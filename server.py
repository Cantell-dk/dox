"""Cantell Dox, a self-hosted application."""
import argparse
import base64
import binascii
from contextlib import contextmanager
from datetime import datetime
from zoneinfo import ZoneInfo
from functools import lru_cache
import getpass
import gzip
import public_list
import hashlib
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

import tracking
import billing
import payments
import server_render
import uniconta_integration

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CANTELL_DATA_DIR", ROOT / "data")).resolve()
SESSION_SECONDS = 8 * 60 * 60
MAX_BODY = 5_000_000
MAX_PDF = 9_000_000
MIN_PASSWORD_LENGTH = 6
DOCUMENT_ID = re.compile(r"[a-f0-9]{32}\Z")
EMAIL = re.compile(r"[^\s@]{1,100}@[^\s@]{1,150}\.[^\s@]{1,30}\Z")
REGISTRATION_DOMAINS = {"politi": "politi.dk", "admin": "cantell.dk"}
REGISTRATION_TOKEN_SECONDS = 30 * 60

ADR_DRAFT_SLOT = "2027"
DOCUMENT_SLOTS = {"adr": ADR_DRAFT_SLOT, "rid": ADR_DRAFT_SLOT, "2027": ADR_DRAFT_SLOT, "multimodal": "multimodal", "iata": "iata"}
DOCUMENT_MODES = ("adr", "rid", "multimodal", "iata")
DOCUMENT_MODE_CHECK = "CHECK(mode IN ('adr', 'rid', 'multimodal', 'iata'))"
ASSETS = {"tracking.js", "billing.js", "segregation.js", "adr-display.js", "app.css", "app.js", "road.css", "road.js", "legacy.css", "legacy.js",
          "html2pdf.js", "pdf-render.js", "purify.js", "logo.png", "logo-dark.webp", "favicon.png",
          "login-truck.webp", "uploads.css", "iata.js", "iata.css",
          "card-visa.svg", "card-mastercard.svg", "card-american-express.svg", "card-dankort.svg"}
ADDRESS_KEYS = {"afsenderAddresses", "modtagerAddresses"}
USER_DEFAULT_FIELDS = ("issuer", "issuerName", "issuerPlace", "issuerRole", "emergencyPhone")
USER_DEFAULT_SLOT = "user-defaults"
DOCUMENT_IMAGE = re.compile(r"data:image/(png|jpeg|webp);base64,([A-Za-z0-9+/=]+)\Z")
APP_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
           "img-src 'self' blob:; frame-src 'self' blob:; connect-src 'self'; "
           "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
EDITOR_CSP = ("sandbox allow-scripts allow-downloads allow-modals; default-src 'none'; "
              "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data: blob:; font-src 'self'; frame-src about: blob:; "
              "form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
PDF_CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data: blob:; frame-src about: 'self'; form-action 'none'; base-uri 'none'; "
           "frame-ancestors 'self'")

PDF_FILE_CSP = "default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"

class Database:
    def __init__(self, connection, postgres=False):
        self.connection = connection
        self.postgres = postgres

    def execute(self, query, parameters=()):
        if self.postgres:
            # Queries are fixed in the application and use ? only for parameters.
            query = query.replace("?", "%s")
        return self.connection.execute(query, parameters)

    def lock_for_write(self):
        if self.postgres:
            # Match SQLite's serialized writes for login counters and draft edits.
            self.execute("SELECT pg_advisory_xact_lock(6012401658840791573)")
        else:
            self.execute("BEGIN IMMEDIATE")

    def commit(self):
        self.connection.commit()


def azure_postgres_token(client_id):
    parameters = urlencode({
        "resource": "https://ossrdbms-aad.database.windows.net",
        "api-version": "2019-08-01",
        "client_id": client_id,
    })
    request = Request(
        f"{os.environ['IDENTITY_ENDPOINT']}?{parameters}",
        headers={"X-IDENTITY-HEADER": os.environ["IDENTITY_HEADER"]},
    )
    with urlopen(request, timeout=5) as response:
        return json.load(response)["access_token"]


@contextmanager
def database():
    url = os.environ.get("CANTELL_DATABASE_URL")
    if url:
        import psycopg
        from psycopg.rows import dict_row

        client_id = os.environ.get("CANTELL_DATABASE_AZURE_CLIENT_ID")
        options = {"password": azure_postgres_token(client_id)} if client_id else {}
        connection = psycopg.connect(url, row_factory=dict_row, connect_timeout=10, **options)
    else:
        connection = sqlite3.connect(DATA / "cantell.sqlite3", timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield Database(connection, postgres=bool(url))
    finally:
        if not url:
            connection.close()


def init_db():
    os.umask(0o077)
    if not os.environ.get("CANTELL_DATABASE_URL"):
        DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with database() as db:
        if not db.postgres:
            db.execute("PRAGMA journal_mode = WAL")
        db.lock_for_write()
        user_id_type = ("INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY"
                        if db.postgres else "INTEGER PRIMARY KEY")
        documents = f"""
        CREATE TABLE IF NOT EXISTS documents (
            user_id INTEGER NOT NULL REFERENCES users(id), id TEXT NOT NULL,
            name TEXT NOT NULL, mode TEXT NOT NULL CONSTRAINT documents_mode_allowed {DOCUMENT_MODE_CHECK},
            created BIGINT NOT NULL, snapshot TEXT NOT NULL, pdf BYTEA NOT NULL,
            PRIMARY KEY(user_id, id)
        )
        """
        create_view = "CREATE OR REPLACE VIEW" if db.postgres else "CREATE VIEW IF NOT EXISTS"
        schema = f"""
        CREATE TABLE IF NOT EXISTS users (
            id {user_id_type}, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS teams (
            owner_id INTEGER PRIMARY KEY REFERENCES users(id), name TEXT NOT NULL, invite TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS team_members (
            user_id INTEGER PRIMARY KEY REFERENCES users(id), team_id INTEGER NOT NULL REFERENCES teams(owner_id)
        );
        CREATE INDEX IF NOT EXISTS team_members_team ON team_members(team_id);
        CREATE TABLE IF NOT EXISTS team_auto_join_opt_out (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS team_grants (
            owner_id INTEGER NOT NULL REFERENCES users(id), member_id INTEGER NOT NULL REFERENCES users(id),
            access TEXT NOT NULL CHECK(access IN ('read','write')), PRIMARY KEY(owner_id,member_id)
        );
        CREATE TABLE IF NOT EXISTS team_denials (
            owner_id INTEGER NOT NULL REFERENCES users(id), member_id INTEGER NOT NULL REFERENCES users(id),
            PRIMARY KEY(owner_id,member_id)
        );
        CREATE TABLE IF NOT EXISTS official_cantell_team (
            singleton INTEGER PRIMARY KEY CHECK(singleton=1), team_id INTEGER NOT NULL REFERENCES teams(owner_id)
        );
        {create_view} effective_team_grants AS
            SELECT owner_id, member_id, access FROM team_grants
            UNION ALL
            SELECT o.user_id, m.user_id, 'write' FROM team_members o
            JOIN official_cantell_team official ON official.team_id=o.team_id
            JOIN team_members m ON m.team_id=o.team_id AND m.user_id<>o.user_id
            JOIN users u ON u.id=m.user_id AND u.role='admin' AND u.active=1
            WHERE NOT EXISTS (SELECT 1 FROM team_grants g WHERE g.owner_id=o.user_id AND g.member_id=m.user_id)
              AND NOT EXISTS (SELECT 1 FROM team_denials d WHERE d.owner_id=o.user_id AND d.member_id=m.user_id);
        CREATE TABLE IF NOT EXISTS police_users (
            user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE TABLE IF NOT EXISTS police_product_list (
            id INTEGER PRIMARY KEY CHECK(id = 1), products TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drafts (
            user_id INTEGER NOT NULL REFERENCES users(id), slot TEXT NOT NULL,
            data TEXT NOT NULL, PRIMARY KEY(user_id, slot)
        );
        CREATE TABLE IF NOT EXISTS registration_links (
            token TEXT PRIMARY KEY, email TEXT NOT NULL, profile TEXT NOT NULL,
            issued BIGINT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS registration_links_email ON registration_links(email, issued);
        CREATE TABLE IF NOT EXISTS attempts (
            key TEXT PRIMARY KEY, started INTEGER NOT NULL, count INTEGER NOT NULL
        );
        {documents};
        CREATE TABLE IF NOT EXISTS numbered_documents (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            id TEXT NOT NULL, number BIGINT NOT NULL,
            PRIMARY KEY(user_id, id), UNIQUE(user_id, number)
        );
        CREATE TABLE IF NOT EXISTS document_generations (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            id TEXT NOT NULL, PRIMARY KEY(user_id, id)
        );
        CREATE TABLE IF NOT EXISTS user_products (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            name TEXT NOT NULL, name_key TEXT NOT NULL, classification TEXT NOT NULL,
            packaging TEXT NOT NULL, settings TEXT NOT NULL, UNIQUE(user_id, name_key)
        );
        CREATE INDEX IF NOT EXISTS documents_user_created ON documents(user_id, created DESC, id);

        """
        for statement in schema.split(";"):
            if statement.strip():
                db.execute(statement)

        restore_hidden = False
        if db.postgres:
            constraints = db.execute(
                "SELECT conname, pg_get_constraintdef(oid) AS definition FROM pg_constraint "
                "WHERE conrelid='documents'::regclass AND conname IN ('documents_mode_check','documents_mode_allowed')"
            ).fetchall()
            for constraint in constraints:
                if "'rid'" not in constraint["definition"]:
                    db.execute("ALTER TABLE documents DROP CONSTRAINT " + constraint["conname"])
            if not any("'rid'" in constraint["definition"] for constraint in constraints):
                db.execute("ALTER TABLE documents ADD CONSTRAINT documents_mode_allowed " + DOCUMENT_MODE_CHECK)
        else:
            definition = db.execute("SELECT sql FROM sqlite_master WHERE name='documents'").fetchone()["sql"]
            if "'rid'" not in definition:
                restore_hidden = db.execute("SELECT 1 FROM sqlite_master WHERE name='team_hidden_documents'").fetchone()
                if restore_hidden:
                    db.execute("CREATE TEMP TABLE saved_hidden AS SELECT user_id,id FROM team_hidden_documents")
                    db.execute("DROP TABLE team_hidden_documents")
                db.execute("ALTER TABLE documents RENAME TO documents_previous")
                db.execute(documents)
                db.execute("INSERT INTO documents SELECT user_id,id,name,mode,created,snapshot,pdf "
                           "FROM documents_previous")
                db.execute("DROP TABLE documents_previous")
                db.execute("CREATE INDEX documents_user_created ON documents(user_id, created DESC, id)")

        db.execute("""CREATE TABLE IF NOT EXISTS team_hidden_documents (
            user_id INTEGER NOT NULL, id TEXT NOT NULL, PRIMARY KEY(user_id,id),
            FOREIGN KEY(user_id,id) REFERENCES documents(user_id,id) ON DELETE CASCADE
        )""")
        if restore_hidden:
            db.execute("INSERT INTO team_hidden_documents SELECT user_id,id FROM saved_hidden")
            db.execute("DROP TABLE saved_hidden")
        if billing.commercial_enabled() and not server_render.enabled():
            raise RuntimeError("Kommerciel drift kræver serverrendering.")
        tracking.init(db)
        billing.init(db)
        payments.init(db)
        server_render.init(db)
        db.execute("DELETE FROM billing_pdf_previews WHERE created<?",(int(time.time())-900,))
        sync_cantell_administrators(db)


def encode_password(value):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(value.encode(), salt=salt, n=16384, r=8, p=2)
    return salt.hex() + ":" + digest.hex()

def password_matches(value, encoded):
    salt, expected = encoded.split(":")
    digest = hashlib.scrypt(value.encode(), salt=bytes.fromhex(salt), n=16384, r=8, p=2)
    return secrets.compare_digest(digest.hex(), expected)

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def validate_password(value):
    if not isinstance(value, str) or not MIN_PASSWORD_LENGTH <= len(value) <= 128:
        raise ValueError(f"Adgangskoden skal have {MIN_PASSWORD_LENGTH}–128 tegn.")
    return value

def clean_email(value):
    email = str(value).strip().lower()
    if not EMAIL.fullmatch(email):
        raise ValueError("Indtast en gyldig e-mailadresse.")
    return email

def clean_name(value):
    name = str(value).strip()
    if not 1 <= len(name) <= 100:
        raise ValueError("Indtast et navn på 1–100 tegn.")
    return name

def registration_email(value):
    email = clean_email(value)
    if not isinstance(value, str) or not re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9.-]+", email):
        raise ValueError("Indtast en gyldig e-mailadresse.")
    return email


def send_registration_link(email, profile, url):
    key = os.environ.get("RESEND_API_KEY")
    sender = os.environ.get("CANTELL_DOX_MAIL_FROM")
    if not key or not sender:
        raise RuntimeError("Mailafsendelse er ikke konfigureret.")
    label = {"politi": "politiprofil", "admin": "administrator", "standard": "standardbruger"}[profile]
    body = {"from": sender, "to": [email], "subject": "Bekræft din e-mail til Cantell Dox",
            "text": f"Du kan oprette dig som {label} i Cantell Dox ved at åbne linket og vælge din "
                    f"adgangskode. Linket gælder i 30 minutter.\n\n{url}\n\n"
                    "Hvis du ikke har bedt om at blive oprettet, kan du se bort fra mailen."}
    request = Request("https://api.resend.com/emails", data=export_json(body).encode(),
                      headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                               "User-Agent": "Cantell-Dox"})
    with urlopen(request, timeout=10) as response:
        if not 200 <= response.status < 300:
            raise RuntimeError("Mailen kunne ikke sendes.")


