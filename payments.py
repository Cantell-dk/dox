"""Payment provider boundary. No provider calls until explicitly configured.
Stripe Checkout handles card credentials. Dox accepts authenticated, signed
webhook events only; a checkout redirect is never a payment confirmation.
"""
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from urllib.error import URLError

import billing

STRIPE_VERSION = "2024-06-20"
ORDER = re.compile(r"[0-9a-f]{32}\Z")
PROVIDER_ID = re.compile(r"[A-Za-z0-9_]{3,200}\Z")


def stripe_ready():
    key = os.getenv("CANTELL_STRIPE_SECRET_KEY", "")
    mode = os.getenv("CANTELL_STRIPE_MODE", "")
    return (mode in ("test", "live") and key.startswith(("sk_"+mode+"_", "rk_"+mode+"_"))
            and os.getenv("CANTELL_STRIPE_WEBHOOK_SECRET", "").startswith("whsec_")
            and os.getenv("CANTELL_STRIPE_TAX_RATE_ID", "").startswith("txr_")
            and (mode != "live" or (billing.commercial_enabled() and os.getenv("CANTELL_SERVER_PDF") == "1")))


def init(db):
    for sql in (
        """CREATE TABLE IF NOT EXISTS billing_provider_events (
          provider TEXT NOT NULL, event_id TEXT NOT NULL, received BIGINT NOT NULL,
          event_type TEXT NOT NULL, PRIMARY KEY(provider,event_id))""",
        """CREATE TABLE IF NOT EXISTS billing_checkouts (
          order_id TEXT PRIMARY KEY REFERENCES billing_orders(id), session_id TEXT UNIQUE,
          checkout_url TEXT, subscription_id TEXT UNIQUE, payment_intent TEXT UNIQUE,
          created BIGINT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS billing_stripe_customers (
          order_id TEXT PRIMARY KEY REFERENCES billing_orders(id), customer_id TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS billing_period_receipts (
          provider TEXT NOT NULL, receipt TEXT NOT NULL, order_id TEXT NOT NULL REFERENCES billing_orders(id),
          account_id TEXT NOT NULL REFERENCES billing_accounts(id), period_start BIGINT NOT NULL,
          period_end BIGINT NOT NULL, PRIMARY KEY(provider,receipt))""",
        """CREATE TABLE IF NOT EXISTS billing_invoice_jobs (
          id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES billing_orders(id),
          period TEXT NOT NULL, state TEXT NOT NULL, created BIGINT NOT NULL,
          debtor TEXT, invoice_number TEXT, detail TEXT NOT NULL DEFAULT '',
          UNIQUE(order_id,period))""",
        """CREATE TABLE IF NOT EXISTS billing_invoice_details (
          order_id TEXT PRIMARY KEY REFERENCES billing_orders(id), address TEXT NOT NULL,
          postcode TEXT NOT NULL, city TEXT NOT NULL)""",
        """CREATE TABLE IF NOT EXISTS billing_sales_order_jobs (
          id TEXT PRIMARY KEY, order_id TEXT NOT NULL REFERENCES billing_orders(id),
          source TEXT NOT NULL CHECK(source IN ('stripe','uniconta')),
          receipt TEXT NOT NULL, period TEXT NOT NULL, state TEXT NOT NULL,
          created BIGINT NOT NULL, debtor TEXT, sales_order_number TEXT,
          name TEXT NOT NULL DEFAULT '', email TEXT NOT NULL DEFAULT '',
          address TEXT NOT NULL DEFAULT '', postcode TEXT NOT NULL DEFAULT '',
          city TEXT NOT NULL DEFAULT '', detail TEXT NOT NULL DEFAULT '',
          UNIQUE(source,order_id,receipt))""",
    ):
        db.execute(sql)


def stripe_api(path, fields=None, idempotency=None):
    if not stripe_ready():
        raise ValueError("Kortbetaling er endnu ikke tilsluttet.")
    headers = {"Authorization": "Bearer " + os.environ["CANTELL_STRIPE_SECRET_KEY"],
               "Stripe-Version": STRIPE_VERSION, "User-Agent": "Cantell-Dox"}
    if idempotency:
        headers["Idempotency-Key"] = idempotency
    if fields is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = Request("https://api.stripe.com/v1/" + path,
                      data=urlencode(fields).encode() if fields is not None else None, headers=headers)
    try:
        with urlopen(request, timeout=12) as result:
            return json.load(result)
    except (URLError, OSError, ValueError):
        # Never log keys, request payloads or Stripe's potentially sensitive responses.
        raise RuntimeError("Kunne ikke kontakte Stripe. Prøv igen via den eksisterende anmodning.") from None


