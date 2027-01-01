"""Issued document statistics and versioned product PDFs. All access is scoped to the caller."""
import base64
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


def sds_products(db,uid,scope):
    return {r["product"] for r in db.execute(
        f"SELECT DISTINCT f.product FROM product_files f JOIN user_products p ON p.id=f.product "
        f"WHERE f.kind='SDS' AND p.user_id IN {scope}",(uid,uid)).fetchall()}


def product_ids(rows):
    return {r["productId"] for r in rows if isinstance(r,dict) and
            isinstance(r.get("productId"),str) and r["productId"]} if isinstance(rows,list) else set()


def bundle(db, uid, scope, shared, owner, did):
    doc = db.execute("SELECT d.pdf,d.snapshot FROM documents d WHERE d.user_id=? AND d.id=? AND "+
                     visible(shared),(owner,did,uid,uid)).fetchone()
    if not doc:
        raise ValueError("Dokumentet blev ikke fundet.")
    rows = json.loads(doc["snapshot"]).get("rows") or []
    ids = product_ids(rows)
    if not ids.intersection(sds_products(db,uid,scope)):
        raise ValueError("Ingen tilgængelige sikkerhedsdatablade.")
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
        if missing:
            archive.writestr("OBS.txt",
                "SDS mangler eller er utilgængeligt for: "+", ".join(str(r.get("productName") or r["productId"])
                for r in rows if isinstance(r,dict) and r.get("productId") in missing))
    return out.getvalue()


def set_exclusion(db,uid,data):
    did = field(data,"id")
    excluded = data.get("excluded")
    if type(excluded) is not bool or not db.execute(
            "SELECT 1 FROM documents WHERE user_id=? AND id=?",(uid,did)).fetchone():
        raise ValueError("Kontrollér dokument og adgang.")
    # Keep historical location data. Only an explicit opt-out affects statistics.
    db.execute("""INSERT INTO shipment_states (user_id,id,state,sent,location) VALUES(?,?,?,'','')
                  ON CONFLICT(user_id,id) DO UPDATE SET state=excluded.state""",
               (uid,did,"excluded" if excluded else "included"))


def number(n):
    try:
        v = float(str(n).replace(",","."))
        return v if math.isfinite(v) and 0<v<1e18 else 0
    except ValueError:
        return 0


def packing_lines(rows):
    owner_count = 0
    for r in rows if isinstance(rows,list) else []:
        if not isinstance(r,dict):
            continue
        air = r.get("air") if isinstance(r.get("air"),dict) else {}
        if not r.get("together"):
            owner_count = number(r.get("count") or air.get("count"))
        extras = r.get("packages") if isinstance(r.get("packages"),list) else []
        packs = []
        for p in [r]+extras:
            if not isinstance(p,dict):
                continue
            sea = p.get("seaValues") if isinstance(p.get("seaValues"),dict) else {}
            primary = p is r
            if (any(p.get(k) for k in ("amount","count","net","nem","pack","airAmount","airNet","gross"))
                    or any(sea.values()) or primary and (air.get("quantity") or r.get("bulk") or r.get("together"))):
                packs.append((p,sea))
        if not packs and (r.get("id") or air.get("number") or air.get("entry") or r.get("search")):
            packs.append((r,{}))
        for p,sea in packs:
            yield r,p,sea,air,owner_count if p is r else number(p.get("count"))


def legacy(rows, catalog, mode, air_catalog=None):
    """Expand only actual packing lines. Use declared amounts, never gross or density-derived mass."""
    for r,p,sea,air,count in packing_lines(rows):
        primary = p is r
        row = catalog.get(str(r.get("id")),{})
        per = p.get("perPackage") and not (primary and (r.get("bulk") or r.get("together")))
        factor = count if per else 1
        unit = p.get("unit" if primary else "roadUnit")
        amount = number(p.get("amount")) * factor
        kg = (amount if unit=="kg" else 0) or number(p.get("net"))
        litres = amount if unit=="L" else 0
        if mode in ("multimodal","iata") or unit=="L":
            kg = number(sea.get("net"))*factor or kg
            litres = number(sea.get("litres"))*factor or litres
        un,cl = row.get("un"),row.get("cl")
        lq = r.get("lq") is True
        missing = []
        if mode=="iata":
            record = (air_catalog or {}).get(str(air.get("entry")),{})
            code = str(air.get("number") or record.get("number") or "")
            if code and code != record.get("number"):
                record = {}
            un = re.sub(r"^UN\s*","",code) or un
            cl = str(record.get("hazard") or "").split(" ")[0] or cl
            choice = air.get("option") if primary else p.get("option")
            lq = any(opt[0]==choice and str(opt[1]).startswith("Y") for opt in record.get("options",[]) if len(opt)>1)
            air_unit = air.get("unit") if primary else p.get("unit")
            qty = number(air.get("quantity") if primary else p.get("airAmount"))
            net = number(air.get("net") if primary else p.get("airNet"))
            if air_unit=="kg G":
                kg = net*count
                litres = 0
            elif air_unit=="kg" and qty:
                kg = qty*count
            elif air_unit=="L" and qty:
                litres = qty*count
            if not count and (qty or net):
                missing.append("antal kolli")
        if per and not count and "antal kolli" not in missing:
            missing.append("antal kolli")
        nem = number(p.get("nem")) * (count if p.get("nemPerPackage") else 1)
        if str(cl)=="1" and not nem:
            nem = number(r.get("nemFactor"))*kg
        tc = r.get("batteryCategory") if r.get("battery376") else str(row.get("c",{}).get("15","")).split(" ")[0]
        yield dict(un=un,cl=cl,product=r.get("productName"),tc=tc,lq=lq,kg=kg,litres=litres,
                   nem=nem,empty=r.get("empty") is True,missing=missing)