def export_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

@lru_cache(maxsize=1)
def packaging_options():
    return json.loads((ROOT / "packaging.json").read_text(encoding="utf-8"))


IATA_OPTION_COLUMNS = (("lq", "limitedQuantity"), ("pax", "passengerCargo"), ("cao", "cargoOnly"))
IATA_QUANTITY = re.compile(r"(\d+(?:\.\d+)?)\s*(kg G|kg|L|mL|g)")


def battery_instructions(edition, number, instruction):
    # IATA 2026 Battery Guidance, classification flowcharts. Only Section IB
    # appends its letters to the number on the declaration (ICAO 5;4.1.5.8.1).
    limits = {"UN 3480": ("965", 10), "UN 3090": ("968", 2.5)}
    if str(edition) != "67" or number not in limits or not isinstance(instruction, str):
        return []
    pi, ib_limit = limits[number]
    if not re.fullmatch(r"See\s+" + pi, instruction.strip(), re.IGNORECASE):
        return []
    return [["cao-ia", pi, 35, "kg"], ["cao-ib", pi + " IB", ib_limit, "kg"]]


# DGR 67 uses a section reference for radioactive material and exceptions.
RADIOACTIVE_NUMBERS = set("2912 2913 2915 2916 2917 2919 2977 2978 3321 3322 3323 3324 3325 3326 3327 3328 3329 3330 3331 3332 3333".split())
REFERENCE_PI = {"2857": "211", "3363": "962", "3373": "650", "3507": "603"}


def iata_reference(entry):
    number = entry["number"].removeprefix("UN ")
    if entry.get("allForbidden"):
        return entry
    options = []
    for option in entry["options"]:
        kind, instruction, *rest = option
        if number in REFERENCE_PI and instruction.casefold() == "see " + REFERENCE_PI[number]:
            instruction = REFERENCE_PI[number]
        if number in {"0407", "0448"} and instruction == "114 b)":
            instruction = "114"
        options.append([kind, instruction, *rest])
    result = {**entry, "options": options}
    if number in {"2977", "2978"} and result["hazard"] == "7 (6.1)":
        result["hazard"] = "7 (6.1, 8)"
    if number == "3507" and result["hazard"] == "6.1 (7)":
        result["hazard"] = "6.1 (7, 8)"
    if number in RADIOACTIVE_NUMBERS and entry["hazard"].split()[0] == "7":
        result.update(radioactive=True, options=[], note="IATA DGR 10.3. Angiv kollikategori og oplysninger efter 10.8.3.9.3.")
    elif number in {"2908", "2909", "2910", "2911"}:
        result.update(options=[], note="Radioaktivt materiale i undtagelseskolli. Ved opfyldelse af undtagelsesvilkårene kræves normalt ingen Shipper’s Declaration.")
    elif number == "3496":
        result.update(options=[], note="A199: Når betingelserne er opfyldt, er batterierne Not Restricted ved lufttransport.")
    elif number == "3373":
        result.update(options=[], note="PI 650. Forsendelser i overensstemmelse med PI 650 kræver normalt ingen Shipper’s Declaration.")
    return result


def working_iata_option(record, kind, column):
    instruction = (record.get(column + "PackingInstruction") or "").strip()
    if not re.fullmatch(r"Y\d{3}" if kind == "lq" else r"\d{3}", instruction):
        return None
    limit_text = (record.get(column + "MaxNetQuantityPerPackage") or "").strip()
    if limit_text.casefold() == "no limit":
        return [kind, instruction, None, "", limit_text]
    limits = {}
    for value in re.split(r"\s+or\s+", limit_text):
        match = IATA_QUANTITY.fullmatch(value)
        if not match:
            return None
        amount, unit = match.groups()
        normalized_unit = {"mL": "L", "g": "kg"}.get(unit, unit)
        amount = float(amount) / (1000 if unit in {"mL", "g"} else 1)
        if amount <= 0 or normalized_unit in limits:
            return None
        limits[normalized_unit] = amount
    if len(limits) == 1:
        unit, amount = next(iter(limits.items()))
        return [kind, instruction, amount, unit]
    return [kind, instruction, None, "", limit_text, limits]


def normalize_working_iata_catalog(source):
    edition = re.match(r"IATA DGR (\d+)(?:st|nd|rd|th) Edition \((\d{4})\)", source["version"])
    if not edition or int(edition[1]) + 1959 != int(edition[2]) or source.get("schemaVersion") != "1.0":
        raise ValueError("Ukendt udgave eller format for Cantells IATA-arbejdsdatasæt.")
    entries = {}
    for record in source["records"]:
        if record.get("includeInRegulatoryList") is not True:
            continue
        number = re.fullmatch(r"(UN|ID)\s*(\d{4})", record.get("unId") or "")
        name = (record.get("iataProperShippingName") or "").strip()
        full_name = (record.get("properShippingName") or "").strip()
        primary = (record.get("classDivision") or "").strip()
        subsidiary = (record.get("subsidiaryRisk") or "").strip(" ()")
        group = (record.get("packingGroup") or "").strip()
        if (not number or not name or not re.fullmatch(r"[1-9](?:\.\d[A-S]?)?", primary)
                or group not in {"", "I", "II", "III"}
                or (subsidiary and not re.fullmatch(r"[1-9](?:\.\d)?(?:,\s*[1-9](?:\.\d)?)*", subsidiary))):
            continue
        formatted_number = " ".join(number.groups())
        hazard = primary + (f" ({subsidiary})" if subsidiary else "")
        options = [option for kind, column in IATA_OPTION_COLUMNS
                   if (option := working_iata_option(record, kind, column))]
        if edition[1] == "67":
            for kind, column in IATA_OPTION_COLUMNS:
                raw = record.get(column + "PackingInstruction") or ""
                pi = REFERENCE_PI.get(number[2])
                if pi and raw.casefold() == "see " + pi:
                    options.append([kind, pi, None, "", "Se PI " + pi])
                elif number[2] in {"0407", "0448"} and raw == "114 b)":
                    corrected = {**record, column + "PackingInstruction": "114"}
                    if option := working_iata_option(corrected, kind, column):
                        options.append(option)
        options.extend(battery_instructions(edition[1], formatted_number,
                                             record.get("cargoOnlyPackingInstruction") or ""))
        marker = re.compile(re.escape(name.rstrip("*∗★").strip()) + r"\s*[*∗★]", re.IGNORECASE)
        historical = record.get("icao2023_2024Baseline") or {}
        # The current working export sometimes drops the star from the name.
        historical_name = historical.get("properShippingName") or ""
        historical_groups = (historical.get("packingGroup") or "").split()
        same_historical_variant = (historical.get("classDivision") == primary
                                   and (group in historical_groups or not (group or historical_groups)))
        technical = record.get("technicalRequired")
        if not isinstance(technical, bool):
            technical = (bool(re.search(r"[*∗★]\s*$", name))
                         or bool(marker.match(full_name))
                         or bool(re.search(r"[*∗★]\s*†?$", full_name))
                         or (same_historical_variant and bool(marker.match(historical_name))))
        name = re.sub(r"[*∗★]\s*$", "", name).strip()
        qualifier = full_name if full_name.casefold().rstrip("*") != name.casefold() else ""
        key = export_json([formatted_number, name, hazard, group, qualifier])
        entry_id = "working-" + hashlib.sha256(key.encode()).hexdigest()[:24]
        if (formatted_number, name.casefold(), hazard, group, qualifier) == ("UN 1088", "acetal", "3", "II", ""):
            entry_id = "1088-acetal"
        entry = {"id": entry_id, "number": formatted_number, "name": name, "hazard": hazard,
                 "group": group, "qualifier": qualifier, "options": options,
                 "technicalRequired": technical, "verifiedAgainstDgr": False}
        if all(record.get(column + "PackingInstruction") == "Forbidden"
               for column in ("passengerCargo", "cargoOnly")):
            entry["allForbidden"] = True
        if record.get("specialProvisions"):
            entry["specialProvisions"] = record["specialProvisions"]
        if entry_id in entries and entries[entry_id] != entry:
            # Conflicting source rows need a checked catalogue entry before a PI can be selected.
            entry["options"] = []
            entry["technicalRequired"] |= entries[entry_id]["technicalRequired"]
        entries[entry_id] = entry
    return {"edition": edition[1], "verifiedAgainstDgr": False, "entries": list(entries.values())}


def configured_iata_catalog():
    path = os.environ.get("CANTELL_IATA_CATALOG")
    if path:
        source = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        return normalize_working_iata_catalog(source) if "records" in source else source
    return {"edition": "67", "verifiedAgainstDgr": False, "entries": [
        {"id": "1088-acetal", "number": "UN 1088", "name": "Acetal", "nameDa": "ACETAL", "hazard": "3", "group": "II",
         "options": [["lq", "Y341", 1, "L"], ["pax", "353", 5, "L"], ["cao", "364", 60, "L"]]},
        {"id": "1950-flammable", "number": "UN 1950", "name": "Aerosols, flammable",
         "nameDa": "AEROSOLER, brandfarlige", "hazard": "2.1",
         "group": "", "options": [["lq", "Y203", 30, "kg G"], ["pax", "203", 75, "kg"],
                                 ["cao", "203", 150, "kg"]]},
    ]}


@lru_cache(maxsize=1)
def iata_catalog():
    source = configured_iata_catalog()
    if str(source["edition"]) != "67":
        return source
    translations = {"Hay": "HØ", "Straw": "HALM", "Bhusa": "BHUSA"}
    entries = []
    found = set()
    for entry in source["entries"]:
        # Already normalized catalogues can still contain the original cross-reference.
        if not entry.get("allForbidden") and len(entry["options"]) == 1 and entry["options"][0][0] == "cao":
            sections = battery_instructions(source["edition"], entry["number"], entry["options"][0][1])
            if sections:
                entry = {**entry, "options": sections}
        if entry["number"] == "UN 1327" and entry["name"].title() in translations:
            name = entry["name"].title()
            entry = {**entry, "nameDa": translations[name], "qualifier": ""}
            found.add(name)
        entries.append(iata_reference(entry))
    for name in translations:
        if name in found:
            continue
        entries.append({"id": "1327-" + name.lower(), "number": "UN 1327", "name": name,
                        "nameDa": translations[name], "hazard": "4.1", "group": "", "options": [],
                        "allForbidden": True, "specialProvisions": "A2 A198"})
    note = ("Tørt hø, halm og bhusa uden olieforurening er undtaget efter A198. "
            "For vådt, fugtigt eller olieforurenet gods er almindelig lufttransport forbudt. "
            "Se A2 om myndighedsgodkendelse til fragtfly.")
    for index, entry in enumerate(entries):
        if entry["number"] == "UN 1327" and not entry["options"]:
            entries[index] = {**entry, "note": note, "allForbidden": True}
    return {**source, "entries": entries}


def baseline_dgr68_groups(catalog):
    """DGR 68, 4.2 (Bookshelf 324–325). Preserve existing IDs and explicit variants."""
    liquids = {
        "I": [["cao", "361", 30, "L"]],
        "II": [["lq", "Y341", 1, "L"], ["pax", "352", 1, "L"], ["cao", "364", 60, "L"]],
    }
    alkaloids = {
        "I": [["pax", "652", 1, "L"], ["cao", "658", 30, "L"]],
        "II": [["lq", "Y641", 1, "L"], ["pax", "654", 5, "L"], ["cao", "662", 60, "L"]],
    }
    solids = ("6.1", "A3, A5, A6, A239", {
            "I": [["pax", "666", 5, "kg"], ["cao", "673", 50, "kg"]],
            "II": [["lq", "Y644", 1, "kg"], ["pax", "669", 25, "kg"], ["cao", "676", 100, "kg"]],
        })
    rules = {
        ("UN 1986", "Alcohols, flammable, toxic, n.o.s."): ("3 (6.1)", "A3", liquids),
        ("UN 1988", "Aldehydes, flammable, toxic, n.o.s."): ("3 (6.1)", "A3", liquids),
        ("UN 3140", "Alkaloids, liquid, n.o.s."): ("6.1", "A3, A4, A6, A239", alkaloids),
        ("UN 3140", "Alkaloid salts, liquid, n.o.s."): ("6.1", "A3, A4, A6, A239", alkaloids),
        ("UN 1544", "Alkaloid salts, solid, n.o.s."): solids,
        ("UN 1544", "Alkaloids, solid, n.o.s."): solids,
        ("UN 3205", "Alkaline earth metal alcoholates, n.o.s."): ("4.2", "A3, A85, A803", {
            "III": [["pax", "469", 25, "kg"], ["cao", "471", 100, "kg"]],
        }),
    }
    entries = list(catalog["entries"])
    ids = {e["id"] for e in entries}
    for (number, name), (hazard, provisions, groups) in rules.items():
        matches = [e for e in entries if e.get("number") == number and e.get("name") == name]
        if not any(e.get("hazard") == hazard and not e.get("retiredReference") for e in matches):
            continue
        for group, options in groups.items():
            if any(e.get("group") == group and not e.get("retiredReference") for e in matches):
                continue
            key = export_json([number, name, hazard, group, ""])
            identity = "dgr68-" + hashlib.sha256(key.encode()).hexdigest()[:24]
            if identity in ids:
                raise ValueError("Duplicate DGR 68 packing group ID")
            ids.add(identity)
            entries.append(dict(id=identity, number=number, name=name, hazard=hazard,
                                group=group, technicalRequired=True, qualifier="",
                                specialProvisions=provisions, options=options))
    return {**catalog, "entries": entries}


