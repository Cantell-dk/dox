"""Cantell Dox, a self-hosted application."""
import argparse
from contextlib import contextmanager
import getpass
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
from urllib.parse import urlsplit, parse_qs

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("CANTELL_DATA_DIR", ROOT / "data")).resolve()
SESSION_SECONDS = 8 * 60 * 60
MAX_BODY = 5_000_000
EMAIL = re.compile(r"[^\s@]{1,100}@[^\s@]{1,150}\.[^\s@]{1,30}\Z")
SLOTS = {"2025", "2027", "multimodal"}
ASSETS = {"app.css", "app.js", "road.css", "road.js", "legacy.css", "legacy.js",
          "html2pdf.js", "pdf-render.js", "purify.js", "logo.png",
          "login-truck.webp"}
ADDRESS_KEYS = {"afsenderAddresses", "modtagerAddresses"}
APP_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; "
           "img-src 'self'; frame-src 'self' blob:; connect-src 'self'; "
           "form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
EDITOR_CSP = ("sandbox allow-scripts allow-downloads allow-modals; default-src 'none'; "
              "script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
              "img-src 'self' data: blob:; font-src 'self'; frame-src about: blob:; "
              "form-action 'none'; base-uri 'none'; frame-ancestors 'self'")
PDF_CSP = ("default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
           "img-src data: blob:; frame-src about: 'self'; form-action 'none'; base-uri 'none'; "
           "frame-ancestors 'self'")

