"""Uniconta Web API invoice queue, with exactly-once reservation semantics.
Initial credit orders are reviewed by Cantell; monthly renewals of verified
invoice subscriptions are queued automatically. Uncertain writes are NOT retried.
"""
import json
import os
import re
import secrets
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo
import billing
import payments

DK=ZoneInfo("Europe/Copenhagen")


def item_map():
    """Map persistent Dox plan IDs to distinct, explicitly configured ERP items."""
    try:
        mapping=json.loads(os.getenv("CANTELL_UNICONTA_ITEM_MAP",""))
    except (TypeError,ValueError):
        raise ValueError("Dox-varenumrene er ikke konfigureret.") from None
    if (not isinstance(mapping,dict) or not mapping
            or any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",k)
                   or not isinstance(v,str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,40}",v)
                   for k,v in mapping.items())
            or len(set(mapping.values()))!=len(mapping)):
        raise ValueError("Dox-varenumrene er ugyldigt konfigureret.")
    return mapping


def item_for_plan(plan_id):
    item=item_map().get(plan_id)
    if not item:
        raise ValueError("Pakken mangler et særskilt varenummer i Uniconta.")
    return item


def ready():
    if not (billing.commercial_enabled() and os.getenv("CANTELL_UNICONTA_ENABLED")=="1"
            and all(os.getenv(k) for k in ("CANTELL_UNICONTA_USERNAME","CANTELL_UNICONTA_PASSWORD",
                       "CANTELL_UNICONTA_COMPANY","CANTELL_UNICONTA_ITEM_GROUP","CANTELL_UNICONTA_DEBTOR_GROUP",
                       "CANTELL_UNICONTA_PAYMENT_TERMS"))):
        return False
    try:
        return all(plan[0] in item_map() for plan in billing.DEFAULT_PLANS)
    except ValueError:
        return False


def http(path,token=None,data=None):
    headers={"Content-Type":"application/json","User-Agent":"Cantell-Dox"}
    if token: headers["Authorization"]="Bearer "+token
    with urlopen(Request("https://api.uniconta.com/"+path, data=json.dumps(data).encode() if data is not None else None,
                         headers=headers),timeout=20) as response:
        return response.read()


class API:
    def __init__(self):
        body=json.loads(http("login",data={"Username":os.environ["CANTELL_UNICONTA_USERNAME"],"Password":os.environ["CANTELL_UNICONTA_PASSWORD"]}))
        self.token=body["token"]
        company=os.environ["CANTELL_UNICONTA_COMPANY"]
        if not company.isdigit(): raise ValueError("Ugyldigt regnskab.")
        reply=http("Company/ChangeCompany/"+company,self.token)
        if company.encode() not in reply or b"Cantell ApS" not in reply:
            raise ValueError("Cantell-regnskabet kunne ikke verificeres.")

    def query(self,table,**filters):
        rows=json.loads(http("Query/Get/"+table,self.token,[{"PropertyName":k,"FilterValue":str(v)} for k,v in filters.items()]))
        if not isinstance(rows,list): raise ValueError("Uniconta returnerede ikke en liste.")
        return rows

    def post(self,path,body):
        return http(path,self.token,body)


def monthly_bounds(period):
    year,month=map(int,period.split("-"))
    start=datetime(year,month,1,tzinfo=DK)
    end=datetime(year+(month==12),month%12+1,1,tzinfo=DK)
    return int(start.timestamp()),int(end.timestamp())