def checkout_fields(order, email, origin):
    subscription = order["kind"] == "subscription"
    order_id = order["id"]
    prefix = "line_items[0][price_data]"
    result = {
        "mode": "subscription" if subscription else "payment",
        "payment_method_types[0]": "card", "currency": "dkk",
        "client_reference_id": order_id, "metadata[dox_order]": order_id,
        "success_url": origin+"/abonnement?betaling=afventer",
        "cancel_url": origin+"/abonnement?betaling=afbrudt",
        "customer_email": email, "locale": "da",
        "billing_address_collection": "required",
        "line_items[0][quantity]": str(order["quantity"]),
        "line_items[0][tax_rates][0]": os.environ["CANTELL_STRIPE_TAX_RATE_ID"],
        prefix+"[currency]": "dkk",
        prefix+"[unit_amount]": str(order["price_ore"]),
        prefix+"[tax_behavior]": "exclusive",
        prefix+"[product_data][name]": "Cantell Dox – "+order["plan_name"],
        # Restrict initial commercial launch to DKK/Danish billing. Stripe's
        # address is validated again on fulfillment, tax setup must be approved.
    }
    # Keep provider billing and entitlement on identical paid monthly periods.
    if subscription:
        result[prefix+"[recurring][interval]"] = "month"
        result["subscription_data[metadata][dox_order]"] = order_id
    else:
        result["payment_intent_data[metadata][dox_order]"] = order_id
    return result


def checkout_start(db, user, order_id, origin):
    if not stripe_ready() or not ORDER.fullmatch(str(order_id)):
        raise ValueError("Kortbetaling er ikke tilgængelig.")
    target = billing.scope(db, user["id"])
    account = billing.account_for(db, *target[:2])
    if not account or target[1] != user["id"]:
        raise ValueError("Bestillingen findes ikke.")
    order = db.execute("SELECT * FROM billing_orders WHERE id=? AND account_id=?", (order_id, account["id"])).fetchone()
    if not order or order["payment_method"] != "card" or order["status"] != "pending":
        raise ValueError("Bestillingen afventer ikke kortbetaling.")
    if order["kind"] == "subscription":
        other=db.execute("SELECT 1 FROM billing_orders WHERE account_id=? AND id<>? AND kind='subscription' "
                         "AND (status='approved' AND payment_state NOT IN ('cancelled','expired') "
                         "OR status='pending' AND payment_state IN ('invoice_queued','order_queued','order_review'))",(account["id"],order_id)).fetchone()
        if other: raise ValueError("Der findes allerede et abonnement eller en fakturaanmodning under behandling.")
        conflict = db.execute(
            "SELECT 1 FROM billing_orders o JOIN billing_checkouts c ON o.id=c.order_id "
            "WHERE o.account_id=? AND o.id<>? AND o.kind='subscription' "
            "AND o.status IN ('pending','approved') AND o.payment_state NOT IN ('cancelled','expired')", (account["id"],order_id)).fetchone()
        if conflict or account["mode"] == "monthly":
            raise ValueError("Der findes allerede et abonnement eller en åbent betalingsforløb. Kontakt Cantell ved ændring.")
    checkout = db.execute("SELECT * FROM billing_checkouts WHERE order_id=?", (order_id,)).fetchone()
    if checkout and checkout["checkout_url"]:
        return checkout["checkout_url"]
    if checkout and billing.now() - checkout["created"] > 23*3600:
        raise ValueError("Betalingsforløbet er udløbet; kontakt Cantell, før der forsøges igen.")
    db.execute("INSERT INTO billing_checkouts(order_id,created) VALUES (?,?) ON CONFLICT(order_id) DO NOTHING",(order_id,billing.now()))
    # Reserve durably before calling provider. Stripe's idempotency key protects
    # a retry if the request reached Stripe but the response was lost.
    db.commit()
    session = stripe_api("checkout/sessions", checkout_fields(order,order["invoice_email"] or user["email"],origin), "dox-"+order_id)
    session_id, url = session.get("id",""), session.get("url","")
    parsed = urlsplit(url)
    if not PROVIDER_ID.fullmatch(session_id) or not session_id.startswith("cs_") or parsed.scheme != "https" or parsed.hostname != "checkout.stripe.com":
        raise RuntimeError("Stripe returnerede ikke en gyldig betalingsside.")
    db.lock_for_write()
    db.execute("UPDATE billing_checkouts SET session_id=?,checkout_url=? WHERE order_id=?", (session_id,url,order_id))
    return url