def report_lines(snap,catalog,mode,air_catalog=None):
    report = snap.get("shipmentReport")
    frozen = report.get("lines") if isinstance(report,dict) else None
    original = list(legacy(snap.get("rows"),catalog,mode,air_catalog))
    saved = frozen if isinstance(frozen,list) and frozen else []
    # Prefer the frozen classification. Older reports sometimes stored both
    # a declared volume and a calculated mass. Recover the input basis by line.
    aligned = len(original)==len(saved)
    for i,r in enumerate(saved or original or [{}],1):
        r = r if isinstance(r,dict) else {}
        source = original[i-1] if aligned and saved else (r if not saved else {})
        line = {k:re.sub(r"[\x00-\x1f]"," ",str(r.get(k) or source.get(k) or "")[:160])
                for k in ("un","cl","tc","product")}
        kg,litres = number(r.get("kg")),number(r.get("litres"))
        if saved and (source.get("kg") or source.get("litres")):
            if source.get("kg"):
                kg = source["kg"]
            elif source.get("litres"):
                kg,litres = 0,source["litres"]
        empty = r.get("empty") is True or source.get("empty") is True
        if empty:
            kg = litres = 0
        nem = 0 if empty else number(r.get("nem")) or number(source.get("nem"))
        issues = list(source.get("missing",[])) if not saved else []
        if not line["un"]:
            issues.append("UN-/ID-nummer")
        if not line["cl"]:
            issues.append("fareklasse")
        if not empty and not (kg or litres):
            issues.append("nettovægt eller volumen")
        if not empty and line["cl"]=="1" and not nem:
            issues.append("NEM")
        line.update(amount=kg or litres,unit="kg" if kg else "L" if litres else "",
                    nem=nem,lq=r.get("lq") is True,missing=issues,index=i)
        yield line


def shipments(db,uid,shared,catalog,air_catalog=None):
    result = []
    sql = """SELECT d.id,d.user_id,d.snapshot,d.mode,d.created,d.name,u.name AS account,
             s.location FROM documents d JOIN users u ON u.id=d.user_id
             LEFT JOIN shipment_states s ON s.user_id=d.user_id AND s.id=d.id
             WHERE COALESCE(s.state,'') <> 'excluded' AND """
    for d in db.execute(sql+visible(shared)+" ORDER BY d.created DESC",(uid,uid)):
        snap = json.loads(d["snapshot"])
        report = snap.get("shipmentReport")
        lines = list(report_lines(snap,catalog,d["mode"],air_catalog))
        result.append(dict(id=d["id"],owner=d["user_id"] if d["user_id"]!=uid else None,
            date=datetime.fromtimestamp(d["created"],ZONE).date().isoformat(),
            location=d["location"] or "",account=d["account"],
            reference=str(snap.get("reference") or d["name"])[:180],mode=d["mode"].upper(),
            sender=str(snap.get("sender") or "")[:400],recipient=str(snap.get("recipient") or "")[:400],
            exempt=isinstance(report,dict) and d["mode"]=="adr" and report.get("exempt") is True,
            lines=lines))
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
    summary.append(["Transportform","UN / ID","Klasse","Transportkategori","LQ","Dokumenter*","Mængde (kg / L)","Enhed","NEM kg","Manglende oplysninger"])
    detail.append(["Udstedt","Reference","Bruger","Lokation","Afsender","Modtager","Produkt","ADR under grænse"]+
                  [c.value for c in summary[1]][:5]+["Mængde (kg / L)","Enhed","NEM kg","Manglende oplysninger"])
    notes.append(["Afgrænsning","Værdi"])
    notes.append(["Grundlag","Udstedte transportdokumenter, bortset fra slettede og manuelt udeladte dokumenter."])
    notes.append(["* Optælling","Hvert dokument tælles én gang pr. gruppe og kan indgå i flere grupper."])
    notes.append(["Mængder","Nettovægt i kg, ellers volumen i L. Hver linje tælles én gang. NEM opgøres særskilt."])
    groups = defaultdict(lambda: [set(),0, set(),0,set()])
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
        if not start<=d["date"]<=end:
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
            g = groups[key]
            g[0].add(i)
            g[1] += line["amount"]
            if line["unit"]:
                g[2].add(line["unit"])
            g[3] += line["nem"]
            g[4].update(line["missing"])
            detail.append([ILLEGAL_CHARACTERS_RE.sub("",d[k]) for k in ("date","reference","account","location","sender","recipient")]+
                [line["product"],"Ja" if d["exempt"] else ""]+list(key)+
                [line["amount"] or None,line["unit"],line["nem"] or None,", ".join(line["missing"])])
        count += int(matched)
    notes.append(["Unikke dokumenter",count])
    notes.append(["Mængde (kg / L)",math.fsum(g[1] for g in groups.values())])
    for key,(ids,amount,units,nem,issues) in sorted(groups.items()):
        summary.append([*key,len(ids),amount or None,"kg / L" if len(units)>1 else next(iter(units),""),
                        nem or None,", ".join(sorted(issues))])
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
