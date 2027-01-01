"""Shipment confirmations and versioned product PDFs. All access is scoped to the caller."""
import base64
import hashlib
import io
import json
import math
import re
import secrets
import zipfile
from collections import defaultdict
from datetime import date, datetime
from zoneinfo import ZoneInfo

ZONE = ZoneInfo("Europe/Copenhagen")
KINDS = ("SDS", "Teknisk datablad", "Andet bilag")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def init(db):
    db.execute("""CREATE TABLE IF NOT EXISTS shipment_states (
        user_id INTEGER NOT NULL, id TEXT NOT NULL, state TEXT NOT NULL, sent TEXT NOT NULL,
        location TEXT NOT NULL, PRIMARY KEY(user_id,id),
        FOREIGN KEY(user_id,id) REFERENCES documents(user_id,id) ON DELETE CASCADE ON UPDATE CASCADE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS product_files (
        id TEXT PRIMARY KEY, product TEXT NOT NULL REFERENCES user_products(id) ON DELETE CASCADE,
        series TEXT NOT NULL, version INTEGER NOT NULL, kind TEXT NOT NULL, lang TEXT NOT NULL,
        revision TEXT NOT NULL, review TEXT NOT NULL, title TEXT NOT NULL, pdf BYTEA NOT NULL,
        UNIQUE(product,series,version))""")


def field(data, key, limit=120):
    s = data.get(key, "")
    if not isinstance(s, str) or len(s) > limit or any(ord(c) < 32 for c in s):
        raise ValueError("Kontrollér feltet " + key)
    return s.strip()


def details(data):
    result = {k: field(data, k, n) for k,n in
              (("sku",80), ("supplier",150), ("internalNote",1000), ("density",20), ("flashpoint",20))}
    for key, pattern in [("density", r"\d{1,6}(?:\.\d{1,9})?"), ("flashpoint", r"<?-?\d{1,5}(?:\.\d{1,5})?")]:
        value = result[key].replace(",", ".")
        if value and (not re.fullmatch(pattern, value) or (key == "density" and not 0 < float(value) <= 25)):
            raise ValueError("Kontrollér densitet og flammepunkt.")
        result[key] = value
    return {k:v for k,v in result.items() if v}


def today():
    return datetime.now(ZONE).date().isoformat()


def day(s):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", s):
        raise ValueError("Angiv en dato.")
    return date.fromisoformat(s).isoformat()


def files(db, uid, scope, product=None, history=False):
    sql = f"""SELECT f.id,f.product,f.series,f.version,f.kind,f.lang,f.revision,f.review,f.title
              FROM product_files f JOIN user_products p ON p.id=f.product
              WHERE p.user_id IN {scope}"""
    args = [uid, uid]
    if product is not None:
        sql += " AND p.id=?"
        args.append(product)
    if not history:
        sql += """ AND NOT EXISTS (SELECT 1 FROM product_files n WHERE n.product=f.product
                  AND n.series=f.series AND n.version>f.version)"""
    return [dict(r) for r in db.execute(sql+" ORDER BY f.kind,f.lang,f.series,f.version DESC",args).fetchall()]


def upload(db, uid, scope, data):
    product = field(data,"product")
    if not db.execute(f"SELECT 1 FROM user_products WHERE user_id IN {scope} AND id=?",
                      (uid,uid,product)).fetchone():
        raise ValueError("Produktet blev ikke fundet.")
    current = files(db, uid, scope, product)
    previous = field(data,"previous")
    old = next((f for f in current if f["id"] == previous), None)
    if previous and not old:
        raise ValueError("Bilaget er ændret. Genåbn listen.")
    kind, lang = field(data,"kind"), field(data,"lang").upper()
    if kind not in KINDS or not re.fullmatch("[A-Z]{2,3}",lang):
        raise ValueError("Vælg dokumenttype og angiv sprogkode.")
    if old and (kind,lang) != (old["kind"],old["lang"]):
        raise ValueError("Versionen skal have samme type og sprog.")
    if kind == "SDS" and not old and any(f["kind"] == kind and f["lang"] == lang for f in current):
        raise ValueError("Brug Erstat på det eksisterende SDS for dette sprog.")
    revision = day(field(data,"revision"))
    review = field(data,"review")
    if revision > today() or (review and day(review) <= revision):
        raise ValueError("Kontrollér revisions- og gennemgangsdato.")
    title = field(data,"title",200)
    if not title.lower().endswith(".pdf"):
        raise ValueError("Vælg en PDF-fil.")
    pdf = base64.b64decode(data["pdf"],validate=True)
    if len(pdf)>9000000 or not re.match(rb"%PDF-\d\.\d",pdf) or b"%%EOF" not in pdf[-1024:]:
        raise ValueError("Vælg en gyldig PDF på højst 9 MB.")
    fid = secrets.token_hex(16)
    db.execute("INSERT INTO product_files VALUES(?,?,?,?,?,?,?,?,?,?)",
               (fid,product,old["series"] if old else fid,old["version"]+1 if old else 1,
                kind,lang,revision,review,title,pdf))