def verified_event(raw, header, secret, now=None):
    timestamp = None
    signatures = []
    for field in (header or "").split(","):
        k, _, v = field.partition("=")
        if k == "t":
            timestamp = int(v)
        elif k == "v1":
            signatures.append(v)
    if not timestamp or abs((time.time() if now is None else now)-timestamp) > 300:
        raise ValueError("Ugyldig tidsangivelse.")
    proof = hmac.new(secret.encode(), str(timestamp).encode()+b"."+raw, hashlib.sha256).hexdigest()
    if not any(hmac.compare_digest(proof, sig) for sig in signatures):
        raise ValueError("Ugyldig webhook-signatur.")
    event = json.loads(raw)
    if not isinstance(event,dict) or not PROVIDER_ID.fullmatch(str(event.get("id",""))):
        raise ValueError("Ugyldig hændelse.")
    return event


def order_by_id(db, order_id):
    return db.execute("SELECT * FROM billing_orders WHERE id=?", (order_id,)).fetchone() if ORDER.fullmatch(str(order_id)) else None


def invoice_period(invoice, order):
    # API version is fixed for this endpoint. Only the exact subscription line
    # belonging to this Dox order grants access; no prorated/unknown items.
    lines = invoice.get("lines",{}).get("data",[])
    if invoice.get("lines",{}).get("has_more") or len(lines)!=1:
        raise ValueError("Fakturaens abonnementslinje kunne ikke verificeres.")
    item = lines[0]
    start, end = item.get("period",{}).get("start"), item.get("period",{}).get("end")
    if (item.get("proration") or item.get("amount")!=order["price_ore"]
            or type(start) is not int or type(end) is not int or not 27*86400 <= end-start <= 32*86400):
        raise ValueError("Fakturaperiode eller beløb kunne ikke verificeres.")
    return start,end


def activate(db, order, provider, receipt, start, end):
    # Unique external receipt is the authority for fulfillment.
    inserted = db.execute("INSERT INTO billing_period_receipts VALUES (?,?,?,?,?,?) "
                          "ON CONFLICT(provider,receipt) DO NOTHING RETURNING receipt",
                          (provider,receipt,order["id"],order["account_id"],start,end)).fetchone()
    if not inserted:
        return
    if order["status"] == "pending":
        billing.resolve_order(db,{"action":"approve","id":order["id"]}, verified=True)
    elif order["status"] != "approved":
        raise ValueError("Betalingen knytter sig til en afsluttet ordre. Kontakt Cantell.")
    db.execute("UPDATE billing_orders SET payment_state=?,provider=? WHERE id=?",
               ("ordered" if provider=="uniconta" else "paid",provider,order["id"]))


def expected_gross(order):
    subtotal=order["price_ore"]*order["quantity"]
    return subtotal+(subtotal*25+50)//100


def queue_stripe_sale(db, order, receipt, period, name, email, address):
    """Durably record every verified Stripe payment, including renewals.
    No ERP call in the webhook and no automatic posting. Missing customer
    details leave an explicit review job, not a lost paid sale."""
    address=address or {}
    name=str(order["company"] or name or "").strip()[:150]
    # The customer's confirmed Dox billing address is independent from the
    # cardholder's Stripe address. Earlier orders did not capture it; preserve
    # the signed Stripe fallback for those already in progress.
    saved=db.execute("SELECT * FROM billing_invoice_details WHERE order_id=?",(order["id"],)).fetchone()
    if saved:
        email=str(order["invoice_email"] or "").strip()[:250]
        street,postcode,city=(saved[k] for k in ("address","postcode","city"))
    else:
        email=str(email or order["invoice_email"] or "").strip()[:250]
        street=" ".join(str(address.get(k) or "").strip() for k in ("line1","line2")).strip()[:150]
        postcode=str(address.get("postal_code") or "").strip()
        city=str(address.get("city") or "").strip()[:100]
    valid=bool(name and re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",email) and street
               and re.fullmatch(r"[0-9]{4}",postcode) and city and address.get("country")=="DK")
    db.execute("INSERT INTO billing_sales_order_jobs(id,order_id,source,receipt,period,state,created,name,email,address,postcode,city,detail) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(source,order_id,receipt) DO NOTHING",
               (secrets.token_hex(16),order["id"],"stripe",receipt,period,"queued" if valid else "review",billing.now(),
                name,email,street,postcode[:12],city,"" if valid else "Kortbetalt – manglende fakturaoplysninger. Kontrollér Stripe-betalingen manuelt."))