def connect():
    db = sqlite3.connect(DATA / "cantell.sqlite3", timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db

@contextmanager
def database():
    db = connect()
    try:
        with db:
            yield db
    finally:
        db.close()

def init_db():
    os.umask(0o077)
    DATA.mkdir(mode=0o700, parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
            password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            expires INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS drafts (
            user_id INTEGER NOT NULL REFERENCES users(id), slot TEXT NOT NULL,
            data TEXT NOT NULL, PRIMARY KEY(user_id, slot)
        );
        CREATE TABLE IF NOT EXISTS attempts (
            key TEXT PRIMARY KEY, started INTEGER NOT NULL, count INTEGER NOT NULL
        );
        """)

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
    if not isinstance(value, str) or not 12 <= len(value) <= 128:
        raise ValueError("Adgangskoden skal have 12–128 tegn.")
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

def export_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

class Handler(BaseHTTPRequestHandler):
    server_version = "CantellDox"
    sys_version = ""

    def respond(self, status, content=b"", content_type="application/json; charset=utf-8",
                csp=APP_CSP, cookie=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", csp)
        if self.server.origin.startswith("https:"):
            self.send_header("Strict-Transport-Security", "max-age=31536000")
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
            "SELECT u.id, u.email, u.name, u.role FROM users u JOIN sessions s "
            "ON s.user_id = u.id WHERE s.token = ? AND s.expires > ? AND u.active = 1",
            (token_hash(token), int(time.time())),
        ).fetchone()

    def do_GET(self):
        parsed = urlsplit(self.path)
        path = parsed.path
        if path in {"/", "/dokument", "/stoffer", "/administration"}:
            return self.file(ROOT / "public/index.html")
        if path.startswith("/assets/") and path.removeprefix("/assets/") in ASSETS:
            asset = ROOT / "public" / path.removeprefix("/assets/")
            if asset.is_file():
                return self.file(asset)
        with database() as db:
            user = self.user(db)
            if path == "/api/session":
                return self.json(200, {"user": dict(user) if user else None})
            if not user:
                return self.json(401, {"error": "Du skal være logget ind."})
            if path == "/pdf-render":
                return self.file(ROOT / "public/pdf-render.html", PDF_CSP)
            if path == "/api/users":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                rows = db.execute("SELECT id, email, name, role, active FROM users ORDER BY name, email")
                return self.json(200, {"users": [dict(row) for row in rows]})
            if path in {"/editor", "/api/catalog"}:
                slot = parse_qs(parsed.query).get("version", ["2027"])[0]
                if slot not in SLOTS:
                    return self.json(400, {"error": "Ukendt udgave."})
                if path == "/editor":
                    draft = self.read_draft(db, user["id"], slot)
                    draft.update(self.read_draft(db, user["id"], "addresses"))
                    html = (ROOT / "public" / ("editor.html" if slot == "multimodal" else "road.html")).read_text(encoding="utf-8")
                    if slot != "multimodal":
                        catalog = (ROOT / f"catalog-{slot}.json").read_text(encoding="utf-8")
                        html = html.replace("__CANTELL_CATALOG__", catalog.replace("<", "\\u003c"))
                    html = html.replace("__CANTELL_BOOTSTRAP__",
                                        export_json({"slot": slot, "draft": draft}).replace("<", "\\u003c"), 1)
                    return self.respond(200, html.encode(), "text/html; charset=utf-8", EDITOR_CSP)
                if slot != "multimodal":
                    return self.file(ROOT / f"catalog-{slot}.json")
        self.json(404, {"error": "Siden blev ikke fundet."})

    def do_POST(self):
        if self.headers.get("Origin") != self.server.origin:
            return self.json(403, {"error": "Ugyldig oprindelse."})
        if self.headers.get_content_type() != "application/json":
            return self.json(415, {"error": "Forventede JSON."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= MAX_BODY:
            return self.json(413, {"error": "Filen eller forespørgslen er for stor."})
        try:
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError("Ugyldige data.")
            self.post(urlsplit(self.path).path, data)
        except (ValueError, KeyError, TypeError) as error:
            self.json(400, {"error": str(error) if isinstance(error, ValueError)
                            and not isinstance(error, json.JSONDecodeError) else "Ugyldige data."})

    def post(self, path, data):
        if path == "/api/login":
            return self.login(data)
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            user = self.user(db)
            if not user:
                return self.json(401, {"error": "Din session er udløbet. Log ind igen."})
            if path == "/api/logout":
                db.execute("DELETE FROM sessions WHERE token = ?", (token_hash(self.session_token()),))
                db.commit()
                return self.json(200, {}, cookie=self.session_cookie())
            if path == "/api/password":
                previous = data.get("previous")
                replacement = validate_password(data.get("password"))
                encoded = db.execute("SELECT password FROM users WHERE id=?", (user["id"],)).fetchone()[0]
                if not isinstance(previous, str) or len(previous) > 128 or not password_matches(previous, encoded):
                    raise ValueError("Den nuværende adgangskode er forkert.")
                db.execute("UPDATE users SET password=? WHERE id=?", (encode_password(replacement), user["id"]))
                db.execute("DELETE FROM sessions WHERE user_id=? AND token<>?",
                           (user["id"], token_hash(self.session_token())))
            elif path == "/api/draft":
                self.save_draft(db, user["id"], data)
            elif path == "/api/users":
                if user["role"] != "admin":
                    return self.json(403, {"error": "Kræver administratoradgang."})
                self.manage_user(db, user, data)
            else:
                return self.json(404, {"error": "Siden blev ikke fundet."})
            db.commit()
        self.json(200, {})

    def login(self, data):
        email = clean_email(data.get("email", ""))
        password = data.get("password", "")
        if not isinstance(password, str) or len(password) > 128:
            raise ValueError("Ugyldig e-mail eller adgangskode.")
        now = int(time.time())
        keys = [f"email:{email}", f"ip:{self.client_address[0]}"]
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
            for key, limit in zip(keys, (8, 120)):
                attempt = db.execute("SELECT count FROM attempts WHERE key=? AND started>?", (key, now-900)).fetchone()
                if attempt and attempt[0] >= limit:
                    return self.json(429, {"error": "For mange loginforsøg. Prøv igen om 15 minutter."})
            correct = password_matches(password, row["password"] if row else self.server.dummy_password)
            if not correct or not row or not row["active"]:
                db.execute("DELETE FROM attempts WHERE started <= ?", (now-900,))
                for key in keys:
                    db.execute("INSERT INTO attempts VALUES (?,?,1) ON CONFLICT(key) "
                               "DO UPDATE SET count=count+1", (key, now))
                db.commit()
                return self.json(401, {"error": "Ugyldig e-mail eller adgangskode."})
            db.execute("DELETE FROM attempts WHERE key = ?", (keys[0],))
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            token = secrets.token_urlsafe(32)
            db.execute("INSERT INTO sessions VALUES (?,?,?)", (token_hash(token), row["id"], now+SESSION_SECONDS))
            db.commit()
            return self.json(200, {}, cookie=self.session_cookie(token, SESSION_SECONDS))

    @staticmethod
    def read_draft(db, user_id, slot):
        row = db.execute("SELECT data FROM drafts WHERE user_id=? AND slot=?", (user_id, slot)).fetchone()
        return json.loads(row[0]) if row else {}

    @staticmethod
    def write_draft(db, user_id, slot, draft):
        encoded = export_json(draft)
        if len(encoded.encode()) > MAX_BODY - 50_000 or len(draft) > 800:
            raise ValueError("Kladden er for stor. Reducér størrelsen på billederne.")
        db.execute("INSERT INTO drafts VALUES (?,?,?) ON CONFLICT(user_id,slot) DO UPDATE SET data=excluded.data",
                   (user_id, slot, encoded))

    def save_draft(self, db, user_id, data):
        slot, changes = data["slot"], data["changes"]
        if slot not in SLOTS or not isinstance(changes, list) or len(changes) > 800:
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
        self.write_draft(db, user_id, slot, draft)
        if addresses != previous_addresses:
            self.write_draft(db, user_id, "addresses", addresses)

    @staticmethod
    def manage_user(db, actor, data):
        action = data.get("action")
        if action == "create":
            role = data.get("role")
            if role not in {"admin", "user"}:
                raise ValueError("Vælg en gyldig rolle.")
            try:
                db.execute("INSERT INTO users (email,name,password,role) VALUES (?,?,?,?)", (
                    clean_email(data["email"]), clean_name(data["name"]),
                    encode_password(validate_password(data.get("password"))), role))
            except sqlite3.IntegrityError:
                raise ValueError("E-mailadressen er allerede i brug.") from None
            return
        target_id = data.get("id")
        if type(target_id) is not int:
            raise ValueError("Vælg en gyldig bruger.")
        target = db.execute("SELECT * FROM users WHERE id=?", (target_id,)).fetchone()
        if not target:
            raise ValueError("Brugeren blev ikke fundet.")
        if target_id == actor["id"]:
            raise ValueError("Brug Min konto til at ændre din egen adgangskode.")
        if action == "active" and type(data.get("active")) is bool:
            db.execute("UPDATE users SET active=? WHERE id=?", (int(data["active"]), target_id))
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
    init_db()
    if args.init_admin:
        try:
            email = clean_email(args.init_admin)
            password = validate_password(getpass.getpass("Adgangskode (mindst 12 tegn): "))
            if getpass.getpass("Gentag adgangskoden: ") != password:
                raise ValueError("Adgangskoderne er forskellige.")
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
                    raise ValueError("Første administrator er allerede oprettet.")
                db.execute("INSERT INTO users (email,name,password,role) VALUES (?,?,?,'admin')",
                           (email, clean_name(args.name), encode_password(password)))
        except (ValueError, sqlite3.IntegrityError) as error:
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
        server.serve_forever()

if __name__ == "__main__":
    main()