def download(db, uid, scope, fid):
    r = db.execute(f"""SELECT f.pdf FROM product_files f JOIN user_products p ON p.id=f.product
                       WHERE p.user_id IN {scope} AND f.id=?""",(uid,uid,fid)).fetchone()
    if not r:
        raise ValueError("Bilaget blev ikke fundet.")
    return bytes(r["pdf"])


def visible(shared):
    return f"""(d.user_id=? OR (d.user_id IN (SELECT owner_id FROM ({shared}) grants)
        AND NOT EXISTS (SELECT 1 FROM team_hidden_documents h WHERE h.user_id=d.user_id AND h.id=d.id)))"""


def bundle(db, uid, scope, shared, owner, did):
    doc = db.execute("SELECT d.pdf,d.snapshot FROM documents d WHERE d.user_id=? AND d.id=? AND "+
                     visible(shared),(owner,did,uid,uid)).fetchone()
    if not doc:
        raise ValueError("Dokumentet blev ikke fundet.")
    rows = json.loads(doc["snapshot"]).get("rows") or []
    ids = {r["productId"] for r in rows if isinstance(r,dict) and isinstance(r.get("productId"),str) and r["productId"]}
    out = io.BytesIO()
    with zipfile.ZipFile(out,"w") as archive:
        archive.writestr("Transportdokument.pdf",bytes(doc["pdf"]))
        missing = []
        index = []
        for i,pid in enumerate(sorted(ids),1):
            sheets = [f for f in files(db,uid,scope,pid) if f["kind"]=="SDS"]
            name = next((str(r.get("productName") or pid) for r in rows if isinstance(r,dict)
                         and r.get("productId")==pid),pid)
            index.append(f"SDS-{i} · {name}" if sheets else f"Mangler · {name}")
            if not sheets:
                missing.append(pid)
            for f in sheets:
                if out.tell()>90000000:
                    raise ValueError("Arkivet er for stort. Hent bilagene enkeltvis.")
                archive.writestr(f"SDS-{i}-{f['lang']}-{f['revision']}.pdf",download(db,uid,scope,f["id"]))
        if len(index)>1:
            archive.writestr("Produkter.txt","\n".join(index))
        if missing or not ids:
            archive.writestr("OBS.txt", "Ingen produktlinks." if not ids else
                "SDS mangler eller er utilgængeligt for: "+", ".join(str(r.get("productName") or r["productId"])
                for r in rows if isinstance(r,dict) and r.get("productId") in missing))
    return out.getvalue()


def token(snapshot):
    return hashlib.sha256(snapshot.encode()).hexdigest()


def confirm(db,uid,data):
    did, state = field(data,"id"),field(data,"state")
    doc = db.execute("SELECT snapshot FROM documents WHERE user_id=? AND id=?",(uid,did)).fetchone()
    if not doc or token(doc["snapshot"]) != data.get("revision"):
        raise ValueError("Dokumentet er ændret eller fjernet. Genindlæs siden.")
    sent = day(field(data,"date"))
    if state not in ("Gennemført","Uafklaret","Annulleret","Test") or (state=="Gennemført" and sent>today()):
        raise ValueError("Kontrollér status og afsendelsesdato.")
    db.execute("""INSERT INTO shipment_states VALUES(?,?,?,?,?) ON CONFLICT(user_id,id)
               DO UPDATE SET state=excluded.state,sent=excluded.sent,location=excluded.location""",
               (uid,did,state,sent,field(data,"location")))


def number(n):
    try:
        v = float(str(n).replace(",","."))
        return v if math.isfinite(v) and 0<v<1e18 else 0
    except ValueError:
        return 0


def legacy(rows, catalog, mode):
    # Only use unambiguous original quantities. Never assume a historical exemption.
    for r in rows if isinstance(rows,list) else []:
        if not isinstance(r,dict):
            continue
        row = catalog.get(str(r.get("id")),{})
        for p in [r]+(r["packages"] if isinstance(r.get("packages"),list) else []):
            if not isinstance(p,dict) or (p is not r and not p.get("amount") and not p.get("count")):
                continue
            qty = number(p.get("amount")) * (number(p.get("count")) if p.get("perPackage") else 1)
            unit = p.get("unit" if p is r else "roadUnit")
            if mode not in ("adr","rid") or r.get("empty"):
                qty = 0
            yield dict(un=row.get("un"),cl=row.get("cl"),product=r.get("productName"),
                       tc=str(row.get("c",{}).get("15","")).split(" ")[0],lq=r.get("lq"),
                       kg=qty if unit=="kg" else 0, litres=qty if unit=="L" else 0)