def apply_stripe_event(db,event):
    if event.get("livemode") != (os.getenv("CANTELL_STRIPE_MODE")=="live"):
        raise ValueError("Forkert Stripe-miljø.")
    event_type=event.get("type","")
    if db.execute("SELECT 1 FROM billing_provider_events WHERE provider='stripe' AND event_id=?", (event["id"],)).fetchone():
        return
    obj=event.get("data",{}).get("object",{})
    if event_type in ("checkout.session.completed","checkout.session.async_payment_succeeded"):
        order=order_by_id(db,obj.get("metadata",{}).get("dox_order"))
        if order:
            c=db.execute("SELECT * FROM billing_checkouts WHERE order_id=?", (order["id"],)).fetchone()
            if (not c or order["payment_method"]!="card" or (c["session_id"] and c["session_id"]!=obj.get("id"))
                    or obj.get("client_reference_id")!=order["id"] or obj.get("currency")!="dkk"
                    or obj.get("amount_subtotal")!=order["price_ore"]*order["quantity"]):
                raise ValueError("Stripe Checkout matcher ikke bestillingen.")
            if obj.get("customer_details",{}).get("address",{}).get("country")!="DK":
                raise ValueError("Kun danske fakturaadresser er understøttet.")
            customer=obj.get("customer")
            if isinstance(customer,str) and customer.startswith("cus_"):
                db.execute("INSERT INTO billing_stripe_customers VALUES (?,?) ON CONFLICT(order_id) DO NOTHING",(order["id"],customer))
            if order["kind"]=="credit" and obj.get("mode")=="payment" and obj.get("payment_status")=="paid":
                intent=obj.get("payment_intent","")
                if (not PROVIDER_ID.fullmatch(str(intent)) or obj.get("amount_total")!=expected_gross(order)
                        or obj.get("total_details",{}).get("amount_tax")!=expected_gross(order)-order["price_ore"]*order["quantity"]):
                    raise ValueError("Betaling kunne ikke verificeres.")
                db.execute("UPDATE billing_checkouts SET session_id=?,payment_intent=? WHERE order_id=?", (obj["id"],intent,order["id"]))
                activate(db,order,"stripe",intent,0,0)
                customer_details=obj.get("customer_details") or {}
                queue_stripe_sale(db,order,intent,"single",customer_details.get("name"),customer_details.get("email"),customer_details.get("address"))
            elif order["kind"]=="subscription" and obj.get("mode")=="subscription":
                sub=obj.get("subscription","")
                if not PROVIDER_ID.fullmatch(str(sub)):
                    raise ValueError("Abonnementet kunne ikke verificeres.")
                db.execute("UPDATE billing_checkouts SET session_id=?,subscription_id=? WHERE order_id=?",(obj["id"],sub,order["id"]))
    elif event_type=="invoice.paid":
        subscription=obj.get("subscription")
        metadata=obj.get("subscription_details",{}).get("metadata",{}) if obj.get("subscription_details") else {}
        order=order_by_id(db,metadata.get("dox_order"))
        if not order and subscription:
            order=db.execute("SELECT o.* FROM billing_orders o JOIN billing_checkouts c ON c.order_id=o.id WHERE c.subscription_id=?", (subscription,)).fetchone()
        if order:
            c=db.execute("SELECT * FROM billing_checkouts WHERE order_id=?", (order["id"],)).fetchone()
            if not c or (c["subscription_id"] and c["subscription_id"]!=subscription) or order["kind"]!="subscription" or order["payment_method"]!="card":
                raise ValueError("Stripe abonnement matcher ikke.")
            if (obj.get("status")!="paid" or not obj.get("paid") or obj.get("currency")!="dkk"
                    or obj.get("amount_paid")!=expected_gross(order) or obj.get("total")!=expected_gross(order)
                    or obj.get("subtotal")!=order["price_ore"]*order["quantity"]
                    or not PROVIDER_ID.fullmatch(str(subscription)) or not PROVIDER_ID.fullmatch(str(obj.get("id","")))):
                raise ValueError("Fakturaen er ikke betalt.")
            # Invoices can arrive before checkout.session.completed; require
            # independent invoice address and immutable order metadata.
            if (obj.get("customer_address") or {}).get("country")!="DK":
                raise ValueError("Kun danske fakturaadresser er understøttet.")
            start,end=invoice_period(obj,order)
            customer=obj.get("customer")
            if isinstance(customer,str) and customer.startswith("cus_"):
                db.execute("INSERT INTO billing_stripe_customers VALUES (?,?) ON CONFLICT(order_id) DO NOTHING",(order["id"],customer))
            db.execute("UPDATE billing_checkouts SET subscription_id=? WHERE order_id=?",(subscription,order["id"]))
            activate(db,order,"stripe",obj["id"],start,end)
            zone=ZoneInfo("Europe/Copenhagen")
            period=f"{datetime.fromtimestamp(start,zone):%d-%m-%Y} – {datetime.fromtimestamp(end,zone):%d-%m-%Y}"
            queue_stripe_sale(db,order,obj["id"],period,obj.get("customer_name"),obj.get("customer_email"),obj.get("customer_address"))
    elif event_type=="checkout.session.expired":
        order=order_by_id(db,obj.get("metadata",{}).get("dox_order"))
        if order and order["status"]=="pending":
            c=db.execute("SELECT * FROM billing_checkouts WHERE order_id=?",(order["id"],)).fetchone()
            if c and c["session_id"]==obj.get("id"):
                db.execute("UPDATE billing_orders SET status='cancelled',payment_state='expired',resolved=? WHERE id=?", (billing.now(),order["id"]))
    elif event_type in ("customer.subscription.deleted","invoice.payment_failed","charge.refunded","charge.dispute.created"):
        field="subscription_id" if event_type in ("customer.subscription.deleted","invoice.payment_failed") else "payment_intent"
        ident=obj.get("id") if event_type=="customer.subscription.deleted" else obj.get("subscription" if field=="subscription_id" else "payment_intent")
        if ident:
            c=db.execute(f"SELECT order_id FROM billing_checkouts WHERE {field}=?", (ident,)).fetchone()
            if c:
                state="cancelled" if event_type=="customer.subscription.deleted" else "failed" if event_type=="invoice.payment_failed" else "review"
                db.execute("UPDATE billing_orders SET payment_state=? WHERE id=?", (state,c["order_id"]))
                # Do not silently restore spent credits; refunds/disputes
                # require manual reconciliation. Paid periods expire naturally.
    db.execute("INSERT INTO billing_provider_events VALUES ('stripe',?,?,?)", (event["id"],billing.now(),event_type))