def queue(db,order_id):
    order=payments.order_by_id(db,order_id)
    if not order or order["payment_method"]!="invoice" or order["status"]!="pending":
        raise ValueError("Anmodningen afventer ikke fakturering.")
    if not ready(): raise ValueError("Uniconta er endnu ikke tilsluttet.")
    item_for_plan(order["plan_id"])
    if order["ean"]:
        raise ValueError("EAN-fakturering kræver særskilt kontrol i Uniconta.")
    if not re.fullmatch(r"[0-9]{8}",order["cvr"]) or not db.execute("SELECT 1 FROM billing_invoice_details WHERE order_id=?",(order_id,)).fetchone():
        raise ValueError("Der kræves CVR og fuldstændige fakturaoplysninger.")
    if order["kind"]=="subscription":
        conflict=db.execute("SELECT 1 FROM billing_orders WHERE account_id=? AND id<>? AND kind='subscription' "
                            "AND (status='approved' AND payment_state NOT IN ('cancelled','expired') "
                            "OR status='pending' AND payment_state='invoice_queued')",(order["account_id"],order["id"])).fetchone()
        if conflict: raise ValueError("Kontoen har allerede et abonnement eller en ordre under behandling.")
    period=billing.billing_month()[0] if order["kind"]=="subscription" else "single"
    db.execute("INSERT INTO billing_invoice_jobs(id,order_id,period,state,created) VALUES (?,?,?,'queued',?) "
               "ON CONFLICT(order_id,period) DO NOTHING",(secrets.token_hex(16),order_id,period,billing.now()))
    db.execute("UPDATE billing_orders SET payment_state='invoice_queued' WHERE id=?",(order_id,))


def queue_renewals(db):
    period=billing.billing_month()[0]
    for order in db.execute("SELECT o.* FROM billing_orders o JOIN billing_accounts a ON a.id=o.account_id "
                            "WHERE o.kind='subscription' AND o.provider='uniconta' AND o.status='approved' "
                            "AND o.payment_state='invoiced' AND a.mode='monthly' AND a.payment_method='invoice'").fetchall():
        db.execute("INSERT INTO billing_invoice_jobs(id,order_id,period,state,created) VALUES (?,?,?,'queued',?) "
                   "ON CONFLICT(order_id,period) DO NOTHING",(secrets.token_hex(16),order["id"],period,billing.now()))


def decimal_ore(value):
    return int(Decimal(str(value))*100)


def ensure_debtor(api,order,details):
    cvr=order["cvr"]
    candidates=[d for d in api.query("DebtorClient",CompanyRegNo=cvr) if str(d.get("CompanyRegNo",""))==cvr]
    if len(candidates)>1: raise ValueError("Flere debitorer har samme CVR.")
    if not candidates:
        # Deterministic account number ensures an interrupted create cannot be
        # duplicated. Group/terms/item are approved configuration, not guesses.
        account="DOX-"+cvr
        if api.query("DebtorClient",Account=account):
            raise ValueError("Kontonummeret er allerede i brug.")
        api.post("Crud/Insert/DebtorClient",{"Account":account,"Name":order["company"],"CompanyRegNo":cvr,
                   "Address1":details["address"],"ZipCode":details["postcode"],"City":details["city"],
                   "Country":"Denmark","Currency":"DKK","VatZone":"Domestic","Group":os.environ["CANTELL_UNICONTA_DEBTOR_GROUP"],
                   "PaymentTerms":os.environ["CANTELL_UNICONTA_PAYMENT_TERMS"],"InvoiceEmail":order["invoice_email"]})
        candidates=[d for d in api.query("DebtorClient",Account=account) if str(d.get("Account"))==account and str(d.get("CompanyRegNo"))==cvr]
    if len(candidates)!=1: raise ValueError("Debitoren kunne ikke bekræftes.")
    d=candidates[0]
    if (d.get("Blocked") is not False or d.get("CountryName")!="Denmark" or d.get("VatZone")!="Domestic"
            or d.get("Currency") not in ("DKK","") or d.get("PricesInclVat") is not False
            or d.get("InvoiceAccount") not in (None,"",d.get("Account")) or d.get("EndDiscountPct") or d.get("LineDiscountPct")):
        raise ValueError("Debitorens moms, valuta eller kreditvilkår kræver kontrol.")
    # Do not silently overwrite an existing customer's master data or email.
    if str(d.get("InvoiceEmail") or "").strip().lower()!=order["invoice_email"].lower():
        raise ValueError("Faktura-e-mail matcher ikke debitorens stamdata.")
    return str(d["Account"])