def shipments(db,uid,shared,catalog):
    result = []
    sql = """SELECT d.id,d.user_id,d.snapshot,d.mode,d.created,d.name,u.name AS account,
             s.state,s.sent,s.location FROM documents d JOIN users u ON u.id=d.user_id
             LEFT JOIN shipment_states s ON s.user_id=d.user_id AND s.id=d.id WHERE """
    for d in db.execute(sql+visible(shared)+" ORDER BY d.created DESC",(uid,uid)):
        snap = json.loads(d["snapshot"])
        report = snap.get("shipmentReport")
        old = not isinstance(report,dict) or not isinstance(report.get("lines"),list)
        raw = legacy(snap.get("rows"),catalog,d["mode"]) if old else report["lines"]
        lines = []
        for r in raw:
            if isinstance(r,dict):
                line = {k:re.sub(r"[\x00-\x1f]"," ",str(r.get(k) or "")[:160]) for k in ("un","cl","tc","product")}
                line.update(kg=number(r.get("kg")),litres=number(r.get("litres")),nem=number(r.get("nem")),lq=r.get("lq") is True)
                lines.append(line)
        result.append(dict(id=d["id"],mine=d["user_id"]==uid,revision=token(d["snapshot"]),
            date=d["sent"] or datetime.fromtimestamp(d["created"],ZONE).date().isoformat(),
            location=d["location"] or "",account=d["account"],state=d["state"] or "Uafklaret",
            reference=str(snap.get("reference") or d["name"])[:180],mode=d["mode"].upper(),
            sender=str(snap.get("sender") or "")[:400],recipient=str(snap.get("recipient") or "")[:400],
            exempt=not old and d["mode"]=="adr" and report.get("exempt") is True,
            old=old,lines=lines or [dict(un="",cl="",tc="",product="",kg=0,litres=0,nem=0,lq=False)]))
    return result


def workbook(docs, filters):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
    book = Workbook()
    summary = book.active
    summary.title = "DGSA"
    detail = book.create_sheet("Godslinjer")
    notes = book.create_sheet("Grundlag")
    summary.append(["Transportform","UN / ID","Klasse","Transportkategori","LQ","Forsendelser*","kg","Liter","NEM kg","Kontrol"])
    detail.append(["Afsendt","Reference","Bruger","Lokation","Afsender","Modtager","Produkt","ADR under grænse"]+
                  [c.value for c in summary[1]][:5]+["kg","Liter","NEM kg","Kontrol"])
    notes.append(["Afgrænsning","Værdi"])
    notes.append(["Status","Kun gennemførte forsendelser"])
    notes.append(["* Optælling","Samme forsendelse kan indgå i flere grupper."])
    notes.append(["Mængder","Liter og kg kan beskrive samme gods. NEM opgøres særskilt."])
    notes.append(["Historik","Ældre linjer kan mangle mængder og frimængdeberegning. Kontrollér mod PDF."])
    groups = defaultdict(lambda: [set(),0,0,0,0])
    count = 0
    start,end = day(filters["from"]),day(filters["to"])
    if start>end:
        raise ValueError("Kontrollér perioden.")
    labels = dict(account="Bruger",location="Lokation",mode="Transportform",sender="Afsender",
                  recipient="Modtager",product="Produkt",un="UN / ID",cl="Klasse",tc="Transportkategori",lq="LQ")
    notes.append(["Fra",start])
    notes.append(["Til",end])
    for key,label in labels.items():
        if filters.get(key):
            notes.append([label,filters[key]])
    for i,d in enumerate(docs):
        if d["state"]!="Gennemført" or not start<=d["date"]<=end:
            continue
        if any(filters.get(k) and filters[k]!=d[k] for k in ("account","location","mode","sender","recipient")):
            continue
        matched = False
        for line in d["lines"]:
            if any(filters.get(k) and filters[k]!=line[k] for k in ("product","un","cl","tc")):
                continue
            if filters.get("lq") and filters["lq"]!=("Ja" if line["lq"] else "Nej"):
                continue
            matched = True
            key = (d["mode"],line["un"],line["cl"],line["tc"],"Ja" if line["lq"] else "Nej")
            values = [line[k] for k in ("kg","litres","nem")]
            check = d["old"] or not any(values) or not line["un"] or not line["cl"]
            g = groups[key]
            g[0].add(i)
            for j,n in enumerate(values,1):
                g[j]+=n
            g[4]+=int(check)
            detail.append([ILLEGAL_CHARACTERS_RE.sub("",d[k]) for k in ("date","reference","account","location","sender","recipient")]+
                [line["product"],"Ja" if d["exempt"] else ""]+list(key)+[v or None for v in values]+["Kontrollér" if check else ""])
        count += int(matched)
    notes.append(["Unikke forsendelser",count])
    for key,(ids,kg,litres,nem,check) in sorted(groups.items()):
        summary.append([*key,len(ids),kg or None,litres or None,nem or None,check])
    for sheet in book:
        sheet.freeze_panes="A2"
        sheet.auto_filter.ref=sheet.dimensions
        for cell in sheet[1]:
            sheet.column_dimensions[get_column_letter(cell.column)].width=22
            cell.font=Font(color="FFFFFF",bold=True)
            cell.fill=PatternFill("solid",fgColor="12364B")
        for row in sheet:
            for c in row:
                if isinstance(c.value,str):
                    c.data_type="s"
    notes.column_dimensions["B"].width=90
    stream = io.BytesIO()
    book.save(stream)
    return stream.getvalue()
