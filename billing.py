"""Dox billing foundation: plans, manual orders, account entitlements and immutable usage.

All writes are made inside the caller's serialized database transaction. No payment
provider is contacted; an approved request is a manual entitlement, not a payment receipt.
"""
from datetime import datetime, timezone, timedelta
import re
import os
import secrets
import time
from zoneinfo import ZoneInfo

DEFAULT_PLANS = (
    ("single", "Enkeltkøb", "credit", 1, 4900, 1),
    ("basis", "Basis", "subscription", 10, 19900, 1),
    ("erhverv", "Erhverv", "subscription", 50, 49900, 1),
    ("professionel", "Professionel", "subscription", 200, 119900, 1),
)
METHODS = {"manual", "card", "invoice"}
MODES = {"pilot", "monthly", "credits", "unlimited", "paused"}


class LimitError(ValueError):
    """No new finalized document is permitted for this account."""


def now():
    return int(time.time())


def billing_month(timestamp=None):
    date = datetime.fromtimestamp(now() if timestamp is None else timestamp, ZoneInfo("Europe/Copenhagen"))
    month = date.strftime("%Y-%m")
    renewal = f"{date.year + (date.month == 12):04d}-{date.month % 12 + 1:02d}-01"
    return month, renewal


def calendar_bounds(timestamp=None, card=False):
    zone=timezone.utc if card else ZoneInfo("Europe/Copenhagen")
    date=datetime.fromtimestamp(now() if timestamp is None else timestamp,zone)
    start=datetime(date.year,date.month,1,tzinfo=zone)
    end=datetime(date.year+(date.month==12),date.month%12+1,1,tzinfo=zone)
    return int(start.timestamp()),int(end.timestamp())