def invoice(api,order,details,job):
    item=item_for_plan(order["plan_id"])
    items=[x for x in api.query("InvItemClient",Item=item) if str(x.get("Item"))==item]
    if (len(items)!=1 or items[0].get("Blocked") is not False
            or items[0].get("ItemType")!="Service"
            or items[0].get("Group")!=os.environ["CANTELL_UNICONTA_ITEM_GROUP"]):
        raise ValueError("Dox-varenummeret kunne ikke bekræftes.")
    debtor=ensure_debtor(api,order,details)
    ref="DOX-"+job["id"]
    def matching(table):
        return [r for r in api.query(table,Remark=ref) if r.get("Remark")==ref and str(r.get("Account"))==debtor]
    # Recovery from an already posted invoice is read-only and must uniquely
    # match verified debtor and total. Never create an additional invoice.
    previous=matching("DebtorInvoiceClient")
    if len(previous)>1: raise ValueError("Mulige dubletfakturaer.")
    if previous:
        created=previous[0]
    else:
        existing=matching("DebtorOrderClient")
        if len(existing)>1: raise ValueError("Mulige dubletordrer.")
        if not existing:
            api.post("Crud/InsertMasterAndDetails/DebtorOrderClient/DebtorOrderLineClient",{
                "Master":{"Account":debtor,"Remark":ref,"Requisition":order["reference"],"PricesInclVat":False},
                "Details":[{"Item":item,"Qty":order["quantity"],"Price":order["price_ore"]/100,"Discount":0,
                            "DiscountPct":0,"Text":"Cantell Dox – "+order["plan_name"]+" · "+job["period"]}]})
            existing=matching("DebtorOrderClient")
        if len(existing)!=1: raise ValueError("Salgsordren kunne ikke bekræftes.")
        number=existing[0].get("OrderNumber")
        if not str(number).isdigit(): raise ValueError("Ugyldigt ordrenummer.")
        lines=api.query("DebtorOrderLineClient",OrderNumber=number)
        if (len(lines)!=1 or str(lines[0].get("Item"))!=item or Decimal(str(lines[0].get("Qty")))!=order["quantity"]
                or decimal_ore(lines[0].get("Price"))!=order["price_ore"] or lines[0].get("DiscountPct") or lines[0].get("Discount")):
            raise ValueError("Varelinjen afviger fra det aftalte beløb.")
        api.post("Invoice/GenerateDebtorInvoice",{"OrderNumber":int(number),"Date":datetime.now(DK).isoformat(),
                                               "Simulate":False,"SendEmail":True,"SendXML":False})
        previous=matching("DebtorInvoiceClient")
        if len(previous)!=1: raise ValueError("Faktura kunne ikke genfindes efter postering.")
        created=previous[0]
    number=created.get("InvoiceNumber")
    if decimal_ore(created.get("Amount", "-1")) != order["price_ore"]*order["quantity"]:
        raise ValueError("Posteret beløb kunne ikke verificeres.")
    if not str(number or "").isdigit():
        raise ValueError("Fakturanummer kunne ikke verificeres.")
    return debtor,str(number)


def process_one(database):
    """Claim a job durably before any external write. A timeout is review,
    never an automatic retry, because an ERP may commit before responding."""
    if not ready(): return False
    with database() as db:
        db.lock_for_write()
        queue_renewals(db)
        row=db.execute("SELECT * FROM billing_invoice_jobs WHERE state='queued' ORDER BY created LIMIT 1").fetchone()
        if not row: return False
        job=dict(row)
        order=dict(payments.order_by_id(db,job["order_id"]))
        ds=db.execute("SELECT * FROM billing_invoice_details WHERE order_id=?",(order["id"],)).fetchone()
        details=dict(ds) if ds else {}
        db.execute("UPDATE billing_invoice_jobs SET state='processing' WHERE id=?",(job["id"],))
    try:
        debtor,number=invoice(API(),order,details,job)
        start,end=monthly_bounds(job["period"]) if order["kind"]=="subscription" else (0,0)
        with database() as db:
            db.lock_for_write()
            current=payments.order_by_id(db,order["id"])
            payments.activate(db,current,"uniconta",number,start,end)
            db.execute("UPDATE billing_invoice_jobs SET state='invoiced',debtor=?,invoice_number=? WHERE id=?",
                       (debtor,number,job["id"]))
    except Exception:
        with database() as db:
            db.lock_for_write()
            db.execute("UPDATE billing_invoice_jobs SET state='review',detail=? WHERE id=?",
                       ("Uniconta-resultatet kunne ikke verificeres. Kontrollér DOX-"+job["id"]+" før videre behandling.",job["id"]))
    return True