def complete_dgr68_groups(catalog):
    path = ROOT / "dgr68-delta.json"
    if not path.exists():
        return baseline_dgr68_groups(catalog)
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != "3970c268495a47d5e67ac2e1bd81443f65f33b62d0f4a54e40eeef633aacbfc3":
        raise ValueError("Unexpected DGR 68 supplement version")
    return apply_dgr68_review(catalog, json.loads(data))


def apply_dgr68_review(catalog, delta):
    """Apply the DGR 68 section 4.2 review only to the matching active variants."""
    updates = {tuple(key): changes for *key, changes in delta["updates"]}

    def signature(row):
        return tuple(row.get(k) or "" for k in ("number", "name", "hazard", "group", "qualifier"))

    entries = []
    active = set()
    for row in catalog["entries"]:
        if not row.get("retiredReference"):
            key = signature(row)
            active.add(key)
            if key in updates:
                row = {**row, **{k: v for k, v in updates[key].items() if not row.get(k)}}
        entries.append(row)
    numbers = {key[0] for key in active}
    ids = {e["id"] for e in entries}
    for variant in delta["variants"]:
        key = signature(variant)
        if key in active or key[0] not in numbers:
            continue
        identity = "dgr68-" + hashlib.sha256(export_json(list(key)).encode()).hexdigest()[:24]
        if identity in ids or bool(variant.get("allForbidden")) == bool(variant["options"]):
            raise ValueError("Invalid DGR 68 variant: " + key[0])
        ids.add(identity)
        active.add(key)
        entries.append(dict(variant, id=identity))
    return {**catalog, "entries": entries}


@lru_cache(maxsize=1)
def iata_catalogs():
    """Keep the live 67 catalogue and a separately mounted 68 candidate."""
    primary = iata_catalog()
    catalogs = {str(primary["edition"]): primary}
    path = os.environ.get("CANTELL_IATA_CATALOG_68")
    if path:
        if "68" in catalogs:
            raise ValueError("IATA DGR 68 er konfigureret to gange.")
        source = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        if "records" in source:
            raise ValueError("Montér Dox-normaliseret 68-katalog, ikke rå arbejdsdata.")
        if str(source.get("edition")) != "68" or not source.get("entries"):
            raise ValueError("Separat IATA-katalog skal have udgave 68 og poster.")
        entries = source["entries"]
        ids = [row.get("id") for row in entries]
        if not all(ids) or len(set(ids)) != len(ids):
            raise ValueError("Dubleret eller manglende IATA-variant-ID.")
        if any(not isinstance(row.get("options"), list) or
               ((row.get("allForbidden") or row.get("retiredReference")) and row["options"])
               for row in entries):
            raise ValueError("IATA-kataloget indeholder en modstridende pakkeinstruktion.")
        catalogs["68"] = {**source, "edition": "68"}
    if "68" in catalogs:
        catalogs["68"] = complete_dgr68_groups(catalogs["68"])
    return catalogs


def lookup_iata_catalog(now=None):
    """Select the edition by Danish calendar year, not by server startup time."""
    catalogs = iata_catalogs()
    now = now or datetime.now(ZoneInfo("Europe/Copenhagen"))
    edition = str(now.astimezone(ZoneInfo("Europe/Copenhagen")).year - 1959)
    # No relabelling of a missing edition; carry the real primary edition and
    # show its dated status in the UI. Existing drafts retain their edition.
    return catalogs.get(edition, iata_catalog())


def public_air_lookup(catalog, number):
    """Only public transport fields for one number, never customer or source data."""
    records = []
    for row in catalog["entries"]:
        if row["number"] != number or row.get("retiredReference"):
            continue
        entry = {k: row[k] for k in ("name", "group", "hazard", "specialProvisions",
                                     "qualifier", "qualifierDa", "radioactive", "allForbidden", "ergCode")
                 if row.get(k)}
        entry["options"] = []
        if not (row.get("allForbidden") or row.get("radioactive")):
            for option in row["options"]:
                kind, pi, limit, unit = option[:4]
                if kind == "lq" and (not limit or not unit):
                    continue
                entry["options"].append([kind, pi, limit, unit, option[4] if len(option)>4 else ""])
        if number in {"UN 3373", "UN 2857", "UN 3363", "UN 3507"} and not row.get("allForbidden"):
            entry["reference"] = REFERENCE_PI[number[-4:]]
        if number in {"UN 2031", "UN 1835"} and entry in records:
            continue
        records.append(entry)
    return {"edition": str(catalog["edition"]), "number": number, "records": records}


def iata_bootstrap():
    return {"iata": lookup_iata_catalog()}