def prorated_ore(price, timestamp, card=False):
    start,end=calendar_bounds(timestamp,card)
    if not card:
        day=datetime.fromtimestamp(timestamp,ZoneInfo("Europe/Copenhagen"))
        # Invoice quotes are stable for the whole purchase date (whole days).
        days=(datetime.fromtimestamp(end,ZoneInfo("Europe/Copenhagen")).date()-day.date()).days
        total=(datetime.fromtimestamp(end,ZoneInfo("Europe/Copenhagen")).date()-datetime.fromtimestamp(start,ZoneInfo("Europe/Copenhagen")).date()).days
        return (price*days+total//2)//total
    # The card amount is finalized by the payment provider at checkout. Both
    # methods charge proportionally to the remaining time, never per seat.
    return max(0,min(price,(price*(end-timestamp)+(end-start)//2)//(end-start)))


def end_date(timestamp):
    return (datetime.fromtimestamp(timestamp,ZoneInfo("Europe/Copenhagen")).date()-timedelta(days=1)).isoformat()


def subscription_order(db,account_id):
    return db.execute("SELECT o.* FROM billing_orders o WHERE o.account_id=? AND o.kind='subscription' "
                      "AND o.status='approved' AND o.provider IS NOT NULL ORDER BY o.resolved DESC,o.created DESC LIMIT 1",(account_id,)).fetchone()


def cancellation(db,order_id):
    return db.execute("SELECT * FROM billing_subscription_cancellations WHERE order_id=?",(order_id,)).fetchone()


def init(db):
    schema = """
    CREATE TABLE IF NOT EXISTS billing_migrations (
      name TEXT PRIMARY KEY, completed BIGINT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS billing_grandfathered (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS billing_pilot_users (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS billing_plans (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('subscription','credit')),
      allowance INTEGER NOT NULL CHECK(allowance>0), price_ore INTEGER NOT NULL CHECK(price_ore>=0),
      enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
    );
    CREATE TABLE IF NOT EXISTS billing_accounts (
      id TEXT PRIMARY KEY, user_id INTEGER UNIQUE REFERENCES users(id) ON DELETE SET NULL,
      team_id INTEGER UNIQUE REFERENCES teams(owner_id) ON DELETE SET NULL,
      mode TEXT NOT NULL CHECK(mode IN ('pilot','monthly','credits','unlimited','paused')),
      plan_id TEXT REFERENCES billing_plans(id), plan_name TEXT NOT NULL DEFAULT '',
      allowance INTEGER NOT NULL DEFAULT 0 CHECK(allowance>=0), price_ore INTEGER NOT NULL DEFAULT 0 CHECK(price_ore>=0),
      payment_method TEXT NOT NULL DEFAULT 'manual' CHECK(payment_method IN ('manual','card','invoice')),
      changed BIGINT NOT NULL, CHECK(user_id IS NULL OR team_id IS NULL)
    );
    CREATE TABLE IF NOT EXISTS billing_managed_users (
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
    );
    CREATE TABLE IF NOT EXISTS billing_usage (
      id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES billing_accounts(id),
      period TEXT NOT NULL, source TEXT NOT NULL CHECK(source IN ('monthly','credit','open','exempt')),
      occurred BIGINT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS billing_usage_period ON billing_usage(account_id,period,source);
    CREATE TABLE IF NOT EXISTS billing_document_keys (
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, document_id TEXT NOT NULL,
      event_id TEXT NOT NULL REFERENCES billing_usage(id), PRIMARY KEY(user_id,document_id)
    );
    CREATE TABLE IF NOT EXISTS billing_credit_grants (
      id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES billing_accounts(id),
      quantity INTEGER NOT NULL CHECK(quantity>0), note TEXT NOT NULL, occurred BIGINT NOT NULL,
      order_id TEXT UNIQUE
    );
    CREATE TABLE IF NOT EXISTS billing_orders (
      id TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES billing_accounts(id),
      plan_id TEXT NOT NULL REFERENCES billing_plans(id), plan_name TEXT NOT NULL,
      kind TEXT NOT NULL CHECK(kind IN ('subscription','credit')), allowance INTEGER NOT NULL CHECK(allowance>0),
      price_ore INTEGER NOT NULL CHECK(price_ore>=0), quantity INTEGER NOT NULL CHECK(quantity>0),
      payment_method TEXT NOT NULL CHECK(payment_method IN ('card','invoice')),
      company TEXT NOT NULL DEFAULT '', cvr TEXT NOT NULL DEFAULT '', ean TEXT NOT NULL DEFAULT '',
      invoice_email TEXT NOT NULL DEFAULT '', reference TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','cancelled')),
      payment_state TEXT NOT NULL DEFAULT 'unconfirmed',
      provider TEXT, provider_ref TEXT, created BIGINT NOT NULL, resolved BIGINT,
      UNIQUE(provider,provider_ref)
    );
    CREATE INDEX IF NOT EXISTS billing_orders_account ON billing_orders(account_id,created);
    CREATE TABLE IF NOT EXISTS billing_subscription_cancellations (
      order_id TEXT PRIMARY KEY REFERENCES billing_orders(id), effective_at BIGINT NOT NULL, requested BIGINT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS billing_calendar_subscriptions (
      order_id TEXT PRIMARY KEY REFERENCES billing_orders(id), anchor BIGINT NOT NULL, quoted_at BIGINT NOT NULL
    );
    """
    for statement in schema.split(";"):
        if statement.strip():
            db.execute(statement)
    # Snapshot all accounts at the first deployment of commercial access. Never
    # repeat this on restart: new registrations must not inherit the exemption.
    if not db.execute("SELECT 1 FROM billing_migrations WHERE name='grandfather-v1'").fetchone():
        db.execute("INSERT INTO billing_grandfathered(user_id) SELECT id FROM users WHERE 1=1 ON CONFLICT(user_id) DO NOTHING")
        db.execute("INSERT INTO billing_migrations VALUES ('grandfather-v1',?)", (now(),))
    # All accounts created before the first actual commercial launch keep the
    # same permanent free access. Never repeat the launch snapshot.
    if commercial_enabled() and os.getenv("CANTELL_GRANDFATHER_ON_LAUNCH")=="1" and not db.execute(
            "SELECT 1 FROM billing_migrations WHERE name='grandfather-launch-v1'").fetchone():
        db.execute("INSERT INTO billing_grandfathered(user_id) SELECT id FROM users WHERE 1=1 ON CONFLICT(user_id) DO NOTHING")
        db.execute("INSERT INTO billing_migrations VALUES ('grandfather-launch-v1',?)",(now(),))
    for plan in DEFAULT_PLANS:
        db.execute("INSERT INTO billing_plans VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING", plan)


def plan_list(db, public=False):
    return [dict(row) for row in db.execute(
        "SELECT * FROM billing_plans " + ("WHERE enabled=1 " if public else "") +
        "ORDER BY CASE WHEN kind='subscription' THEN 0 ELSE 1 END, allowance, name"
    ).fetchall()]


def integer(value, label, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} skal være et helt tal mellem {low} og {high}.")
    return value


def short(value, label, limit, required=False):
    if not isinstance(value, str) or len(value.strip()) > limit or (required and not value.strip()):
        raise ValueError(f"Ugyldigt felt: {label}.")
    return value.strip()


def plan_by_id(db, plan_id, enabled=False):
    if not isinstance(plan_id, str):
        raise ValueError("Vælg en gyldig pakke.")
    row = db.execute("SELECT * FROM billing_plans WHERE id=?" + (" AND enabled=1" if enabled else ""), (plan_id,)).fetchone()
    if not row:
        raise ValueError("Pakken findes ikke eller er ikke længere tilgængelig.")
    return row


def save_plan(db, data):
    name = short(data.get("name"), "navn", 80, True)
    kind = data.get("kind")
    if kind not in ("subscription", "credit"):
        raise ValueError("Vælg abonnement eller dokumentpakke.")
    allowance = integer(data.get("allowance"), "Dokumentantal", 1, 1_000_000)
    price = integer(data.get("price_ore"), "Pris i øre", 0, 100_000_000)
    enabled = data.get("enabled")
    if type(enabled) is not bool:
        raise ValueError("Angiv om pakken skal være synlig.")
    plan_id = data.get("id")
    if plan_id:
        previous = plan_by_id(db, plan_id)
        if previous["kind"] != kind:
            raise ValueError("Pakkens type kan ikke ændres. Opret i stedet en ny pakke.")
        db.execute("UPDATE billing_plans SET name=?,allowance=?,price_ore=?,enabled=? WHERE id=?",
                   (name, allowance, price, int(enabled), plan_id))
    else:
        db.execute("INSERT INTO billing_plans VALUES (?,?,?,?,?,?)",
                   (secrets.token_hex(16), name, kind, allowance, price, int(enabled)))


def scope(db, user_id):
    team = db.execute("SELECT t.owner_id,t.name FROM teams t JOIN team_members m ON m.team_id=t.owner_id "
                      "WHERE m.user_id=?", (user_id,)).fetchone()
    if team:
        return ("team", team["owner_id"], team["name"])
    user = db.execute("SELECT name FROM users WHERE id=?", (user_id,)).fetchone()
    if not user:
        raise ValueError("Brugeren findes ikke.")
    return ("user", user_id, user["name"])


def account_for(db, kind, subject, create=False):
    column = "team_id" if kind == "team" else "user_id"
    row = db.execute(f"SELECT * FROM billing_accounts WHERE {column}=?", (subject,)).fetchone()
    if row is None and create:
        db.execute(f"INSERT INTO billing_accounts(id,{column},mode,changed) VALUES (?,?,?,?)",
                   (secrets.token_hex(16), subject, "pilot", now()))
        row = db.execute(f"SELECT * FROM billing_accounts WHERE {column}=?", (subject,)).fetchone()
    return row


def account_target(db, kind, subject):
    if kind not in ("user", "team") or type(subject) is not int:
        raise ValueError("Vælg en gyldig konto.")
    row = db.execute("SELECT name FROM " + ("teams WHERE owner_id=?" if kind == "team" else "users WHERE id=?"),
                     (subject,)).fetchone()
    if not row:
        raise ValueError("Kontoen findes ikke længere.")
    return (kind, subject, row["name"])


def is_managed(db, user_id):
    return bool(db.execute("SELECT 1 FROM billing_managed_users WHERE user_id=?", (user_id,)).fetchone())


def mark_managed(db, kind, subject):
    if kind == "team":
        db.execute("INSERT INTO billing_managed_users(user_id) SELECT user_id FROM team_members WHERE team_id=? "
                   "ON CONFLICT(user_id) DO NOTHING", (subject,))
    else:
        db.execute("INSERT INTO billing_managed_users(user_id) VALUES (?) ON CONFLICT(user_id) DO NOTHING", (subject,))


def create_team_account(db, owner):
    # The purchaser can create a team afterwards. Move the stable account ID,
    # including paid periods, pending purchases and usage, not the credit values.
    db.execute("UPDATE billing_accounts SET user_id=NULL,team_id=? WHERE user_id=?",(owner,owner))


def prevent_hidden_personal_purchase(db, owner):
    account=account_for(db,"user",owner)
    if not account:
        return
    view=account_view(db,("user",owner,""),account)
    open_order=db.execute("SELECT 1 FROM billing_orders WHERE account_id=? AND (status='pending' OR "
                          "(kind='subscription' AND status='approved' AND provider IS NOT NULL AND "
                          "payment_state NOT IN ('cancelled','expired'))) LIMIT 1",(account["id"],)).fetchone()
    if view["creditBalance"] or view["mode"]=="monthly" or open_order:
        raise ValueError("Du har et personligt abonnement, en saldo eller en uafsluttet bestilling. Opret dit eget team, eller kontakt Cantell før du tilslutter dig et andet team.")


def dissolve_team_account(db, owner):
    account=account_for(db,"team",owner)
    if not account:
        return
    # The last member retains the same balance/renewal and can still cancel.
    # Never silently merge independent account ledgers or strand a subscription.
    if account_for(db,"user",owner):
        raise ValueError("Kontakt Cantell for at lukke teamet og bevare dine kontooplysninger.")
    db.execute("UPDATE billing_accounts SET user_id=?,team_id=NULL WHERE team_id=?",(owner,owner))

def joined_team(db, user_id):
    kind, subject, _ = scope(db, user_id)
    if kind != "team":
        return
    account = account_for(db, kind, subject)
    if account and account["mode"] in ("monthly", "credits", "paused"):
        mark_managed(db, "user", user_id)


def transfer_team(db, old_owner, successor):
    # Stable account ID and ledger follow a transfer of team ownership.
    db.execute("UPDATE billing_accounts SET team_id=? WHERE team_id=?", (successor, old_owner))


def free_profile(db, user_id):
    row = db.execute(
        "SELECT u.role, (p.user_id IS NOT NULL) AS police, "
        "(f.user_id IS NOT NULL) AS grandfathered, (t.user_id IS NOT NULL) AS pilot "
        "FROM users u LEFT JOIN police_users p ON u.id=p.user_id "
        "LEFT JOIN billing_grandfathered f ON u.id=f.user_id "
        "LEFT JOIN billing_pilot_users t ON u.id=t.user_id WHERE u.id=?", (user_id,)).fetchone()
    if not row:
        return None
    if row["role"] == "admin":
        return "administrator"
    if row["police"]:
        return "politi"
    if row["pilot"]:
        return "pilot"
    if row["grandfathered"]:
        return "existing"
    return None


def set_pilot(db, user_id, enabled):
    if type(enabled) is not bool:
        raise ValueError("Vælg en gyldig Pilot-profil.")
    if enabled:
        db.execute("INSERT INTO billing_pilot_users VALUES (?) ON CONFLICT(user_id) DO NOTHING", (user_id,))
    else:
        db.execute("DELETE FROM billing_pilot_users WHERE user_id=?", (user_id,))


def commercial_enabled():
    return os.environ.get("CANTELL_COMMERCIAL_ENABLED") == "1"



def account_view(db, target, account=None, actor=None):
    kind, subject, name = target
    account_id = account["id"] if account else None
    month, renewal = billing_month()
    mode = account["mode"] if account else "pilot"
    paid_period = None
    order=subscription_order(db,account_id) if account_id else None
    scheduled=cancellation(db,order["id"]) if order else None
    if mode == "monthly" and account and account["payment_method"] in ("card","invoice"):
        if order:
            paid_period = db.execute("SELECT period_start,period_end FROM billing_period_receipts WHERE order_id=? "
                                     "AND period_start<=? AND period_end>? ORDER BY period_end DESC LIMIT 1",
                                     (order["id"],now(),now())).fetchone()
            if paid_period and order["payment_state"] not in ("review",) and (not scheduled or now()<scheduled["effective_at"]):
                month = "paid:" + str(paid_period["period_start"])
                renewal = datetime.fromtimestamp(paid_period["period_end"], ZoneInfo("Europe/Copenhagen")).date().isoformat()
            else:
                mode = "credits"   # Purchased extra credits are still usable.
        elif commercial_enabled():
            mode = "credits"
    if mode == "pilot" and actor and (commercial_enabled() or is_managed(db, actor["id"])):
        mode = "pending"
    if mode == "pilot" and not actor:
        # The administrator should see when a team/individual needs explicit activation.
        if kind == "user":
            managed = is_managed(db, subject)
        else:
            managed = bool(db.execute("SELECT 1 FROM billing_managed_users b JOIN team_members m "
                                      "ON m.user_id=b.user_id WHERE m.team_id=? LIMIT 1", (subject,)).fetchone())
        if managed or commercial_enabled():
            mode = "pending"
    totals = db.execute("SELECT source,COUNT(*) AS n FROM billing_usage WHERE account_id=? AND period=? GROUP BY source",
                        (account_id, month)).fetchall() if account_id else []
    by_source = {row["source"]:row["n"] for row in totals}
    credit_balance = 0
    if account_id:
        credit_balance = db.execute(
            "SELECT COALESCE((SELECT SUM(quantity) FROM billing_credit_grants WHERE account_id=?),0) "
            "- (SELECT COUNT(*) FROM billing_usage WHERE account_id=? AND source='credit') AS n",
            (account_id, account_id)).fetchone()["n"]
    allowance = account["allowance"] if account and mode == "monthly" else 0
    monthly_used = by_source.get("monthly", 0)
    remaining = max(0, allowance - monthly_used)
    free = free_profile(db, actor["id"] if actor else subject) if actor or kind == "user" else None
    exempt = bool(free)
    can_manage = not actor or actor["id"] == subject
    cancel_date=end_date(scheduled["effective_at"]) if scheduled else None
    if order and not scheduled and paid_period:
        cancel_on=end_date(paid_period["period_end"])
    else:
        cancel_on=end_date(calendar_bounds()[1])
    return {"subscriptionOrderId":order["id"] if order else None,
            "canCancel":bool(can_manage and order and not scheduled and order["payment_state"] not in ("cancelled","expired")),
            "cancelDate":cancel_date,"cancelOn":cancel_on,
            "id": account_id, "scope": kind, "subject": subject, "name": name,
            "mode": mode, "configuredMode": account["mode"] if account else "pilot",
            "planId": account["plan_id"] if account else None, "planName": account["plan_name"] if account else "",
            "priceOre": account["price_ore"] if account and mode == "monthly" else 0,
            "allowance": allowance, "monthlyUsed": monthly_used, "remaining": remaining,
            "creditBalance": max(0, credit_balance), "totalUsed": sum(by_source.values()),
            "period": month, "renewal": renewal, "paymentMethod": account["payment_method"] if account else "manual",
            "exempt": exempt, "freeProfile": free, "canManage": can_manage}


def current(db, user):
    target = scope(db, user["id"])
    return account_view(db, target, account_for(db, *target[:2]), actor=user)


def record_final(db, user, owner, document_id, already_saved):
    if already_saved or db.execute("SELECT 1 FROM billing_document_keys WHERE user_id=? AND document_id=?",
                                  (owner, document_id)).fetchone():
        return
    target = scope(db, owner)
    account = account_for(db, *target[:2], create=True)
    view = account_view(db, target, account, actor=user)
    if free_profile(db, owner):
        source = "exempt"
    elif view["mode"] in ("pilot", "unlimited"):
        source = "open"
    elif view["mode"] == "monthly" and view["remaining"] > 0:
        source = "monthly"
    elif view["mode"] in ("monthly", "credits") and view["creditBalance"] > 0:
        source = "credit"
    else:
        raise LimitError("Du har ingen tilgængelige kreditter. Gå til Mit abonnement for at vælge et abonnement eller købe kreditter som enkeltkøb.")
    event_id = secrets.token_hex(16)
    db.execute("INSERT INTO billing_usage VALUES (?,?,?,?,?)",
               (event_id, account["id"], view["period"], source, now()))
    db.execute("INSERT INTO billing_document_keys VALUES (?,?,?)", (owner, document_id, event_id))


def configure_account(db, target, mode, plan=None, method="manual"):
    if mode not in MODES or method not in METHODS:
        raise ValueError("Vælg en gyldig adgang og betalingsmetode.")
    if mode == "monthly" and (not plan or plan["kind"] != "subscription"):
        raise ValueError("Vælg et abonnement.")
    kind, subject, _ = target
    account = account_for(db, kind, subject, True)
    db.execute("UPDATE billing_accounts SET mode=?,plan_id=?,plan_name=?,allowance=?,price_ore=?,payment_method=?,changed=? WHERE id=?",
               (mode, plan["id"] if mode == "monthly" else None, plan["name"] if mode == "monthly" else "",
                plan["allowance"] if mode == "monthly" else 0, plan["price_ore"] if mode == "monthly" else 0,
                method, now(), account["id"]))
    if mode in ("monthly", "credits", "paused"):
        mark_managed(db, kind, subject)
    return account["id"]


def grant(db, account_id, quantity, note, order_id=None):
    integer(quantity, "Dokumentkreditter", 1, 1_000_000)
    note = short(note, "bemærkning", 250, True)
    db.execute("INSERT INTO billing_credit_grants VALUES (?,?,?,?,?,?)",
               (secrets.token_hex(16), account_id, quantity, note, now(), order_id))


def request_order(db, user, data):
    target = scope(db, user["id"])
    if free_profile(db, user["id"]) and target[0] == "user":
        raise ValueError("Din konto har gratis adgang og behøver ikke et abonnement.")
    if target[1] != user["id"]:
        raise ValueError("Kun teamets ejer kan købe abonnement eller ekstra dokumentkreditter.")
    plan = plan_by_id(db, data.get("planId"), enabled=True)
    quantity = integer(data.get("quantity", 1), "Antal pakker", 1, 100)
    if plan["kind"] == "subscription" and quantity != 1:
        raise ValueError("Vælg ét abonnement.")
    method = data.get("paymentMethod")
    if method not in ("invoice", "card"):
        raise ValueError("Vælg kortbetaling eller faktura.")
    order_id = data.get("requestId")
    if not isinstance(order_id, str) or not re.fullmatch(r"[a-f0-9]{32}", order_id):
        raise ValueError("Ugyldigt bestillings-ID.")
    details = [short(data.get(key, ""), label, limit) for key,label,limit in
               (("company","virksomhed",150),("cvr","CVR",8),("ean","EAN",13),("invoiceEmail","faktura-e-mail",250),("reference","rekvisition",150))]
    if details[1] and not re.fullmatch(r"[0-9]{8}",details[1]):
        raise ValueError("CVR skal være otte cifre.")
    if details[2] and not re.fullmatch(r"[0-9]{13}",details[2]):
        raise ValueError("EAN skal være 13 cifre.")
    if details[3] and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+",details[3]):
        raise ValueError("Angiv en gyldig faktura-e-mail.")
    if method == "invoice" and (not details[0] or not details[3]):
        raise ValueError("Angiv virksomhed og faktura-e-mail.")
    if commercial_enabled() and method == "card" and (not details[0] or not details[3]):
        raise ValueError("Angiv navn eller virksomhed samt faktura-e-mail.")
    if plan["allowance"] * quantity > 1_000_000:
        raise ValueError("Den ønskede dokumentmængde er for stor.")
    account = account_for(db, *target[:2], create=True)
    existing = db.execute("SELECT * FROM billing_orders WHERE id=?", (order_id,)).fetchone()
    if existing:
        if existing["account_id"] != account["id"]:
            raise ValueError("Ugyldig bestilling.")
        if (existing["plan_id"] != plan["id"] or existing["quantity"] != quantity
                or existing["payment_method"] != method
                or tuple(existing[k] for k in ("company","cvr","ean","invoice_email","reference")) != tuple(details)):
            raise ValueError("Bestillingen er allerede registreret med andre oplysninger. Gå tilbage til dine bestillinger.")
        return
    if plan["kind"]=="subscription" and commercial_enabled() and account_view(db,target,account,actor=user)["mode"]=="monthly":
        raise ValueError("Du har allerede et abonnement i den aktuelle periode.")
    db.execute("INSERT INTO billing_orders(id,account_id,plan_id,plan_name,kind,allowance,price_ore,quantity,payment_method,"
               "company,cvr,ean,invoice_email,reference,status,created) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (order_id,account["id"],plan["id"],plan["name"],plan["kind"],plan["allowance"],plan["price_ore"],quantity,
                method,*details,"pending",now()))


def list_orders(db, account_id=None, admin=False):
    if not admin and not account_id:
        return []
    where = "" if admin else "WHERE o.account_id=?"
    return [dict(row) for row in db.execute(
        "SELECT o.*,COALESCE((SELECT b.price_ore FROM billing_sales_order_jobs j JOIN billing_sales_order_amounts b ON b.job_id=j.id "
        "WHERE j.order_id=o.id ORDER BY j.created,j.id LIMIT 1),o.price_ore) AS initial_price_ore, "
        "COALESCE(t.name,u.name,'Tidligere konto') AS account_name FROM billing_orders o "
        "JOIN billing_accounts a ON a.id=o.account_id LEFT JOIN users u ON a.user_id=u.id "
        "LEFT JOIN teams t ON a.team_id=t.owner_id " + where +
        " ORDER BY CASE WHEN o.status='pending' THEN 0 ELSE 1 END,o.created DESC LIMIT 300",
        () if admin else (account_id,)).fetchall()]


def resolve_order(db, data, user=None, verified=False):
    order = db.execute("SELECT o.*,a.user_id,a.team_id,a.mode FROM billing_orders o JOIN billing_accounts a ON a.id=o.account_id "
                       "WHERE o.id=?", (data.get("id"),)).fetchone()
    if not order:
        raise ValueError("Bestillingen findes ikke.")
    action = data.get("action")
    if user:
        target = scope(db, user["id"])
        account = account_for(db, *target[:2])
        if target[1] != user["id"] or not account or account["id"] != order["account_id"] or action != "cancel":
            raise ValueError("Du har ikke adgang til at ændre bestillingen.")
    if order["status"] != "pending":
        raise ValueError("Bestillingen er allerede behandlet.")
    active_checkout = db.execute("SELECT 1 FROM billing_checkouts WHERE order_id=?", (order["id"],)).fetchone()
    active_invoice = (db.execute("SELECT 1 FROM billing_invoice_jobs WHERE order_id=?", (order["id"],)).fetchone()
                      or db.execute("SELECT 1 FROM billing_sales_order_jobs WHERE order_id=?",(order["id"],)).fetchone())
    if not verified and active_invoice:
        raise ValueError("Bestillingen behandles. Kontakt Cantell.")
    if not verified and active_checkout:
        raise ValueError("Betalingsforløbet skal afsluttes eller udløbe, før bestillingen kan annulleres.")
    if action == "approve" and commercial_enabled() and not verified:
        raise ValueError("Kommercielle køb aktiveres først efter bekræftet betaling eller salgsordre.")
    if action == "approve" and not user:
        if order["team_id"] is not None:
            target = account_target(db, "team", order["team_id"])
        elif order["user_id"] is not None:
            target = account_target(db, "user", order["user_id"])
        else:
            raise ValueError("Kontoen eksisterer ikke længere.")
        if order["kind"] == "subscription":
            # Use the quoted terms captured at request time, never silently change price.
            plan = {"id":order["plan_id"],"name":order["plan_name"],"kind":order["kind"],
                    "allowance":order["allowance"],"price_ore":order["price_ore"]}
            configure_account(db, target, "monthly", plan, order["payment_method"])
        else:
            if order["mode"] in ("pilot", "paused"):
                configure_account(db, target, "credits", method=order["payment_method"])
            grant(db, order["account_id"], order["allowance"] * order["quantity"], "Manuelt godkendt dokumentkøb", order["id"])
        status = "approved"
    elif action == "reject" and not user:
        status = "rejected"
    elif action == "cancel" and user:
        status = "cancelled"
    else:
        raise ValueError("Ukendt ordrehandling.")
    db.execute("UPDATE billing_orders SET status=?,resolved=? WHERE id=?", (status, now(), order["id"]))


def customer_page(db, user):
    view = current(db, user)
    plans=plan_list(db,True)
    stamp=now()
    if commercial_enabled():
        for p in plans:
            if p["kind"]=="subscription":
                p.update(firstInvoiceOre=prorated_ore(p["price_ore"],stamp),firstCardOre=prorated_ore(p["price_ore"],stamp,True),
                         firstPeriodEnd=end_date(calendar_bounds(stamp)[1]))
    return {"account":view,"plans":plans,
            "orders":list_orders(db,view["id"]) if view["canManage"] else [],
            "paymentsConnected":False}


def admin_page(db):
    accounts = []
    for row in db.execute("SELECT t.owner_id,t.name,COUNT(m.user_id) AS members FROM teams t "
                          "LEFT JOIN team_members m ON m.team_id=t.owner_id GROUP BY t.owner_id,t.name ORDER BY t.name").fetchall():
        target = ("team",row["owner_id"],row["name"])
        view = account_view(db,target,account_for(db,*target[:2]))
        view.update(members=row["members"],email="",dormant=False)
        accounts.append(view)
    for row in db.execute("SELECT u.id,u.name,u.email,u.active,m.team_id FROM users u LEFT JOIN team_members m ON m.user_id=u.id "
                          "ORDER BY u.name,u.email").fetchall():
        account = account_for(db,"user",row["id"])
        if row["team_id"] and (not account or account["mode"] == "pilot"):
            continue
        view = account_view(db,("user",row["id"],row["name"]),account)
        view.update(members=1,email=row["email"],dormant=bool(row["team_id"] or not row["active"]))
        accounts.append(view)
    return {"accounts":accounts,"plans":plan_list(db),"orders":list_orders(db,admin=True),
            "paymentsConnected":False,
            "monthlyValueOre":sum(a["priceOre"] for a in accounts if not a["dormant"]),
            "monthlyDocuments":sum(a["totalUsed"] for a in accounts if not a["dormant"])}


def admin_action(db, data):
    action = data.get("action")
    if action == "savePlan":
        return save_plan(db,data)
    if action in ("approve","reject"):
        return resolve_order(db,data)
    target = account_target(db,data.get("scope"),data.get("subject"))
    if action == "configure":
        mode = data.get("mode")
        plan = plan_by_id(db,data.get("planId")) if mode == "monthly" else None
        return configure_account(db,target,mode,plan,data.get("paymentMethod","manual"))
    if action == "grant":
        account = account_for(db,*target[:2],create=True)
        return grant(db,account["id"],data.get("quantity"),data.get("note"))
    raise ValueError("Ukendt abonnementshandling.")