def manage_subscription(db,user,origin):
    target=billing.scope(db,user["id"])
    acct=billing.account_for(db,*target[:2])
    if not acct or target[1]!=user["id"]:
        raise ValueError("Kun kontoejeren kan administrere abonnementet.")
    order=db.execute("SELECT o.*,c.customer_id FROM billing_orders o LEFT JOIN billing_stripe_customers c ON c.order_id=o.id "
                     "WHERE o.account_id=? AND o.kind='subscription' AND o.status='approved' "
                     "AND o.provider IS NOT NULL ORDER BY o.resolved DESC LIMIT 1",(acct["id"],)).fetchone()
    if not order: raise ValueError("Der findes ikke et aktivt betalingsabonnement.")
    if order["provider"]=="uniconta":
        db.execute("UPDATE billing_orders SET payment_state='cancelled' WHERE id=?",(order["id"],))
        return {"cancelled":True}
    if not order["customer_id"] or not stripe_ready(): raise ValueError("Stripe-administration er endnu ikke klar. Kontakt Cantell.")
    session=stripe_api("billing_portal/sessions",{"customer":order["customer_id"],"return_url":origin+"/abonnement"})
    url=session.get("url","")
    parsed=urlsplit(url)
    if parsed.scheme!="https" or parsed.hostname!="billing.stripe.com": raise RuntimeError("Stripe returnerede ikke en gyldig administrationsside.")
    return {"checkoutUrl":url}