@lru_cache(maxsize=1)
def liquid_data():
    return json.loads((ROOT / "liquids.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def imdg_supplement():
    return json.loads((ROOT / "imdg-supplement.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def sea_lookup():
    cards = public_list.read("sea-cards")
    result = {}
    for key, ref in zip(public_list.read("list-extra")["variants"], cards["mapping"], strict=True):
        if ref is None:
            continue
        card = cards["entries"][str(ref)]
        result[key] = {k: card[k] for k in ("packageInstruction", "packingCodes", "ibcInstruction", "alternateDa") if card.get(k)}
    return result


@lru_cache(maxsize=1)
def catalog_rows():
    rows = json.loads((ROOT / f"catalog-{ADR_DRAFT_SLOT}.json").read_text(encoding="utf-8"))
    danish = json.loads((ROOT / "catalog-da-draft.json").read_text(encoding="utf-8"))
    for row in rows:
        row.update(danish.get(row["id"], {}))
    return rows


@lru_cache(maxsize=1)
def catalog_json():
    return export_json(catalog_rows())


@lru_cache(maxsize=1)
def public_road_sea():
    defaults = json.loads((ROOT / "imdg-defaults.json").read_text(encoding="utf-8"))
    data = public_list.build(catalog_rows(), defaults, segregation_groups(), imdg_supplement())
    return gzip.compress(export_json(data).encode(), compresslevel=5, mtime=0)


@lru_cache(maxsize=1)
def public_sheet():
    bundle = json.loads(gzip.decompress(public_road_sea()))
    return public_list.spreadsheet(bundle["adr2027.json"]["records"])


@lru_cache(maxsize=1)
def catalog_classifications():
    return {row["id"]: (row["cl"], row["un"], len(row["names"])) for row in catalog_rows() if row["names"]}


@lru_cache(maxsize=1)
def segregation_groups():
    return json.loads((ROOT / "imdg-segregation.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def environmental_classifications():
    groups = json.loads((ROOT / "imdg-defaults.json").read_text(encoding="utf-8"))
    return frozenset(row_id for _, flags, ids in groups if flags & 1 for row_id in ids.split())


@lru_cache(maxsize=1)
def configured_police_products():
    products = json.loads(os.environ.get("CANTELL_POLICE_PRODUCTS", "[]"))
    valid = catalog_classifications()
    if not isinstance(products, list) or len(products) > 250:
        raise ValueError("Ugyldig produktliste til Politi-profil.")
    result = []
    for index, product in enumerate(products, start=1):
        if (not isinstance(product, dict) or not isinstance(product.get("name"), str)
                or product.get("classification") not in valid
                or (product.get("packaging") and product["packaging"] not in packaging_options())):
            raise ValueError("Ugyldig post i produktlisten til Politi-profil.")
        result.append({**product, "id": f"police-{index}", "police": True})
    return result


def police_products(db):
    row = db.execute("SELECT products FROM police_product_list WHERE id=1").fetchone()
    return json.loads(row["products"]) if row else list(configured_police_products())


TEAM_PRODUCT_SCOPE = "(SELECT user_id FROM team_members WHERE team_id=(SELECT team_id FROM team_members WHERE user_id=?) UNION SELECT ?)"


def has_team(db, actor):
    return bool(db.execute("SELECT 1 FROM team_members WHERE user_id=?", (actor,)).fetchone())


def sync_cantell_administrators(db):
    official = db.execute("SELECT team_id FROM official_cantell_team").fetchone()
    if official:
        team_id = official["team_id"]
    else:
        founder = db.execute("SELECT id FROM users WHERE email='mh@cantell.dk' AND role='admin' AND active=1 "
                             "AND id NOT IN (SELECT user_id FROM team_auto_join_opt_out)").fetchone()
        if not founder:
            return
        team_id = founder["id"]
        db.execute("INSERT INTO teams(owner_id,name,invite) VALUES(?,?,?) ON CONFLICT(owner_id) DO NOTHING",
                   (team_id,"Cantell",secrets.token_urlsafe(24)))
        db.execute("INSERT INTO official_cantell_team(singleton,team_id) VALUES(1,?)", (team_id,))
    db.execute("INSERT INTO team_members(user_id,team_id) SELECT id,? FROM users WHERE role='admin' AND active=1 "
               "AND id NOT IN (SELECT user_id FROM team_auto_join_opt_out) "
               "ON CONFLICT(user_id) DO UPDATE SET team_id=excluded.team_id WHERE team_members.team_id<>excluded.team_id",
               (team_id,))


def team_details(db, actor):
    team = db.execute("SELECT t.* FROM teams t JOIN team_members m ON m.team_id=t.owner_id WHERE m.user_id=?",
                      (actor,)).fetchone()
    if not team:
        return {"team": None}
    members = db.execute(
        "SELECT u.id,u.name,u.email,g.access AS granted,r.access AS received FROM team_members m "
        "JOIN users u ON u.id=m.user_id LEFT JOIN effective_team_grants g ON g.owner_id=? AND g.member_id=u.id "
        "LEFT JOIN effective_team_grants r ON r.owner_id=u.id AND r.member_id=? WHERE m.team_id=? AND u.active=1 "
        "ORDER BY u.name,u.email", (actor,actor,team["owner_id"])).fetchall()
    return {"team": {"name": team["name"], "key": team["invite"], "isOwner": team["owner_id"] == actor,
                     "members": [dict(m) for m in members]}}


SHARED_DOCUMENT_OWNERS = (
    "SELECT g.owner_id, g.access FROM effective_team_grants g "
    "JOIN team_members a ON a.user_id=g.owner_id "
    "JOIN team_members b ON b.user_id=g.member_id AND b.team_id=a.team_id "
    "JOIN users u ON u.id=a.user_id AND u.active=1 WHERE g.member_id=?"
)


def team_access(db, owner, member, document_id=None):
    if document_id is not None and (not isinstance(document_id,str) or db.execute(
            "SELECT 1 FROM team_hidden_documents WHERE user_id=? AND id=?", (owner,document_id)).fetchone()):
        return None
    row = db.execute(SHARED_DOCUMENT_OWNERS + " AND g.owner_id=?", (member,owner)).fetchone()
    return row and row["access"]


def manage_team(db, actor, data):
    action = data.get("action")
    membership = db.execute("SELECT team_id FROM team_members WHERE user_id=?", (actor,)).fetchone()
    if action in ("create","join"):
        if membership:
            raise ValueError("Du er allerede medlem af et team.")
        if action == "create":
            name = data.get("name")
            if not isinstance(name,str) or not 1 <= len(name.strip()) <= 80:
                raise ValueError("Angiv et teamnavn på højst 80 tegn.")
            db.execute("INSERT INTO teams(owner_id,name,invite) VALUES(?,?,?)",
                       (actor,name.strip(),secrets.token_urlsafe(24)))
            team_id = actor
            billing.create_team_account(db, actor)
        else:
            billing.prevent_hidden_personal_purchase(db, actor)
            key = data.get("key")
            team = db.execute("SELECT owner_id FROM teams WHERE invite=?", (key.strip(),)).fetchone() if isinstance(key,str) else None
            if not team:
                raise ValueError("Teamnøglen er ugyldig.")
            team_id = team["owner_id"]
        db.execute("INSERT INTO team_members(user_id,team_id) VALUES(?,?)", (actor,team_id))
        billing.joined_team(db, actor)
        db.execute("DELETE FROM team_auto_join_opt_out WHERE user_id=? "
                   "AND EXISTS (SELECT 1 FROM official_cantell_team WHERE team_id=?)", (actor,team_id))
    elif action == "leave":
        if not membership:
            return
        db.execute("INSERT INTO team_auto_join_opt_out(user_id) VALUES(?) ON CONFLICT DO NOTHING", (actor,))
        db.execute("UPDATE teams SET invite=? WHERE owner_id=?",
                   (secrets.token_urlsafe(24),membership["team_id"]))
        if membership["team_id"] == actor:
            transfer_team(db, actor, None)
        db.execute("DELETE FROM team_members WHERE user_id=?", (actor,))
        db.execute("DELETE FROM team_grants WHERE owner_id=? OR member_id=?", (actor,actor))
    elif action == "grant" and membership:
        member, access = data.get("member"), data.get("access")
        if (type(member) is not int or member == actor or access not in ("none","read","write") or
                not db.execute("SELECT 1 FROM team_members WHERE user_id=? AND team_id=?",
                               (member,membership["team_id"])).fetchone()):
            raise ValueError("Ugyldigt medlem eller adgangsniveau.")
        if access == "none":
            db.execute("INSERT INTO team_denials VALUES(?,?) ON CONFLICT DO NOTHING", (actor,member))
            db.execute("DELETE FROM team_grants WHERE owner_id=? AND member_id=?", (actor,member))
        else:
            db.execute("DELETE FROM team_denials WHERE owner_id=? AND member_id=?", (actor,member))
            db.execute("INSERT INTO team_grants(owner_id,member_id,access) VALUES(?,?,?) "
                       "ON CONFLICT(owner_id,member_id) DO UPDATE SET access=excluded.access", (actor,member,access))
    else:
        raise ValueError("Ukendt teamhandling.")


def deletion_plan(db, user_id):
    membership = db.execute("SELECT team_id FROM team_members WHERE user_id=?", (user_id,)).fetchone()
    team_id = membership["team_id"] if membership else None
    members = db.execute("SELECT u.id,u.name,u.email,u.active FROM team_members m JOIN users u ON u.id=m.user_id "
                         "WHERE m.team_id=? AND u.id<>? ORDER BY u.name,u.email", (team_id,user_id)).fetchall()
    # Membership can survive deactivation. Base retention on the configured sharing rights.
    shared = bool(db.execute("SELECT 1 FROM effective_team_grants g JOIN team_members m ON m.user_id=g.member_id "
                             "WHERE g.owner_id=? AND m.team_id=?", (user_id,team_id)).fetchone())
    docs = db.execute("SELECT COUNT(*) AS total, COUNT(h.id) AS hidden FROM documents d LEFT JOIN "
                      "team_hidden_documents h ON h.user_id=d.user_id AND h.id=d.id WHERE d.user_id=?", (user_id,)).fetchone()
    products = db.execute("SELECT COUNT(*) AS n FROM user_products WHERE user_id=?", (user_id,)).fetchone()["n"]
    transfer = docs["total"] - docs["hidden"] if shared else 0
    return {"recipients":[dict(m) for m in members if m["active"]], "transferDocuments":transfer,
            "deleteDocuments":docs["total"]-transfer, "transferProducts":products if members else 0,
            "deleteProducts":0 if members else products,
            "needsRecipient":bool(members and (transfer or products or team_id == user_id))}


def transfer_team(db, owner, preferred):
    team = db.execute("SELECT * FROM teams WHERE owner_id=?", (owner,)).fetchone()
    if not team:
        return
    members = db.execute("SELECT m.user_id,t.owner_id,u.active FROM team_members m JOIN users u ON u.id=m.user_id "
                         "LEFT JOIN teams t ON t.owner_id=m.user_id WHERE m.team_id=? AND m.user_id<>? "
                         "ORDER BY u.active DESC,m.user_id", (owner,owner)).fetchall()
    if members:
        available = [m["user_id"] for m in members if m["owner_id"] is None]
        if not available:
            raise ValueError("Teamet skal have et medlem, der kan overtage ejerskabet.")
        successor = preferred if preferred in available else available[0]
        db.execute("UPDATE teams SET invite=? WHERE owner_id=?", (secrets.token_urlsafe(24),owner))
        db.execute("INSERT INTO teams(owner_id,name,invite) VALUES(?,?,?)",(successor,team["name"],team["invite"]))
        billing.transfer_team(db, owner, successor)
        db.execute("UPDATE team_members SET team_id=? WHERE team_id=?",(successor,owner))
        db.execute("UPDATE official_cantell_team SET team_id=? WHERE team_id=?",(successor,owner))
    else:
        billing.dissolve_team_account(db, owner)
        db.execute("DELETE FROM team_members WHERE team_id=?", (owner,))
        db.execute("DELETE FROM official_cantell_team WHERE team_id=?", (owner,))
    db.execute("DELETE FROM teams WHERE owner_id=?", (owner,))


def delete_user(db, target, data):
    owner = target["id"]
    if data.get("email") != target["email"]:
        raise ValueError("Brugeroplysningerne er ændret. Genåbn sletningen.")
    plan = deletion_plan(db,owner)
    if data.get("plan") != plan:
        raise ValueError("Brugerens data eller team er ændret. Luk vinduet, og vælg Slet bruger igen.")
    recipient = data.get("recipient")
    if plan["needsRecipient"]:
        if type(recipient) is not int or recipient not in [m["id"] for m in plan["recipients"]]:
            raise ValueError("Vælg et aktivt medlem af brugerens team som modtager.")
    else:
        recipient = None
    if plan["transferDocuments"]:
        documents = db.execute("SELECT id,mode,snapshot FROM documents d WHERE user_id=? AND NOT EXISTS "
                               "(SELECT 1 FROM team_hidden_documents h WHERE h.user_id=d.user_id AND h.id=d.id)",
                               (owner,)).fetchall()
        for doc in documents:
            # Personal drafts and history can refer to an ID even after a document was deleted.
            new_id = secrets.token_hex(16)
            snapshot = json.loads(doc["snapshot"])
            snapshot[{"iata":"iataTransportId","rid":"ridTransportId"}.get(doc["mode"],"transportId")] = new_id
            db.execute("UPDATE documents SET user_id=?,id=?,snapshot=? WHERE user_id=? AND id=?",
                       (recipient,new_id,export_json(snapshot),owner,doc["id"]))
    if plan["transferProducts"]:
        for product in db.execute("SELECT id,name,name_key FROM user_products WHERE user_id=? ORDER BY id",(owner,)).fetchall():
            name,key = product["name"],product["name_key"]
            suffix = 1
            while db.execute("SELECT 1 FROM user_products WHERE user_id=? AND name_key=?",(recipient,key)).fetchone():
                suffix += 1
                name = f"{product['name'][:100]} ({suffix})"
                key = name.casefold()
            db.execute("UPDATE user_products SET user_id=?,name=?,name_key=? WHERE id=?",(recipient,name,key,product["id"]))
    transfer_team(db,owner,recipient)
    for table in ("team_grants","team_denials"):
        db.execute(f"DELETE FROM {table} WHERE owner_id=? OR member_id=?", (owner,owner))
    db.execute("DELETE FROM registration_links WHERE email=?", (target["email"],))
    db.execute("DELETE FROM drafts WHERE slot LIKE ?", (f"team:{owner}:%",))
    for table in ("sessions","drafts","documents","team_members"):
        db.execute(f"DELETE FROM {table} WHERE user_id=?", (owner,))
    db.execute("DELETE FROM users WHERE id=?", (owner,))


def product_listing(db, user):
    result = police_products(db) if user["police"] else []
    sheets = tracking.sds_products(db,user["id"],TEAM_PRODUCT_SCOPE)
    for row in db.execute(
        "SELECT id, name, classification, packaging, settings FROM user_products "
        f"WHERE user_id IN {TEAM_PRODUCT_SCOPE} ORDER BY name_key,id", (user["id"],user["id"])
    ).fetchall():
        product = dict(row)
        product["hasSds"] = product["id"] in sheets
        settings = product.pop("settings")
        product.update(json.loads(settings) if settings else {})
        result.append(product)
    return result


def product_weight(data, field, label):
    value = data.get(field, "")
    if value == "":
        return ""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,9})?", value):
        raise ValueError(f"{label} skal være et positivt tal med højst ni decimaler.")
    value = value.replace(",", ".")
    if float(value) <= 0:
        raise ValueError(f"{label} skal være større end nul.")
    return value


def product_settings(data, classification):
    class_code, un_number, name_count = catalog_classifications()[classification]
    env = data.get("environmental", False)
    if type(env) is not bool:
        raise ValueError("Vælg, om produktet er miljøfarligt.")
    net = product_weight(data, "net", "Nettovægt")
    gross = product_weight(data, "gross", "Bruttovægt")
    nem = product_weight(data, "nem", "NEM")
    factor = product_weight(data, "nemFactor", "Omregningsfaktor")
    firework = data.get("firework", "")
    if not isinstance(firework, str) or len(firework) > 160:
        raise ValueError("Fyrværkerireferencen må højst have 160 tegn.")
    firework = firework.strip()
    if firework and (not re.fullmatch(r"033[3-7]", un_number) or not re.fullmatch(r"[A-Za-z]{1,3}/\S.+", firework)):
        raise ValueError("Angiv en fyrværkerireference med landekode for et fyrværkeriprodukt.")
    if (nem or factor) and class_code != "1":
        raise ValueError("Standard-NEM gælder kun produkter i klasse 1.")
    if nem and factor:
        raise ValueError("Vælg fast NEM eller en omregningsfaktor.")
    if factor and float(factor) > 1:
        raise ValueError("NEM-faktoren skal være større end 0 og højst 1.")
    if net and gross and float(gross) < float(net):
        raise ValueError("Bruttovægten må ikke være mindre end nettovægten.")
    if nem and net and float(nem) > float(net):
        raise ValueError("NEM må ikke være højere end nettovægten.")
    settings = {"net": net, "gross": gross, "environmental": env or classification in environmental_classifications(),
                "nem": nem, "nemFactor": factor, "firework": firework}
    for key in ("techDa", "techEn"):
        if key in data:
            value = data[key]
            if not isinstance(value, str) or len(value) > 160:
                raise ValueError("Teknisk betegnelse må højst have 160 tegn.")
            settings[key] = value.strip()
    radiation = data.get("radiation", {})
    keys = {"radNuclide", "radForm", "radActivity", "category", "ti", "dimensions", "radCert", "radFissile"}
    if (not isinstance(radiation, dict) or (radiation and class_code != "7")
            or any(key not in keys or not isinstance(value, str) or len(value) > 118 for key, value in radiation.items())
            or radiation.get("category", "") not in ("", "I-WHITE", "II-YELLOW", "III-YELLOW")):
        raise ValueError("Ugyldige klasse 7-standarder.")
    settings["radiation"] = {key: value.strip() for key, value in radiation.items() if value.strip()}
    inner = data.get("innerPackages", [])
    if not isinstance(inner, list) or len(inner) > 30 or (inner and not data.get("packaging", "").endswith("Papkasse(r)")):
        raise ValueError("Indvendige emballager kræver en papkasse og højst 30 indholdslinjer.")
    settings["innerPackages"] = []
    for item in inner:
        if not isinstance(item, dict) or any(not isinstance(item.get(key, ""), str) or len(item.get(key, "")) > 70
                                             for key in ("type", "custom", "count", "amount", "unit")):
            raise ValueError("Ugyldig indvendig emballage.")
        if (not re.fullmatch(r"[1-9][0-9]{0,8}", item.get("count", "")) or not item.get("type", "").strip()
                or (item["type"] == "other" and not item.get("custom", "").strip())
                or item.get("unit") not in ("mL", "L", "g", "kg") or not product_weight(item, "amount", "Mængde")):
            raise ValueError("Angiv antal, emballagetype, mængde og enhed.")
        settings["innerPackages"].append({key: item.get(key, "").strip() for key in ("type", "custom", "count", "amount", "unit")})
    if "nameIndex" in data:
        index = data["nameIndex"]
        if type(index) is not int or not 0 <= index < name_count:
            raise ValueError("Vælg en gyldig variant af godsbetegnelsen.")
        settings["nameIndex"] = index
    return settings


def product_fields(data):
    name = data.get("name")
    classification = data.get("classification")
    packaging = data.get("packaging", "")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 150:
        raise ValueError("Indtast et produktnavn på højst 150 tegn.")
    if not isinstance(classification, str) or classification not in catalog_classifications():
        raise ValueError("Vælg en klassifikation fra stoflisten.")
    if not isinstance(packaging, str) or (packaging and packaging not in packaging_options()):
        raise ValueError("Vælg en standardemballage fra listen.")
    return name.strip(), classification, packaging


class Handler(BaseHTTPRequestHandler):
    server_version = "CantellDox"
    sys_version = ""

    def respond(self, status, content=b"", content_type="application/json; charset=utf-8",
                csp=APP_CSP, cookie=None, disposition=None, public_air=False):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        if self.server.origin.startswith("https:"):
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        if public_air:
            origin = self.headers.get("Origin")
            self.send_header("Vary", "Origin")
            if origin in {"https://www.cantell.dk", "https://cantell.dk"}:
                self.send_header("Access-Control-Allow-Origin", origin)
        if disposition:
            self.send_header("Content-Disposition", disposition)
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        if content:
            self.wfile.write(content)

    def json(self, status, value, cookie=None):
        self.respond(status, export_json(value).encode(), cookie=cookie)

    def file(self, path, csp=APP_CSP):
        content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        if content_type.startswith("text/") or path.suffix in {".js", ".json"}:
            content_type += "; charset=utf-8"
        self.respond(200, path.read_bytes(), content_type, csp=csp)

    def session_token(self):
        try:
            jar = cookies.SimpleCookie(self.headers.get("Cookie", ""))
            return jar["cantell_session"].value if "cantell_session" in jar else ""
        except cookies.CookieError:
            return ""

    def session_cookie(self, value="", age=0):
        secure = "; Secure" if self.server.origin.startswith("https:") else ""
        return f"cantell_session={value}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}"

    def user(self, db):
        token = self.session_token()
        if not token:
            return None
        return db.execute(
            "SELECT u.id, u.email, u.name, u.role, (p.user_id IS NOT NULL) AS police, (b.user_id IS NOT NULL) AS pilot, (g.user_id IS NOT NULL) AS grandfathered "
            "FROM users u JOIN sessions s ON s.user_id=u.id "
            "LEFT JOIN police_users p ON p.user_id=u.id LEFT JOIN billing_pilot_users b ON b.user_id=u.id LEFT JOIN billing_grandfathered g ON g.user_id=u.id WHERE s.token = ? AND s.expires > ? AND u.active = 1",
            (token_hash(token), int(time.time())),
        ).fetchone()

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        if path == "/api/public/adr-imdg/Cantell-ADR-2027.xlsx":
            return self.respond(200, public_sheet(),
                                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                disposition='attachment; filename="Cantell-ADR-2027.xlsx"', public_air=True)
        if path == "/api/public/adr-imdg/2027-42-24.json.gz":
            return self.respond(200, public_road_sea(), "application/gzip", public_air=True)
        match = re.fullmatch(r"/api/public/iata/([0-9]{4})", path)
        if match:
            number = match[1]
            key = ("ID " if number == "8000" else "UN ") + number
            result = public_air_lookup(lookup_iata_catalog(), key)
            return self.respond(200, export_json(result).encode(), public_air=True)
        if path in {"/", "/opret", "/politi", "/admin", "/opret/bekraeft", "/dokument", "/stoffer", "/statistik", "/produkter", "/mit-team", "/indstillinger", "/administration",
                    "/administration/politiets-produktliste", "/abonnement", "/administration/abonnementer"}:
            return self.file(ROOT / "public/index.html")
        if path.startswith("/assets/") and path.removeprefix("/assets/") in ASSETS:
            asset = ROOT / "public" / path.removeprefix("/assets/")
            if server_render.enabled() and asset.name in {"html2pdf.js","pdf-render.js"}:
                return self.json(410,{"error":"PDF-generering foregår på serveren."})
            if asset.is_file():
                return self.file(asset)
        if path=="/api/registration-policy":
            return self.json(200,{"verifyEmail":billing.commercial_enabled()})
        with database() as db:
            user = self.user(db)
            if path == "/api/session":
                return self.json(200, {"user": dict(user) if user else None})
            if not user:
                return self.json(401, {"error": "Du skal være logget ind."})
            if path.startswith("/api/tracking/"):
                try:
                    uid = user["id"]
                    args = {k:v[0] for k,v in parse_qs(parsed.query).items()}
                    if path in ("/api/tracking/stats","/api/tracking/excel"):
                        docs = tracking.shipments(db,uid,SHARED_DOCUMENT_OWNERS,
                            {r["id"]:r for r in catalog_rows()},
                            {r["id"]:r for r in lookup_iata_catalog()["entries"]})
                        if path.endswith("stats"):
                            return self.json(200,{"docs":docs,"today":tracking.today()})
                        return self.respond(200,tracking.workbook(docs,args),tracking.XLSX,
                                            disposition='attachment; filename="Dox-DGSA.xlsx"')
                    if path == "/api/tracking/files":
                        return self.json(200,{"files":tracking.files(db,uid,TEAM_PRODUCT_SCOPE,args["product"],True)})
                    if path == "/api/tracking/pdf":
                        pdf=tracking.download(db,uid,TEAM_PRODUCT_SCOPE,args["id"])
                        action="attachment" if "download" in args else "inline"
                        return self.respond(200,pdf,"application/pdf",PDF_FILE_CSP,
                                            disposition=action+'; filename="Bilag.pdf"')
                    if path == "/api/tracking/zip":
                        archive=tracking.bundle(db,uid,TEAM_PRODUCT_SCOPE,SHARED_DOCUMENT_OWNERS,
                                                int(args.get("user",uid)),args["id"])
                        return self.respond(200,archive,"application/zip",disposition='attachment; filename="Dox-SDS.zip"')
                except (ValueError, KeyError, OverflowError):
                    return self.json(400,{"error":"Kontrollér valg og adgang. Filen kunne ikke hentes."})
            if path == "/api/billing/status":
                return self.json(200, {**billing.current(db,user),"serverPdf":server_render.enabled(),"invoiceConnected":uniconta_integration.ready()})
            if path == "/api/billing":
                return self.json(200, self.billing_page(db, user))
            if path == "/api/admin/billing":
                if user["role"] != "admin":
                    return self.json(403, {"error":"Kræver administratoradgang."})
                return self.json(200, {**billing.admin_page(db), "cardConnected": payments.stripe_ready() and uniconta_integration.ready(), "invoiceConnected":uniconta_integration.ready(), "salesOrderJobs":[dict(r) for r in db.execute("SELECT j.id,j.order_id,j.source,j.receipt,j.period,j.state,j.created,j.debtor,j.sales_order_number,j.detail,o.plan_name,o.price_ore,o.quantity FROM billing_sales_order_jobs j JOIN billing_orders o ON o.id=j.order_id ORDER BY j.created DESC LIMIT 300").fetchall()]})
            if path == "/api/team":
                return self.json(200, team_details(db,user["id"]))
            shared = re.fullmatch(r"/api/team/([1-9][0-9]{0,9})/documents(?:/([a-f0-9]{32})/pdf)?",path)
            if shared:
                owner = int(shared[1])
                if not team_access(db,owner,user["id"],shared[2]):
                    return self.json(403, {"error":"Du har ikke adgang til disse dokumenter."})
                if shared[2]:
                    return self.document_pdf(db,owner,shared[2])
                return self.document_history(db,owner,parsed.query,team_view=True,viewer=user["id"])
            if path == "/api/settings":
                return self.json(200, self.read_draft(db, user["id"], USER_DEFAULT_SLOT))
            if path == "/api/products":
                return self.json(200, {"files":tracking.files(db,user["id"],TEAM_PRODUCT_SCOPE),"today":tracking.today(),"products": product_listing(db, user), "team":has_team(db,user["id"]),
                                       "packaging": packaging_options(),
                                       "environmentalClassifications": sorted(environmental_classifications())})
            if path == "/api/admin/police-products":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                return self.json(200, {"products": police_products(db), "packaging": packaging_options(),
                                       "environmentalClassifications": sorted(environmental_classifications())})
            if path == "/api/documents":
                return self.document_history(db, user["id"], parsed.query, overview=parse_qs(parsed.query).get("scope") == ["team"])
            deletion = re.fullmatch(r"/api/admin/users/([1-9][0-9]*)/deletion",path)
            if deletion:
                if user["role"] != "admin":
                    return self.json(403, {"error":"Kræver administratoradgang."})
                return self.json(200,deletion_plan(db,int(deletion[1])))
            admin_documents = re.fullmatch(
                r"/api/admin/users/([1-9][0-9]{0,8})/documents(?:/([a-f0-9]{32})/pdf)?", path
            )
            if admin_documents:
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                owner_id = int(admin_documents[1])
                if admin_documents[2]:
                    return self.document_pdf(db, owner_id, admin_documents[2])
                return self.document_history(db, owner_id, parsed.query, admin=True)
            pdf_route = re.fullmatch(r"/api/documents/([a-f0-9]{32})/pdf", path)
            if pdf_route:
                return self.document_pdf(db, user["id"], pdf_route[1])
            if path == "/pdf-render":
                if server_render.enabled():
                    return self.json(410,{"error":"PDF-generering foregår på serveren."})
                return self.file(ROOT / "public/pdf-render.html", PDF_CSP)
            if path == "/api/users":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                rows = db.execute(
                    "SELECT u.id, u.email, u.name, u.role, u.active, (p.user_id IS NOT NULL) AS police, (b.user_id IS NOT NULL) AS pilot, (g.user_id IS NOT NULL) AS grandfathered "
                    "FROM users u LEFT JOIN police_users p ON p.user_id=u.id LEFT JOIN billing_pilot_users b ON b.user_id=u.id LEFT JOIN billing_grandfathered g ON g.user_id=u.id ORDER BY u.name, u.email"
                )
                return self.json(200, {"users": [dict(row) for row in rows]})
            if path in {"/editor", "/api/catalog"}:
                version = parse_qs(parsed.query).get("version", ["adr"])[0]
                slot = DOCUMENT_SLOTS.get(version)
                if slot is None:
                    return self.json(400, {"error": "Ukendt dokumenttype."})
                if path == "/editor":
                    history_id = parse_qs(parsed.query).get("history", [""])[0]
                    owner = parse_qs(parsed.query).get("owner", [None])[0]
                    revision = None
                    if owner is not None and (not history_id or not re.fullmatch(r"[1-9][0-9]{0,9}",owner)
                            or team_access(db,int(owner),user["id"],history_id) != "write"):
                        return self.json(403, {"error":"Du har ikke skriveadgang til dokumentet."})
                    copy_id = parse_qs(parsed.query).get("copy", [""])[0]
                    if copy_id:
                        if owner or history_id or not DOCUMENT_ID.fullmatch(copy_id):
                            return self.json(400, {"error":"Ugyldig dokumentkladde."})
                        draft = self.read_draft(db,user["id"],"copy:"+copy_id)
                        if not draft:
                            return self.json(404, {"error":"Kladden blev ikke fundet."})
                    elif history_id:
                        snapshot = self.document_snapshot(db, int(owner) if owner else user["id"], history_id)
                        if snapshot is None:
                            return self.json(404, {"error": "Dokumentet blev ikke fundet."})
                        revision = token_hash(snapshot)
                        slot = "team:" + owner + ":" + history_id if owner else "history:" + history_id
                        draft = self.read_draft(db,user["id"],slot)
                        if draft.get("_baseRevision",revision) != revision:
                            draft = {}
                        draft.setdefault("roadDocument", snapshot)
                    else:
                        draft = self.read_draft(db, user["id"], ADR_DRAFT_SLOT)
                    draft.update(self.read_draft(db, user["id"], "addresses"))
                    html = (ROOT / "public/road.html").read_text(encoding="utf-8")
                    catalog = catalog_json()
                    html = html.replace("__CANTELL_CATALOG__", catalog.replace("<", "\\u003c"))
                    imdg = (ROOT / "imdg-defaults.json").read_text(encoding="utf-8")
                    html = html.replace("__CANTELL_IMDG_DEFAULTS__", imdg, 1)
                    bootstrap = {"draft": draft, "historyId": history_id, "revision":revision,"team":has_team(db,user["id"]),
                                 "products": product_listing(db, user), "police": user["police"], "serverPdf":server_render.enabled(),
                                 "packaging": packaging_options(), **iata_bootstrap(), "imdg": imdg_supplement(),
                                 "segregation": segregation_groups(), "liquids": liquid_data(),
                                 "defaults": self.read_draft(db, user["id"], USER_DEFAULT_SLOT)}
                    html = html.replace("__CANTELL_BOOTSTRAP__", export_json(bootstrap).replace("<", "\\u003c"), 1)
                    return self.respond(200, html.encode(), "text/html; charset=utf-8", EDITOR_CSP)
                if parse_qs(parsed.query).get("view") == ["lookup"]:
                    return self.json(200, {"rows": catalog_rows(), "imdg": imdg_supplement(), "iata": lookup_iata_catalog(),
                                           "seaPacking": sea_lookup(), "seaDefaults": json.loads((ROOT / "imdg-defaults.json").read_text()),
                                           "segregation": segregation_groups()})
                if version in {"adr", "rid", "2027"}:
                    return self.respond(200, catalog_json().encode())
        self.json(404, {"error": "Siden blev ikke fundet."})

    def preview_document(self,data):
        if not server_render.enabled():
            return self.json(404,{"error":"Serverrendering er ikke aktiveret."})
        mode=data.get("mode")
        snapshot=data.get("snapshot")
        if mode not in DOCUMENT_MODES or not isinstance(snapshot,str) or len(snapshot.encode())>3_000_000 or not isinstance(json.loads(snapshot),dict):
            raise ValueError("Ugyldige dokumentdata.")
        history=data.get("historyId")
        copy=data.get("copyId")
        owner=data.get("owner")
        revision=data.get("revision")
        if history and not DOCUMENT_ID.fullmatch(str(history)) or copy and not DOCUMENT_ID.fullmatch(str(copy)) or history and copy:
            raise ValueError("Ugyldigt dokument.")
        with database() as db:
            user=self.user(db)
            if not user: return self.json(401,{"error":"Log ind igen."})
            actor=user["id"]
            if owner is None: owner=actor
            elif type(owner) is not int or not history or team_access(db,owner,actor,history)!="write":
                return self.json(403,{"error":"Du har ikke skriveadgang."})
            if history:
                old=self.document_snapshot(db,owner,history)
                if old is None or token_hash(old)!=revision:
                    return self.json(409,{"error":"Dokumentet er ændret. Genåbn historikken."})
            if copy and not self.read_draft(db,actor,"copy:"+copy):
                raise ValueError("Kopikladde blev ikke fundet.")
            html=(ROOT/"public/road.html").read_text()
            bootstrap={"draft":{"roadDocument":snapshot},"historyId":history or "", "revision":revision,
                       "team":False,"products":product_listing(db,user),"police":user["police"],
                       "packaging":packaging_options(),**iata_bootstrap(),"imdg":imdg_supplement(),
                       "segregation":segregation_groups(),"liquids":liquid_data(),"defaults":{}}
            html=html.replace("__CANTELL_CATALOG__",catalog_json().replace("<","\\u003c"))
            html=html.replace("__CANTELL_IMDG_DEFAULTS__",(ROOT/"imdg-defaults.json").read_text(),1)
            html=html.replace("__CANTELL_BOOTSTRAP__",export_json(bootstrap).replace("<","\\u003c"),1)
        normalized,name,pdf,previews=server_render.render(html,mode)
        with database() as db:
            db.lock_for_write()
            if history:
                previous=db.execute("SELECT snapshot,mode FROM documents WHERE user_id=? AND id=?",(owner,history)).fetchone()
                if not previous or token_hash(previous["snapshot"])!=revision:
                    return self.json(409,{"error":"Dokumentet er ændret. Genåbn historikken."})
                if billing.commercial_enabled() and not billing.free_profile(db,owner) and server_render.fingerprint(previous["snapshot"],previous["mode"])!=server_render.fingerprint(normalized,mode):
                    raise ValueError("Forsendelsesoplysningerne er ændret. Vælg Lav kopi for at oprette et nyt dokument.")
            token=secrets.token_hex(32)
            docid=history or copy or secrets.token_hex(16)
            context=export_json({"mode":mode,"name":name,"historyId":history,"copyId":copy,
                                 "owner":owner if owner!=actor else None,"revision":revision})
            db.execute("DELETE FROM billing_pdf_previews WHERE created<?",(int(time.time())-900,))
            # One active preview per actor; older previews cannot be used to
            # replace a different document or consume an additional quota.
            db.execute("DELETE FROM billing_pdf_previews WHERE actor=?",(actor,))
            db.execute("INSERT INTO billing_pdf_previews VALUES (?,?,?,?,?,?,?,?)",
                       (token,actor,owner,docid,context,normalized,pdf,int(time.time())))
        self.json(200,{"token":token,"id":docid,"name":name,"pages":previews})

    def billing_page(self,db,user):
        return {**billing.customer_page(db,user),"cardConnected":payments.stripe_ready() and uniconta_integration.ready(),"serverPdf":server_render.enabled(),"invoiceConnected":uniconta_integration.ready()}

    def stripe_webhook(self):
        if not payments.stripe_ready():
            return self.json(503,{"error":"Kortbetaling er ikke tilsluttet."})
        try:
            length=int(self.headers.get("Content-Length","0"))
            if not 0<length<=1_000_000: raise ValueError("Ugyldig størrelse.")
            event=payments.verified_event(self.rfile.read(length),self.headers.get("Stripe-Signature"),
                                         os.environ["CANTELL_STRIPE_WEBHOOK_SECRET"])
            with database() as db:
                db.lock_for_write()
                payments.apply_stripe_event(db,event)
            return self.json(200,{"received":True})
        except (ValueError,TypeError,KeyError):
            return self.json(400,{"error":"Stripe-hændelsen kunne ikke verificeres."})
        except Exception:
            return self.json(503,{"error":"Hændelsen kunne ikke behandles."})

    def do_POST(self):
        if urlsplit(self.path).path == "/api/payments/stripe/webhook":
            return self.stripe_webhook()
        if self.headers.get("Origin") != self.server.origin:
            return self.json(403, {"error": "Ugyldig oprindelse."})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Forventede JSON."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        path = urlsplit(self.path).path
        limit = MAX_BODY + (MAX_PDF * 4 // 3 + 1024 if path in ("/api/documents","/api/product-files") else 0)
        if path in {"/api/register", "/api/registration-links"}:
            limit = 4096
        if not 0 < length <= limit:
            return self.json(413, {"error": "Filen eller forespørgslen er for stor."})
        try:
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ugyldige data.")
            self.post(path, data)
        except RuntimeError as error:
            self.json(503, {"error": str(error)})
        except billing.LimitError as error:
            self.json(402, {"error": str(error)})
        except (ValueError, KeyError, TypeError) as error:
            self.json(400, {"error": str(error) if isinstance(error, ValueError)
                            and not isinstance(error, json.JSONDecodeError) else "Ugyldige data."})

    def post(self, path, data):
        if path == "/api/documents/preview":
            return self.preview_document(data)
        if path == "/api/login":
            return self.login(data)
        if path == "/api/register":
            return self.register(data)
        if path == "/api/registration-links":
            return self.request_registration_link(data)
        with database() as db:
            db.lock_for_write()
            user = self.user(db)
            if not user:
                return self.json(401, {"error": "Din session er udløbet. Log ind igen."})
            result = {}
            if path=="/api/documents" and server_render.enabled():
                token=data.get("previewToken")
                if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{64}",token):
                    raise ValueError("Gennemse dokumentet igen for at hente den endelige PDF.")
                preview=db.execute("SELECT * FROM billing_pdf_previews WHERE token=? AND actor=? AND created>?",
                                   (token,user["id"],int(time.time())-900)).fetchone()
                if not preview:
                    raise ValueError("Forhåndsvisningen er udløbet. Gennemse dokumentet igen.")
                data={**json.loads(preview["context"]),"id":preview["document_id"],"snapshot":preview["snapshot"],
                      "pdf":base64.b64encode(bytes(preview["pdf"])).decode(),"hideFromTeam":data.get("hideFromTeam",False)}
            elif path=="/api/documents" and billing.commercial_enabled():
                raise RuntimeError("Dokumentserveren er ikke klar.")
            owner = user["id"]
            history_id = data.get("historyId")
            shared = data.get("owner") is not None
            if shared:
                owner = data["owner"]
                if (path not in ("/api/documents","/api/draft") or type(owner) is not int or
                        team_access(db,owner,user["id"],history_id) != "write" or not history_id):
                    return self.json(403, {"error":"Du har ikke skriveadgang til dokumentet."})
            if history_id and path in ("/api/documents","/api/draft"):
                snapshot = self.document_snapshot(db,owner,history_id)
                if snapshot is None or ((shared or data.get("revision")) and data.get("revision") != token_hash(snapshot)):
                    return self.json(409, {"error":"Dokumentet er ændret eller fjernet. Genåbn det fra historikken."})
            if path == "/api/logout":
                db.execute("DELETE FROM sessions WHERE token = ?", (token_hash(self.session_token()),))
                db.commit()
                return self.json(200, {}, cookie=self.session_cookie())
            if path == "/api/password":
                previous = data.get("previous")
                replacement = validate_password(data.get("password"))
                encoded = db.execute("SELECT password FROM users WHERE id=?", (user["id"],)).fetchone()["password"]
                if not isinstance(previous, str) or len(previous) > 128 or not password_matches(previous, encoded):
                    raise ValueError("Den nuværende adgangskode er forkert.")
                db.execute("UPDATE users SET password=? WHERE id=?", (encode_password(replacement), user["id"]))
                db.execute("DELETE FROM sessions WHERE user_id=? AND token<>?",
                           (user["id"], token_hash(self.session_token())))
            elif path == "/api/billing":
                if data.get("action") == "request":
                    method=data.get("paymentMethod")
                    details=None
                    if billing.commercial_enabled():
                        if data.get("acceptOrder") is not True:
                            raise ValueError("Bekræft købet og betalingsvilkårene.")
                        if method=="invoice" and not uniconta_integration.ready():
                            raise ValueError("Fakturakøb er endnu ikke tilgængeligt.")
                        if method=="card" and not (payments.stripe_ready() and uniconta_integration.ready()):
                            raise ValueError("Kortbetaling er endnu ikke tilgængelig.")
                        if method in ("invoice","card"):
                            # Collect the accounting address in Dox before either
                            # payment method. Stripe still collects its own payment
                            # details; the address used for ERP is the one confirmed here.
                            address=billing.short(data.get("address",""),"adresse",150,True)
                            postcode=billing.short(data.get("postcode",""),"postnummer",4,True)
                            city=billing.short(data.get("city",""),"by",100,True)
                            if data.get("country","DK")!="DK" or not re.fullmatch(r"[0-9]{4}",postcode):
                                raise ValueError("Angiv en dansk fakturaadresse og et dansk postnummer.")
                            if method=="invoice" and not re.fullmatch(r"[0-9]{8}",billing.short(data.get("cvr",""),"CVR",8,True)):
                                raise ValueError("Angiv dansk CVR ved fakturakøb.")
                            details=(address,postcode,city)
                    billing.request_order(db,user,data)
                    if details is not None:
                        order=payments.order_by_id(db,data["requestId"])
                        if not order or order["payment_method"]!=method:
                            raise ValueError("Bestillingen matcher ikke betalingsmetoden.")
                        saved=db.execute("SELECT * FROM billing_invoice_details WHERE order_id=?",(order["id"],)).fetchone()
                        if saved and tuple(saved[k] for k in ("address","postcode","city"))!=details:
                            raise ValueError("Bestillingen er allerede registreret med en anden fakturaadresse.")
                        if not saved:
                            db.execute("INSERT INTO billing_invoice_details VALUES (?,?,?,?) ON CONFLICT(order_id) DO NOTHING",
                                       (order["id"],*details))
                        if method=="invoice" and order["status"]=="pending":
                            uniconta_integration.queue(db,order["id"])
                            # The job is durable and claims are serialized. The
                            # foreground request attempts this order immediately;
                            # the background worker can safely claim it first.
                            db.commit()
                            uniconta_integration.process_one(database,order["id"])
                            db.lock_for_write()
                elif data.get("action") == "cancel":
                    billing.resolve_order(db,data,user)
                elif data.get("action") == "checkout":
                    if billing.commercial_enabled() and not uniconta_integration.ready():
                        raise ValueError("Kortbetaling er endnu ikke tilgængelig.")
                    result["checkoutUrl"] = payments.checkout_start(db,user,data.get("id"),self.server.origin)
                elif data.get("action") == "cancelSubscription":
                    result.update(payments.cancel_subscription(db,user))
                elif data.get("action") == "manageSubscription":
                    result.update(payments.manage_subscription(db,user,self.server.origin))
                else:
                    raise ValueError("Ukendt abonnementshandling.")
                result.update(self.billing_page(db,user))
            elif path == "/api/admin/billing":
                if user["role"] != "admin":
                    return self.json(403, {"error":"Kræver administratoradgang."})
                if data.get("action")=="invoice":
                    uniconta_integration.queue(db,data.get("id"))
                else:
                    billing.admin_action(db,data)
            elif path == "/api/team":
                manage_team(db,user["id"],data)
            elif path == "/api/draft":
                self.save_draft(db, user["id"], data)
            elif path == "/api/settings":
                self.save_user_defaults(db, user["id"], data)
            elif path == "/api/documents/copy":
                source_owner = data.get("sourceOwner",user["id"])
                if type(source_owner) is not int or (source_owner != user["id"] and
                        not team_access(db,source_owner,user["id"],data.get("id"))):
                    return self.json(403, {"error":"Du har ikke adgang til dokumentet."})
                snapshot = self.document_snapshot(db,source_owner,data.get("id"))
                if snapshot is None:
                    return self.json(404, {"error":"Dokumentet blev ikke fundet."})
                mode = db.execute("SELECT mode FROM documents WHERE user_id=? AND id=?",
                                  (source_owner,data["id"])).fetchone()["mode"]
                details = json.loads(snapshot)
                if source_owner != user["id"]:
                    defaults = self.read_draft(db,user["id"],USER_DEFAULT_SLOT)
                    for key in ("issuer","issuerName","issuerRole","issuerPlace","signature"):
                        details[key] = defaults.get(key,"")
                details.update(ridTransportId=secrets.token_hex(16),transportId=secrets.token_hex(16),iataTransportId=secrets.token_hex(16))
                copy_id = details["ridTransportId" if mode == "rid" else "transportId"]
                self.write_draft(db,user["id"],"copy:"+copy_id,{"roadDocument":export_json(details)})
                result.update(id=copy_id,mode=mode)
            elif path == "/api/documents":
                if data.get("copyId"):
                    if data.get("id") != data["copyId"]:
                        raise ValueError("Ugyldigt dokument.")
                    # A lost response can cause the same completed save to be retried.
                    if self.document_snapshot(db,owner,data["id"]) != data.get("snapshot"):
                        self.copy_slot(db,owner,data)
                    db.execute("DELETE FROM drafts WHERE user_id=? AND slot=?", (owner,"copy:"+data["id"]))
                if shared and data["id"] != history_id:
                    raise ValueError("Ugyldigt dokument.")
                already_saved = self.document_snapshot(db,owner,data.get("id")) is not None
                result["name"] = self.save_document(db, owner, data)
                billing.record_final(db,user,owner,data["id"],already_saved)
                result["billing"] = billing.current(db,user)
                if not shared and data.get("hideFromTeam") is True:
                    db.execute("INSERT INTO team_hidden_documents VALUES(?,?) ON CONFLICT DO NOTHING",(owner,data["id"]))
                result["revision"] = token_hash(data["snapshot"])
                result["id"] = data["id"]
                if shared:
                    db.execute("DELETE FROM drafts WHERE user_id=? AND slot=?",
                               (user["id"],f"team:{owner}:{history_id}"))
                if "generationId" in data:
                    self.record_generation(db, user["id"], data["generationId"])
            elif path == "/api/documents/generations":
                self.record_generation(db, user["id"], data.get("id"))
            elif path == "/api/documents/visibility":
                document_id = data.get("id")
                if not isinstance(document_id,str) or type(data.get("hidden")) is not bool:
                    raise ValueError("Ugyldig dokumentindstilling.")
                if not db.execute("SELECT 1 FROM documents WHERE user_id=? AND id=?", (owner,document_id)).fetchone():
                    return self.json(404, {"error":"Dokumentet blev ikke fundet."})
                if data["hidden"]:
                    db.execute("INSERT INTO team_hidden_documents VALUES(?,?) ON CONFLICT DO NOTHING",(owner,document_id))
                else:
                    db.execute("DELETE FROM team_hidden_documents WHERE user_id=? AND id=?",(owner,document_id))
            elif path == "/api/documents/delete":
                self.delete_document(db, user["id"], data.get("id"))
            elif path == "/api/product-files":
                tracking.upload(db,user["id"],TEAM_PRODUCT_SCOPE,data)
            elif path == "/api/documents/statistics":
                tracking.set_exclusion(db,user["id"],data)
            elif path == "/api/products":
                self.manage_product(db, user["id"], data)
            elif path == "/api/admin/police-products":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                self.manage_police_product(db, data)
            elif path == "/api/users":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                self.manage_user(db, user, data)
            else:
                return self.json(404, {"error": "Siden blev ikke fundet."})
            db.commit()
        self.json(200, result)

    def allow_registration_attempt(self, db, now):
        key = "register:" + self.client_address[0]
        db.execute("DELETE FROM attempts WHERE started<=?", (now-900,))
        row = db.execute(
            "INSERT INTO attempts (key,started,count) VALUES (?,?,1) "
            "ON CONFLICT(key) DO UPDATE SET count=attempts.count+1 RETURNING count", (key, now)
        ).fetchone()
        return row["count"] <= 120

    def request_registration_link(self, data):
        if set(data) != {"email", "profile"}:
            raise ValueError("Ugyldig anmodning om bekræftelsesmail.")
        profile = data.get("profile")
        email = registration_email(data.get("email"))
        domain = email.rpartition("@")[2]
        if profile == "standard":
            if not billing.commercial_enabled() and domain not in REGISTRATION_DOMAINS.values():
                raise ValueError("Brug den almindelige brugeroprettelse.")
        elif not isinstance(profile, str) or profile not in REGISTRATION_DOMAINS:
            raise ValueError("Ukendt brugerprofil.")
        elif domain != REGISTRATION_DOMAINS[profile]:
            raise ValueError(f"Brug din arbejdsmail på @{REGISTRATION_DOMAINS[profile]}.")
        now = int(time.time())
        token = secrets.token_urlsafe(32)
        digest = token_hash(token)
        with database() as db:
            db.lock_for_write()
            if not self.allow_registration_attempt(db, now):
                return self.json(429, {"error": "For mange oprettelser. Prøv igen om 15 minutter."})
            db.execute("DELETE FROM registration_links WHERE issued<=?", (now-REGISTRATION_TOKEN_SECONDS,))
            recent = db.execute("SELECT COUNT(*) AS n, MAX(issued) AS last FROM registration_links "
                                "WHERE email=?", (email,)).fetchone()
            if recent["n"] >= 5 or (recent["last"] and recent["last"] > now-60):
                return self.json(429, {"error": "Der er allerede sendt et link. Prøv igen senere."})
            if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                return self.json(409, {"error": "E-mailadressen er allerede i brug. Log ind med din eksisterende konto."})
            db.execute("INSERT INTO registration_links (token,email,profile,issued) VALUES (?,?,?,?)",
                       (digest, email, profile, now))
        try:
            send_registration_link(email, profile, f"{self.server.origin}/opret/bekraeft#{token}")
        except (RuntimeError, OSError):
            with database() as db:
                db.execute("DELETE FROM registration_links WHERE token=?", (digest,))
            return self.json(503, {"error": "Bekræftelsesmailen kunne ikke sendes. Prøv igen senere."})
        self.json(200, {"sent": True})

    def register(self, data):
        verified = "token" in data
        expected = {"name", "password", "token" if verified else "email"}
        if set(data) != expected or not all(isinstance(v, str) for v in data.values()):
            raise ValueError("Udfyld navn, e-mail og adgangskode.")
        profile = "standard"
        now = int(time.time())
        with database() as db:
            db.lock_for_write()
            if not self.allow_registration_attempt(db, now):
                return self.json(429, {"error": "For mange oprettelser. Prøv igen om 15 minutter."})
            if verified:
                link = db.execute("SELECT email,profile FROM registration_links WHERE token=? AND issued>?",
                                  (token_hash(data["token"]), now-REGISTRATION_TOKEN_SECONDS)).fetchone()
                if not link:
                    return self.json(400, {"error": "Linket er udløbet eller allerede brugt. Bestil et nyt link."})
                email, profile = link["email"], link["profile"]
            else:
                email = registration_email(data["email"])
                if billing.commercial_enabled() or email.rpartition("@")[2] in REGISTRATION_DOMAINS.values():
                    return self.json(400, {"error": "Bekræft din e-mail for at oprette en bruger."})
            if db.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                return self.json(409, {"error": "E-mailadressen er allerede i brug."})
            self.create_user(db, {**data, "email": email}, "admin" if profile == "admin" else "user",
                             profile == "politi")
            db.execute("DELETE FROM registration_links WHERE email=?", (email,))
            db.commit()
        self.json(201, {})

    def login(self, data):
        email = clean_email(data.get("email", ""))
        password = data.get("password", "")
        if not isinstance(password, str) or len(password) > 128:
            raise ValueError("Ugyldig e-mail eller adgangskode.")
        now = int(time.time())
        keys = [f"email:{email}", f"ip:{self.client_address[0]}"]
        with database() as db:
            db.lock_for_write()
            row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            for key, limit in zip(keys, (8, 120)):
                attempt = db.execute("SELECT count FROM attempts WHERE key=? AND started>?", (key, now-900)).fetchone()
                if attempt and attempt["count"] >= limit:
                    return self.json(429, {"error": "For mange loginforsøg. Prøv igen om 15 minutter."})
            correct = password_matches(password, row["password"] if row else self.server.dummy_password)
            if not correct or not row or not row["active"]:
                db.execute("DELETE FROM attempts WHERE started <= ?", (now-900,))
                for key in keys:
                    db.execute("INSERT INTO attempts VALUES (?,?,1) ON CONFLICT(key) "
                               "DO UPDATE SET count=attempts.count+1", (key, now))
                db.commit()
                return self.json(401, {"error": "Ugyldig e-mail eller adgangskode."})
            db.execute("DELETE FROM attempts WHERE key = ?", (keys[0],))
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), row["id"], now+SESSION_SECONDS))
            db.commit()
            return self.json(200, {}, cookie=self.session_cookie(token, SESSION_SECONDS))

    def document_pdf(self, db, user_id, document_id):
        row = db.execute("SELECT pdf FROM documents WHERE user_id=? AND id=?",
                         (user_id, document_id)).fetchone()
        if not row:
            return self.json(404, {"error": "Dokumentet blev ikke fundet."})
        return self.respond(200, bytes(row["pdf"]), "application/pdf", PDF_FILE_CSP)

    def document_history(self, db, user_id, query, admin=False, overview=False, team_view=False, viewer=None):
        raw_page = parse_qs(query).get("page", ["1"])[0]
        if not re.fullmatch(r"[1-9][0-9]{0,5}", raw_page):
            return self.json(400, {"error": "Ugyldigt sidenummer."})
        page_size = 10
        snapshot = "snapshot::json" if db.postgres else "snapshot"
        sources = "FROM documents d WHERE d.user_id=?"
        owner_fields = ""
        params = (user_id,)
        if overview:
            sources = ("FROM documents d JOIN (" + SHARED_DOCUMENT_OWNERS +
                       " UNION ALL SELECT id,'owner' FROM users WHERE id=?) owners ON owners.owner_id=d.user_id")
            owner_fields = "owners.owner_id, owners.access, "
            params = (user_id,user_id)
        hidden = "EXISTS (SELECT 1 FROM team_hidden_documents h WHERE h.user_id=d.user_id AND h.id=d.id)"
        if team_view:
            sources += " AND NOT " + hidden
        if overview:
            sources += " WHERE owners.access='owner' OR NOT " + hidden
            owner_fields += hidden + " AS hidden, "
        owner_fields += ("EXISTS (SELECT 1 FROM shipment_states opt WHERE opt.user_id=d.user_id "
                         "AND opt.id=d.id AND opt.state='excluded') AS stats_excluded, ")
        rows = db.execute(
            f"SELECT {owner_fields}d.id, d.name, d.mode, d.created, {snapshot} ->> 'sender' AS sender, "
            f"{snapshot} ->> 'recipient' AS recipient, {snapshot} ->> 'issuerName' AS issuer, "
            f"{snapshot} ->> 'rows' AS goods_rows, {snapshot} ->> 'reference' AS reference {sources} "
            "ORDER BY d.created DESC, d.id DESC, d.user_id DESC LIMIT ? OFFSET ?",
            (*params,page_size + 1,(int(raw_page) - 1) * page_size),
        ).fetchall()
        result = {"documents": [dict(row) for row in rows[:page_size]], "more": len(rows) > page_size}
        sheets = set() if admin else tracking.sds_products(db,viewer or user_id,TEAM_PRODUCT_SCOPE)
        for doc in result["documents"]:
            raw = doc.pop("goods_rows")
            rows = json.loads(raw) if isinstance(raw,str) and raw.startswith("[") else []
            doc["hasSds"] = bool(sheets.intersection(tracking.product_ids(rows)))
        if admin:
            usage = db.execute(
                "SELECT name, email, "
                "(SELECT COUNT(*) FROM document_generations WHERE user_id=u.id) AS generated, "
                "(SELECT COUNT(*) FROM documents WHERE user_id=u.id) AS saved "
                "FROM users u WHERE id=?", (user_id,)
            ).fetchone()
            if not usage:
                return self.json(404, {"error": "Brugeren blev ikke fundet."})
            result["usage"] = dict(usage)
        self.json(200, result)

    @staticmethod
    def record_generation(db, user_id, generation_id):
        if not isinstance(generation_id, str) or not DOCUMENT_ID.fullmatch(generation_id):
            raise ValueError("Ugyldigt ID for PDF-generering.")
        db.execute(
            "INSERT INTO document_generations (user_id,id) VALUES (?,?) "
            "ON CONFLICT (user_id,id) DO NOTHING", (user_id, generation_id)
        )

    @staticmethod
    def document_snapshot(db, user_id, document_id):
        if not isinstance(document_id, str) or not DOCUMENT_ID.fullmatch(document_id):
            return None
        row = db.execute("SELECT snapshot FROM documents WHERE user_id=? AND id=?",
                         (user_id, document_id)).fetchone()
        return row["snapshot"] if row else None

    @staticmethod
    def save_document(db, user_id, data):
        document_id, name, mode, snapshot, encoded = (
            data["id"], data["name"], data["mode"], data["snapshot"], data["pdf"],
        )
        if (not isinstance(document_id, str) or not DOCUMENT_ID.fullmatch(document_id)
                or mode not in DOCUMENT_MODES
                or (name is not None and (not isinstance(name, str) or not name.strip() or len(name) > 200))
                or not isinstance(snapshot, str) or len(snapshot.encode()) > MAX_BODY - 50_000
                or not isinstance(encoded, str) or len(encoded) > (MAX_PDF + 2) // 3 * 4):
            raise ValueError("Dokumentdata kunne ikke gemmes.")
        details = json.loads(snapshot)
        if not isinstance(details, dict):
            raise ValueError("Dokumentdata kunne ikke gemmes.")
        try:
            pdf = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("PDF-filen kunne ikke læses.") from None
        if not pdf.startswith(b"%PDF-") or len(pdf) > MAX_PDF:
            raise ValueError("PDF-filen kunne ikke gemmes.")
        if name is None:
            if any(not isinstance(details.get(key, ""), str) or details.get(key, "").strip()
                   for key in ("sender", "recipient")):
                raise ValueError("Automatisk nummerering kræver tom afsender og modtager.")
            # Keep the number tied to the document ID, including across saves and deletions.
            db.execute(
                "INSERT INTO numbered_documents (user_id,id,number) "
                "SELECT ?,?,COALESCE(MAX(number),0)+1 FROM numbered_documents WHERE user_id=? "
                "ON CONFLICT (user_id,id) DO NOTHING", (user_id, document_id, user_id),
            )
            number = db.execute("SELECT number FROM numbered_documents WHERE user_id=? AND id=?",
                                (user_id, document_id)).fetchone()["number"]
            name = f"Dokument #{number}.pdf"
        db.execute(
            "INSERT INTO documents (user_id,id,name,mode,created,snapshot,pdf) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT (user_id,id) DO UPDATE SET name=excluded.name, mode=excluded.mode, "
            "snapshot=excluded.snapshot, pdf=excluded.pdf",
            (user_id, document_id, name, mode, int(time.time()), snapshot, pdf),
        )

        if data.get("owner") is None:
            db.execute("DELETE FROM drafts WHERE user_id=? AND slot=?", (user_id, "history:" + document_id))
        return name

    @staticmethod
    def delete_document(db, user_id, document_id):
        if not isinstance(document_id, str) or not DOCUMENT_ID.fullmatch(document_id):
            raise ValueError("Ugyldigt transportdokument.")
        db.execute("DELETE FROM drafts WHERE user_id=? AND slot=?", (user_id, "history:" + document_id))
        db.execute("DELETE FROM documents WHERE user_id=? AND id=?", (user_id, document_id))

    @staticmethod
    def read_draft(db, user_id, slot):
        row = db.execute("SELECT data FROM drafts WHERE user_id=? AND slot=?", (user_id, slot)).fetchone()
        return json.loads(row["data"]) if row else {}

    @staticmethod
    def write_draft(db, user_id, slot, draft):
        encoded = export_json(draft)
        if len(encoded.encode()) > MAX_BODY - 50_000 or len(draft) > 800:
            raise ValueError("Kladden er for stor. Reducér størrelsen på billederne.")
        db.execute("INSERT INTO drafts VALUES (?,?,?) ON CONFLICT(user_id,slot) DO UPDATE SET data=excluded.data",
                   (user_id, slot, encoded))

    def save_user_defaults(self, db, user_id, data):
        defaults = {}
        for key in USER_DEFAULT_FIELDS:
            value = data.get(key, "")
            if not isinstance(value, str) or len(value) > 150:
                raise ValueError("Tekstfelter må højst have 150 tegn.")
            if value.strip():
                defaults[key] = value.strip()
        for key in ("logo", "signature"):
            value = data.get(key, "")
            if value == "":
                continue
            match = DOCUMENT_IMAGE.fullmatch(value) if isinstance(value, str) and len(value) < 1_000_000 else None
            try:
                raw = base64.b64decode(match[2], validate=True) if match else b""
            except binascii.Error:
                raw = b""
            if not raw or len(raw) > 700_000:
                raise ValueError("Vælg en PNG-, JPG- eller WebP-fil på højst 700 kB.")
            kind = match[1]
            valid = {"png": raw.startswith(b"\x89PNG\r\n\x1a\n"), "jpeg": raw.startswith(b"\xff\xd8\xff"),
                     "webp": raw[:4] == b"RIFF" and raw[8:12] == b"WEBP"}
            if not valid[kind]:
                raise ValueError("Billedets indhold svarer ikke til filtypen.")
            defaults[key] = value
        self.write_draft(db, user_id, USER_DEFAULT_SLOT, defaults)

    def copy_slot(self, db, user_id, data):
        copy_id = data["copyId"]
        if not isinstance(copy_id,str) or not DOCUMENT_ID.fullmatch(copy_id) or data.get("historyId") or data.get("owner"):
            raise ValueError("Ugyldig dokumentkladde.")
        slot = "copy:" + copy_id
        if not db.execute("SELECT 1 FROM drafts WHERE user_id=? AND slot=?", (user_id,slot)).fetchone():
            raise ValueError("Kladden blev ikke fundet. Åbn dokumentet fra oversigten.")
        return slot

    def save_draft(self, db, user_id, data):
        slot, changes = DOCUMENT_SLOTS.get(data["slot"]), data["changes"]
        history_id = data.get("historyId")
        if history_id:
            if slot != ADR_DRAFT_SLOT:
                raise ValueError("Dokumentet blev ikke fundet.")
            slot = f"team:{data['owner']}:{history_id}" if data.get("owner") else "history:" + history_id
        if data.get("copyId"):
            slot = self.copy_slot(db,user_id,data)
        if slot is None or not isinstance(changes, list) or len(changes) > 800:
            raise ValueError("Ugyldig kladde.")
        draft = self.read_draft(db, user_id, slot)
        addresses = self.read_draft(db, user_id, "addresses")
        previous_addresses = dict(addresses)
        for change in changes:
            if change == ["clear"]:
                draft.clear()
                continue
            if (not isinstance(change, list) or len(change) != 2 or not isinstance(change[0], str)
                    or not re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", change[0])
                    or (change[1] is not None and not isinstance(change[1], str))):
                raise ValueError("Ugyldigt kladdefelt.")
            key, value = change
            target = addresses if key in ADDRESS_KEYS else draft
            if key in ADDRESS_KEYS and value is not None:
                listing = json.loads(value)
                if (not isinstance(listing, list) or len(listing) > 150
                        or any(not isinstance(item, str) or len(item) > 800 for item in listing)):
                    raise ValueError("En adresse må højst have 800 tegn, og hver liste kan rumme 150 adresser.")
            if value is None:
                target.pop(key, None)
            else:
                target[key] = value
        if history_id and data.get("revision"):
            draft["_baseRevision"] = data["revision"]
        self.write_draft(db, user_id, slot, draft)
        if addresses != previous_addresses:
            self.write_draft(db, user_id, "addresses", addresses)

    @staticmethod
    def manage_product(db, user_id, data):
        action = data.get("action")
        product_id = data.get("id")
        if action in ("update", "delete"):
            if not isinstance(product_id, str) or not DOCUMENT_ID.fullmatch(product_id):
                raise ValueError("Vælg et gyldigt produkt.")
            current = db.execute(f"SELECT user_id,name_key,classification,settings FROM user_products WHERE user_id IN {TEAM_PRODUCT_SCOPE} AND id=?",
                                 (user_id,user_id,product_id)).fetchone()
            if not current:
                raise ValueError("Produktet blev ikke fundet.")
            user_id = current["user_id"]
            if action == "delete":
                db.execute("DELETE FROM user_products WHERE user_id=? AND id=?", (user_id, product_id))
                return
        elif action == "create":
            product_id = None
        else:
            raise ValueError("Ukendt produkthandling.")

        name, classification, packaging = product_fields(data)
        name_key = name.casefold()
        existing = db.execute(f"SELECT id FROM user_products WHERE user_id IN {TEAM_PRODUCT_SCOPE} AND name_key=? AND id<>?",
                              (user_id,user_id,name_key,product_id or "")).fetchone()
        if existing and (not product_id or current["name_key"] != name_key):
            raise ValueError("Der findes allerede et produkt med det navn.")
        settings = product_settings(data, classification)
        settings.update(tracking.details(data))
        if action == "update" and current["classification"] == classification and "nameIndex" not in settings:
            index = json.loads(current["settings"]).get("nameIndex")
            if index is not None:
                settings["nameIndex"] = index
        values = (name, name_key, classification, packaging, export_json(settings))
        if action == "create":
            db.execute("INSERT INTO user_products (user_id,id,name,name_key,classification,packaging,settings) "
                       "VALUES (?,?,?,?,?,?,?)", (user_id, secrets.token_hex(16), *values))
        else:
            db.execute("UPDATE user_products SET name=?,name_key=?,classification=?,packaging=?,settings=? "
                       "WHERE user_id=? AND id=?", (*values, user_id, product_id))

    @staticmethod
    def manage_police_product(db, data):
        products = police_products(db)
        action, product_id = data.get("action"), data.get("id")
        if action in ("update", "delete"):
            index = next((i for i, product in enumerate(products) if product["id"] == product_id), None)
            if index is None:
                raise ValueError("Produktet blev ikke fundet.")
        elif action == "create":
            if len(products) >= 250:
                raise ValueError("Politiets produktliste kan indeholde højst 250 produkter.")
            index = len(products)
            product_id = "police-" + secrets.token_hex(16)
        else:
            raise ValueError("Ukendt produkthandling.")

        if action == "delete":
            products.pop(index)
        else:
            name, classification, packaging = product_fields(data)
            if any(product["id"] != product_id and product["name"].casefold() == name.casefold()
                   for product in products):
                raise ValueError("Der findes allerede et produkt med det navn på Politiets produktliste.")
            settings = product_settings(data, classification)
            previous = products[index] if action == "update" else {}
            # Keep the existing transport defaults specific to the selected classification.
            if previous.get("classification") != classification:
                previous = {}
            updated = {**previous, **settings, "id": product_id, "police": True, "name": name,
                       "classification": classification, "packaging": packaging}
            if action == "create":
                products.append(updated)
            else:
                products[index] = updated
        db.execute(
            "INSERT INTO police_product_list (id,products) VALUES (1,?) "
            "ON CONFLICT(id) DO UPDATE SET products=excluded.products",
            (export_json(products),),
        )

    @staticmethod
    def set_police_profile(db, user_id, enabled):
        if type(enabled) is not bool:
            raise ValueError("Vælg en gyldig Politi-profil.")
        if enabled:
            if not police_products(db):
                raise ValueError("Politiets produktliste er ikke konfigureret.")
            db.execute("INSERT INTO police_users (user_id) VALUES (?) ON CONFLICT(user_id) DO NOTHING", (user_id,))
        else:
            db.execute("DELETE FROM police_users WHERE user_id=?", (user_id,))

    @staticmethod
    def create_user(db, data, role, police, pilot=False):
        created = db.execute(
            "INSERT INTO users (email,name,password,role) VALUES (?,?,?,?) "
            "ON CONFLICT(email) DO NOTHING RETURNING id",
            (clean_email(data["email"]), clean_name(data["name"]),
             encode_password(validate_password(data.get("password"))), role),
        ).fetchone()
        if created is None:
            raise ValueError("E-mailadressen er allerede i brug.")
        Handler.set_police_profile(db, created["id"], police)
        billing.set_pilot(db, created["id"], pilot)
        if role == "admin":
            sync_cantell_administrators(db)

    @staticmethod
    def manage_user(db, actor, data):
        action = data.get("action")
        if action == "create":
            role = data.get("role")
            if role not in {"admin", "user"}:
                raise ValueError("Vælg en gyldig rolle.")
            Handler.create_user(db, data, role, data.get("police", False), data.get("pilot", False))
            return
        target_id = data.get("id")
        if type(target_id) is not int:
            raise ValueError("Vælg en gyldig bruger.")
        target = db.execute("SELECT * FROM users WHERE id=?", (target_id,)).fetchone()
        if not target:
            raise ValueError("Brugeren blev ikke fundet.")
        if action == "delete":
            if target_id == actor["id"]:
                raise ValueError("Du kan ikke slette din egen administratorkonto.")
            delete_user(db,target,data)
            return
        if action == "pilot":
            billing.set_pilot(db, target_id, data.get("pilot"))
            return
        if action == "police":
            Handler.set_police_profile(db, target_id, data.get("police"))
            return
        if action == "role":
            if target_id == actor["id"]:
                raise ValueError("En anden administrator skal ændre din rolle.")
            role = data.get("role")
            if role not in ("admin", "user"):
                raise ValueError("Vælg en gyldig rolle.")
            db.execute("UPDATE users SET role=? WHERE id=?", (role, target_id))
            if role == "admin":
                sync_cantell_administrators(db)
            return
        if target_id == actor["id"]:
            raise ValueError("Brug Min konto til at ændre din egen adgangskode.")
        if action == "active" and type(data.get("active")) is bool:
            db.execute("UPDATE users SET active=? WHERE id=?", (int(data["active"]), target_id))
            if data["active"] and target["role"] == "admin":
                sync_cantell_administrators(db)
        elif action == "reset":
            db.execute("UPDATE users SET password=? WHERE id=?",
                       (encode_password(validate_password(data.get("password"))), target_id))
        else:
            raise ValueError("Ukendt handling.")
        db.execute("DELETE FROM sessions WHERE user_id=?", (target_id,))

def main():
    parser = argparse.ArgumentParser(description="Cantell Dox")
    parser.add_argument("--init-admin", metavar="EMAIL")
    parser.add_argument("--name", default="Administrator")
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--origin", help="Ekstern HTTPS-adresse eller lokal HTTP-adresse")
    args = parser.parse_args()
    configured_police_products()
    iata_catalogs()
    init_db()
    if args.init_admin:
        try:
            email = clean_email(args.init_admin)
            password = validate_password(getpass.getpass(f"Adgangskode (mindst {MIN_PASSWORD_LENGTH} tegn): "))
            if getpass.getpass("Gentag adgangskoden: ") != password:
                raise ValueError("Adgangskoderne er forskellige.")
            with database() as db:
                db.lock_for_write()
                if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                    raise ValueError("Første administrator er allerede oprettet.")
                db.execute("INSERT INTO users (email,name,password,role) VALUES (?,?,?,'admin')",
                           (email, clean_name(args.name), encode_password(password)))
                sync_cantell_administrators(db)
        except ValueError as error:
            parser.error(str(error))
        print("Administratorkonto oprettet.")
        return
    origin = args.origin or f"http://{'[::1]' if args.bind == '::1' else args.bind}:{args.port}"
    if args.origin and not re.fullmatch(
        r"(?:https://[A-Za-z0-9.-]+|http://(?:localhost|127\.0\.0\.1))(?::\d+)?", origin
    ):
        parser.error("--origin skal være en HTTPS-adresse eller en lokal HTTP-adresse uden sti")
    if not args.origin and args.bind != "127.0.0.1":
        parser.error("Adgang uden HTTPS kan kun startes lokalt på 127.0.0.1")
    with ThreadingHTTPServer((args.bind, args.port), Handler) as server:
        server.origin = origin
        server.dummy_password = encode_password(secrets.token_hex(24))
        print(f"Cantell Dox · {origin}", flush=True)
        if uniconta_integration.ready() or server_render.enabled():
            import threading
            def sales_order_worker():
                while True:
                    try:
                        with database() as db:
                            db.lock_for_write()
                            db.execute("DELETE FROM billing_pdf_previews WHERE created<?",(int(time.time())-900,))
                        while uniconta_integration.process_one(database):
                            pass
                    except Exception:
                        pass
                    time.sleep(60)
            threading.Thread(target=sales_order_worker,daemon=True,name="billing-sales-orders").start()
        server.serve_forever()

if __name__ == "__main__":
    main()
