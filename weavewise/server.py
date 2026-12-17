"""Weavewise local server: JSON API + modern web UI, stdlib only (Windows-friendly).

Run:  python -m weavewise.server            (default http://127.0.0.1:8765)
      python -m weavewise.desktop           (native Windows Tkinter shell)

Confidentiality firewall (enforced here, server-side, not just hidden in UI):
  * POS bills, retail prices, margins and retailer revenue live only in the
    Confidential Vault DB. Those endpoints require a *retailer* session and
    always scope to the caller's own organisation.
  * Manufacturer sessions receive 403 from every POS/pricing endpoint and
    can only ever see *aggregated* demand (see analytics.py, which never
    opens the Vault at all) plus retailer *identity* where consented.
  * Finance/payroll endpoints scope to the caller's own org (admins only);
    asking for another org's books is 403 (Platform Steward oversight aside).
"""

from __future__ import annotations

import base64
import csv
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import shutil
import socket
import sqlite3
import sys
import tempfile
import threading
import time
import urllib.parse
import zipfile
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import analytics, db, services
from .security import (
    PRIVILEGE_CATALOGUE, ROLE_LABELS, hash_password, new_session, parse_overrides,
    password_problem, permissions_for, valid_email, verify_password,
)

VERSION = "1.8.0"

# Per-launch app token: when set (native shell / desktop host sets it), every
# request must present it - so the UI can only be opened from an app window
# (Host shell on this PC; native client apps on LAN PCs, which fetch the
# token via the discovery beacon), never from a web browser. Unset (e.g. dev
# server) = gate disabled.
APP_TOKEN = os.environ.get("WEAVEWISE_APP_TOKEN", "")

# Set while a backup restore swaps the database files: API requests then get
# 503 (health + the restore call itself exempt) so nothing reads a half-swapped DB.
_RESTORE_GATE = threading.Event()

# Backup container ("can only be read/restored by the Weavewise app"):
# magic + JSON header (salt/nonce/HMAC) + HMAC-CTR-encrypted ZIP payload
# (both databases, uploads tree, manifest with SHA-256 checksums).
_BACKUP_MAGIC = b"WWBAK1"
_BACKUP_PASSPHRASE = "Weavewise-App-Backup-v1|textile-intelligence-erp|do-not-share"
_OWN_IP_CACHE = {"at": 0.0, "ips": set()}


def _own_ip_set():
    now = time.time()
    if now - _OWN_IP_CACHE["at"] > 10:
        try:
            _OWN_IP_CACHE["ips"] = set(lan_ipv4_addresses()) | {"127.0.0.1", "::1"}
        except Exception:
            _OWN_IP_CACHE["ips"] = {"127.0.0.1", "::1"}
        _OWN_IP_CACHE["at"] = now
    return _OWN_IP_CACHE["ips"]

_LOGIN_FAILS = {}  # (email, ip) -> [timestamps] for sign-in throttling

BASE_DIR = db.BASE_DIR


def _resolve_web_dir() -> str:
    """Static-asset folder. In a frozen PyInstaller build the bundled ``web``
    tree lives under ``sys._MEIPASS`` (one-file temp dir, or ``_internal`` in
    one-dir); prefer it, falling back to a ``web`` folder beside the exe."""
    if getattr(sys, "frozen", False):
        bundled = os.path.join(getattr(sys, "_MEIPASS", ""), "web")
        if os.path.isdir(bundled):
            return bundled
        beside_exe = os.path.join(os.path.dirname(os.path.abspath(sys.executable)), "web")
        if os.path.isdir(beside_exe):
            return beside_exe
        return bundled
    return os.path.join(BASE_DIR, "web")


WEB_DIR = _resolve_web_dir()
GST_RATE = 0.05
COOKIE = "weavewise_session"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def rows_to_dicts(rows):
    return [dict(r) for r in rows]


def _override_of(user_row):
    try:
        return user_row["permissions_override"]
    except Exception:
        return ""


def user_payload(core, user_row):
    org = core.execute("SELECT * FROM orgs WHERE id=?", (user_row["org_id"],)).fetchone()
    override_raw = _override_of(user_row)
    # Effective demo flag (single source of truth, mirrors _actor_is_demo):
    # seeded steward email, per-user flag, or a demo organisation.
    _demo_flag = (
        (user_row["email"] or "").lower() == "steward@weavewise.example"
        or ("is_demo_account" in user_row.keys() and bool(user_row["is_demo_account"]))
        or bool(org and "is_demo" in org.keys() and org["is_demo"])
    )
    payload = {
        "id": user_row["id"], "org_id": user_row["org_id"],
        "email": user_row["email"], "full_name": user_row["full_name"],
        "role": user_row["role"],
        "org_name": org["name"] if org else "", "org_type": org["type"] if org else "",
        "org_city": org["city"] if org else "", "org_state": org["state"] if org else "",
        "permissions": permissions_for(user_row["role"], override_raw),
        "permission_overrides": parse_overrides(override_raw),
        "is_demo_account": _demo_flag,
        "avatar_path": user_row["avatar_path"] if "avatar_path" in user_row.keys() else "",
        "org_is_demo": bool(org["is_demo"]) if org and "is_demo" in org.keys() else False,
        "logo_path": org["logo_path"] if org and "logo_path" in org.keys() else "",
    }
    payload["permissions"]["role_label"] = ROLE_LABELS.get(user_row["role"], user_row["role"])
    return payload


def audit(core, user, action, entity="", entity_id=None, detail=""):
    core.execute(
        "INSERT INTO audit_log(ts,user_id,org_id,action,entity,entity_id,detail) "
        "VALUES (?,?,?,?,?,?,?)",
        (db.now_iso(), user["id"] if user else None, user["org_id"] if user else None,
         action, entity, entity_id, (detail or "")[:500]),
    )


def get_session_user(core, headers):
    token = headers.get("X-Session-Token") or ""
    if not token:
        cookie = headers.get("Cookie") or ""
        for part in cookie.split(";"):
            part = part.strip()
            if part.startswith(COOKIE + "="):
                token = part[len(COOKIE) + 1:]
    if not token:
        return None
    row = core.execute(
        "SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
        "WHERE s.token=? AND s.expires_at>=? AND u.is_active=1",
        (token, db.now_iso()),
    ).fetchone()
    return row


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def integer(v, default=0):
    return int(num(v, default))


CURRENCY_SYMBOLS = {"INR": "₹", "USD": "$", "EUR": "€", "GBP": "£", "AED": "AED ", "SAR": "SAR ", "QAR": "QR ", "KWD": "KD ", "SGD": "S$", "AUD": "A$", "CAD": "C$", "JPY": "¥", "CNY": "¥", "CHF": "CHF ", "MYR": "RM", "THB": "฿", "KRW": "₩"}
SETTINGS_DEFAULTS = {"currency": "INR", "currency_symbol": "₹", "gst_rate": "5",
                     "invoice_prefix": "BILL", "default_payment_mode": "UPI", "currency_decimals": "2",
                     "invoice_format": "a4", "invoice_printer": "", "barcode_printer": "",
                     "barcode_print_size": "58x40", "barcode_print_type": "single"}


def get_org_settings(core, org_id):
    out = dict(SETTINGS_DEFAULTS)
    try:
        for r in core.execute("SELECT key, value FROM org_settings WHERE org_id=?", (org_id,)).fetchall():
            out[r["key"]] = r["value"]
    except Exception:
        pass
    return out


def default_warehouse_id(core, org_id):
    row = core.execute(
        "SELECT id FROM warehouses WHERE org_id=? AND active=1 ORDER BY is_default DESC, id LIMIT 1",
        (org_id,)).fetchone()
    return row["id"] if row else None


def wh_adjust(core, org_id, item_type, item_id, delta, warehouse_id=None, location_id=None):
    """Adjust per-warehouse stock tracking (no-op until a warehouse exists for the org)."""
    wid = warehouse_id or default_warehouse_id(core, org_id)
    if not wid:
        return
    core.execute(
        "INSERT INTO warehouse_stock(org_id,warehouse_id,location_id,item_type,item_id,qty) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(org_id,warehouse_id,location_id,item_type,item_id) DO UPDATE SET qty=qty+excluded.qty",
        (org_id, wid, location_id, item_type, item_id, float(delta)))


PAYMENT_MODES = {"Cash", "Bank Transfer", "UPI", "Card", "Cheque", "Credit"}


def normalize_payment_mode(value, default="Bank Transfer"):
    s = (value or "").strip()
    if not s:
        return default
    if s == "Bank":
        return "Bank Transfer"
    if s not in PAYMENT_MODES:
        raise ApiError(400, f"Invalid payment mode '{s}'. Use one of: {', '.join(sorted(PAYMENT_MODES))}.")
    return s


def parse_payment_date(value):
    s = (value or "").strip()
    if not s:
        return db.today_iso()
    try:
        return date.fromisoformat(s).isoformat()
    except Exception:
        raise ApiError(400, "payment_date must be YYYY-MM-DD.")


def create_batch(core, org_id, item_type, item_id, qty, source_ref="", production_order_id=None, user_id=None):
    """Auto-numbered QC batch for a finished production run or a raw-material receipt."""
    prefix = "B" if item_type == "finished" else "RB"
    n = core.execute("SELECT COUNT(*) c FROM batches WHERE org_id=? AND item_type=?",
                     (org_id, item_type)).fetchone()["c"] + 1
    batch_no = f"{prefix}-{date.today().strftime('%Y%m')}-{1000 + n}"
    while core.execute("SELECT 1 FROM batches WHERE org_id=? AND batch_no=?", (org_id, batch_no)).fetchone():
        n += 1
        batch_no = f"{prefix}-{date.today().strftime('%Y%m')}-{1000 + n}"
    cur = core.execute(
        "INSERT INTO batches(org_id,batch_no,item_type,item_id,qty,qc_status,production_order_id,source_ref,"
        "produced_date,created_by,created_at) VALUES (?,?,?,?,?, 'pending',?,?,?, ?,?)",
        (org_id, batch_no, item_type, item_id, float(qty), production_order_id,
         source_ref, db.today_iso(), user_id, db.now_iso()))
    return cur.lastrowid, batch_no


def set_org_setting(core, org_id, key, value):
    core.execute(
        "INSERT INTO org_settings(org_id, key, value) VALUES (?,?,?) "
        "ON CONFLICT(org_id, key) DO UPDATE SET value=excluded.value",
        (org_id, key, str(value)))


class ApiError(Exception):
    def __init__(self, status, message):
        self.status, self.message = status, message


# --------------------------------------------------------------------------- #
# request handler
# --------------------------------------------------------------------------- #
class Handler(BaseHTTPRequestHandler):
    server_version = "Weavewise/1.0"
    protocol_version = "HTTP/1.1"

    # -- plumbing --------------------------------------------------------------
    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, status, body, content_type="application/json", extra=None):
        data = body if isinstance(body, bytes) else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status, payload, extra=None):
        self._send(status, json.dumps(payload), extra=extra)

    def _body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode() or "{}")
        except Exception:
            raise ApiError(400, "Invalid JSON body.")

    def _user(self, core):
        return get_session_user(core, self.headers)

    def _require(self, user, perm=None, roles=None):
        if user is None:
            raise ApiError(401, "Please log in first.")
        perms = permissions_for(user["role"], _override_of(user))
        if perm and not perms.get(perm):
            raise ApiError(403, f"Your role ({perms['role_label']}) cannot do this.")
        if roles and user["role"] not in roles:
            raise ApiError(403, "Your role cannot do this.")
        return perms

    def _target_org(self, user, query):
        """Org whose private books may be accessed: caller's own (steward may specify)."""
        target = integer(query.get("org_id", [user["org_id"]])[0], user["org_id"])
        if target != user["org_id"] and user["role"] != "steward":
            raise ApiError(403, "Confidential records of other organisations are not accessible.")
        return target

    # -- verb entry points -------------------------------------------------------
    def do_GET(self):
        self._dispatch("GET")

    def do_POST(self):
        self._dispatch("POST")

    def do_PUT(self):
        self._dispatch("PUT")

    def do_DELETE(self):
        self._dispatch("DELETE")

    def _enforce_app_token(self, path, query):
        """True if the request was handled (redirect) or rejected (403).

        When APP_TOKEN is set (Host shell launches the sidecar with it), the
        token is required from EVERY machine: the Host app presents the token
        it generated, and LAN client apps fetch it via the discovery beacon
        at startup. Plain browser access (Host PC or client PCs) is revoked.
        Health + client-update endpoints stay exempt so shells/clients can
        probe and self-update before presenting any token."""
        if not APP_TOKEN or path in ("/api/health", "/api/client-version",
                                      "/api/client-setup"):
            return False
        presented = query.get("app_token", [""])[0] or ""
        m = re.search(r"ww_app_token=([^;]+)", self.headers.get("Cookie") or "")
        if m:
            presented = presented or m.group(1)
        hdr = self.headers.get("X-App-Token") or ""
        if hdr:
            presented = hdr
        if presented and secrets.compare_digest(presented, APP_TOKEN):
            if query.get("app_token") and path in ("/", "/index.html"):
                self._send(302, b"", "text/html", {
                    "Location": "/",
                    "Set-Cookie": f"ww_app_token={APP_TOKEN}; Path=/; HttpOnly; SameSite=Lax"})
                return True
            return False
        if path.startswith("/api"):
            self._json(403, {"error": "Open Weavewise from the app window, not a web browser."})
        else:
            self._send(403, b"<!doctype html><title>Weavewise</title>"
                            b"<p style='font-family:sans-serif;padding:24px'>Please open Weavewise "
                            b"from the <b>Weavewise app window</b>, not a web browser.</p>",
                       "text/html; charset=utf-8")
        return True

    def _dispatch(self, method):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = urllib.parse.parse_qs(parsed.query)
        try:
            if self._enforce_app_token(path, query):
                return
            if (_RESTORE_GATE.is_set() and path.startswith("/api")
                    and path not in ("/api/health", "/api/backup/restore")):
                self._json(503, {"error": "Weavewise is restoring a backup — please wait a moment and retry."})
                return
            if path.startswith("/api"):
                self._api(method, path, query)
            else:
                self._static(path)
        except ApiError as exc:
            self._json(exc.status, {"error": exc.message})
        except BrokenPipeError:
            pass
        except Exception as exc:  # pragma: no cover - defensive
            try:
                self._json(500, {"error": f"Server error: {exc}"})
            except Exception:
                pass

    def _static(self, path):
        if path == "/":
            path = "/index.html"
        elif path in ("/m", "/mobile"):
            path = "/mobile.html"
        rel = path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB_DIR, rel))
        if not full.startswith(os.path.normpath(WEB_DIR)) or not os.path.isfile(full):
            self._send(404, "Not found", "text/plain")
            return
        ext = os.path.splitext(full)[1].lower()
        ctype = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
                 ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml",
                 ".png": "image/png", ".ico": "image/x-icon",
                 ".webmanifest": "application/manifest+json"}.get(ext, "application/octet-stream")
        with open(full, "rb") as fh:
            self._send(200, fh.read(), ctype)

    # -- API router ---------------------------------------------------------------
    def _actor_is_demo(self, core, user):
        """True for accounts belonging to seeded demo organisations (fixed,
        publicly known demo password) - such accounts get no control over
        user accounts and cannot change their password/email."""
        if user is None:
            return False
        if (user["email"] or "").lower() == "steward@weavewise.example":
            return True  # seeded demo steward (public password) is a demo account
        if "is_demo_account" in user.keys() and user["is_demo_account"]:
            return True
        org = core.execute("SELECT is_demo FROM orgs WHERE id=?",
                           (user["org_id"],)).fetchone()
        return bool(org and org["is_demo"])

    def _api(self, method, path, query):
        seg = [s for s in path.split("/") if s]  # ['api', ...]
        # CSRF hardening: state-changing requests carrying a body must be
        # JSON (cross-origin simple requests cannot set this without a
        # CORS preflight, which this API does not approve).
        if method in ("POST", "PUT", "PATCH"):
            _clen = int(self.headers.get("Content-Length") or 0)
            if _clen > 0 and "application/json" not in (self.headers.get("Content-Type") or ""):
                raise ApiError(415, "Requests with a body must send Content-Type: application/json.")
        body = self._body() if method in ("POST", "PUT", "PATCH") else {}
        core = db.connect_core()
        try:
            user = self._user(core)
            route = seg[1:]

            if route == ["health"] and method == "GET":
                return self._json(200, {"ok": True, "app": "Weavewise",
                                        "version": VERSION, "databases": db.db_files()})

            # ---- client self-update (public: the launcher checks before login) ----
            if route == ["client-version"] and method == "GET":
                setup_path = os.path.join(db.BASE_DIR, "client-update",
                                          "Weavewise-Client-Setup.exe")
                available = os.path.isfile(setup_path)
                return self._json(200, {
                    "version": VERSION,
                    "setup_available": available,
                    "setup_size": os.path.getsize(setup_path) if available else 0,
                })
            if route == ["client-setup"] and method == "GET":
                setup_path = os.path.join(db.BASE_DIR, "client-update",
                                          "Weavewise-Client-Setup.exe")
                if not os.path.isfile(setup_path):
                    return self._json(404, {"error": "No client update is bundled with this Host."})
                with open(setup_path, "rb") as fh:
                    data = fh.read()
                return self._send(200, data, "application/octet-stream",
                                  {"Content-Disposition": 'attachment; filename="Weavewise-Client-Setup.exe"'})

            # ---- auth -----------------------------------------------------------
            if route == ["register"] and method == "POST":
                return self._register(core, body)
            if route == ["login"] and method == "POST":
                return self._login(core, body, ip=self.client_address[0] if self.client_address else "")
            if route == ["logout"] and method == "POST":
                token = self._token()
                if token:
                    core.execute("DELETE FROM sessions WHERE token=?", (token,))
                    core.commit()
                return self._json(200, {"ok": True},
                                  {"Set-Cookie": f"{COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"})
            if route == ["me"] and method == "GET":
                self._require(user)
                return self._json(200, user_payload(core, user))
            # ---- self-service profile (avatar menu) --------------------------------
            if route == ["me", "avatar"] and method in ("POST", "DELETE"):
                self._require(user)
                upload_dir = os.path.join(WEB_DIR, "uploads", "avatars")
                fresh = core.execute("SELECT avatar_path FROM users WHERE id=?",
                                     (user["id"],)).fetchone()
                old_path = fresh["avatar_path"] if fresh else ""
                if method == "DELETE":
                    if old_path:
                        target = os.path.normpath(os.path.join(WEB_DIR, old_path))
                        if target.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target):
                            os.remove(target)
                    core.execute("UPDATE users SET avatar_path='' WHERE id=?", (user["id"],))
                    audit(core, user, "avatar_delete", "user", user["id"], "")
                    core.commit()
                    return self._json(200, {"ok": True, "avatar_path": "",
                                            "user": user_payload(core, core.execute(
                                                "SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())})
                data_url = body.get("image_data") or ""
                m = re.match(r"data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url, re.S)
                if not m:
                    raise ApiError(400, "Upload a PNG, JPG or WebP picture.")
                ext = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "webp": "webp"}[m.group(1)]
                try:
                    raw = base64.b64decode(m.group(2), validate=True)
                except Exception:
                    raise ApiError(400, "Picture data is corrupt.")
                if not raw or len(raw) > 2_000_000:
                    raise ApiError(400, "Picture must be between 1 byte and 2 MB.")
                os.makedirs(upload_dir, exist_ok=True)
                if old_path:
                    target_old = os.path.normpath(os.path.join(WEB_DIR, old_path))
                    if target_old.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target_old):
                        os.remove(target_old)
                filename = f"user-{user['id']}_{secrets.token_hex(4)}.{ext}"
                with open(os.path.join(upload_dir, filename), "wb") as fh:
                    fh.write(raw)
                rel_path = f"uploads/avatars/{filename}"
                core.execute("UPDATE users SET avatar_path=? WHERE id=?", (rel_path, user["id"]))
                audit(core, user, "avatar_upload", "user", user["id"], filename)
                core.commit()
                return self._json(200, {"ok": True, "avatar_path": rel_path,
                                        "user": user_payload(core, core.execute(
                                            "SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())})
            if route == ["me", "profile"] and method == "PUT":
                self._require(user)
                full_name = (body.get("full_name") or "").strip()
                if not full_name or len(full_name) > 100:
                    raise ApiError(400, "Full name is required (up to 100 characters).")
                email = (body.get("email") or "").strip()
                if self._actor_is_demo(core, user) and email and \
                        email.lower() != (user["email"] or "").lower():
                    raise ApiError(403, "Demo account email is fixed (demo accounts sign in "
                                        "with their seeded email and the default demo password).")
                if email:
                    if not valid_email(email):
                        raise ApiError(400, "Enter a valid email address.")
                    clash = core.execute(
                        "SELECT id FROM users WHERE email=? COLLATE NOCASE AND id<>?",
                        (email, user["id"])).fetchone()
                    if clash:
                        raise ApiError(409, "That email is already registered to another account.")
                else:
                    email = user["email"]
                core.execute("UPDATE users SET full_name=?, email=? WHERE id=?",
                             (full_name, email, user["id"]))
                audit(core, user, "profile_update", "user", user["id"], full_name)
                core.commit()
                return self._json(200, user_payload(core, core.execute(
                    "SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()))
            if route == ["me", "password"] and method == "POST":
                self._require(user)
                if self._actor_is_demo(core, user):
                    raise ApiError(403, "Demo account passwords are fixed - demo accounts "
                                        "can only sign in with the default demo password.")
                if not verify_password(body.get("current_password") or "", user["password_hash"]):
                    raise ApiError(400, "Current password is incorrect.")
                problem = password_problem(body.get("new_password") or "")
                if problem:
                    raise ApiError(400, problem)
                core.execute("UPDATE users SET password_hash=? WHERE id=?",
                             (hash_password(body["new_password"]), user["id"]))
                # invalidate every other session for this user
                core.execute("DELETE FROM sessions WHERE user_id=? AND token<>?",
                             (user["id"], self._token()))
                audit(core, user, "password_change", "user", user["id"], "")
                core.commit()
                return self._json(200, {"ok": True})
            # public online store (Business-style): only listings the retailer switched on
            if len(route) == 2 and route[0] == "store" and method == "GET":
                return self._public_store(core, integer(route[1]))

            # everything below needs a session
            self._require(user)
            perms = permissions_for(user["role"], _override_of(user))

            if route == ["dashboard"] and method == "GET":
                return self._dashboard(core, user, perms)
            if route and route[0] == "users":
                return self._users(core, user, perms, method, route, body)
            if route and route[0] == "backup":
                return self._backups(core, user, perms, method, route, body)
            if route and route[0] == "designs":
                return self._designs(core, user, perms, method, route, query, body)
            if route and route[0] == "demand":
                return self._demand(core, user, perms, method, route, query, body)
            if route == ["intelligence", "live-sales"] and method == "GET":
                return self._live_sales(core, user, perms, query)
            if route and route[0] == "intelligence" and method == "GET":
                return self._intelligence(core, user, query)
            if route == ["pricing", "wholesale"] and method == "PUT":
                self._require(user)
                did = integer(body.get("design_id"))
                price = num(body.get("wholesale_price"))
                design = core.execute("SELECT * FROM designs WHERE id=?", (did,)).fetchone()
                if not design:
                    raise ApiError(404, "Design not found.")
                if design["org_id"] != user["org_id"] and user["role"] != "steward":
                    raise ApiError(403, "Only the design's manufacturer can change its wholesale price.")
                if price <= 0:
                    raise ApiError(400, "Wholesale price must be greater than zero.")
                core.execute("UPDATE designs SET wholesale_price=?, updated_at=? WHERE id=?",
                             (price, db.now_iso(), did))
                audit(core, user, "wholesale_price_update", "design", did, str(price))
                core.commit()
                return self._json(200, {"ok": True, "design_id": did, "wholesale_price": price})
            if route and route[0] == "pricing" and method == "GET":
                return self._pricing_items(core, user, perms, query)
            if route == ["barcode", "lookup"] and method == "GET":
                return self._barcode_lookup(core, user, perms, query)
            if route and route[0] == "recommendations":
                return self._recommendations(core, user, perms, method, route, body)
            if route and route[0] == "production":
                return self._production(core, user, perms, method, route, body)
            if route and route[0] == "raw-materials":
                return self._raw_materials(core, user, perms, method, route, body)
            if route and route[0] == "suppliers":
                return self._suppliers(core, user, perms, method, route, body)
            if route and route[0] == "purchase-orders":
                return self._purchase_orders(core, user, perms, method, route, body)
            if route and route[0] == "inventory":
                return self._inventory(core, user, perms, method, route, body, query)
            if route and route[0] == "pos":
                return self._pos(core, user, perms, method, route, query, body)
            if route and route[0] == "finance":
                return self._finance(core, user, perms, method, route, query, body)
            if route and route[0] == "employees":
                return self._employees(core, user, perms, method, body)
            if route and route[0] == "payroll":
                return self._payroll(core, user, perms, method, route, query, body)
            if route and route[0] == "reports":
                return self._reports(core, user, perms, method, route, query)
            if route == ["transactions"] and method == "GET":
                return self._transactions_endpoint(core, user, query)
            if route == ["parties"] and method == "GET":
                return self._parties(core, user)
            if route and route[0] == "payments":
                return self._payments(core, user, perms, method, body)
            if route and route[0] == "estimates":
                return self._estimates(core, user, perms, method, route, body)
            if route and route[0] == "challans":
                return self._challans(core, user, perms, method, route, body)
            if route and route[0] == "settings":
                return self._settings(core, user, perms, method, route, body)
            if route and route[0] == "planner" and method == "GET":
                if route == ["planner", "carbon"]:
                    return self._carbon_calculator(core, user, perms, query)
                return self._retailer_planner(core, user, perms, query)
            if route and route[0] == "messages":
                return self._messages(core, user, perms, method, route, query, body)
            if route and route[0] == "wholesale-invoices":
                return self._wholesale_invoices(core, user, perms, method, route, body)
            if route and route[0] == "wholesale-credit-notes":
                return self._wholesale_credit_notes(core, user, perms, method, route, body)
            if route and route[0] == "mfr-purchase-orders":
                return self._mfr_purchase_orders(core, user, perms, method, route, body)
            if route and route[0] == "warehouses":
                return self._warehouses(core, user, perms, method, route, body)
            if route and route[0] == "stock-transfers":
                return self._stock_transfers(core, user, perms, method, route, body)
            if route and route[0] == "waybills":
                return self._waybills(core, user, perms, method, route, query, body)
            if route and route[0] == "batches":
                return self._batches(core, user, perms, method, route, body)
            if route and route[0] == "notes":
                merged = dict(body)
                merged["_entity_type"] = query.get("entity_type", [""])[0]
                merged["_entity_id"] = query.get("entity_id", [""])[0]
                return self._notes(core, user, perms, method, route, merged)
            if route and route[0] == "governance":
                return self._governance(core, user, perms, method, route, body)
            if route and route[0] == "steward" and method == "GET":
                return self._steward_queue(core, user)
            if route and route[0] == "orgs" and method == "GET":
                q = "SELECT id,name,type,city,state,status,is_demo FROM orgs ORDER BY type,name"
                if user["role"] != "steward":
                    q = ("SELECT id,name,type,city,state,status,is_demo FROM orgs "
                         "WHERE type IN ('manufacturer','retailer') ORDER BY type,name")
                return self._json(200, {"orgs": rows_to_dicts(core.execute(q).fetchall())})
            raise ApiError(404, "Unknown endpoint.")
        finally:
            core.close()

    def _token(self):
        token = self.headers.get("X-Session-Token") or ""
        if not token:
            for part in (self.headers.get("Cookie") or "").split(";"):
                part = part.strip()
                if part.startswith(COOKIE + "="):
                    token = part[len(COOKIE) + 1:]
        return token

    def _session_response(self, core, user_row, status=200):
        token, expires = new_session()
        core.execute(
            "INSERT INTO sessions(token,user_id,created_at,expires_at,user_agent) VALUES (?,?,?,?,?)",
            (token, user_row["id"], db.now_iso(), expires, "Weavewise/1.0"),
        )
        core.execute("UPDATE users SET last_login=? WHERE id=?", (db.now_iso(), user_row["id"]))
        core.commit()
        payload = user_payload(core, user_row)
        payload["session_token"] = token  # header fallback for desktop/tests
        return self._json(status, payload, {
            "Set-Cookie": f"{COOKIE}={token}; Path=/; Max-Age={7*86400}; HttpOnly; SameSite=Lax"})

    # ---- auth handlers -----------------------------------------------------------
    def _register(self, core, body):
        org_name = (body.get("org_name") or "").strip()
        org_type = (body.get("org_type") or "").strip().lower()
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        full_name = (body.get("full_name") or "").strip()
        if org_type not in ("manufacturer", "retailer"):
            raise ApiError(400, "Organisation type must be manufacturer or retailer.")
        if not org_name or not full_name:
            raise ApiError(400, "Organisation name and your full name are required.")
        if not valid_email(email):
            raise ApiError(400, "Enter a valid email address.")
        problem = password_problem(password)
        if problem:
            raise ApiError(400, problem)
        if core.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone():
            raise ApiError(409, "An account with this email already exists. Please log in.")
        cur = core.execute(
            "INSERT INTO orgs(name,type,city,state,gstin,contact_name,contact_email,contact_phone,created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (org_name, org_type, body.get("city", ""), body.get("state", ""),
             body.get("gstin", ""), full_name, email, body.get("phone", ""), db.now_iso()),
        )
        org_id = cur.lastrowid
        role = "manufacturer_admin" if org_type == "manufacturer" else "retailer_admin"
        cur = core.execute(
            "INSERT INTO users(org_id,email,password_hash,full_name,role,created_at) VALUES (?,?,?,?,?,?)",
            (org_id, email, hash_password(password), full_name, role, db.now_iso()),
        )
        user_id = cur.lastrowid
        if org_type == "retailer":
            services.seed_consents(core, org_id, granted=True)
        core.commit()
        vault = db.connect_vault()
        try:
            services.seed_chart_of_accounts(vault, org_id)
            vault.commit()
        finally:
            vault.close()
        row = core.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
        audit(core, row, "register", "org", org_id, f"{org_type}: {org_name}")
        core.commit()
        return self._session_response(core, row, status=201)

    def _login(self, core, body, ip=""):
        email = (body.get("email") or "").strip().lower()
        password = body.get("password") or ""
        key = (email, ip)
        now = time.time()
        fails = [t for t in _LOGIN_FAILS.get(key, []) if now - t < 300]
        _LOGIN_FAILS[key] = fails
        if len(fails) >= 5:
            raise ApiError(429, "Too many failed sign-in attempts for this account. "
                                "Try again in a few minutes.")
        row = core.execute(
            "SELECT * FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone()
        if not row or not row["is_active"] or not verify_password(password, row["password_hash"]):
            fails.append(now)
            _LOGIN_FAILS[key] = fails
            audit(core, row, "login_failed", "user",
                  row["id"] if row else None, email)
            core.commit()
            raise ApiError(401, "Invalid email or password.")
        _LOGIN_FAILS.pop(key, None)
        audit(core, row, "login", "user", row["id"], "")
        core.commit()
        return self._session_response(core, row)

    # ---- users ----------------------------------------------------------------------
    def _users(self, core, user, perms, method, route, body):
        def clean_overrides(raw):
            if raw is None:
                return {}
            if not isinstance(raw, dict):
                raise ApiError(400, "permissions must be an object of privilege flags.")
            out = {}
            for k, v in raw.items():
                if k not in PRIVILEGE_CATALOGUE:
                    raise ApiError(400, f"Unknown privilege '{k}'.")
                if isinstance(v, bool):
                    out[k] = v
                elif v in (0, 1):
                    out[k] = bool(v)
                else:
                    raise ApiError(400, f"Privilege '{k}' must be true or false.")
            return out

        # Demo accounts (seeded, publicly known password) must never control
        # other user accounts: no creating accounts, changing privileges, or
        # deactivating/reactivating anyone - including the demo steward.
        if method != "GET" and self._actor_is_demo(core, user):
            raise ApiError(403, "Demo accounts cannot manage user accounts (create accounts, "
                                "change privileges, or deactivate users). Register a real "
                                "organisation account to manage your team.")
        if method == "GET" and len(route) == 1:
            if user["role"] == "steward":
                rows = core.execute(
                    "SELECT u.id,u.org_id,u.email,u.full_name,u.role,u.is_active,u.created_at,u.permissions_override,u.is_demo_account,o.is_demo org_is_demo,"
                    "o.name org_name,o.type org_type FROM users u JOIN orgs o ON o.id=u.org_id "
                    "ORDER BY o.name,u.full_name").fetchall()
            elif user["role"].endswith("_admin"):
                rows = core.execute(
                    "SELECT u.id,u.org_id,u.email,u.full_name,u.role,u.is_active,u.created_at,u.permissions_override,u.is_demo_account,o.is_demo org_is_demo,"
                    "o.name org_name,o.type org_type FROM users u JOIN orgs o ON o.id=u.org_id "
                    "WHERE u.org_id=? ORDER BY u.full_name", (user["org_id"],)).fetchall()
            else:
                raise ApiError(403, "Only organisation admins can list users.")
            users = rows_to_dicts(rows)
            for u in users:
                # effective demo flag (seeded steward has flag=0 in DB but is demo)
                u["is_demo_account"] = bool(
                    u.get("is_demo_account") or u.get("org_is_demo")
                    or (u.get("email") or "").lower() == "steward@weavewise.example")
                ov = parse_overrides(u.get("permissions_override"))
                u["permission_overrides"] = ov
                eff = permissions_for(u["role"], ov)
                u["effective_permissions"] = {k: bool(eff.get(k, False)) for k in PRIVILEGE_CATALOGUE}
            return self._json(200, {"users": users, "privilege_catalogue": PRIVILEGE_CATALOGUE})
        if method == "POST" and len(route) == 1:
            # Organisation admins create accounts in their own org; the platform
            # steward can create accounts (incl. Admin accounts) in ANY organisation.
            is_steward = user["role"] == "steward"
            if not (user["role"].endswith("_admin") or is_steward):
                raise ApiError(403, "Only organisation admins (or the platform steward) can create user accounts.")
            email = (body.get("email") or "").strip().lower()
            password = body.get("password") or ""
            role = (body.get("role") or "").strip()
            if is_steward:
                target_org_id = integer(body.get("org_id"))
                if not target_org_id:
                    raise ApiError(400, "Choose the organisation this account belongs to.")
            else:
                target_org_id = user["org_id"]
            target_org = core.execute("SELECT * FROM orgs WHERE id=?", (target_org_id,)).fetchone()
            if not target_org:
                raise ApiError(400, "Organisation not found.")
            allowed_by_type = {
                "manufacturer": {"manufacturer_admin", "manufacturer_staff"},
                "retailer": {"retailer_admin", "retailer_staff"},
                "platform": {"steward"},
            }
            allowed = allowed_by_type.get(target_org["type"], set())
            if role not in allowed:
                raise ApiError(400, f"Role must be one of {sorted(allowed)} for a {target_org['type']} organisation.")
            if not valid_email(email):
                raise ApiError(400, "Enter a valid email address.")
            problem = password_problem(password)
            if problem:
                raise ApiError(400, problem)
            if core.execute("SELECT 1 FROM users WHERE email=? COLLATE NOCASE", (email,)).fetchone():
                raise ApiError(409, "An account with this email already exists.")
            overrides = clean_overrides(body.get("permissions"))
            cur = core.execute(
                "INSERT INTO users(org_id,email,password_hash,full_name,role,permissions_override,is_demo_account,created_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (target_org_id, email, hash_password(password),
                 (body.get("full_name") or "").strip(), role,
                 json.dumps(overrides) if overrides else "",
                 1 if target_org["is_demo"] else 0, db.now_iso()))
            core.commit()
            row = core.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone()
            audit(core, user, "user_create", "user", cur.lastrowid,
                  f"{email} role={role} org={target_org['name']}")
            core.commit()
            return self._json(201, {"user": user_payload(core, row)})
        if method == "PUT" and len(route) == 3 and route[2] == "permissions":
            # Admin-defined privileges for an employee account (own org admins / steward).
            if not (user["role"].endswith("_admin") or user["role"] == "steward"):
                raise ApiError(403, "Only organisation admins can define user privileges.")
            uid = integer(route[1])
            target = core.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target or (target["org_id"] != user["org_id"] and user["role"] != "steward"):
                raise ApiError(404, "User not found in your organisation.")
            if uid == user["id"]:
                raise ApiError(400, "You cannot change your own privileges.")
            overrides = clean_overrides(body.get("permissions"))
            core.execute("UPDATE users SET permissions_override=? WHERE id=?",
                         (json.dumps(overrides) if overrides else "", uid))
            granted = ", ".join(k for k, v in sorted(overrides.items()) if v) or "(role defaults)"
            audit(core, user, "user_privileges", "user", uid, granted)
            core.commit()
            row = core.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            return self._json(200, {"user": user_payload(core, row)})
        if method == "POST" and len(route) == 3 and route[2] == "deactivate":
            if not user["role"].endswith("_admin") and user["role"] != "steward":
                raise ApiError(403, "Only organisation admins can deactivate users.")
            uid = integer(route[1])
            target = core.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
            if not target or (target["org_id"] != user["org_id"] and user["role"] != "steward"):
                raise ApiError(404, "User not found in your organisation.")
            if uid == user["id"]:
                raise ApiError(400, "You cannot deactivate your own account.")
            core.execute("UPDATE users SET is_active=0 WHERE id=?", (uid,))
            core.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            audit(core, user, "user_deactivate", "user", uid, "")
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown users endpoint.")

    # ---- Backup & restore (admin only; single encrypted .wwbak, custom password) --------
    def _backup_require_admin(self, core, user):
        if self._actor_is_demo(core, user):
            raise ApiError(403, "Demo accounts cannot back up or restore data. Register a real "
                                "organisation account to manage backups.")
        if not (user["role"] == "steward" or user["role"].endswith("_admin")):
            raise ApiError(403, "Only organisation admins (or the platform steward) can back up or restore data.")

    @staticmethod
    def _backup_key(password, salt):
        material = (password + "|" + _BACKUP_PASSPHRASE).encode("utf-8")
        return hashlib.pbkdf2_hmac("sha256", material, salt, 200_000, dklen=32)

    def _backup_encrypt(self, payload, password):
        salt = secrets.token_bytes(16)
        nonce = secrets.token_bytes(16)
        key = self._backup_key(password, salt)
        stream = bytearray()
        counter = 0
        while len(stream) < len(payload):
            stream.extend(hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest())
            counter += 1
        ct = bytes(a ^ b for a, b in zip(payload, stream))
        mac = hmac.new(key, b"WWBAK-MAC" + nonce + ct, hashlib.sha256).digest()
        header = json.dumps({"v": 1, "created_at": db.now_iso(), "app_version": VERSION,
                             "salt": base64.b64encode(salt).decode(),
                             "nonce": base64.b64encode(nonce).decode(),
                             "mac": base64.b64encode(mac).decode()}).encode()
        return _BACKUP_MAGIC + b"\n" + header + b"\n" + ct

    def _backup_decrypt(self, data, password):
        if not password:
            raise ApiError(400, "Enter the backup file password.")
        if not data.startswith(_BACKUP_MAGIC + b"\n"):
            raise ApiError(400, "Not a Weavewise backup file (.wwbak) — only files created by the Weavewise Backup option can be restored.")
        rest = data[len(_BACKUP_MAGIC) + 1:]
        try:
            header_line, ct = rest.split(b"\n", 1)
            header = json.loads(header_line)
            salt = base64.b64decode(header["salt"])
            nonce = base64.b64decode(header["nonce"])
            mac = base64.b64decode(header["mac"])
        except Exception:
            raise ApiError(400, "Backup file is corrupt (invalid header).")
        key = self._backup_key(password, salt)
        expected = hmac.new(key, b"WWBAK-MAC" + nonce + ct, hashlib.sha256).digest()
        if not secrets.compare_digest(expected, mac):
            raise ApiError(400, "Wrong backup password, or the file is corrupt / was not created by Weavewise (integrity check failed).")
        stream = bytearray()
        counter = 0
        while len(stream) < len(ct):
            stream.extend(hmac.new(key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest())
            counter += 1
        return bytes(a ^ b for a, b in zip(ct, stream))

    def _build_backup_payload(self):
        manifest = {"created_at": db.now_iso(), "app_version": VERSION, "files": []}

        def _snapshot(connect):
            src = connect()
            fd, tmp = tempfile.mkstemp(suffix=".db")
            os.close(fd)
            try:
                dst = sqlite3.connect(tmp)
                try:
                    src.backup(dst)
                finally:
                    dst.close()
                with open(tmp, "rb") as fh:
                    return fh.read()
            finally:
                src.close()
                try:
                    os.unlink(tmp)
                except OSError:
                    pass

        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for label, connect in (("core", db.connect_core), ("vault", db.connect_vault)):
                data = _snapshot(connect)
                zf.writestr(label + ".db", data)
                manifest["files"].append({"name": label + ".db",
                                          "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
            uploads_root = os.path.join(WEB_DIR, "uploads")
            if os.path.isdir(uploads_root):
                for base, _dirs, files in os.walk(uploads_root):
                    for fn in sorted(files):
                        full = os.path.join(base, fn)
                        arc = "uploads/" + os.path.relpath(full, uploads_root).replace(os.sep, "/")
                        with open(full, "rb") as fh:
                            data = fh.read()
                        zf.writestr(arc, data)
                        manifest["files"].append({"name": arc,
                                                  "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
            zf.writestr("manifest.json", json.dumps(manifest, indent=2))
        return buf.getvalue(), manifest

    def _write_backup_file(self, path, password):
        payload, manifest = self._build_backup_payload()
        blob = self._backup_encrypt(payload, password)
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(blob)
        os.replace(tmp, path)
        return blob, manifest

    @staticmethod
    def _backup_path(raw, required=False):
        path = (raw or "").strip()
        if not path:
            if required:
                raise ApiError(400, "Enter the backup file path on the Host PC.")
            ts = time.strftime("%Y%m%d-%H%M%S")
            path = os.path.join(db.DATA_DIR, "backups", f"weavewise-backup-{ts}.wwbak")
        if not os.path.isabs(path):
            raise ApiError(400, "Enter an absolute path on the Host PC (e.g. D:\\Backups\\weavewise-backup.wwbak).")
        if not path.lower().endswith(".wwbak"):
            path += ".wwbak"
        return path

    @staticmethod
    def _replace_db_file(data, dest):
        tmp = dest + ".restore-tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        last = None
        for _ in range(20):
            try:
                os.replace(tmp, dest)
                break
            except PermissionError as exc:  # a connection may still be closing
                last = exc
                time.sleep(0.25)
        else:
            raise ApiError(500, f"Could not replace the database file (in use): {last}")
        for suffix in ("-wal", "-shm", "-journal"):
            try:
                os.unlink(dest + suffix)
            except OSError:
                pass

    def _backups(self, core, user, perms, method, route, body):
        self._backup_require_admin(core, user)
        ts = time.strftime("%Y%m%d-%H%M%S")
        if method == "GET" and len(route) == 1:
            return self._json(200, {
                "default_path": os.path.join(db.DATA_DIR, "backups", f"weavewise-backup-{ts}.wwbak"),
                "data_dir": db.DATA_DIR,
            })
        if method == "POST" and len(route) == 1:
            password = body.get("password") or ""
            if len(password) < 8:
                raise ApiError(400, "Set a backup password of at least 8 characters — you will need it to restore this file.")
            path = self._backup_path(body.get("path"))
            try:
                blob, manifest = self._write_backup_file(path, password)
            except OSError as exc:
                raise ApiError(400, f"Could not write the backup file: {exc}")
            audit(core, user, "backup_create", "backup", 0, os.path.basename(path))
            core.commit()
            return self._json(201, {"saved_to": path, "size": len(blob),
                                    "sha256": hashlib.sha256(blob).hexdigest(),
                                    "created_at": manifest["created_at"],
                                    "file_count": len(manifest["files"])})
        if method == "POST" and len(route) == 2 and route[1] == "restore":
            if not body.get("confirm"):
                raise ApiError(400, "Please confirm that restoring will replace ALL current data.")
            password = body.get("password") or ""
            path = self._backup_path(body.get("path"), required=True)
            if not os.path.isfile(path):
                raise ApiError(404, "Backup file not found at that path on the Host PC.")
            if os.path.getsize(path) > 2_000_000_000:
                raise ApiError(400, "Backup file is too large.")
            with open(path, "rb") as fh:
                payload = self._backup_decrypt(fh.read(), password)
            try:
                zf = zipfile.ZipFile(io.BytesIO(payload))
                names = zf.namelist()
                if not {"core.db", "vault.db", "manifest.json"} <= set(names):
                    raise ApiError(400, "Backup contents are incomplete (databases not found).")
                manifest = json.loads(zf.read("manifest.json"))
                for entry in manifest.get("files", []):
                    if entry.get("name") in ("core.db", "vault.db"):
                        if hashlib.sha256(zf.read(entry["name"])).hexdigest() != entry.get("sha256"):
                            raise ApiError(400, "Backup database checksum mismatch — file is corrupt.")
            except ApiError:
                raise
            except Exception:
                raise ApiError(400, "Backup payload is corrupt and cannot be restored.")
            _RESTORE_GATE.set()
            pre_path = os.path.join(db.DATA_DIR, "backups", f"pre-restore-{ts}.wwbak")
            try:
                # Safety backup of CURRENT data (same password) before anything is replaced.
                self._write_backup_file(pre_path, password)
                audit(core, user, "backup_restore", "backup", 0,
                      f"{os.path.basename(path)} (pre-restore backup saved first)")
                core.commit()
                try:
                    core.close()
                except Exception:
                    pass
                self._replace_db_file(zf.read("core.db"), db.CORE_PATH)
                self._replace_db_file(zf.read("vault.db"), db.VAULT_PATH)
                uploads_root = os.path.join(WEB_DIR, "uploads")

                def _retry(what, fn):
                    last = None
                    for _ in range(20):
                        try:
                            return fn()
                        except OSError as exc:
                            last = exc
                            time.sleep(0.25)
                    raise ApiError(500, f"Could not {what} (file in use): {last}")

                # Overwrite/add backup uploads in place, then remove stale files.
                # (File-level ops only — renaming whole directories can be denied
                # by sync/antivirus locks on the Host PC.)
                new_rels = []
                for name in names:
                    if not name.startswith("uploads/"):
                        continue
                    rel = name[len("uploads/"):]
                    target = os.path.normpath(os.path.join(uploads_root, rel))
                    if not target.startswith(os.path.normpath(uploads_root) + os.sep):
                        continue
                    new_rels.append(rel)
                    data = zf.read(name)
                    os.makedirs(os.path.dirname(target), exist_ok=True)

                    def _write(t=target, d=data):
                        with open(t, "wb") as fh:
                            fh.write(d)
                    _retry(f"write upload {rel}", _write)
                keep = set(new_rels)
                if os.path.isdir(uploads_root):
                    for base, _dirs, files in os.walk(uploads_root):
                        for fn in files:
                            full = os.path.join(base, fn)
                            rel = os.path.relpath(full, uploads_root).replace(os.sep, "/")
                            if rel not in keep:
                                _retry(f"remove stale upload {rel}", lambda f=full: os.unlink(f))
                    for base, dirs, _files in os.walk(uploads_root, topdown=False):
                        for d in dirs:
                            try:
                                os.rmdir(os.path.join(base, d))
                            except OSError:
                                pass
            finally:
                _RESTORE_GATE.clear()
            try:
                nc = db.connect_core()
                try:
                    audit(nc, user, "backup_restore_done", "backup", 0, os.path.basename(path))
                    nc.commit()
                finally:
                    nc.close()
            except Exception:
                pass
            return self._json(200, {"restored": True, "source": path, "pre_restore_backup": pre_path})
        raise ApiError(404, "Unknown backup endpoint.")

    # ---- dashboard --------------------------------------------------------------------
    def _dashboard(self, core, user, perms):
        workspace = perms["workspace"]
        data = {"workspace": workspace, "role_label": perms["role_label"]}
        since30 = (date.today() - timedelta(days=30)).isoformat()
        if workspace == "manufacturer":
            data["designs"] = core.execute(
                "SELECT COUNT(*) c FROM designs WHERE org_id=? AND status='active'",
                (user["org_id"],)).fetchone()["c"]
            data["production_in_progress"] = core.execute(
                "SELECT COUNT(*) c FROM production_orders WHERE org_id=? AND status NOT IN ('completed','cancelled')",
                (user["org_id"],)).fetchone()["c"]
            data["proposed_recommendations"] = core.execute(
                "SELECT COUNT(*) c FROM recommendations WHERE org_id=? AND status='proposed'",
                (user["org_id"],)).fetchone()["c"]
            data["low_raw_materials"] = core.execute(
                "SELECT COUNT(*) c FROM raw_materials WHERE org_id=? AND stock_qty<=reorder_level",
                (user["org_id"],)).fetchone()["c"]
            intel = analytics.intelligence(core, 30, "design", user["org_id"])
            data["confirmed_demand_30d"] = sum(i["confirmed_demand"] for i in intel["items"])
            data["indicative_demand_30d"] = sum(i["indicative_demand"] for i in intel["items"])
            dead = analytics.dead_stock_report(core, 90, user["org_id"])
            data["dead_stock_designs"] = len(dead)
            data["dead_stock_items"] = dead
            data["dead_stock_units"] = sum(d["total_stock"] for d in dead)
            data["recent_recommendations"] = rows_to_dicts(core.execute(
                "SELECT r.id,r.action,r.suggested_min,r.suggested_max,r.confidence,r.status,"
                "d.code,d.name FROM recommendations r JOIN designs d ON d.id=r.design_id "
                "WHERE r.org_id=? ORDER BY r.id DESC LIMIT 5", (user["org_id"],)).fetchall())
            data["low_stock"] = rows_to_dicts(core.execute(
                "SELECT code,name,stock_qty,reorder_level,uom FROM raw_materials "
                "WHERE org_id=? AND stock_qty<=reorder_level ORDER BY stock_qty",
                (user["org_id"],)).fetchall())
        elif workspace == "retailer":
            data["designs_stocked"] = core.execute(
                "SELECT COUNT(*) c FROM retail_stock WHERE retailer_org_id=?",
                (user["org_id"],)).fetchone()["c"]
            data["stock_units"] = core.execute(
                "SELECT COALESCE(SUM(qty_on_hand),0) s FROM retail_stock WHERE retailer_org_id=?",
                (user["org_id"],)).fetchone()["s"]
            data["low_stock"] = rows_to_dicts(core.execute(
                "SELECT d.code,d.name,rs.qty_on_hand,rs.reorder_level FROM retail_stock rs "
                "JOIN designs d ON d.id=rs.design_id WHERE rs.retailer_org_id=? "
                "AND rs.qty_on_hand<=rs.reorder_level ORDER BY rs.qty_on_hand",
                (user["org_id"],)).fetchall())
            data["demand_entries_30d"] = core.execute(
                "SELECT COUNT(*) c FROM demand_entries WHERE retailer_org_id=? AND entry_date>=?",
                (user["org_id"], since30)).fetchone()["c"]
            data["open_preorders"] = core.execute(
                "SELECT COALESCE(SUM(qty),0) s FROM demand_entries WHERE retailer_org_id=? "
                "AND entry_type='preorder' AND entry_date>=?", (user["org_id"], since30)).fetchone()["s"]
            # Dead-stock elimination (retail side): stocked designs with no sale from THIS
            # retailer in 90 days - quantities only, this is the retailer's own data.
            since90 = (date.today() - timedelta(days=90)).isoformat()
            data["slow_moving_stock"] = rows_to_dicts(core.execute(
                "SELECT d.code,d.name,rs.qty_on_hand FROM retail_stock rs "
                "JOIN designs d ON d.id=rs.design_id WHERE rs.retailer_org_id=? AND rs.qty_on_hand>0 "
                "AND NOT EXISTS (SELECT 1 FROM demand_entries de WHERE de.retailer_org_id=? "
                "AND de.design_id=rs.design_id AND de.entry_type='sale' AND de.qty>0 AND de.entry_date>=?) "
                "ORDER BY rs.qty_on_hand DESC", (user["org_id"], user["org_id"], since90)).fetchall())
            data["slow_moving_units"] = sum(r["qty_on_hand"] for r in data["slow_moving_stock"])
            data["dead_stock_designs"] = len(data["slow_moving_stock"])
            vault = db.connect_vault()
            try:
                today = date.today().isoformat()
                row = vault.execute(
                    "SELECT COALESCE(SUM(total),0) s, COUNT(*) c FROM pos_sales "
                    "WHERE retailer_org_id=? AND bill_date=? AND status='paid'",
                    (user["org_id"], today)).fetchone()
                data["pos_today_revenue"] = round(row["s"], 2)
                data["pos_today_bills"] = row["c"]
            finally:
                vault.close()
        else:  # steward
            data["organisations"] = core.execute("SELECT COUNT(*) c FROM orgs").fetchone()["c"]
            data["manufacturers"] = core.execute(
                "SELECT COUNT(*) c FROM orgs WHERE type='manufacturer'").fetchone()["c"]
            data["retailers"] = core.execute(
                "SELECT COUNT(*) c FROM orgs WHERE type='retailer'").fetchone()["c"]
            data["designs"] = core.execute("SELECT COUNT(*) c FROM designs").fetchone()["c"]
            data["pending_validations"] = core.execute(
                "SELECT COUNT(*) c FROM demand_entries WHERE status='submitted'").fetchone()["c"]
            data["open_corrections"] = core.execute(
                "SELECT COUNT(*) c FROM correction_requests WHERE status='open'").fetchone()["c"]
            data["open_feedback"] = core.execute(
                "SELECT COUNT(*) c FROM feedback WHERE status='open'").fetchone()["c"]
        # --- Business-style business overview tiles + recent transactions (own org only) ---
        data["business_tiles"] = []
        if perms["finance_view"] and workspace in ("manufacturer", "retailer"):
            vault = db.connect_vault()
            try:
                bals = services.account_balances(vault, user["org_id"])
                bal = lambda c: round(bals.get(c, {}).get("balance", 0), 2)  # noqa: E731
                if workspace == "manufacturer":
                    data["business_tiles"] = [
                        {"label": "Wholesale sales", "value": bal("4000"), "kind": "sale"},
                        {"label": "Raw material stock value", "value": bal("1100"), "kind": "purchase"},
                        {"label": "To receive", "value": bal("1020"), "kind": "receive"},
                        {"label": "To pay", "value": bal("2000"), "kind": "pay"},
                    ]
                else:
                    month_start = date.today().replace(day=1).isoformat()
                    month_sales = vault.execute(
                        "SELECT COALESCE(SUM(total),0) s FROM pos_sales WHERE retailer_org_id=? "
                        "AND status='paid' AND bill_date>=?", (user["org_id"], month_start)).fetchone()["s"]
                    prices = {r["design_id"]: float(r["unit_cost"]) for r in vault.execute(
                        "SELECT design_id, unit_cost FROM retail_prices WHERE retailer_org_id=?",
                        (user["org_id"],)).fetchall()}
                # (retail stock-at-cost computed below from core rows)
            finally:
                vault.close()
            if workspace == "retailer":
                stock_rows = core.execute(
                    "SELECT design_id, qty_on_hand FROM retail_stock WHERE retailer_org_id=?",
                    (user["org_id"],)).fetchall()
                stock_at_cost = round(sum(int(r["qty_on_hand"]) * prices.get(r["design_id"], 0)
                                          for r in stock_rows), 2)
                data["business_tiles"] = [
                    {"label": "Sales this month (POS)", "value": round(float(month_sales), 2), "kind": "sale"},
                    {"label": "Stock at cost", "value": stock_at_cost, "kind": "purchase"},
                    {"label": "To receive", "value": bal("1020"), "kind": "receive"},
                    {"label": "To pay", "value": bal("2000"), "kind": "pay"},
                ]
        data["recent_transactions"] = self._build_transactions(core, user, user["org_id"])[:6]
        # --- UI-Kit dashboard data: 90-day aggregated intelligence (donut + top designs) ---
        _intel = analytics.intelligence(core, 90, "design",
                                        user["org_id"] if workspace == "manufacturer" else None)
        _live = [i for i in _intel["items"] if not i["suppressed"]]
        data["intel_totals"] = {
            "confirmed": round(sum(i["confirmed_demand"] for i in _live), 1),
            "indicative": round(sum(i["indicative_demand"] for i in _live), 1),
            "sales": round(sum(i["sales"] for i in _live), 1),
            "preorders": round(sum(i["preorders"] for i in _live), 1),
            "enquiries": round(sum(i["enquiries"] for i in _live), 1),
            "retail_stock": sum(i["retail_stock_on_hand"] for i in _live),
            "retailers": max([i["contributing_retailers"] for i in _live], default=0),
        }
        data["top_designs"] = [{
            "label": i["label"], "code": i["code"], "name": i["name"], "weave": i["weave"],
            "colors": services.parse_colors(i["colors"]),
            "confirmed": i["confirmed_demand"], "indicative": i["indicative_demand"],
            "stock": i["retail_stock_on_hand"],
        } for i in sorted(_live, key=lambda x: -x["confirmed_demand"])[:5]]
        return self._json(200, data)

    # ---- Business-style Parties & Transactions (Day Book) --------------------------------
    def _build_transactions(self, core, user, target_org):
        """Unified Day-Book list for ONE organisation (own books / steward oversight).

        Amounts come only from the target org's own records. Demand quantities are
        included only for the owning retailer (or steward view) — never per-retailer
        rows for a manufacturer.
        """
        out = []
        vault = db.connect_vault()
        try:
            for r in vault.execute(
                "SELECT bill_date, bill_no, customer_name, total FROM pos_sales "
                "WHERE retailer_org_id=? ORDER BY bill_date DESC, id DESC LIMIT 200", (target_org,)).fetchall():
                out.append({"date": r["bill_date"], "type": "Sale",
                            "description": f"{r['bill_no']} · {r['customer_name']}",
                            "party": r["customer_name"], "amount": round(float(r["total"]), 2), "qty": None})
            _type_map = {"receipt": "Receipt", "payment": "Payment", "expense": "Expense", "income": "Income"}
            for r in vault.execute(
                "SELECT kind, party_name, amount, entry_date, note, mode FROM party_payments "
                "WHERE org_id=? ORDER BY entry_date DESC LIMIT 200", (target_org,)).fetchall():
                out.append({"date": r["entry_date"], "type": _type_map.get(r["kind"], "Payment"),
                            "description": r["note"] or _type_map.get(r["kind"], "Payment"),
                            "party": r["party_name"], "amount": round(float(r["amount"]), 2), "qty": None})
            for r in vault.execute(
                "SELECT cn.credit_no, cn.credit_date, cn.reason, cn.amount, s.customer_name "
                "FROM pos_credit_notes cn JOIN pos_sales s ON s.id=cn.pos_sale_id "
                "WHERE cn.retailer_org_id=? ORDER BY cn.credit_date DESC", (target_org,)).fetchall():
                out.append({"date": r["credit_date"], "type": "Credit Note",
                            "description": f"{r['credit_no']} · {r['reason']}",
                            "party": r["customer_name"], "amount": -round(float(r["amount"]), 2), "qty": None})
            for r in vault.execute(
                "SELECT period, total_net FROM payroll_runs WHERE org_id=? ORDER BY period DESC",
                (target_org,)).fetchall():
                out.append({"date": r["period"] + "-28", "type": "Payroll",
                            "description": f"Payroll {r['period']}", "party": "Employees",
                            "amount": round(float(r["total_net"]), 2), "qty": None})
            for r in vault.execute(
                "SELECT j.entry_date, j.memo, j.source, COALESCE(SUM(l.debit),0) amt "
                "FROM fin_journal j JOIN fin_lines l ON l.journal_id=j.id WHERE j.org_id=? "
                "GROUP BY j.id ORDER BY j.entry_date DESC LIMIT 200", (target_org,)).fetchall():
                out.append({"date": r["entry_date"], "type": "Journal",
                            "description": r["memo"], "party": r["source"],
                            "amount": round(float(r["amt"]), 2), "qty": None})
        finally:
            vault.close()
        for r in core.execute(
            "SELECT po.po_no, po.order_date, s.name supplier, "
            "COALESCE((SELECT SUM(qty*unit_cost) FROM purchase_order_items WHERE po_id=po.id),0) total "
            "FROM purchase_orders po JOIN suppliers s ON s.id=po.supplier_id WHERE po.org_id=? "
            "ORDER BY po.order_date DESC", (target_org,)).fetchall():
            out.append({"date": r["order_date"], "type": "Purchase",
                        "description": r["po_no"], "party": r["supplier"],
                        "amount": round(float(r["total"]), 2), "qty": None})
        for r in core.execute(
            "SELECT w.invoice_no, w.invoice_date, w.total, w.org_id seller_id, "
            "so.name seller, ro.name buyer FROM wholesale_invoices w "
            "JOIN orgs so ON so.id=w.org_id JOIN orgs ro ON ro.id=w.recipient_org_id "
            "WHERE w.org_id=? OR w.recipient_org_id=? ORDER BY w.invoice_date DESC",
            (target_org, target_org)).fetchall():
            is_seller = r["seller_id"] == target_org
            out.append({"date": r["invoice_date"],
                        "type": "Wholesale Sale" if is_seller else "Wholesale Purchase",
                        "description": r["invoice_no"],
                        "party": r["buyer"] if is_seller else r["seller"],
                        "amount": round(float(r["total"]), 2), "qty": None})
        for r in core.execute(
            "SELECT cn.credit_no, cn.credit_date, cn.total, cn.reason, cn.accepted_at, cn.org_id seller_id, "
            "so.name seller, ro.name buyer FROM wholesale_credit_notes cn "
            "JOIN orgs so ON so.id=cn.org_id JOIN orgs ro ON ro.id=cn.recipient_org_id "
            "WHERE cn.org_id=? OR cn.recipient_org_id=? ORDER BY cn.credit_date DESC",
            (target_org, target_org)).fetchall():
            is_seller = r["seller_id"] == target_org
            if is_seller or r["accepted_at"]:
                out.append({"date": r["credit_date"], "type": "Credit Note",
                            "description": f"{r['credit_no']} · {r['reason']}",
                            "party": r["buyer"] if is_seller else r["seller"],
                            "amount": -round(float(r["total"]), 2), "qty": None})
        for r in core.execute(
            "SELECT p.po_no, p.start_date, p.qty, d.code FROM production_orders p "
            "JOIN designs d ON d.id=p.design_id WHERE p.org_id=? ORDER BY p.start_date DESC",
            (target_org,)).fetchall():
            out.append({"date": r["start_date"], "type": "Production",
                        "description": f"{r['po_no']} · {r['code']}", "party": r["code"],
                        "amount": None, "qty": r["qty"]})
        is_retailer_self = (user["role"].startswith("retailer") and target_org == user["org_id"])
        if is_retailer_self or user["role"] == "steward":
            for r in core.execute(
                "SELECT de.entry_date, de.entry_type, de.qty, d.code FROM demand_entries de "
                "JOIN designs d ON d.id=de.design_id WHERE de.retailer_org_id=? "
                "ORDER BY de.entry_date DESC LIMIT 200", (target_org,)).fetchall():
                out.append({"date": r["entry_date"], "type": "Demand",
                            "description": f"{r['entry_type']} · {r['code']}", "party": r["code"],
                            "amount": None, "qty": r["qty"]})
        out.sort(key=lambda x: x["date"] or "", reverse=True)
        return out

    def _transactions_endpoint(self, core, user, query):
        target = self._target_org(user, query)
        rows = self._build_transactions(core, user, target)
        audit(core, user, "transactions_view", "daybook", target, f"{len(rows)} txns")
        core.commit()
        return self._json(200, {"transactions": rows, "org_id": target})

    def _parties(self, core, user):
        """Business-style Parties: the organisations you trade with.

        Privacy: a manufacturer sees only consenting retailers' *names* and which
        of its designs they carry — never per-retailer quantities, prices or revenue.
        A retailer sees manufacturers (with the designs it stocks) and its own POS
        customers aggregated from its own Vault bills.
        """
        parties = []
        if user["role"].startswith("retailer"):
            for org in core.execute(
                "SELECT * FROM orgs WHERE type='manufacturer' ORDER BY name").fetchall():
                carried = [r["code"] for r in core.execute(
                    "SELECT d.code FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                    "WHERE rs.retailer_org_id=? AND d.org_id=? ORDER BY d.code",
                    (user["org_id"], org["id"])).fetchall()]
                total_designs = core.execute(
                    "SELECT COUNT(*) c FROM designs WHERE org_id=? AND status='active'",
                    (org["id"],)).fetchone()["c"]
                parties.append({"id": org["id"], "name": org["name"], "type": "manufacturer",
                                "party_type": "Supplier (weaver)", "city": org["city"],
                                "state": org["state"], "gstin": org["gstin"],
                                "designs_carried": carried, "designs_count": total_designs,
                                "bills": None, "amount": None})
            vault = db.connect_vault()
            try:
                _agg = {}
                for r in vault.execute(
                    "SELECT customer_name, COUNT(*) bills, SUM(total) amt FROM pos_sales "
                    "WHERE retailer_org_id=? AND status='paid' GROUP BY customer_name",
                    (user["org_id"],)).fetchall():
                    _agg[r["customer_name"]] = r
            finally:
                vault.close()
            for name, r in _agg.items():
                parties.append({"id": None, "name": name, "type": "customer",
                                "party_type": "Customer (POS)", "city": "", "state": "", "gstin": "",
                                "designs_carried": [], "designs_count": 0,
                                "bills": r["bills"], "amount": round(float(r["amt"] or 0), 2)})
        elif user["role"].startswith("manufacturer"):
            consent = analytics.consented_retailers(core)
            for org in core.execute(
                "SELECT * FROM orgs WHERE type='retailer' ORDER BY name").fetchall():
                if not consent.get(org["id"], {}).get("identity", False):
                    continue  # identity withheld by retailer consent
                carried = [r["code"] for r in core.execute(
                    "SELECT d.code FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                    "WHERE rs.retailer_org_id=? AND d.org_id=? ORDER BY d.code",
                    (org["id"], user["org_id"])).fetchall()]
                parties.append({"id": org["id"], "name": org["name"], "type": "retailer",
                                "party_type": "Retailer", "city": org["city"], "state": org["state"],
                                "gstin": org["gstin"], "designs_carried": carried,
                                "designs_count": len(carried), "bills": None, "amount": None})
        else:  # steward: full directory (no amounts)
            for org in core.execute(
                "SELECT * FROM orgs WHERE type IN ('manufacturer','retailer') ORDER BY type,name").fetchall():
                carried = [r["code"] for r in core.execute(
                    "SELECT d.code FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                    "WHERE rs.retailer_org_id=? ORDER BY d.code", (org["id"],)).fetchall()] \
                    if org["type"] == "retailer" else []
                parties.append({"id": org["id"], "name": org["name"], "type": org["type"],
                                "party_type": "Manufacturer" if org["type"] == "manufacturer" else "Retailer",
                                "city": org["city"], "state": org["state"], "gstin": org["gstin"],
                                "designs_carried": carried, "designs_count": len(carried),
                                "bills": None, "amount": None})
        audit(core, user, "parties_view", "party", None, f"{len(parties)} parties")
        core.commit()
        return self._json(200, {"parties": parties})

    # ---- Business-style documents: settings, payments, estimates, challans, store -------
    def _public_store(self, core, org_id):
        org = core.execute("SELECT name, city, state FROM orgs WHERE id=? AND type='retailer'",
                           (org_id,)).fetchone()
        if not org:
            raise ApiError(404, "Store not found.")
        vault = db.connect_vault()
        try:
            listings = vault.execute(
                "SELECT design_id, online_price FROM online_listings WHERE org_id=? AND active=1",
                (org_id,)).fetchall()
        finally:
            vault.close()
        items = []
        for row in listings:
            d = core.execute("SELECT code, name, fabric, weave, colors FROM designs WHERE id=?",
                             (row["design_id"],)).fetchone()
            if d:
                items.append({**dict(d), "design_id": row["design_id"],
                              "online_price": float(row["online_price"]),
                              "colors": services.parse_colors(d["colors"])})
        return self._json(200, {"store": dict(org), "items": items})

    def _settings(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        if route == ["settings", "logo"] and method in ("POST", "DELETE"):
            if not (user["role"].endswith("_admin") or user["role"] == "steward"):
                raise ApiError(403, "Only organisation admins can change the company logo.")
            upload_dir = os.path.join(WEB_DIR, "uploads", "logos")
            cur_org = core.execute("SELECT logo_path FROM orgs WHERE id=?", (oid,)).fetchone()
            old_path = cur_org["logo_path"] if cur_org else ""
            if method == "DELETE":
                if old_path:
                    target = os.path.normpath(os.path.join(WEB_DIR, old_path))
                    if target.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target):
                        os.remove(target)
                core.execute("UPDATE orgs SET logo_path='' WHERE id=?", (oid,))
                audit(core, user, "logo_delete", "org", oid, "")
                core.commit()
                return self._json(200, {"ok": True, "logo_path": ""})
            data_url = body.get("image_data") or ""
            m = re.match(r"data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url, re.S)
            if not m:
                raise ApiError(400, "Upload a PNG, JPG or WebP logo.")
            ext = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "webp": "webp"}[m.group(1)]
            try:
                raw = base64.b64decode(m.group(2), validate=True)
            except Exception:
                raise ApiError(400, "Logo data is corrupt.")
            if not raw or len(raw) > 2_000_000:
                raise ApiError(400, "Logo must be between 1 byte and 2 MB.")
            os.makedirs(upload_dir, exist_ok=True)
            if old_path:
                target_old = os.path.normpath(os.path.join(WEB_DIR, old_path))
                if target_old.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target_old):
                    os.remove(target_old)
            filename = f"org-{oid}_{secrets.token_hex(4)}.{ext}"
            with open(os.path.join(upload_dir, filename), "wb") as fh:
                fh.write(raw)
            rel_path = f"uploads/logos/{filename}"
            core.execute("UPDATE orgs SET logo_path=? WHERE id=?", (rel_path, oid))
            audit(core, user, "logo_upload", "org", oid, filename)
            core.commit()
            return self._json(200, {"ok": True, "logo_path": rel_path})
        if method == "GET":
            org = core.execute("SELECT name, type, city, state, gstin, contact_name, contact_email, "
                               "contact_phone, logo_path FROM orgs WHERE id=?", (oid,)).fetchone()
            return self._json(200, {"settings": get_org_settings(core, oid), "org": dict(org)})
        if method in ("POST", "PUT"):
            if not (user["role"].endswith("_admin") or user["role"] == "steward"):
                raise ApiError(403, "Only organisation admins can change business settings.")
            currency = (body.get("currency") or "").upper()
            if currency in CURRENCY_SYMBOLS:
                set_org_setting(core, oid, "currency", currency)
                set_org_setting(core, oid, "currency_symbol", CURRENCY_SYMBOLS[currency])
                set_org_setting(core, oid, "currency_decimals",
                                "0" if currency in ("JPY", "KRW", "VND", "CLP") else "2")
            if body.get("gst_rate") not in (None, ""):
                try:
                    gr = float(body["gst_rate"])
                except Exception:
                    raise ApiError(400, "GST rate must be a number.")
                if gr < 0 or gr > 28:
                    raise ApiError(400, "GST rate must be between 0 and 28 (%).")
                set_org_setting(core, oid, "gst_rate", gr)
            for key in ("invoice_prefix", "default_payment_mode"):
                if body.get(key) not in (None, ""):
                    set_org_setting(core, oid, key, str(body[key]).strip()[:20])
            if body.get("invoice_format") not in (None, ""):
                fmt = str(body["invoice_format"]).strip().lower()
                if fmt not in ("thermal-80", "thermal-80-modern", "thermal-58", "a4", "a4-modern", "a5"):
                    raise ApiError(400, "Invoice format must be a thermal (80/58mm) or document (A4/A5) design.")
                set_org_setting(core, oid, "invoice_format", fmt)
            for key in ("invoice_printer", "barcode_printer"):
                if body.get(key) not in (None,):
                    set_org_setting(core, oid, key, str(body[key]).strip()[:80])
            if body.get("barcode_print_size") not in (None, ""):
                bsz = str(body["barcode_print_size"]).strip().lower()
                if bsz not in ("58x40", "50x30", "38x25"):
                    raise ApiError(400, "Barcode label size must be 58x40, 50x30 or 38x25 (mm).")
                set_org_setting(core, oid, "barcode_print_size", bsz)
            if body.get("barcode_print_type") not in (None, ""):
                bty = str(body["barcode_print_type"]).strip().lower()
                if bty not in ("single", "roll", "sheet"):
                    raise ApiError(400, "Barcode print type must be single, roll or sheet.")
                set_org_setting(core, oid, "barcode_print_type", bty)
            # business profile (own org only)
            org_fields = {k: body[k] for k in ("name", "city", "state", "gstin", "contact_phone", "contact_email")
                          if body.get(k)}
            if org_fields:
                cols = ", ".join(f"{k}=?" for k in org_fields)
                core.execute(f"UPDATE orgs SET {cols} WHERE id=?", (*org_fields.values(), oid))
            audit(core, user, "settings_update", "org", oid, currency or "profile")
            core.commit()
            org = core.execute("SELECT name, type, city, state, gstin, contact_name, contact_email, "
                               "contact_phone, logo_path FROM orgs WHERE id=?", (oid,)).fetchone()
            return self._json(200, {"ok": True, "settings": get_org_settings(core, oid), "org": dict(org)})
        raise ApiError(404, "Unknown settings endpoint.")

    def _payments(self, core, user, perms, method, body):
        oid = user["org_id"]
        vault = db.connect_vault()
        try:
            if method == "GET":
                return self._json(200, {"payments": rows_to_dicts(vault.execute(
                    "SELECT * FROM party_payments WHERE org_id=? ORDER BY entry_date DESC, id DESC LIMIT 200",
                    (oid,)).fetchall())})
            if method == "POST":
                kind = (body.get("kind") or "").strip().lower()
                if kind not in ("receipt", "payment", "expense", "income"):
                    raise ApiError(400, "kind must be receipt, payment, expense or income.")
                if kind in ("expense", "income"):
                    self._require(user, "finance_view")
                elif not (perms.get("pos_write") or perms.get("finance_view")):
                    raise ApiError(403, "Your role cannot record payments.")
                amount = round(num(body.get("amount")), 2)
                if amount <= 0:
                    raise ApiError(400, "Amount must be greater than zero.")
                mode = body.get("mode") or "Bank"
                bank_acct = "1000" if mode == "Cash" else "1010"
                entry_date = body.get("entry_date") or db.today_iso()
                party = (body.get("party_name") or "").strip()
                note = body.get("note", "")
                acct = (body.get("account_code") or "").strip()
                if kind == "receipt":
                    lines = [(bank_acct, amount, 0), ("1020", 0, amount)]
                elif kind == "payment":
                    lines = [("2000", amount, 0), (bank_acct, 0, amount)]
                elif kind == "expense":
                    if acct not in ("5200", "5300", "5400", "5500", "5900", "5100"):
                        acct = "5900"
                    lines = [(acct, amount, 0), (bank_acct, 0, amount)]
                else:
                    lines = [(bank_acct, amount, 0), ("4020", 0, amount)]
                jid = services.post_journal(vault, oid, entry_date,
                                            f"{kind.title()} · {party or note}", lines,
                                            source=f"payment_{kind}")
                cur = vault.execute(
                    "INSERT INTO party_payments(org_id,kind,party_name,amount,mode,account_code,"
                    "entry_date,note,journal_id,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, kind, party, amount, mode, acct, entry_date, note, jid, user["id"], db.now_iso()))
                vault.commit()
                audit(core, user, "payment_record", "party_payment", cur.lastrowid, f"{kind} {amount}")
                core.commit()
                return self._json(201, {"id": cur.lastrowid, "journal_id": jid, "kind": kind, "amount": amount})
        finally:
            vault.close()
        raise ApiError(404, "Unknown payments endpoint.")

    def _estimates(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        if method == "GET" and len(route) == 1:
            docs = rows_to_dicts(core.execute(
                "SELECT * FROM estimates WHERE org_id=? ORDER BY id DESC LIMIT 100", (oid,)).fetchall())
            for doc in docs:
                doc["items"] = rows_to_dicts(core.execute(
                    "SELECT ei.*, d.code, d.name FROM estimate_items ei JOIN designs d ON d.id=ei.design_id "
                    "WHERE ei.estimate_id=?", (doc["id"],)).fetchall())
                doc["total"] = round(sum(i["qty"] * i["unit_price"] for i in doc["items"]), 2)
            return self._json(200, {"estimates": docs})
        if method == "POST" and len(route) == 1:
            items = body.get("items") or []
            if not items:
                raise ApiError(400, "Add at least one item line.")
            dtype = (body.get("doc_type") or "estimate").lower()
            if dtype not in ("estimate", "quotation", "proforma"):
                raise ApiError(400, "doc_type must be estimate, quotation or proforma.")
            _n = core.execute("SELECT COUNT(*) c FROM estimates WHERE org_id=? AND doc_type=?",
                              (oid, dtype)).fetchone()["c"] + 1
            doc_no = f"{dtype[:3].upper()}-{date.today().strftime('%Y%m')}-{1000 + _n}"
            while core.execute("SELECT 1 FROM estimates WHERE org_id=? AND doc_no=?", (oid, doc_no)).fetchone():
                _n += 1
                doc_no = f"{dtype[:3].upper()}-{date.today().strftime('%Y%m')}-{1000 + _n}"
            cur = core.execute(
                "INSERT INTO estimates(org_id,doc_type,doc_no,party_name,doc_date,status,notes,created_by,created_at) "
                "VALUES (?,?,?,?,?, 'draft',?,?,?)",
                (oid, dtype, doc_no, body.get("party_name", ""), db.today_iso(),
                 body.get("notes", ""), user["id"], db.now_iso()))
            eid = cur.lastrowid
            for it in items:
                core.execute(
                    "INSERT INTO estimate_items(estimate_id,design_id,qty,unit_price) VALUES (?,?,?,?)",
                    (eid, integer(it.get("design_id")), num(it.get("qty")), num(it.get("unit_price"))))
            audit(core, user, "estimate_create", "estimate", eid, doc_no)
            core.commit()
            return self._json(201, {"id": eid, "doc_no": doc_no})
        if method == "POST" and len(route) == 3 and route[2] in ("status", "convert"):
            eid = integer(route[1])
            doc = core.execute("SELECT * FROM estimates WHERE id=? AND org_id=?", (eid, oid)).fetchone()
            if not doc:
                raise ApiError(404, "Document not found.")
            if route[2] == "status":
                core.execute("UPDATE estimates SET status=? WHERE id=?",
                             ((body.get("status") or "draft"), eid))
            else:
                if user["role"].startswith("retailer"):
                    for it in core.execute("SELECT * FROM estimate_items WHERE estimate_id=?", (eid,)).fetchall():
                        core.execute(
                            "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
                            "source,channel,status,note,created_by,created_at,updated_at) "
                            "VALUES (?,?, 'preorder',?,?,'estimate',?,'validated',?, ?,?,?)",
                            (oid, it["design_id"], it["qty"], db.today_iso(), "Store",
                             f"Estimate {doc['doc_no']} converted", user["id"], db.now_iso(), db.now_iso()))
                core.execute("UPDATE estimates SET status='converted' WHERE id=?", (eid,))
                audit(core, user, "estimate_convert", "estimate", eid, doc["doc_no"])
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown estimates endpoint.")

    def _challans(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        if method == "GET" and len(route) == 1:
            if user["role"].startswith("manufacturer"):
                q = "SELECT * FROM delivery_challans WHERE org_id=? ORDER BY id DESC LIMIT 100"
                docs = rows_to_dicts(core.execute(q, (oid,)).fetchall())
            elif user["role"].startswith("retailer"):
                docs = rows_to_dicts(core.execute(
                    "SELECT * FROM delivery_challans WHERE retailer_org_id=? ORDER BY id DESC LIMIT 100",
                    (oid,)).fetchall())
            else:
                docs = rows_to_dicts(core.execute(
                    "SELECT * FROM delivery_challans ORDER BY id DESC LIMIT 100").fetchall())
            for doc in docs:
                doc["items"] = rows_to_dicts(core.execute(
                    "SELECT ci.*, d.code, d.name FROM challan_items ci JOIN designs d ON d.id=ci.design_id "
                    "WHERE ci.challan_id=?", (doc["id"],)).fetchall())
            return self._json(200, {"challans": docs})
        if method == "POST" and len(route) == 1:
            self._require(user, "production_write")
            items = body.get("items") or []
            if not items:
                raise ApiError(400, "Add at least one item line.")
            kind = (body.get("kind") or "delivery").lower()
            if kind not in ("delivery", "jobwork"):
                raise ApiError(400, "kind must be delivery or jobwork.")
            prefix = "DC" if kind == "delivery" else "JW"
            _n = core.execute("SELECT COUNT(*) c FROM delivery_challans WHERE org_id=? AND kind=?",
                              (oid, kind)).fetchone()["c"] + 1
            challan_no = f"{prefix}-{date.today().strftime('%Y%m')}-{1000 + _n}"
            while core.execute("SELECT 1 FROM delivery_challans WHERE org_id=? AND challan_no=?",
                               (oid, challan_no)).fetchone():
                _n += 1
                challan_no = f"{prefix}-{date.today().strftime('%Y%m')}-{1000 + _n}"
            cur = core.execute(
                "INSERT INTO delivery_challans(org_id,kind,challan_no,party_name,retailer_org_id,"
                "challan_date,status,notes,created_by,created_at) VALUES (?,?,?,?,?,?, 'issued',?,?,?)",
                (oid, kind, challan_no, body.get("party_name", ""),
                 integer(body.get("retailer_org_id")) or None,
                 db.today_iso(), body.get("notes", ""),
                 user["id"], db.now_iso()))
            cid = cur.lastrowid
            for it in items:
                core.execute(
                    "INSERT INTO challan_items(challan_id,design_id,qty) VALUES (?,?,?)",
                    (cid, integer(it.get("design_id")), num(it.get("qty"))))
            audit(core, user, "challan_create", "challan", cid, challan_no)
            core.commit()
            return self._json(201, {"id": cid, "challan_no": challan_no})
        if method == "POST" and len(route) == 3 and route[2] in ("dispatch", "return"):
            self._require(user, "production_write")
            cid = integer(route[1])
            doc = core.execute("SELECT * FROM delivery_challans WHERE id=? AND org_id=?",
                               (cid, oid)).fetchone()
            if not doc:
                raise ApiError(404, "Challan not found.")
            dispatched = route[2] == "dispatch"
            for it in core.execute("SELECT * FROM challan_items WHERE challan_id=?", (cid,)).fetchall():
                delta = -float(it["qty"]) if dispatched else float(it["qty"])
                if dispatched:
                    core.execute("UPDATE challan_items SET returned_qty=0 WHERE id=?", (it["id"],))
                else:
                    core.execute("UPDATE challan_items SET returned_qty=? WHERE id=?",
                                 (float(it["qty"]), it["id"]))
                core.execute(
                    "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) "
                    "VALUES (?,'finished',?, ?, ?,?,?)",
                    (oid, it["design_id"], delta,
                     ("Dispatched on " if dispatched else "Returned from ") + doc["challan_no"],
                     doc["challan_no"], db.now_iso()))
                wh_adjust(core, oid, "finished", it["design_id"], delta)
            core.execute("UPDATE delivery_challans SET status=? WHERE id=?",
                         (("dispatched" if dispatched else "returned"), cid))
            audit(core, user, "challan_dispatch" if dispatched else "challan_return",
                  "challan", cid, doc["challan_no"])
            core.commit()
            return self._json(200, {"ok": True, "status": "dispatched" if dispatched else "returned"})
        raise ApiError(404, "Unknown challans endpoint.")

    # ---- Messaging: retailers <-> manufacturers (threaded, org-to-org) ------------------
    def _messages(self, core, user, perms, method, route, query, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        if method == "GET" and len(route) == 1:
            folder = query.get("folder", ["all"])[0]
            q = ("SELECT m.*, so.name sender_org, ro.name recipient_org "
                 "FROM messages m JOIN orgs so ON so.id=m.org_id JOIN orgs ro ON ro.id=m.recipient_org_id")
            p = []
            if not is_steward:
                q += " WHERE (m.org_id=? OR m.recipient_org_id=?)"
                p = [oid, oid]
                if folder == "inbox":
                    q += " AND m.recipient_org_id=?"
                    p.append(oid)
                elif folder == "sent":
                    q += " AND m.org_id=?"
                    p.append(oid)
            if query.get("thread_id"):
                q += (" AND " if p else " WHERE ") + "m.thread_id=?"
                p.append(integer(query["thread_id"][0]))
            q += " ORDER BY m.id ASC LIMIT 500"
            rows = rows_to_dicts(core.execute(q, p).fetchall())
            unread = core.execute(
                "SELECT COUNT(*) c FROM messages WHERE recipient_org_id=? AND is_read=0",
                (oid,)).fetchone()["c"] if not is_steward else 0
            return self._json(200, {"messages": rows, "unread_count": unread})
        if method == "POST" and len(route) == 3 and route[2] == "read":
            mid = integer(route[1])
            cur = core.execute(
                "UPDATE messages SET is_read=1 WHERE id=? AND recipient_org_id=?", (mid, oid))
            core.commit()
            if cur.rowcount == 0:
                raise ApiError(404, "Message not found for your organisation.")
            return self._json(200, {"ok": True})
        if method == "POST" and len(route) == 1:
            if is_steward:
                raise ApiError(403, "The platform steward oversees messaging but does not send business messages.")
            body_text = (body.get("body") or "").strip()
            if not body_text:
                raise ApiError(400, "Message text is required.")
            if len(body_text) > 2000:
                raise ApiError(400, "Message is too long (max 2000 characters).")
            my_type = user["org_type"] if "org_type" in user.keys() else perms["workspace"]
            thread_id = integer(body.get("thread_id") or 0)
            recipient_id = integer(body.get("recipient_org_id") or 0)
            subject = (body.get("subject") or "").strip()[:120]
            if thread_id:
                thread_rows = core.execute(
                    "SELECT * FROM messages WHERE thread_id=? ORDER BY id", (thread_id,)).fetchall()
                participants = set()
                for r in thread_rows:
                    participants.add(r["org_id"]); participants.add(r["recipient_org_id"])
                if oid not in participants:
                    raise ApiError(403, "You are not part of this conversation.")
                others = participants - {oid}
                if len(others) != 1:
                    raise ApiError(400, "Conversation participants are unclear.")
                recipient_id = others.pop()
                root = thread_rows[0]
                subject = subject or root["subject"] or "(No subject)"
            else:
                recip = core.execute("SELECT * FROM orgs WHERE id=?", (recipient_id,)).fetchone()
                if not recip:
                    raise ApiError(400, "Choose a recipient organisation.")
                if my_type == "retailer" and recip["type"] != "manufacturer":
                    raise ApiError(400, "Retailers message manufacturers. Choose a manufacturer organisation.")
                if my_type == "manufacturer" and recip["type"] != "retailer":
                    raise ApiError(400, "Manufacturers message retailers. Choose a retailer organisation.")
                if my_type == "manufacturer":
                    consent = analytics.consented_retailers(core)
                    identity_ok = consent.get(recipient_id, {}).get("identity", False)
                    prior = core.execute(
                        "SELECT 1 FROM messages WHERE org_id=? AND recipient_org_id=? LIMIT 1",
                        (recipient_id, oid)).fetchone()
                    if not identity_ok and not prior:
                        raise ApiError(403, "This retailer has not consented to identity visibility and "
                                            "has not messaged you yet. They must start the conversation.")
                subject = subject or "(No subject)"
            cur = core.execute(
                "INSERT INTO messages(org_id,recipient_org_id,sender_user_id,subject,body,thread_id,is_read,created_at) "
                "VALUES (?,?,?,?,?,?,0,?)",
                (oid, recipient_id, user["id"], subject, body_text, thread_id or 0, db.now_iso()))
            mid = cur.lastrowid
            if not thread_id:
                core.execute("UPDATE messages SET thread_id=? WHERE id=?", (mid, mid))
                thread_id = mid
            audit(core, user, "message_send", "message", mid, subject)
            core.commit()
            return self._json(201, {"id": mid, "thread_id": thread_id, "recipient_org_id": recipient_id})
        raise ApiError(404, "Unknown messages endpoint.")

    # ---- Wholesale billing: Manufacturer -> Retailer --------------------------------------
    # The shared invoice record holds only what both parties must know (items, qty,
    # wholesale unit price charged, totals, status). Manufacturer unit COST is used
    # for their COGS journal in their own Vault and is never stored on the shared
    # invoice, so the retailer can never see manufacturer margins. Retailer resale
    # prices/revenue likewise stay in the retailer Vault (POS) and never reach here.
    def _ws_serialize(self, core, row):
        d = dict(row)
        d["status"] = ("paid" if d.get("buyer_paid_at") else
                       "received" if d.get("received_at") else "issued")
        d["items"] = rows_to_dicts(core.execute(
            "SELECT wi.*, d.code, d.name FROM wholesale_invoice_items wi "
            "JOIN designs d ON d.id=wi.design_id WHERE wi.invoice_id=? ORDER BY wi.id",
            (d["id"],)).fetchall())
        return d

    def _ws_fetch(self, core, inv_id):
        return core.execute(
            "SELECT w.*, so.name seller_name, so.gstin seller_gstin, so.city seller_city, so.logo_path seller_logo_path, ro.name recipient_name FROM wholesale_invoices w "
            "JOIN orgs so ON so.id=w.org_id JOIN orgs ro ON ro.id=w.recipient_org_id WHERE w.id=?",
            (inv_id,)).fetchone()

    def _wholesale_invoices(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        base_q = ("SELECT w.*, so.name seller_name, so.gstin seller_gstin, so.city seller_city, so.logo_path seller_logo_path, ro.name recipient_name FROM wholesale_invoices w "
                  "JOIN orgs so ON so.id=w.org_id JOIN orgs ro ON ro.id=w.recipient_org_id")
        if method == "GET" and len(route) == 1:
            if is_steward:
                rows = core.execute(base_q + " ORDER BY w.id DESC LIMIT 200").fetchall()
            elif perms["workspace"] == "manufacturer":
                rows = core.execute(base_q + " WHERE w.org_id=? ORDER BY w.id DESC LIMIT 200", (oid,)).fetchall()
            elif perms["workspace"] == "retailer":
                rows = core.execute(base_q + " WHERE w.recipient_org_id=? ORDER BY w.id DESC LIMIT 200", (oid,)).fetchall()
            else:
                raise ApiError(403, "Wholesale invoices are between manufacturer and retailer accounts.")
            return self._json(200, {"invoices": [self._ws_serialize(core, r) for r in rows]})
        if method == "GET" and route == ["wholesale-invoices", "next-number"]:
            if perms["workspace"] != "manufacturer":
                raise ApiError(403, "Invoice numbers are generated for manufacturer accounts.")
            settings = get_org_settings(core, oid)
            prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
            n = core.execute("SELECT COUNT(*) c FROM wholesale_invoices WHERE org_id=?", (oid,)).fetchone()["c"] + 1
            invoice_no = f"{prefix}-WS-{1000 + n}"
            while core.execute("SELECT 1 FROM wholesale_invoices WHERE org_id=? AND invoice_no=?",
                               (oid, invoice_no)).fetchone():
                n += 1
                invoice_no = f"{prefix}-WS-{1000 + n}"
            return self._json(200, {"invoice_no": invoice_no, "invoice_date": db.today_iso()})
        if method == "GET" and len(route) == 2:
            inv = self._ws_fetch(core, integer(route[1]))
            if not inv or not (is_steward or inv["org_id"] == oid or inv["recipient_org_id"] == oid):
                raise ApiError(404, "Invoice not found.")
            return self._json(200, {"invoice": self._ws_serialize(core, inv)})
        if method == "POST" and len(route) == 1:
            if perms["workspace"] != "manufacturer":
                raise ApiError(403, "Wholesale invoices are issued by manufacturer accounts. "
                                    "Retailers bill their customers from POS Billing.")
            self._require(user, "catalogue_write")
            recipient_id = integer(body.get("recipient_org_id"))
            recip = core.execute("SELECT * FROM orgs WHERE id=? AND type='retailer'", (recipient_id,)).fetchone()
            if not recip:
                raise ApiError(400, "Choose a retailer organisation to bill.")
            consent = analytics.consented_retailers(core)
            prior = core.execute(
                "SELECT 1 FROM wholesale_invoices WHERE org_id=? AND recipient_org_id=? LIMIT 1",
                (oid, recipient_id)).fetchone()
            if not consent.get(recipient_id, {}).get("identity", False) and not prior:
                raise ApiError(403, "This retailer has not consented to identity visibility and has no prior "
                                    "billing relationship with you. They must contact you first.")
            items = body.get("items") or []
            if not items:
                raise ApiError(400, "Add at least one invoice line.")
            discount = num(body.get("discount"))
            subtotal = 0.0
            cost_total = 0.0
            lines = []
            for it in items:
                did = integer(it.get("design_id"))
                qty = num(it.get("qty"))
                design = core.execute("SELECT * FROM designs WHERE id=? AND org_id=?", (did, oid)).fetchone()
                if not design:
                    raise ApiError(400, "Each invoice line must be one of your own designs.")
                if qty <= 0:
                    raise ApiError(400, "Quantities must be greater than zero.")
                unit_price = num(it.get("unit_price"), float(design["wholesale_price"]))
                if unit_price < 0:
                    raise ApiError(400, "Unit prices cannot be negative.")
                batch_no = (it.get("batch_no") or "").strip().upper()
                if batch_no:
                    batch = core.execute(
                        "SELECT * FROM batches WHERE org_id=? AND batch_no=? AND item_type='finished' AND item_id=?",
                        (oid, batch_no, did)).fetchone()
                    if not batch:
                        raise ApiError(400, f"Batch {batch_no} not found for this design.")
                    if batch["qc_status"] != "passed":
                        raise ApiError(400, f"Batch {batch_no} has not passed QC ({batch['qc_status']}).")
                    already_billed = core.execute(
                        "SELECT COALESCE(SUM(qty),0) s FROM wholesale_invoice_items WHERE batch_no=? AND invoice_id IN "
                        "(SELECT id FROM wholesale_invoices WHERE org_id=?)", (batch_no, oid)).fetchone()["s"]
                    if float(already_billed) + qty > float(batch["qty"]) + 1e-9:
                        raise ApiError(400, f"Batch {batch_no} quantity exceeded ({float(already_billed):g} already invoiced).")
                subtotal += unit_price * qty
                cost_total += num(it.get("unit_cost")) * qty
                lines.append((did, qty, round(unit_price, 2), round(unit_price * qty, 2), batch_no))
            if discount < 0 or discount > subtotal:
                raise ApiError(400, "Discount cannot exceed the subtotal.")
            settings = get_org_settings(core, oid)
            try:
                gst_rate = float(settings.get("gst_rate", 5)) / 100.0
            except Exception:
                gst_rate = GST_RATE
            taxable = round(subtotal - discount, 2)
            tax = round(taxable * gst_rate, 2)
            total = round(taxable + tax, 2)
            prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
            n = core.execute("SELECT COUNT(*) c FROM wholesale_invoices WHERE org_id=?", (oid,)).fetchone()["c"] + 1
            invoice_no = f"{prefix}-WS-{1000 + n}"
            while core.execute("SELECT 1 FROM wholesale_invoices WHERE org_id=? AND invoice_no=?",
                               (oid, invoice_no)).fetchone():
                n += 1
                invoice_no = f"{prefix}-WS-{1000 + n}"
            inv_date = db.today_iso()  # automatic invoice date
            mode = normalize_payment_mode(body.get("payment_mode"), "Bank Transfer")
            cur = core.execute(
                "INSERT INTO wholesale_invoices(org_id,recipient_org_id,invoice_no,invoice_date,payment_mode,"
                "subtotal,discount,tax,total,notes,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (oid, recipient_id, invoice_no, inv_date, mode, round(subtotal, 2), round(discount, 2),
                 tax, total, body.get("notes", ""), user["id"], db.now_iso()))
            inv_id = cur.lastrowid
            for did, qty, up, lt, batch_no in lines:
                core.execute(
                    "INSERT INTO wholesale_invoice_items(invoice_id,design_id,qty,unit_price,line_total,batch_no) VALUES (?,?,?,?,?,?)",
                    (inv_id, did, qty, up, lt, batch_no))
            audit(core, user, "wholesale_invoice_create", "wholesale_invoice", inv_id, invoice_no)
            core.commit()
            vault = db.connect_vault()
            try:
                acct = "1000" if mode == "Cash" else "1010"
                services.post_journal(vault, oid, inv_date, f"Wholesale invoice {invoice_no} to {recip['name']}",
                                      [(acct if mode in ("Cash", "Bank Transfer") and body.get("record_payment_now") else "1020", total, 0),
                                       ("4000", 0, taxable), ("2010", 0, tax)],
                                      source="wholesale_sale", source_id=inv_id)
                if cost_total > 0:
                    services.post_journal(vault, oid, inv_date, f"Wholesale COGS {invoice_no}",
                                          [("5000", round(cost_total, 2), 0), ("1110", 0, round(cost_total, 2))],
                                          source="wholesale_cogs", source_id=inv_id)
                vault.commit()
            finally:
                vault.close()
            return self._json(201, {"invoice": self._ws_serialize(core, self._ws_fetch(core, inv_id))})
        if method == "POST" and len(route) == 3 and route[2] in ("receive", "pay"):
            inv = self._ws_fetch(core, integer(route[1]))
            if not inv or not (is_steward or inv["org_id"] == oid or inv["recipient_org_id"] == oid):
                raise ApiError(404, "Invoice not found.")
            inv_id = inv["id"]
            total = float(inv["total"])
            mode = normalize_payment_mode(body.get("payment_mode") or inv["payment_mode"], "Bank Transfer")
            pay_ref = (body.get("payment_ref") or "").strip()[:60]
            pay_date = parse_payment_date(body.get("payment_date") or "")
            bank_acct = "1000" if mode == "Cash" else "1010"
            if route[2] == "receive":
                if inv["recipient_org_id"] != oid:
                    raise ApiError(403, "Only the billed retailer can confirm receipt.")
                if inv["received_at"]:
                    raise ApiError(409, "This invoice has already been received.")
                core.execute("UPDATE wholesale_invoices SET received_at=? WHERE id=?", (db.now_iso(), inv_id))
                for it in core.execute("SELECT * FROM wholesale_invoice_items WHERE invoice_id=?", (inv_id,)).fetchall():
                    core.execute(
                        "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
                        "VALUES (?,?,?,5,?) ON CONFLICT(retailer_org_id,design_id) "
                        "DO UPDATE SET qty_on_hand=retail_stock.qty_on_hand+excluded.qty_on_hand, updated_at=excluded.updated_at",
                        (oid, it["design_id"], integer(it["qty"]), db.now_iso()))
                    wh_adjust(core, oid, "retail", it["design_id"], float(it["qty"]))
                core.commit()
                vault = db.connect_vault()
                try:
                    services.post_journal(vault, oid, db.today_iso(),
                                          f"Wholesale purchase {inv['invoice_no']} from {inv['seller_name']}",
                                          [("1120", total, 0), ("2000", 0, total)],
                                          source="wholesale_purchase", source_id=inv_id)
                    for it in core.execute("SELECT * FROM wholesale_invoice_items WHERE invoice_id=?", (inv_id,)).fetchall():
                        vault.execute(
                            "INSERT INTO retail_prices(retailer_org_id,design_id,retail_price,unit_cost,effective_from,updated_at) "
                            "VALUES (?,?,?,?,?,?) ON CONFLICT(retailer_org_id,design_id) "
                            "DO UPDATE SET unit_cost=excluded.unit_cost, updated_at=excluded.updated_at",
                            (oid, it["design_id"], float(it["unit_price"]), float(it["unit_price"]),
                             db.today_iso(), db.now_iso()))
                    vault.commit()
                finally:
                    vault.close()
                audit(core, user, "wholesale_invoice_receive", "wholesale_invoice", inv_id, inv["invoice_no"])
                core.commit()
            else:  # pay: recipient records payment out; seller records money in
                vault = db.connect_vault()
                try:
                    if inv["recipient_org_id"] == oid:
                        if inv["buyer_paid_at"]:
                            raise ApiError(409, "You have already recorded payment for this invoice.")
                        core.execute("UPDATE wholesale_invoices SET buyer_paid_at=?, buyer_paid_mode=?, buyer_paid_ref=? WHERE id=?",
                                     (db.now_iso(), mode, pay_ref, inv_id))
                        services.post_journal(vault, oid, pay_date,
                                              f"Payment for {inv['invoice_no']} ({inv['seller_name']}) · {mode}" + (f" · Ref {pay_ref}" if pay_ref else ""),
                                              [("2000", total, 0), (bank_acct, 0, total)],
                                              source="wholesale_payment", source_id=inv_id)
                    elif inv["org_id"] == oid:
                        if inv["seller_paid_recorded_at"]:
                            raise ApiError(409, "Receipt of payment already recorded for this invoice.")
                        core.execute("UPDATE wholesale_invoices SET seller_paid_recorded_at=?, seller_paid_mode=?, seller_paid_ref=? WHERE id=?",
                                     (db.now_iso(), mode, pay_ref, inv_id))
                        services.post_journal(vault, oid, pay_date,
                                              f"Payment received {inv['invoice_no']} ({inv['recipient_name']}) · {mode}" + (f" · Ref {pay_ref}" if pay_ref else ""),
                                              [(bank_acct, total, 0), ("1020", 0, total)],
                                              source="wholesale_receipt", source_id=inv_id)
                    else:
                        raise ApiError(403, "Only the two parties to this invoice can record payment.")
                    vault.commit()
                finally:
                    vault.close()
                audit(core, user, "wholesale_invoice_pay", "wholesale_invoice", inv_id, inv["invoice_no"])
                core.commit()
            return self._json(200, {"invoice": self._ws_serialize(core, self._ws_fetch(core, inv_id))})
        raise ApiError(404, "Unknown wholesale-invoices endpoint.")

    # ---- Credit notes: wholesale (seller->retailer) -------------------------------------
    def _ws_credit_serialize(self, core, row):
        d = dict(row)
        d["status"] = "accepted" if d.get("accepted_at") else "issued"
        d["items"] = rows_to_dicts(core.execute(
            "SELECT ci.*, d.code, d.name FROM wholesale_credit_note_items ci "
            "JOIN designs d ON d.id=ci.design_id WHERE ci.credit_note_id=? ORDER BY ci.id",
            (d["id"],)).fetchall())
        return d

    def _wholesale_credit_notes(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        base_q = ("SELECT cn.*, so.name seller_name, ro.name recipient_name FROM wholesale_credit_notes cn "
                  "JOIN orgs so ON so.id=cn.org_id JOIN orgs ro ON ro.id=cn.recipient_org_id")
        if method == "GET" and len(route) == 1:
            if is_steward:
                rows = core.execute(base_q + " ORDER BY cn.id DESC LIMIT 200").fetchall()
            elif perms["workspace"] == "manufacturer":
                rows = core.execute(base_q + " WHERE cn.org_id=? ORDER BY cn.id DESC LIMIT 200", (oid,)).fetchall()
            elif perms["workspace"] == "retailer":
                rows = core.execute(base_q + " WHERE cn.recipient_org_id=? ORDER BY cn.id DESC LIMIT 200", (oid,)).fetchall()
            else:
                raise ApiError(403, "Credit notes are between manufacturer and retailer accounts.")
            return self._json(200, {"credit_notes": [self._ws_credit_serialize(core, r) for r in rows]})
        if method == "POST" and len(route) == 1:
            if perms["workspace"] != "manufacturer":
                raise ApiError(403, "Wholesale credit notes are issued by the manufacturer (seller).")
            self._require(user, "catalogue_write")
            inv = self._ws_fetch(core, integer(body.get("wholesale_invoice_id")))
            if not inv or inv["org_id"] != oid:
                raise ApiError(404, "Invoice not found for your organisation.")
            inv_items = {r["design_id"]: r for r in core.execute(
                "SELECT * FROM wholesale_invoice_items WHERE invoice_id=?", (inv["id"],)).fetchall()}
            already = {}
            for r in core.execute(
                "SELECT ci.design_id, SUM(ci.qty) q FROM wholesale_credit_note_items ci "
                "JOIN wholesale_credit_notes cn ON cn.id=ci.credit_note_id "
                "WHERE cn.wholesale_invoice_id=? GROUP BY ci.design_id", (inv["id"],)).fetchall():
                already[r["design_id"]] = float(r["q"])
            items_in = body.get("items") or []
            if not items_in:
                raise ApiError(400, "Add at least one credit line.")
            lines = []
            subtotal = 0.0
            for it in items_in:
                did = integer(it.get("design_id"))
                qty = num(it.get("qty"))
                if did not in inv_items:
                    raise ApiError(400, "Each credit line must be a design on the original invoice.")
                if qty <= 0:
                    raise ApiError(400, "Quantities must be greater than zero.")
                if already.get(did, 0) + qty > float(inv_items[did]["qty"]) + 1e-9:
                    raise ApiError(400, f"Credit quantity for design {did} exceeds the invoiced quantity.")
                price = float(inv_items[did]["unit_price"])
                subtotal += price * qty
                lines.append((did, qty, price, round(price * qty, 2)))
            settings = get_org_settings(core, oid)
            try:
                gst_rate = float(settings.get("gst_rate", 5)) / 100.0
            except Exception:
                gst_rate = GST_RATE
            tax = round(subtotal * gst_rate, 2)
            total = round(subtotal + tax, 2)
            prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
            n = core.execute("SELECT COUNT(*) c FROM wholesale_credit_notes WHERE org_id=?", (oid,)).fetchone()["c"] + 1
            credit_no = f"{prefix}-CN-{1000 + n}"
            while core.execute("SELECT 1 FROM wholesale_credit_notes WHERE org_id=? AND credit_no=?",
                               (oid, credit_no)).fetchone():
                n += 1
                credit_no = f"{prefix}-CN-{1000 + n}"
            goods_returned = 1 if body.get("goods_returned") else 0
            cdate = db.today_iso()  # automatic document date
            cur = core.execute(
                "INSERT INTO wholesale_credit_notes(org_id,recipient_org_id,wholesale_invoice_id,credit_no,"
                "credit_date,reason,goods_returned,subtotal,tax,total,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (oid, inv["recipient_org_id"], inv["id"], credit_no, cdate,
                 (body.get("reason") or "").strip(), goods_returned, round(subtotal, 2), tax, total,
                 user["id"], db.now_iso()))
            cn_id = cur.lastrowid
            for did, qty, price, lt in lines:
                core.execute(
                    "INSERT INTO wholesale_credit_note_items(credit_note_id,design_id,qty,unit_price,line_total) VALUES (?,?,?,?,?)",
                    (cn_id, did, qty, price, lt))
                if goods_returned:
                    core.execute(
                        "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) "
                        "VALUES (?,'finished',?, ?, ?,?,?)",
                        (oid, did, float(qty), f"Sales return {credit_no}", credit_no, db.now_iso()))
                    wh_adjust(core, oid, "finished", did, float(qty))
            audit(core, user, "wholesale_credit_create", "wholesale_credit_note", cn_id, credit_no)
            core.commit()
            vault = db.connect_vault()
            try:
                services.post_journal(vault, oid, cdate,
                                      f"Credit note {credit_no} against {inv['invoice_no']}",
                                      [("4000", round(subtotal, 2), 0), ("2010", tax, 0), ("1020", 0, total)],
                                      source="wholesale_credit", source_id=cn_id)
                vault.commit()
            finally:
                vault.close()
            row = core.execute(base_q + " WHERE cn.id=?", (cn_id,)).fetchone()
            return self._json(201, {"credit_note": self._ws_credit_serialize(core, row)})
        if method == "POST" and len(route) == 3 and route[2] == "accept":
            cn = core.execute(base_q + " WHERE cn.id=?", (integer(route[1]),)).fetchone()
            if not cn or cn["recipient_org_id"] != oid:
                raise ApiError(404, "Credit note not found for your organisation.")
            if cn["accepted_at"]:
                raise ApiError(409, "This credit note has already been accepted.")
            core.execute("UPDATE wholesale_credit_notes SET accepted_at=? WHERE id=?", (db.now_iso(), cn["id"]))
            vault = db.connect_vault()
            try:
                services.post_journal(vault, oid, db.today_iso(),
                                      f"Credit note {cn['credit_no']} from {cn['seller_name']}",
                                      [("2000", float(cn["total"]), 0), ("1120", 0, float(cn["total"]))],
                                      source="wholesale_credit_accept", source_id=cn["id"])
                vault.commit()
            finally:
                vault.close()
            if cn["goods_returned"]:
                for it in core.execute("SELECT * FROM wholesale_credit_note_items WHERE credit_note_id=?",
                                       (cn["id"],)).fetchall():
                    core.execute(
                        "UPDATE retail_stock SET qty_on_hand=MAX(qty_on_hand-?,0), updated_at=? "
                        "WHERE retailer_org_id=? AND design_id=?",
                        (integer(it["qty"]), db.now_iso(), oid, it["design_id"]))
                    wh_adjust(core, oid, "retail", it["design_id"], -float(it["qty"]))
                    core.execute(
                        "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) "
                        "VALUES (?,'retail',?, ?, ?,?,?)",
                        (oid, it["design_id"], -float(it["qty"]), f"Returned on credit note {cn['credit_no']}",
                         cn["credit_no"], db.now_iso()))
            audit(core, user, "wholesale_credit_accept", "wholesale_credit_note", cn["id"], cn["credit_no"])
            core.commit()
            row = core.execute(base_q + " WHERE cn.id=?", (cn["id"],)).fetchone()
            return self._json(200, {"credit_note": self._ws_credit_serialize(core, row)})
        raise ApiError(404, "Unknown wholesale-credit-notes endpoint.")

    # ---- Purchase orders: retailer -> manufacturer (finished designs) ---------------------
    def _mpo_serialize(self, core, row):
        d = dict(row)
        d["items"] = rows_to_dicts(core.execute(
            "SELECT i.design_id, d.code design_code, d.name design_name, i.qty, i.unit_rate, i.line_total "
            "FROM mfr_purchase_order_items i JOIN designs d ON d.id=i.design_id WHERE i.po_id=? ORDER BY i.id",
            (d["id"],)).fetchall())
        d["total"] = round(sum(i["line_total"] for i in d["items"]), 2)
        return d

    def _mpo_fetch(self, core, po_id):
        return core.execute(
            "SELECT po.*, ro.name retailer_name, mo.name manufacturer_name "
            "FROM mfr_purchase_orders po JOIN orgs ro ON ro.id=po.retailer_org_id "
            "JOIN orgs mo ON mo.id=po.manufacturer_org_id WHERE po.id=?", (po_id,)).fetchone()

    def _mfr_purchase_orders(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        base_q = ("SELECT po.*, ro.name retailer_name, mo.name manufacturer_name "
                  "FROM mfr_purchase_orders po JOIN orgs ro ON ro.id=po.retailer_org_id "
                  "JOIN orgs mo ON mo.id=po.manufacturer_org_id")
        if method == "GET" and len(route) == 1:
            if is_steward:
                rows = core.execute(base_q + " ORDER BY po.id DESC LIMIT 200").fetchall()
            elif perms["workspace"] == "retailer":
                rows = core.execute(base_q + " WHERE po.retailer_org_id=? ORDER BY po.id DESC LIMIT 200", (oid,)).fetchall()
            elif perms["workspace"] == "manufacturer":
                rows = core.execute(base_q + " WHERE po.manufacturer_org_id=? ORDER BY po.id DESC LIMIT 200", (oid,)).fetchall()
            else:
                raise ApiError(403, "Purchase orders are between retailer and manufacturer accounts.")
            return self._json(200, {"purchase_orders": [self._mpo_serialize(core, r) for r in rows]})
        if method == "GET" and len(route) == 2:
            po = self._mpo_fetch(core, integer(route[1]))
            if not po or not (is_steward or po["retailer_org_id"] == oid or po["manufacturer_org_id"] == oid):
                raise ApiError(404, "Purchase order not found.")
            return self._json(200, {"purchase_order": self._mpo_serialize(core, po)})
        if method == "POST" and len(route) == 1:
            if perms["workspace"] != "retailer":
                raise ApiError(403, "Purchase orders to manufacturers are issued by retailer accounts.")
            mfr_id = integer(body.get("manufacturer_org_id"))
            mfr = core.execute("SELECT * FROM orgs WHERE id=? AND type='manufacturer'", (mfr_id,)).fetchone()
            if not mfr:
                raise ApiError(400, "Choose a manufacturer organisation to order from.")
            items = body.get("items") or []
            if not items:
                raise ApiError(400, "Add at least one PO line.")
            lines = []
            subtotal = 0.0
            for it in items:
                did = integer(it.get("design_id"))
                qty = num(it.get("qty"))
                design = core.execute("SELECT * FROM designs WHERE id=? AND org_id=?", (did, mfr_id)).fetchone()
                if not design:
                    raise ApiError(400, "Each PO line must be a catalogue design of the chosen manufacturer.")
                if qty <= 0:
                    raise ApiError(400, "Quantities must be greater than zero.")
                rate = num(it.get("unit_rate"), float(design["wholesale_price"]))
                if rate < 0:
                    raise ApiError(400, "Unit rates cannot be negative.")
                subtotal += rate * qty
                lines.append((did, qty, round(rate, 2), round(rate * qty, 2)))
            expected = (body.get("expected_date") or "").strip()
            if expected and not re.match(r"^\d{4}-\d{2}-\d{2}$", expected):
                raise ApiError(400, "Expected delivery date must be YYYY-MM-DD.")
            _n = core.execute("SELECT COUNT(*) c FROM mfr_purchase_orders WHERE retailer_org_id=?",
                              (oid,)).fetchone()["c"] + 1
            po_no = f"PO-{date.today().strftime('%Y%m')}-{1000 + _n}"
            while core.execute("SELECT 1 FROM mfr_purchase_orders WHERE retailer_org_id=? AND po_no=?",
                               (oid, po_no)).fetchone():
                _n += 1
                po_no = f"PO-{date.today().strftime('%Y%m')}-{1000 + _n}"
            cur = core.execute(
                "INSERT INTO mfr_purchase_orders(retailer_org_id,manufacturer_org_id,po_no,order_date,"
                "expected_date,status,notes,created_by,created_at) VALUES (?,?,?,?,?, 'pending',?,?,?)",
                (oid, mfr_id, po_no, db.today_iso(), expected,
                 (body.get("notes") or "").strip()[:500], user["id"], db.now_iso()))
            po_id = cur.lastrowid
            for did, qty, rate, lt in lines:
                core.execute(
                    "INSERT INTO mfr_purchase_order_items(po_id,design_id,qty,unit_rate,line_total) "
                    "VALUES (?,?,?,?,?)", (po_id, did, qty, rate, lt))
            audit(core, user, "mfr_purchase_order_create", "mfr_purchase_order", po_id, po_no)
            core.commit()
            return self._json(201, {"purchase_order": self._mpo_serialize(core, self._mpo_fetch(core, po_id))})
        if method == "POST" and len(route) == 3 and route[2] in ("accept", "reject", "cancel", "convert"):
            po = self._mpo_fetch(core, integer(route[1]))
            if not po or not (is_steward or po["retailer_org_id"] == oid or po["manufacturer_org_id"] == oid):
                raise ApiError(404, "Purchase order not found.")
            action = route[2]
            resp_note = (body.get("response_note") or body.get("reason") or "").strip()[:500]
            if action in ("accept", "reject", "convert"):
                if po["manufacturer_org_id"] != oid and not is_steward:
                    raise ApiError(403, "Only the manufacturer this PO was sent to can respond to it.")
            if action == "accept":
                if po["status"] != "pending":
                    raise ApiError(409, f"This purchase order is {po['status']} and can no longer be accepted.")
                core.execute("UPDATE mfr_purchase_orders SET status='accepted', response_note=? WHERE id=?",
                             (resp_note, po["id"]))
                audit(core, user, "mfr_purchase_order_accept", "mfr_purchase_order", po["id"], po["po_no"])
                core.commit()
                return self._json(200, {"purchase_order": self._mpo_serialize(core, self._mpo_fetch(core, po["id"]))})
            if action == "reject":
                if po["status"] != "pending":
                    raise ApiError(409, f"This purchase order is {po['status']} and can no longer be rejected.")
                core.execute("UPDATE mfr_purchase_orders SET status='rejected', response_note=? WHERE id=?",
                             (resp_note, po["id"]))
                audit(core, user, "mfr_purchase_order_reject", "mfr_purchase_order", po["id"], po["po_no"])
                core.commit()
                return self._json(200, {"purchase_order": self._mpo_serialize(core, self._mpo_fetch(core, po["id"]))})
            if action == "cancel":
                if po["retailer_org_id"] != oid and not is_steward:
                    raise ApiError(403, "Only the retailer who issued this PO can cancel it.")
                if po["status"] not in ("pending", "accepted"):
                    raise ApiError(409, f"This purchase order is {po['status']} and can no longer be cancelled.")
                core.execute("UPDATE mfr_purchase_orders SET status='cancelled', response_note=? WHERE id=?",
                             (resp_note, po["id"]))
                audit(core, user, "mfr_purchase_order_cancel", "mfr_purchase_order", po["id"], po["po_no"])
                core.commit()
                return self._json(200, {"purchase_order": self._mpo_serialize(core, self._mpo_fetch(core, po["id"]))})
            # convert: accepted PO -> wholesale invoice (retailer-initiated contact,
            # so the usual consent/prior-relationship gate is already satisfied by the PO)
            if po["status"] != "accepted":
                raise ApiError(409, f"Only an accepted purchase order can be converted to a wholesale bill (current status: {po['status']}).")
            self._require(user, "catalogue_write")
            mfr_id = po["manufacturer_org_id"]
            items = core.execute("SELECT * FROM mfr_purchase_order_items WHERE po_id=? ORDER BY id",
                                 (po["id"],)).fetchall()
            if not items:
                raise ApiError(400, "This purchase order has no lines.")
            subtotal = round(sum(float(i["qty"]) * float(i["unit_rate"]) for i in items), 2)
            settings = get_org_settings(core, mfr_id)
            try:
                gst_rate = float(settings.get("gst_rate", 5)) / 100.0
            except Exception:
                gst_rate = GST_RATE
            tax = round(subtotal * gst_rate, 2)
            total = round(subtotal + tax, 2)
            prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
            _n = core.execute("SELECT COUNT(*) c FROM wholesale_invoices WHERE org_id=?", (mfr_id,)).fetchone()["c"] + 1
            invoice_no = f"{prefix}-WS-{1000 + _n}"
            while core.execute("SELECT 1 FROM wholesale_invoices WHERE org_id=? AND invoice_no=?",
                               (mfr_id, invoice_no)).fetchone():
                _n += 1
                invoice_no = f"{prefix}-WS-{1000 + _n}"
            inv_date = db.today_iso()
            mode = normalize_payment_mode(body.get("payment_mode"), "Bank Transfer")
            cur = core.execute(
                "INSERT INTO wholesale_invoices(org_id,recipient_org_id,invoice_no,invoice_date,payment_mode,"
                "subtotal,discount,tax,total,notes,created_by,created_at) VALUES (?,?,?,?,?,0,?,?,?,?,?,?)",
                (mfr_id, po["retailer_org_id"], invoice_no, inv_date, mode, subtotal, tax, total,
                 f"Converted from purchase order {po['po_no']}", user["id"], db.now_iso()))
            inv_id = cur.lastrowid
            for it in items:
                core.execute(
                    "INSERT INTO wholesale_invoice_items(invoice_id,design_id,qty,unit_price,line_total,batch_no) "
                    "VALUES (?,?,?,?,?,?)",
                    (inv_id, it["design_id"], it["qty"], it["unit_rate"], it["line_total"], ""))
            core.execute("UPDATE mfr_purchase_orders SET status='invoiced', wholesale_invoice_id=? WHERE id=?",
                         (inv_id, po["id"]))
            audit(core, user, "mfr_purchase_order_convert", "mfr_purchase_order", po["id"], po["po_no"] + " -> " + invoice_no)
            core.commit()
            vault = db.connect_vault()
            try:
                services.post_journal(vault, mfr_id, inv_date, f"Wholesale invoice {invoice_no} (PO {po['po_no']})",
                                      [("1020", total, 0), ("4000", 0, subtotal), ("2010", 0, tax)],
                                      source="wholesale_sale", source_id=inv_id)
                vault.commit()
            finally:
                vault.close()
            return self._json(201, {"purchase_order": self._mpo_serialize(core, self._mpo_fetch(core, po["id"])),
                                     "invoice": self._ws_serialize(core, self._ws_fetch(core, inv_id))})
        raise ApiError(404, "Unknown mfr-purchase-orders endpoint.")

    # ---- Warehouses, locations & stock transfers -------------------------------------------
    def _warehouses(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        if method == "GET" and len(route) == 1:
            if not (perms.get("inventory_write") or is_steward):
                raise ApiError(403, "Your role cannot view warehouses.")
            out = []
            for w in core.execute("SELECT * FROM warehouses WHERE org_id=? ORDER BY is_default DESC, name",
                                  (oid,)).fetchall():
                d = dict(w)
                d["locations"] = rows_to_dicts(core.execute(
                    "SELECT * FROM stock_locations WHERE warehouse_id=? ORDER BY name", (w["id"],)).fetchall())
                d["stock_units"] = core.execute(
                    "SELECT COALESCE(SUM(qty),0) s FROM warehouse_stock WHERE warehouse_id=?", (w["id"],)).fetchone()["s"]
                out.append(d)
            return self._json(200, {"warehouses": out})
        if method == "GET" and len(route) == 3 and route[2] == "stock":
            if not (perms.get("inventory_write") or is_steward):
                raise ApiError(403, "Your role cannot view warehouse stock.")
            wid = integer(route[1])
            wh = core.execute("SELECT * FROM warehouses WHERE id=? AND org_id=?", (wid, oid)).fetchone()
            if not wh:
                raise ApiError(404, "Warehouse not found.")
            mats = {r["id"]: r for r in core.execute("SELECT id, code, name FROM raw_materials WHERE org_id=?", (oid,)).fetchall()}
            designs = {r["id"]: r for r in core.execute("SELECT id, code, name FROM designs").fetchall()}
            rows = []
            for r in core.execute(
                "SELECT ws.*, sl.name location_name FROM warehouse_stock ws "
                "LEFT JOIN stock_locations sl ON sl.id=ws.location_id WHERE ws.warehouse_id=? ORDER BY ws.item_type, ws.item_id",
                (wid,)).fetchall():
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs.get(r["item_id"])
                rows.append({**dict(r), "item_code": item["code"] if item else "",
                             "item_name": item["name"] if item else ""})
            return self._json(200, {"warehouse": dict(wh), "stock": rows})
        if method == "POST" and len(route) == 1:
            self._require(user, "inventory_write")
            name = (body.get("name") or "").strip()
            if not name:
                raise ApiError(400, "Warehouse name is required.")
            is_def = 1 if body.get("is_default") else 0
            try:
                cur = core.execute(
                    "INSERT INTO warehouses(org_id,name,code,city,address,wh_type,is_default,active,created_at) "
                    "VALUES (?,?,?,?,?,?,?,1,?)",
                    (oid, name, (body.get("code") or "").strip(), body.get("city", ""),
                     body.get("address", ""), body.get("wh_type") or "godown", is_def, db.now_iso()))
            except Exception:
                raise ApiError(409, "A warehouse with this name already exists.")
            if is_def:
                core.execute("UPDATE warehouses SET is_default=0 WHERE org_id=? AND id<>?", (oid, cur.lastrowid))
            audit(core, user, "warehouse_create", "warehouse", cur.lastrowid, name)
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        if method == "POST" and len(route) == 3 and route[2] == "locations":
            self._require(user, "inventory_write")
            wid = integer(route[1])
            wh = core.execute("SELECT * FROM warehouses WHERE id=? AND org_id=?", (wid, oid)).fetchone()
            if not wh:
                raise ApiError(404, "Warehouse not found.")
            name = (body.get("name") or "").strip()
            if not name:
                raise ApiError(400, "Location name (rack/bin) is required.")
            try:
                cur = core.execute(
                    "INSERT INTO stock_locations(org_id,warehouse_id,name,code) VALUES (?,?,?,?)",
                    (oid, wid, name, (body.get("code") or "").strip()))
            except Exception:
                raise ApiError(409, "A location with this name already exists in that warehouse.")
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        raise ApiError(404, "Unknown warehouses endpoint.")

    def _stock_transfers(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        if method == "GET" and len(route) == 1:
            if not (perms.get("inventory_write") or user["role"] == "steward"):
                raise ApiError(403, "Your role cannot view transfers.")
            out = []
            for tr in core.execute(
                "SELECT t.*, wf.name from_name, wt.name to_name FROM stock_transfers t "
                "JOIN warehouses wf ON wf.id=t.from_warehouse_id JOIN warehouses wt ON wt.id=t.to_warehouse_id "
                "WHERE t.org_id=? ORDER BY t.id DESC LIMIT 100", (oid,)).fetchall():
                d = dict(tr)
                d["items"] = rows_to_dicts(core.execute(
                    "SELECT * FROM stock_transfer_items WHERE transfer_id=?", (tr["id"],)).fetchall())
                out.append(d)
            return self._json(200, {"transfers": out})
        if method == "POST" and len(route) == 1:
            self._require(user, "inventory_write")
            from_id = integer(body.get("from_warehouse_id"))
            to_id = integer(body.get("to_warehouse_id"))
            if not from_id or not to_id or from_id == to_id:
                raise ApiError(400, "Choose different source and destination warehouses.")
            for wid in (from_id, to_id):
                if not core.execute("SELECT 1 FROM warehouses WHERE id=? AND org_id=? AND active=1",
                                    (wid, oid)).fetchone():
                    raise ApiError(400, "Both warehouses must belong to your organisation.")
            items_in = body.get("items") or []
            if not items_in:
                raise ApiError(400, "Add at least one transfer line.")
            lines = []
            for it in items_in:
                itype = (it.get("item_type") or "").strip()
                iid = integer(it.get("item_id"))
                qty = num(it.get("qty"))
                if qty <= 0:
                    raise ApiError(400, "Transfer quantities must be greater than zero.")
                if itype == "raw":
                    if perms["workspace"] != "manufacturer" or not core.execute(
                            "SELECT 1 FROM raw_materials WHERE id=? AND org_id=?", (iid, oid)).fetchone():
                        raise ApiError(400, "Raw material line must be one of your materials.")
                elif itype == "finished":
                    if perms["workspace"] != "manufacturer" or not core.execute(
                            "SELECT 1 FROM designs WHERE id=? AND org_id=?", (iid, oid)).fetchone():
                        raise ApiError(400, "Finished line must be one of your designs.")
                elif itype == "retail":
                    if perms["workspace"] != "retailer" or not core.execute(
                            "SELECT 1 FROM designs WHERE id=?", (iid,)).fetchone():
                        raise ApiError(400, "Retail line must be a catalogue design.")
                else:
                    raise ApiError(400, "item_type must be raw, finished or retail.")
                from_loc = integer(it.get("from_location_id")) or None
                to_loc = integer(it.get("to_location_id")) or None
                if from_loc and not core.execute(
                        "SELECT 1 FROM stock_locations WHERE id=? AND warehouse_id=?", (from_loc, from_id)).fetchone():
                    raise ApiError(400, "Source location does not belong to the source warehouse.")
                if to_loc and not core.execute(
                        "SELECT 1 FROM stock_locations WHERE id=? AND warehouse_id=?", (to_loc, to_id)).fetchone():
                    raise ApiError(400, "Destination location does not belong to the destination warehouse.")
                if from_loc:
                    avail = core.execute(
                        "SELECT COALESCE(SUM(qty),0) s FROM warehouse_stock WHERE org_id=? AND warehouse_id=? "
                        "AND location_id=? AND item_type=? AND item_id=?", (oid, from_id, from_loc, itype, iid)).fetchone()["s"]
                else:
                    avail = core.execute(
                        "SELECT COALESCE(SUM(qty),0) s FROM warehouse_stock WHERE org_id=? AND warehouse_id=? "
                        "AND item_type=? AND item_id=?", (oid, from_id, itype, iid)).fetchone()["s"]
                if float(avail) < qty:
                    raise ApiError(400, f"Insufficient stock at source warehouse for item {iid} "
                                        f"({float(avail):g} available, {qty:g} requested).")
                lines.append((itype, iid, qty, from_loc, to_loc))
            n = core.execute("SELECT COUNT(*) c FROM stock_transfers WHERE org_id=?", (oid,)).fetchone()["c"] + 1
            transfer_no = f"TRF-{date.today().strftime('%Y%m')}-{1000 + n}"
            while core.execute("SELECT 1 FROM stock_transfers WHERE org_id=? AND transfer_no=?",
                               (oid, transfer_no)).fetchone():
                n += 1
                transfer_no = f"TRF-{date.today().strftime('%Y%m')}-{1000 + n}"
            tdate = db.today_iso()  # automatic document date
            cur = core.execute(
                "INSERT INTO stock_transfers(org_id,transfer_no,from_warehouse_id,to_warehouse_id,transfer_date,status,notes,created_by,created_at) "
                "VALUES (?,?,?,?,?, 'completed',?,?,?)",
                (oid, transfer_no, from_id, to_id, tdate, body.get("notes", ""), user["id"], db.now_iso()))
            tr_id = cur.lastrowid
            for itype, iid, qty, from_loc, to_loc in lines:
                core.execute(
                    "INSERT INTO stock_transfer_items(transfer_id,item_type,item_id,from_location_id,to_location_id,qty) "
                    "VALUES (?,?,?,?,?,?)", (tr_id, itype, iid, from_loc, to_loc, qty))
                wh_adjust(core, oid, itype, iid, -qty, warehouse_id=from_id, location_id=from_loc)
                wh_adjust(core, oid, itype, iid, qty, warehouse_id=to_id, location_id=to_loc)
                core.execute(
                    "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) VALUES (?,?,?,?,?,?,?)",
                    (oid, itype, iid, -qty, f"Transfer out {transfer_no}", transfer_no, db.now_iso()))
                core.execute(
                    "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) VALUES (?,?,?,?,?,?,?)",
                    (oid, itype, iid, qty, f"Transfer in {transfer_no}", transfer_no, db.now_iso()))
            audit(core, user, "stock_transfer", "stock_transfer", tr_id, transfer_no)
            core.commit()
            return self._json(201, {"id": tr_id, "transfer_no": transfer_no})
        raise ApiError(404, "Unknown stock-transfers endpoint.")

    # ---- E-Way Bills (basic generation for goods movement) -----------------------------------
    def _waybill_source(self, core, source_type, source_id):
        """Return {from_place,to_place,doc_value,participants} or None."""
        if source_type == "wholesale_invoice":
            inv = self._ws_fetch(core, source_id)
            if not inv:
                return None
            so = core.execute("SELECT name, city, state FROM orgs WHERE id=?", (inv["org_id"],)).fetchone()
            ro = core.execute("SELECT name, city, state FROM orgs WHERE id=?", (inv["recipient_org_id"],)).fetchone()
            fmt = lambda o: f"{o['name']}, {o['city']}, {o['state']}".strip(", ")
            return {"from_place": fmt(so), "to_place": fmt(ro), "doc_value": float(inv["total"]),
                    "participants": {inv["org_id"], inv["recipient_org_id"]}}
        if source_type == "challan":
            doc = core.execute(
                "SELECT c.*, o.name org_name, o.city org_city, o.state org_state FROM delivery_challans c "
                "JOIN orgs o ON o.id=c.org_id WHERE c.id=?", (source_id,)).fetchone()
            if not doc:
                return None
            value = 0.0
            for it in core.execute(
                "SELECT ci.qty, d.wholesale_price FROM challan_items ci JOIN designs d ON d.id=ci.design_id "
                "WHERE ci.challan_id=?", (source_id,)).fetchall():
                value += float(it["qty"]) * float(it["wholesale_price"])
            to_name = doc["party_name"] or "Customer"
            if doc["retailer_org_id"]:
                ro = core.execute("SELECT name, city, state FROM orgs WHERE id=?", (doc["retailer_org_id"],)).fetchone()
                if ro:
                    to_name = f"{ro['name']}, {ro['city']}, {ro['state']}"
            parts = {doc["org_id"]}
            if doc["retailer_org_id"]:
                parts.add(doc["retailer_org_id"])
            return {"from_place": f"{doc['org_name']}, {doc['org_city']}, {doc['org_state']}",
                    "to_place": to_name, "doc_value": round(value, 2), "participants": parts}
        if source_type == "transfer":
            tr = core.execute(
                "SELECT t.*, wf.name from_name, wf.city from_city, wt.name to_name, wt.city to_city "
                "FROM stock_transfers t JOIN warehouses wf ON wf.id=t.from_warehouse_id "
                "JOIN warehouses wt ON wt.id=t.to_warehouse_id WHERE t.id=?", (source_id,)).fetchone()
            if not tr:
                return None
            value = 0.0
            for it in core.execute("SELECT * FROM stock_transfer_items WHERE transfer_id=?", (source_id,)).fetchall():
                if it["item_type"] == "raw":
                    m = core.execute("SELECT unit_cost FROM raw_materials WHERE id=?", (it["item_id"],)).fetchone()
                    value += float(it["qty"]) * float(m["unit_cost"] if m else 0)
                else:
                    dsg = core.execute("SELECT wholesale_price FROM designs WHERE id=?", (it["item_id"],)).fetchone()
                    value += float(it["qty"]) * float(dsg["wholesale_price"] if dsg else 0)
            return {"from_place": f"{tr['from_name']}, {tr['from_city']}", "to_place": f"{tr['to_name']}, {tr['to_city']}",
                    "doc_value": round(value, 2), "participants": {tr["org_id"]}}
        return None

    def _waybills(self, core, user, perms, method, route, query, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        if method == "GET" and len(route) == 1:
            if is_steward:
                rows = core.execute("SELECT * FROM waybills ORDER BY id DESC LIMIT 200").fetchall()
            else:
                rows = [r for r in core.execute("SELECT * FROM waybills ORDER BY id DESC LIMIT 300").fetchall()
                        if oid == r["org_id"] or oid in (self._waybill_source(core, r["source_type"], r["source_id"]) or {}).get("participants", set())]
            if query.get("source_type"):
                st = query["source_type"][0]
                rows = [r for r in rows if r["source_type"] == st]
            if query.get("source_id"):
                sid = integer(query["source_id"][0])
                rows = [r for r in rows if r["source_id"] == sid]
            return self._json(200, {"waybills": rows_to_dicts(rows)})
        if method == "GET" and len(route) == 2:
            wb = core.execute("SELECT * FROM waybills WHERE id=?", (integer(route[1]),)).fetchone()
            if not wb:
                raise ApiError(404, "Way bill not found.")
            src = self._waybill_source(core, wb["source_type"], wb["source_id"]) or {}
            if not (is_steward or wb["org_id"] == oid or oid in src.get("participants", set())):
                raise ApiError(404, "Way bill not found.")
            return self._json(200, {"waybill": dict(wb)})
        if method == "POST" and len(route) == 1:
            if is_steward:
                raise ApiError(403, "The platform steward does not generate way bills.")
            source_type = (body.get("source_type") or "").strip()
            source_id = integer(body.get("source_id"))
            if source_type not in ("wholesale_invoice", "challan", "transfer"):
                raise ApiError(400, "source_type must be wholesale_invoice, challan or transfer.")
            src = self._waybill_source(core, source_type, source_id)
            if not src or oid not in src["participants"]:
                raise ApiError(404, "Source document not found for your organisation.")
            vehicle = (body.get("vehicle_no") or "").strip().upper().replace(" ", "").replace("-", "")
            if len(vehicle) < 6 or not vehicle.isalnum():
                raise ApiError(400, "Enter a valid vehicle number (e.g. TN37AB1234).")
            try:
                distance = float(body.get("distance_km") or 0)
            except Exception:
                raise ApiError(400, "distance_km must be a number.")
            if distance <= 0:
                raise ApiError(400, "Distance (km) is required to compute validity.")
            import math as _math
            valid_days = max(1, _math.ceil(distance / 200.0))
            valid_until = (date.today() + timedelta(days=valid_days)).isoformat()
            n = core.execute("SELECT COUNT(*) c FROM waybills").fetchone()["c"] + 1
            waybill_no = f"EWB{date.today().strftime('%Y%m%d')}{100000 + n:06d}"
            while core.execute("SELECT 1 FROM waybills WHERE waybill_no=?", (waybill_no,)).fetchone():
                n += 1
                waybill_no = f"EWB{date.today().strftime('%Y%m%d')}{100000 + n:06d}"
            cur = core.execute(
                "INSERT INTO waybills(org_id,source_type,source_id,waybill_no,vehicle_no,transporter_name,"
                "distance_km,from_place,to_place,doc_value,generated_at,valid_until,status,created_by,created_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?, 'generated',?,?)",
                (oid, source_type, source_id, waybill_no, vehicle,
                 (body.get("transporter_name") or "").strip()[:80], distance,
                 src["from_place"], src["to_place"], src["doc_value"],
                 db.now_iso(), valid_until, user["id"], db.now_iso()))
            audit(core, user, "waybill_generate", "waybill", cur.lastrowid, waybill_no)
            core.commit()
            row = core.execute("SELECT * FROM waybills WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._json(201, {"waybill": dict(row)})
        raise ApiError(404, "Unknown waybills endpoint.")

    # ---- Retailer Stock Purchase Planner (mirror of Production Planner) --------------------
    def _retailer_planner(self, core, user, perms, query):
        if perms["workspace"] != "retailer":
            raise ApiError(403, "Stock Purchase Planner is for retailer accounts. "
                                "Manufacturers use the Production Planner.")
        oid = user["org_id"]
        cover_days = max(7, min(integer(query.get("cover_days", ["30"])[0], 30), 90))
        window = max(7, min(integer(query.get("window_days", ["30"])[0], 30), 90))
        since = (date.today() - timedelta(days=window)).isoformat()
        vault = db.connect_vault()
        try:
            sales = {}
            for r in vault.execute(
                "SELECT i.design_id, SUM(i.qty) qty, COUNT(DISTINCT s.id) bills FROM pos_sale_items i "
                "JOIN pos_sales s ON s.id=i.sale_id WHERE s.retailer_org_id=? AND s.status='paid' "
                "AND s.bill_date>=? GROUP BY i.design_id", (oid, since)).fetchall():
                sales[r["design_id"]] = {"qty": int(r["qty"]), "bills": int(r["bills"])}
        finally:
            vault.close()
        enquiries = {r["design_id"]: float(r["q"]) for r in core.execute(
            "SELECT design_id, COALESCE(SUM(qty),0) q FROM demand_entries WHERE retailer_org_id=? "
            "AND entry_type='enquiry' AND entry_date>=? GROUP BY design_id", (oid, since)).fetchall()}
        stock = {r["design_id"]: int(r["qty_on_hand"]) for r in core.execute(
            "SELECT design_id, qty_on_hand FROM retail_stock WHERE retailer_org_id=?", (oid,)).fetchall()}
        org_names = {r["id"]: r["name"] for r in core.execute("SELECT id, name FROM orgs").fetchall()}
        design_ids = sorted(set(stock) | set(sales))
        suggestions = []
        for did in design_ids:
            design = core.execute("SELECT * FROM designs WHERE id=?", (did,)).fetchone()
            if not design:
                continue
            on_hand = stock.get(did, 0)
            sold = sales.get(did, {}).get("qty", 0)
            bills = sales.get(did, {}).get("bills", 0)
            velocity = sold / window if window else 0
            lead = int(design["lead_time_days"] or 21)
            reorder_point = math.ceil(velocity * (lead + 3))
            days_cover = round(on_hand / velocity) if velocity > 0 else None
            moq = int(design["moq"] or 25)
            if velocity <= 0:
                suggested = 0
                action = "DEAD STOCK" if on_hand > 0 else "NO DEMAND"
            else:
                raw_need = max(velocity * cover_days - on_hand, 0)
                suggested = int(math.ceil(raw_need / moq) * moq) if raw_need > 0 else 0
                if on_hand <= reorder_point:
                    action = "ORDER NOW"
                elif days_cover is not None and days_cover < cover_days:
                    action = "PLAN ORDER"
                else:
                    action = "STOCK OK"
                    suggested = 0
            confidence = ("High" if sold >= 30 and bills >= 3 else
                          "Medium" if sold >= 10 else "Low")
            if velocity > 0:
                expl = (f"Sold {sold} units in {window} days ({velocity:.1f}/day) from {bills} bill(s); "
                        f"{on_hand} in stock = {days_cover} days of cover. Reorder point "
                        f"{reorder_point} (lead time {lead}d + 3d buffer); target {cover_days} days' cover.")
            else:
                expl = (f"No POS sales in the last {window} days with {on_hand} units in stock"
                        f" and {int(enquiries.get(did, 0))} enquiries — do not reorder until it moves.")
            suggestions.append({
                "design_id": did, "code": design["code"], "name": design["name"],
                "weave": design["weave"], "colors": services.parse_colors(design["colors"]),
                "manufacturer_org_id": design["org_id"],
                "manufacturer": org_names.get(design["org_id"], ""),
                "stock_on_hand": on_hand, "sales_window": sold, "bills_window": bills,
                "velocity_per_day": round(velocity, 2), "enquiries_window": int(enquiries.get(did, 0)),
                "lead_time_days": lead, "reorder_point": reorder_point,
                "days_cover": days_cover, "suggested_qty": suggested, "moq": moq,
                "action": action, "confidence": confidence, "explanation": expl,
            })
        order = {"ORDER NOW": 0, "PLAN ORDER": 1, "DEAD STOCK": 2, "STOCK OK": 3, "NO DEMAND": 4}
        suggestions.sort(key=lambda s: (order.get(s["action"], 9),
                                        s["days_cover"] if s["days_cover"] is not None else 10 ** 9))
        return self._json(200, {"cover_days": cover_days, "window_days": window,
                                "since": since, "suggestions": suggestions})

    # ---- Private entity notes (own-org only; steward oversight read) -------------------------
    def _notes(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        is_steward = user["role"] == "steward"
        allowed = {"design", "wholesale_invoice", "pos_bill", "party", "warehouse",
                   "transfer", "challan", "estimate", "credit_note", "purchase_order",
                   "production_order", "payment", "day_close", "waybill", "mfr_purchase_order"}
        if method == "GET" and len(route) == 1:
            # entity filters come from the query string via route reuse: body is empty on GET,
            # so callers pass ?entity_type=&entity_id= — handled in _api by forwarding query
            etype = body.get("_entity_type", "")
            eid = integer(body.get("_entity_id"))
            q = ("SELECT n.*, u.full_name author_name FROM entity_notes n "
                 "LEFT JOIN users u ON u.id=n.created_by WHERE n.entity_type=? AND n.entity_id=?")
            p = [etype, eid]
            if not is_steward:
                q += " AND n.org_id=?"
                p.append(oid)
            q += " ORDER BY n.id ASC LIMIT 200"
            return self._json(200, {"notes": rows_to_dicts(core.execute(q, p).fetchall())})
        if method == "POST" and len(route) == 1:
            etype = (body.get("entity_type") or "").strip()
            if etype not in allowed:
                raise ApiError(400, f"entity_type must be one of {sorted(allowed)}.")
            eid = integer(body.get("entity_id"))
            if eid <= 0:
                raise ApiError(400, "entity_id is required.")
            text = (body.get("body") or "").strip()
            if not text:
                raise ApiError(400, "Note text is required.")
            if len(text) > 1000:
                raise ApiError(400, "Notes are limited to 1000 characters.")
            cur = core.execute(
                "INSERT INTO entity_notes(org_id,entity_type,entity_id,body,created_by,created_at) VALUES (?,?,?,?,?,?)",
                (oid, etype, eid, text, user["id"], db.now_iso()))
            core.commit()
            row = core.execute(
                "SELECT n.*, u.full_name author_name FROM entity_notes n LEFT JOIN users u ON u.id=n.created_by "
                "WHERE n.id=?", (cur.lastrowid,)).fetchone()
            audit(core, user, "note_create", "entity_note", cur.lastrowid, f"{etype}:{eid}")
            core.commit()
            return self._json(201, {"note": dict(row)})
        if method == "DELETE" and len(route) == 2:
            nid = integer(route[1])
            cur = core.execute("DELETE FROM entity_notes WHERE id=? AND org_id=?", (nid, oid))
            if cur.rowcount == 0 and not is_steward:
                raise ApiError(404, "Note not found for your organisation.")
            if cur.rowcount == 0 and is_steward:
                cur = core.execute("DELETE FROM entity_notes WHERE id=?", (nid,))
                if cur.rowcount == 0:
                    raise ApiError(404, "Note not found.")
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown notes endpoint.")

    # ---- Batches & QC ------------------------------------------------------------------------
    def _batches(self, core, user, perms, method, route, body):
        oid = user["org_id"]
        mats = {r["id"]: r for r in core.execute(
            "SELECT id, code, name FROM raw_materials WHERE org_id=?", (oid,)).fetchall()}
        designs_map = {r["id"]: r for r in core.execute("SELECT id, code, name FROM designs").fetchall()}
        if method == "GET" and len(route) == 1:
            rows = []
            for r in core.execute("SELECT * FROM batches WHERE org_id=? ORDER BY id DESC LIMIT 200",
                                  (oid,)).fetchall():
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs_map.get(r["item_id"])
                rows.append({**dict(r), "item_code": item["code"] if item else "",
                             "item_name": item["name"] if item else ""})
            return self._json(200, {"batches": rows})
        if method == "POST" and len(route) == 3 and route[2] == "qc":
            self._require(user, "production_write")
            bid = integer(route[1])
            batch = core.execute("SELECT * FROM batches WHERE id=? AND org_id=?", (bid, oid)).fetchone()
            if not batch:
                raise ApiError(404, "Batch not found.")
            qc = (body.get("qc_status") or "").strip().lower()
            if qc not in ("passed", "failed", "hold", "pending"):
                raise ApiError(400, "qc_status must be passed, failed, hold or pending.")
            core.execute("UPDATE batches SET qc_status=?, qc_notes=? WHERE id=?",
                         (qc, (body.get("qc_notes") or "").strip(), bid))
            audit(core, user, "batch_qc", "batch", bid, f"{batch['batch_no']} -> {qc}")
            core.commit()
            row = dict(core.execute("SELECT * FROM batches WHERE id=?", (bid,)).fetchone())
            return self._json(200, {"batch": row})
        if method == "POST" and len(route) == 1:
            # manual batch registration (e.g. opening stock lot)
            self._require(user, "inventory_write")
            itype = (body.get("item_type") or "finished").strip()
            iid = integer(body.get("item_id"))
            qty = num(body.get("qty"))
            if itype not in ("finished", "raw") or iid <= 0 or qty <= 0:
                raise ApiError(400, "item_type (finished/raw), item_id and a positive qty are required.")
            if itype == "raw" and not core.execute(
                    "SELECT 1 FROM raw_materials WHERE id=? AND org_id=?", (iid, oid)).fetchone():
                raise ApiError(400, "Choose one of your raw materials.")
            if itype == "finished" and not core.execute(
                    "SELECT 1 FROM designs WHERE id=? AND org_id=?", (iid, oid)).fetchone():
                raise ApiError(400, "Choose one of your designs.")
            bid, bno = create_batch(core, oid, itype, iid, qty,
                                    source_ref=(body.get("source_ref") or "Manual lot").strip()[:60],
                                    user_id=user["id"])
            audit(core, user, "batch_create", "batch", bid, bno)
            core.commit()
            return self._json(201, {"id": bid, "batch_no": bno})
        raise ApiError(404, "Unknown batches endpoint.")

    # ---- AI Smart Carbon Calculator (dead-stock avoidance estimates) -------------------------
    def _carbon_calculator(self, core, user, perms, query):
        if perms["workspace"] != "manufacturer" and user["role"] != "steward":
            raise ApiError(403, "Carbon Calculator is a manufacturer planning tool. "
                                "Retailers use the Stock Purchase Planner.")
        target = self._target_org(user, query)
        window = max(30, min(integer(query.get("window_days", ["90"])[0], 90), 365))
        since = (date.today() - timedelta(days=window)).isoformat()

        def _f(name, default, lo, hi):
            try:
                v = float(query.get(name, [default])[0])
            except Exception:
                raise ApiError(400, f"{name} must be a number.")
            if v < lo or v > hi:
                raise ApiError(400, f"{name} must be between {lo} and {hi}.")
            return v

        dead_rate = _f("dead_rate", 20, 0, 60) / 100.0
        emission = _f("emission_factor", 6.5, 0.1, 50)
        water_per_kg = _f("water_per_kg", 1800, 0, 10000)
        energy_per_kg = _f("energy_kwh_per_kg", 10, 0, 100)
        weight_default = _f("weight_per_unit", 0.55, 0.05, 5)
        weight_by_weave = {"Checks": 0.4, "Temple Border": 0.7, "Jamdani": 0.35, "Ikat": 0.55, "Stripes": 0.5}
        per_design = []
        tot_produced = tot_avoided = tot_co2 = tot_water = tot_energy = 0.0
        for d in core.execute("SELECT * FROM designs WHERE org_id=? AND status='active' ORDER BY code",
                              (target,)).fetchall():
            produced = core.execute(
                "SELECT COALESCE(SUM(qty),0) s FROM production_orders WHERE org_id=? AND design_id=? "
                "AND status<>'cancelled' AND start_date>=?", (target, d["id"], since)).fetchone()["s"]
            agg = analytics.aggregate_for_design(core, d["id"], window)
            finished = core.execute(
                "SELECT COALESCE(SUM(qty_delta),0) s FROM stock_movements WHERE org_id=? "
                "AND item_type='finished' AND item_id=?", (target, d["id"])).fetchone()["s"]
            rec = core.execute(
                "SELECT action FROM recommendations WHERE org_id=? AND design_id=? ORDER BY id DESC LIMIT 1",
                (target, d["id"])).fetchone()
            latest_action = rec["action"] if rec else ""
            avoided = dead_rate * float(produced or 0)
            if latest_action == "STOP":
                avoided = max(avoided, min(float(d["moq"] or 25) * 2, float(produced or 0)) if produced else float(d["moq"] or 25))
            elif latest_action == "REDUCE":
                avoided = max(avoided, float(d["moq"] or 25))
            weight = weight_by_weave.get(d["weave"], weight_default)
            co2 = avoided * weight * emission
            water = avoided * weight * water_per_kg
            energy = avoided * weight * energy_per_kg
            per_design.append({
                "design_id": d["id"], "code": d["code"], "name": d["name"], "weave": d["weave"],
                "colors": services.parse_colors(d["colors"]),
                "produced_units": int(produced or 0),
                "confirmed_demand": 0 if agg["suppressed"] else agg["confirmed_demand"],
                "finished_stock": int(max(float(finished or 0), 0)),
                "latest_action": latest_action,
                "avoided_units": round(avoided, 1),
                "fabric_kg_avoided": round(avoided * weight, 1),
                "co2e_saved_kg": round(co2, 2),
                "water_saved_litres": round(water),
                "energy_saved_kwh": round(energy),
            })
            tot_produced += float(produced or 0)
            tot_avoided += avoided
            tot_co2 += co2
            tot_water += water
            tot_energy += energy
        with_production = sum(1 for x in per_design if x["produced_units"] > 0)
        confidence = "High" if with_production >= 3 else ("Medium" if with_production >= 1 else "Low")
        return self._json(200, {
            "inputs": {"window_days": window, "since": since, "dead_rate_percent": dead_rate * 100,
                       "emission_factor_kg_co2e_per_kg": emission, "water_litres_per_kg": water_per_kg,
                       "energy_kwh_per_kg": energy_per_kg, "weight_per_unit_kg": weight_default},
            "totals": {
                "produced_units": int(tot_produced),
                "avoided_units": round(tot_avoided, 1),
                "fabric_kg_avoided": round(sum(x["fabric_kg_avoided"] for x in per_design), 1),
                "co2e_saved_kg": round(tot_co2, 2),
                "co2e_saved_tonnes": round(tot_co2 / 1000, 3),
                "water_saved_litres": round(tot_water),
                "energy_saved_kwh": round(tot_energy),
                "trees_equivalent": round(tot_co2 / 21, 1),
                "car_km_equivalent": round(tot_co2 / 0.192),
                "confidence": confidence,
            },
            "per_design": per_design,
            "methodology": (
                "Avoided production = dead-stock rate × units produced in the window "
                "(STOP recommendations count at least 2×MOQ of avoided weaving, REDUCE at least 1×MOQ). "
                "Fabric weight per unit varies by weave (Checks 0.40 kg, Jamdani 0.35 kg, Ikat 0.55 kg, "
                "Temple Border 0.70 kg) unless overridden. CO₂e = avoided units × weight × emission factor; "
                "water/energy likewise per kg. Equivalences: 1 tree ≈ 21 kg CO₂/yr, car ≈ 0.192 kg CO₂/km. "
                "Estimates for planning communication — not a certified LCA. Adjust the factors to match your mill's data."
            ),
        })

    # ---- catalogue -----------------------------------------------------------------------
    def _designs(self, core, user, perms, method, route, query, body):
        if len(route) == 3 and route[2] == "photo":
            self._require(user, "catalogue_write")
            did = integer(route[1])
            design = core.execute("SELECT * FROM designs WHERE id=? AND org_id=?",
                                  (did, user["org_id"])).fetchone()
            if not design:
                raise ApiError(404, "Design not found in your catalogue.")
            upload_dir = os.path.join(WEB_DIR, "uploads", "designs")
            if method == "DELETE":
                old = design["image_path"] or ""
                if old:
                    target = os.path.normpath(os.path.join(WEB_DIR, old))
                    if target.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target):
                        os.remove(target)
                core.execute("UPDATE designs SET image_path='' WHERE id=?", (did,))
                audit(core, user, "design_photo_delete", "design", did, "")
                core.commit()
                return self._json(200, {"ok": True, "image_path": ""})
            if method == "POST":
                data_url = body.get("image_data") or ""
                m = re.match(r"data:image/(png|jpeg|jpg|webp);base64,(.+)$", data_url, re.S)
                if not m:
                    raise ApiError(400, "Upload a PNG, JPG or WebP photo.")
                ext = {"png": "png", "jpeg": "jpg", "jpg": "jpg", "webp": "webp"}[m.group(1)]
                try:
                    raw = base64.b64decode(m.group(2), validate=True)
                except Exception:
                    raise ApiError(400, "Photo data is corrupt.")
                if not raw or len(raw) > 2_000_000:
                    raise ApiError(400, "Photo must be between 1 byte and 2 MB.")
                os.makedirs(upload_dir, exist_ok=True)
                old = design["image_path"] or ""
                if old:
                    target_old = os.path.normpath(os.path.join(WEB_DIR, old))
                    if target_old.startswith(os.path.normpath(upload_dir)) and os.path.isfile(target_old):
                        os.remove(target_old)
                filename = f"{user['org_id']}_{did}_{secrets.token_hex(4)}.{ext}"
                with open(os.path.join(upload_dir, filename), "wb") as fh:
                    fh.write(raw)
                rel_path = f"uploads/designs/{filename}"
                core.execute("UPDATE designs SET image_path=? WHERE id=?", (rel_path, did))
                audit(core, user, "design_photo_upload", "design", did, filename)
                core.commit()
                return self._json(200, {"ok": True, "image_path": rel_path})
            raise ApiError(404, "Unknown designs endpoint.")
        if method == "GET" and len(route) == 1:
            search = (query.get("search", [""])[0] or "").lower()
            category = query.get("category", [""])[0]
            q = ("SELECT d.*, o.name manufacturer FROM designs d JOIN orgs o ON o.id=d.org_id "
                 "WHERE 1=1")
            params = []
            if perms["workspace"] == "retailer":
                q += " AND d.status='active'"
            elif perms["workspace"] == "manufacturer" and query.get("mine", [""])[0] != "all":
                q += " AND d.org_id=?"
                params.append(user["org_id"])
            if category:
                q += " AND d.weave=?"
                params.append(category)
            q += " ORDER BY d.code"
            rows = rows_to_dicts(core.execute(q, params).fetchall())
            if search:
                rows = [r for r in rows if search in (r["code"] + " " + r["name"] + " " +
                        r["fabric"] + " " + r["weave"]).lower()]
            for r in rows:
                r["colors"] = services.parse_colors(r["colors"])
                # peer confidentiality: manufacturers never see fellow manufacturers' wholesale prices
                if perms["workspace"] == "manufacturer" and r["org_id"] != user["org_id"]:
                    r["wholesale_price"] = None
            cats = [r[0] for r in core.execute(
                "SELECT DISTINCT weave FROM designs WHERE weave<>'' ORDER BY weave").fetchall()]
            return self._json(200, {"designs": rows, "categories": cats})
        if method == "GET" and len(route) == 2:
            d = core.execute(
                "SELECT d.*, o.name manufacturer FROM designs d JOIN orgs o ON o.id=d.org_id WHERE d.id=?",
                (integer(route[1]),)).fetchone()
            if not d:
                raise ApiError(404, "Design not found.")
            out = dict(d); out["colors"] = services.parse_colors(out["colors"])
            if perms["workspace"] == "manufacturer" and out["org_id"] != user["org_id"]:
                out["wholesale_price"] = None
            return self._json(200, {"design": out})
        if method in ("POST", "PUT"):
            self._require(user, "catalogue_write")
            name = (body.get("name") or "").strip()
            code = (body.get("code") or "").strip().upper()
            if not name:
                raise ApiError(400, "Design name is required.")
            if method == "POST" and not code:
                # auto-generate the next WW-### custom product code for this catalogue
                nums = []
                for r in core.execute("SELECT code FROM designs WHERE org_id=?", (user["org_id"],)).fetchall():
                    mm = re.search(r"(\d+)$", r["code"] or "")
                    if mm:
                        nums.append(int(mm.group(1)))
                code = f"WW-{(max(nums) + 1) if nums else 1:03d}"
                while core.execute("SELECT 1 FROM designs WHERE org_id=? AND code=?",
                                   (user["org_id"], code)).fetchone():
                    code = f"WW-{int(code.rsplit('-', 1)[1]) + 1:03d}"
            if not re.fullmatch(r"[A-Z0-9][A-Z0-9\-_]{1,29}", code or ""):
                raise ApiError(400, "Custom product code: use 2-30 letters/numbers/-/_ "
                                    "(leave blank on a new design to auto-generate WW-###).")
            if core.execute("SELECT 1 FROM designs WHERE org_id=? AND code=? AND id<>?",
                            (user["org_id"], code, integer(route[1]) if method == "PUT" and len(route) > 1 else -1)).fetchone():
                raise ApiError(409, f"Product code '{code}' already exists in your catalogue.")
            colors = body.get("colors") or []
            if isinstance(colors, str):
                colors = [c.strip() for c in colors.split(",") if c.strip()]
            vals = (name, body.get("fabric", ""), body.get("weave", ""),
                    body.get("finish", ""), integer(body.get("gsm")), integer(body.get("width_cm")),
                    json.dumps(colors), num(body.get("wholesale_price")),
                    integer(body.get("moq"), 25), integer(body.get("lead_time_days"), 21),
                    body.get("availability", "Made to order"), body.get("status", "active"),
                    body.get("description", ""), db.now_iso())
            if method == "POST":
                params = (user["org_id"], code) + vals[:-1] + (db.now_iso(), vals[-1])
                cur = core.execute(
                    "INSERT INTO designs(org_id,code,name,fabric,weave,finish,gsm,width_cm,colors,"
                    "wholesale_price,moq,lead_time_days,availability,status,description,created_at,updated_at) "
                    f"VALUES ({','.join('?' * len(params))})",
                    params)
                did = cur.lastrowid
                audit(core, user, "design_create", "design", did, code)
            else:
                did = integer(route[1]) if len(route) > 1 else 0
                own = core.execute("SELECT id FROM designs WHERE id=? AND org_id=?",
                                   (did, user["org_id"])).fetchone()
                if not own:
                    raise ApiError(404, "Design not found in your catalogue.")
                core.execute(
                    "UPDATE designs SET code=?,name=?,fabric=?,weave=?,finish=?,gsm=?,width_cm=?,"
                    "colors=?,wholesale_price=?,moq=?,lead_time_days=?,availability=?,status=?,"
                    "description=?,updated_at=? WHERE id=?",
                    (code,) + vals + (did,))
                audit(core, user, "design_update", "design", did, code)
            if body.get("hsn") is not None:
                core.execute("UPDATE designs SET hsn=? WHERE id=?", (str(body.get("hsn", "")), did))
            core.commit()
            d = core.execute("SELECT * FROM designs WHERE id=?", (did,)).fetchone()
            out = dict(d); out["colors"] = services.parse_colors(out["colors"])
            return self._json(201 if method == "POST" else 200, {"design": out})
        raise ApiError(404, "Unknown designs endpoint.")

    # ---- demand board -----------------------------------------------------------------------
    def _demand(self, core, user, perms, method, route, query, body):
        if method == "GET" and len(route) == 1:
            if perms["workspace"] == "manufacturer":
                raise ApiError(403, "Manufacturers see aggregated demand intelligence, "
                                    "not retailer-by-retailer entries. Use Shared Demand Intelligence.")
            q = ("SELECT de.*, d.code design_code, d.name design_name, o.name retailer_name "
                 "FROM demand_entries de JOIN designs d ON d.id=de.design_id "
                 "JOIN orgs o ON o.id=de.retailer_org_id WHERE 1=1")
            params = []
            if perms["workspace"] == "retailer":
                q += " AND de.retailer_org_id=?"
                params.append(user["org_id"])
            if query.get("design_id"):
                q += " AND de.design_id=?"; params.append(integer(query["design_id"][0]))
            if query.get("status"):
                q += " AND de.status=?"; params.append(query["status"][0])
            q += " ORDER BY de.entry_date DESC, de.id DESC LIMIT 300"
            return self._json(200, {"entries": rows_to_dicts(core.execute(q, params).fetchall())})
        if method == "POST" and len(route) == 1:
            self._require(user, "demand_write")
            etype = (body.get("entry_type") or "").strip()
            if etype not in ("sale", "stock", "enquiry", "preorder", "reorder"):
                raise ApiError(400, "entry_type must be sale, stock, enquiry, preorder or reorder.")
            did = integer(body.get("design_id"))
            if not core.execute("SELECT 1 FROM designs WHERE id=? AND status='active'", (did,)).fetchone():
                raise ApiError(400, "Choose an active design from the catalogue.")
            qty = num(body.get("qty"))
            if qty <= 0:
                raise ApiError(400, "Quantity must be greater than zero.")
            edate = body.get("entry_date") or db.today_iso()
            cur = core.execute(
                "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
                "source,channel,status,note,created_by,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?, 'submitted',?,?,?,?)",
                (user["org_id"], did, etype, qty, edate, body.get("source", "manual"),
                 body.get("channel", "Store"), body.get("note", ""), user["id"],
                 db.now_iso(), db.now_iso()))
            eid = cur.lastrowid
            if etype == "stock":
                core.execute(
                    "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
                    "VALUES (?,?,?,5,?) ON CONFLICT(retailer_org_id,design_id) "
                    "DO UPDATE SET qty_on_hand=excluded.qty_on_hand, updated_at=excluded.updated_at",
                    (user["org_id"], did, integer(qty), db.now_iso()))
            audit(core, user, "demand_submit", "demand_entry", eid, f"{etype} x{qty:g} design {did}")
            core.commit()
            return self._json(201, {"ok": True, "id": eid,
                                    "message": "Submitted. It is counted in shared aggregates as 'submitted' (the steward can validate or reject it); rejected entries are excluded."})
        if method == "PUT" and len(route) >= 2:
            eid = integer(route[1])
            row = core.execute("SELECT * FROM demand_entries WHERE id=?", (eid,)).fetchone()
            if not row:
                raise ApiError(404, "Demand entry not found.")
            if perms["workspace"] == "retailer":
                self._require(user, "demand_write")
                if row["retailer_org_id"] != user["org_id"]:
                    raise ApiError(403, "You can only edit your own entries.")
                core.execute(
                    "UPDATE demand_entries SET qty=?, entry_date=?, note=?, status='submitted', updated_at=? WHERE id=?",
                    (num(body.get("qty"), row["qty"]), body.get("entry_date") or row["entry_date"],
                     body.get("note", row["note"]), db.now_iso(), eid))
                audit(core, user, "demand_edit", "demand_entry", eid, "")
            elif user["role"] == "steward":
                core.execute(
                    "UPDATE demand_entries SET status=?, validation_note=?, validated_by=?, "
                    "validated_at=?, updated_at=? WHERE id=?",
                    (body.get("status", "validated"), body.get("validation_note", ""),
                     user["id"], db.now_iso(), db.now_iso(), eid))
                audit(core, user, "demand_validate", "demand_entry", eid, body.get("status", "validated"))
            else:
                raise ApiError(403, "Your role cannot edit demand entries.")
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown demand endpoint.")

    # ---- Item Pricing + Live Sales --------------------------------------------------
    def _barcode_lookup(self, core, user, perms, query):
        """Resolve a scanned/typed barcode value to a catalogue product.
        Accepts the printed Manufacturer series (MW-<org>-<CODE>), the
        Retailer series (RT-<org>-<CODE>), or the bare design code."""
        self._require(user)
        raw = (query.get("value", [""])[0] or "").strip().upper()
        if not raw:
            raise ApiError(400, "Barcode value is required.")
        candidates = [raw]
        m = re.match(r"^(MW|RT)-(\d+)-(.+)$", raw)
        if m:
            candidates.append(m.group(3))
        design = None
        for cand in candidates:
            design = core.execute(
                "SELECT d.*, o.name manufacturer_name FROM designs d "
                "JOIN orgs o ON o.id=d.org_id WHERE UPPER(d.code)=? AND d.status='active'",
                (cand,)).fetchone()
            if design:
                break
        if not design:
            raise ApiError(404, f"No product found for barcode {raw}.")
        out = {
            "id": design["id"], "code": design["code"], "name": design["name"],
            "org_id": design["org_id"], "manufacturer_name": design["manufacturer_name"],
            "wholesale_price": (None if design["wholesale_price"] is None
                                else float(design["wholesale_price"])),
            "retail_price": None,
        }
        if perms["workspace"] == "retailer":
            vault = db.connect_vault()
            try:
                rp = vault.execute(
                    "SELECT retail_price FROM retail_prices WHERE retailer_org_id=? AND design_id=?",
                    (user["org_id"], design["id"])).fetchone()
                if rp:
                    out["retail_price"] = float(rp["retail_price"])
            finally:
                vault.close()
        return self._json(200, {"design": out, "matched_value": raw})

    def _pricing_items(self, core, user, perms, query):
        """Every unique catalogue item with its wholesale price (read live, so
        price/availability updates appear on demand). Retail price & margin are
        included ONLY for the calling retailer's own priced items; customer and
        invoice details are never part of this payload."""
        is_retailer = perms["workspace"] == "retailer"
        retail_map = {}
        if is_retailer:
            vault = db.connect_vault()
            try:
                for r in vault.execute(
                        "SELECT design_id, retail_price, unit_cost FROM retail_prices "
                        "WHERE retailer_org_id=?", (user["org_id"],)).fetchall():
                    rp = float(r["retail_price"])
                    uc = float(r["unit_cost"])
                    retail_map[r["design_id"]] = {
                        "retail_price": rp, "unit_cost": uc,
                        "margin": round(rp - uc, 2)}
            finally:
                vault.close()
        retail_stock = {}
        if is_retailer:
            for r in core.execute(
                    "SELECT design_id, qty_on_hand FROM retail_stock WHERE retailer_org_id=?",
                    (user["org_id"],)).fetchall():
                retail_stock[r["design_id"]] = float(r["qty_on_hand"])
        org_names = {o["id"]: o["name"] for o in
                     core.execute("SELECT id, name FROM orgs").fetchall()}
        items = []
        for d in core.execute(
                "SELECT * FROM designs WHERE status='active' ORDER BY code, id").fetchall():
            row = {
                "design_id": d["id"], "code": d["code"], "name": d["name"],
                "fabric": d["fabric"], "weave": d["weave"],
                "colors": services.parse_colors(d["colors"]),
                "manufacturer_org_id": d["org_id"],
                "manufacturer_name": org_names.get(d["org_id"], ""),
                "wholesale_price": (None if d["wholesale_price"] is None
                                    else float(d["wholesale_price"])),
                "moq": d["moq"], "lead_time_days": d["lead_time_days"],
                "hsn_code": d["hsn_code"] if "hsn_code" in d.keys() else "",
                "finished_stock": None,
                "retail_price": None, "retail_unit_cost": None, "margin": None,
                "retail_qty_on_hand": None,
            }
            if d["org_id"] == user["org_id"] and perms["workspace"] == "manufacturer":
                row["finished_stock"] = int(core.execute(
                    "SELECT COALESCE(SUM(qty_delta),0) s FROM stock_movements "
                    "WHERE org_id=? AND item_type='finished' AND item_id=?",
                    (user["org_id"], d["id"])).fetchone()["s"])
            if is_retailer:
                rp = retail_map.get(d["id"])
                if rp:
                    row["retail_price"] = rp["retail_price"]
                    row["retail_unit_cost"] = rp["unit_cost"]
                    row["margin"] = rp["margin"]
                if d["id"] in retail_stock:
                    row["retail_qty_on_hand"] = retail_stock[d["id"]]
            items.append(row)
        return self._json(200, {"items": items, "generated_at": db.now_iso(),
                                "confidentiality": "Retail prices are visible only to the owning retailer; "
                                                   "customer and invoice details are never shared."})

    def _live_sales(self, core, user, perms, query):
        """Live per-item sold quantities for manufacturers (and own sales for
        retailers), built from CORE demand entries posted by POS/manual sales.
        Masked by construction: only safe columns are selected — no retail
        price, no customer, no bill/invoice reference (the demand note/channel
        fields, which can carry the bill number/payment mode, are excluded).
        Retailer names follow the existing identity-visibility consent."""
        ws = perms["workspace"]
        steward_all = user["role"] == "steward" and "org_id" not in query
        where = ["de.entry_type='sale'", "de.qty>0",
                 "(de.source IS NULL OR de.source<>'pos_void')"]
        params = []
        if steward_all:
            pass
        elif ws == "retailer":
            where.append("de.retailer_org_id=?")
            params.append(user["org_id"])
        elif ws == "manufacturer":
            where.append("d.org_id=?")
            params.append(user["org_id"])
        else:  # steward with explicit org_id
            target = self._target_org(user, query)
            trow = core.execute("SELECT type FROM orgs WHERE id=?", (target,)).fetchone()
            if trow and trow["type"] == "retailer":
                where.append("de.retailer_org_id=?")
            else:
                where.append("d.org_id=?")
            params.append(target)
        design_id = integer(query.get("design_id", [""])[0], 0)
        if design_id:
            where.append("de.design_id=?")
            params.append(design_id)
        try:
            limit = max(1, min(int(query.get("limit", ["100"])[0]), 500))
        except ValueError:
            limit = 100
        cond = " AND ".join(where)
        base = ("FROM demand_entries de JOIN designs d ON d.id=de.design_id "
                f"WHERE {cond}")
        totals = core.execute(
            "SELECT COUNT(*) events, "
            "COALESCE(SUM(CASE WHEN date(de.created_at)>=date('now','-1 day') THEN de.qty ELSE 0 END),0) u24, "
            "COALESCE(SUM(CASE WHEN date(de.created_at)>=date('now','-7 days') THEN de.qty ELSE 0 END),0) u7d "
            + base, params).fetchone()
        rows = core.execute(
            "SELECT de.created_at, de.entry_date, de.qty, de.retailer_org_id, "
            "d.id AS design_id, d.code, d.name, d.weave " + base +
            " ORDER BY de.created_at DESC, de.id DESC LIMIT ?", params + [limit]).fetchall()
        consent = analytics.consented_retailers(core)
        org_names = {o["id"]: o["name"] for o in
                     core.execute("SELECT id, name FROM orgs").fetchall()}
        sales = []
        for r in rows:
            rid = r["retailer_org_id"]
            name_visible = (ws == "retailer" and rid == user["org_id"]) or \
                bool(consent.get(rid, {}).get("identity"))
            sales.append({
                "sold_at": r["created_at"], "entry_date": r["entry_date"],
                "design_id": r["design_id"], "code": r["code"], "name": r["name"],
                "weave": r["weave"], "qty": float(r["qty"]) if float(r["qty"]) % 1 else int(r["qty"]),
                "retailer_org_id": rid,
                "retailer_name": org_names.get(rid, "") if name_visible else None,
                "retailer_name_withheld": not name_visible,
            })
        return self._json(200, {
            "sales": sales,
            "totals": {"events": int(totals["events"]),
                       "units_24h": float(totals["u24"]),
                       "units_7d": float(totals["u7d"])},
            "generated_at": db.now_iso(),
            "masked": "Retail prices, customer details and invoice/bill references are never included.",
        })

    def _intelligence(self, core, user, query):
        window = integer(query.get("window_days", ["90"])[0], 90)
        group_by = query.get("group_by", ["design"])[0]
        if group_by not in ("design", "category", "colour"):
            raise ApiError(400, "group_by must be design, category or colour.")
        mfr = None
        if user["role"].startswith("manufacturer"):
            mfr = user["org_id"]
        elif query.get("manufacturer_org_id"):
            mfr = integer(query["manufacturer_org_id"][0])
        result = analytics.intelligence(core, window, group_by, mfr)
        audit(core, user, "intelligence_view", "intelligence", None,
              f"group={group_by} window={window}d")
        core.commit()
        result["note"] = ("Aggregated across consenting retailers. Figures are shown "
                          "from the first contributing retailer (no minimum-count "
                          "suppression). Retail prices, margins and revenue are never included.")
        return self._json(200, result)

    # ---- production planner ------------------------------------------------------------------
    def _recommendations(self, core, user, perms, method, route, body):
        self._require(user, "production_write")
        if method == "GET" and len(route) == 1:
            rows = core.execute(
                "SELECT r.*, d.code, d.name design_name FROM recommendations r "
                "JOIN designs d ON d.id=r.design_id WHERE r.org_id=? ORDER BY r.id DESC LIMIT 100",
                (user["org_id"],)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                try:
                    d["rules"] = json.loads(d["rules_json"])
                except Exception:
                    d["rules"] = {}
                d.pop("rules_json", None)
                out.append(d)
            return self._json(200, {"recommendations": out})
        if method == "POST" and route == ["recommendations", "run"]:
            did = integer(body.get("design_id"))
            design = core.execute("SELECT * FROM designs WHERE id=? AND org_id=?",
                                  (did, user["org_id"])).fetchone()
            if not design:
                raise ApiError(404, "Design not found in your catalogue.")
            window = integer(body.get("window_days"), 30)
            capacity = integer(body.get("capacity"), 80)
            rec = analytics.recommend(core, did, window, capacity)
            if rec is None:
                raise ApiError(400, "Could not generate a recommendation for this design.")
            cur = core.execute(
                "INSERT INTO recommendations(org_id,design_id,run_date,window_weeks,action,"
                "suggested_min,suggested_max,confidence,score,rules_json,summary,status) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,'proposed')",
                (user["org_id"], did, db.today_iso(), max(window // 7, 1), rec["action"],
                 rec["suggested_min"], rec["suggested_max"], rec["confidence"], rec["score"],
                 json.dumps(rec["rules"]), rec["summary"]))
            rid = cur.lastrowid
            audit(core, user, "recommendation_run", "recommendation", rid,
                  f"{design['code']} -> {rec['action']} {rec['suggested_min']}-{rec['suggested_max']}")
            core.commit()
            created = dict(core.execute("SELECT * FROM recommendations WHERE id=?", (rid,)).fetchone())
            created["rules"] = rec["rules"]; created["aggregate"] = rec["aggregate"]
            return self._json(201, {"recommendation": created})
        if method == "POST" and len(route) == 3 and route[2] == "decide":
            rid = integer(route[1])
            rec = core.execute("SELECT * FROM recommendations WHERE id=? AND org_id=?",
                               (rid, user["org_id"])).fetchone()
            if not rec or rec["status"] != "proposed":
                raise ApiError(404, "Proposed recommendation not found.")
            decision = (body.get("decision") or "").strip().lower()
            if decision not in ("accept", "edit", "reject"):
                raise ApiError(400, "decision must be accept, edit or reject.")
            qty = integer(body.get("qty"), rec["suggested_max"])
            status = {"accept": "accepted", "edit": "edited", "reject": "rejected"}[decision]
            prod_id = None
            if decision in ("accept", "edit") and qty > 0:
                design = core.execute("SELECT * FROM designs WHERE id=?", (rec["design_id"],)).fetchone()
                due = (date.today() + timedelta(days=design["lead_time_days"] or 21)).isoformat()
                po_no = f"PROD-{date.today().strftime('%Y%m')}-{rid:04d}"
                cur = core.execute(
                    "INSERT INTO production_orders(org_id,design_id,po_no,qty,status,start_date,"
                    "due_date,recommendation_id,notes,created_at) VALUES (?,?,?,?, 'planned',?,?,?,?,?)",
                    (user["org_id"], rec["design_id"], po_no, qty, db.today_iso(), due, rid,
                     body.get("note", ""), db.now_iso()))
                prod_id = cur.lastrowid
                _bid, _bno = create_batch(core, user["org_id"], "finished", rec["design_id"], qty,
                                          source_ref=po_no, production_order_id=prod_id, user_id=user["id"])
                core.execute("UPDATE production_orders SET batch_id=? WHERE id=?", (_bid, prod_id))
            core.execute(
                "UPDATE recommendations SET status=?, decided_by=?, decided_at=?, decision_qty=?,"
                "decision_note=?, production_order_id=? WHERE id=?",
                (status, user["id"], db.now_iso(), qty if decision != "reject" else 0,
                 body.get("note", ""), prod_id, rid))
            audit(core, user, "recommendation_decide", "recommendation", rid,
                  f"{decision} qty={qty}")
            core.commit()
            return self._json(200, {"ok": True, "status": status, "production_order_id": prod_id})
        raise ApiError(404, "Unknown recommendations endpoint.")

    def _production(self, core, user, perms, method, route, body):
        self._require(user, "production_write")
        if method == "GET" and len(route) == 1:
            rows = core.execute(
                "SELECT p.*, d.code, d.name design_name, b.batch_no, b.qc_status, b.qty batch_qty "
                "FROM production_orders p JOIN designs d ON d.id=p.design_id "
                "LEFT JOIN batches b ON b.id=p.batch_id WHERE p.org_id=? ORDER BY p.id DESC",
                (user["org_id"],)).fetchall()
            return self._json(200, {"production_orders": rows_to_dicts(rows)})
        if method == "POST" and len(route) == 1:
            did = integer(body.get("design_id"))
            if not core.execute("SELECT 1 FROM designs WHERE id=? AND org_id=?",
                                (did, user["org_id"])).fetchone():
                raise ApiError(400, "Choose one of your designs.")
            qty = integer(body.get("qty"))
            if qty <= 0:
                raise ApiError(400, "Quantity must be greater than zero.")
            design = core.execute("SELECT lead_time_days FROM designs WHERE id=?", (did,)).fetchone()
            due = body.get("due_date") or (date.today() + timedelta(days=design["lead_time_days"] or 21)).isoformat()
            _n = core.execute("SELECT COUNT(*) c FROM production_orders WHERE org_id=?",
                              (user["org_id"],)).fetchone()["c"] + 1
            po_no = f"PROD-{date.today().strftime('%Y%m')}-{1000 + _n}"
            while core.execute("SELECT 1 FROM production_orders WHERE org_id=? AND po_no=?",
                               (user["org_id"], po_no)).fetchone():
                _n += 1
                po_no = f"PROD-{date.today().strftime('%Y%m')}-{1000 + _n}"
            cur = core.execute(
                "INSERT INTO production_orders(org_id,design_id,po_no,qty,status,start_date,due_date,notes,created_at) "
                "VALUES (?,?,?,?, 'planned',?,?,?,?)",
                (user["org_id"], did, po_no, qty, db.today_iso(), due,
                 body.get("notes", ""), db.now_iso()))
            _bid, _bno = create_batch(core, user["org_id"], "finished", did, qty,
                                      source_ref=po_no, production_order_id=cur.lastrowid, user_id=user["id"])
            core.execute("UPDATE production_orders SET batch_id=? WHERE id=?", (_bid, cur.lastrowid))
            core.commit()
            return self._json(201, {"id": cur.lastrowid, "batch_no": _bno, "batch_id": _bid})
        if method == "POST" and len(route) == 3 and route[2] in ("status", "receive"):
            pid = integer(route[1])
            po = core.execute("SELECT * FROM production_orders WHERE id=? AND org_id=?",
                              (pid, user["org_id"])).fetchone()
            if not po:
                raise ApiError(404, "Production order not found.")
            new_status = body.get("status") or ("completed" if route[2] == "receive" else "in_progress")
            core.execute("UPDATE production_orders SET status=? WHERE id=?", (new_status, pid))
            if route[2] == "receive" or new_status == "completed":
                qty = integer(body.get("received_qty"), po["qty"])
                _batch = core.execute("SELECT * FROM batches WHERE id=?", (po["batch_id"],)).fetchone() if po["batch_id"] else None
                if _batch and _batch["qc_status"] != "passed":
                    raise ApiError(409, f"Batch {_batch['batch_no']} has not passed QC ({_batch['qc_status']}). "
                                        "Mark QC passed before receiving into finished stock.")
                core.execute(
                    "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts,batch_no) "
                    "VALUES (?,'finished',?, ?, 'Production received',?,?,?)",
                    (user["org_id"], po["design_id"], qty, po["po_no"],
                     _batch["batch_no"] if _batch else "", db.now_iso()))
                wh_adjust(core, user["org_id"], "finished", po["design_id"], qty,
                          warehouse_id=integer(body.get("warehouse_id")) or None,
                          location_id=integer(body.get("location_id")) or None)
            audit(core, user, "production_update", "production_order", pid, new_status)
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown production endpoint.")

    # ---- raw materials & purchases ------------------------------------------------------------
    def _raw_materials(self, core, user, perms, method, route, body):
        self._require(user, "purchase_write")
        if method == "GET" and len(route) == 1:
            rows = rows_to_dicts(core.execute(
                "SELECT * FROM raw_materials WHERE org_id=? ORDER BY name", (user["org_id"],)).fetchall())
            for r in rows:
                r["low_stock"] = float(r["stock_qty"]) <= float(r["reorder_level"])
            return self._json(200, {"materials": rows})
        if method == "POST" and len(route) == 1:
            code = (body.get("code") or "").strip()
            if not code:
                raise ApiError(400, "Material code is required.")
            try:
                cur = core.execute(
                    "INSERT INTO raw_materials(org_id,code,name,category,uom,unit_cost,stock_qty,reorder_level) "
                    "VALUES (?,?,?,?,?,?,?,?)",
                    (user["org_id"], code, body.get("name", code), body.get("category", "Yarn"),
                     body.get("uom", "kg"), num(body.get("unit_cost")),
                     num(body.get("stock_qty")), num(body.get("reorder_level"))))
            except Exception:
                raise ApiError(409, "A material with this code already exists.")
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        if method == "PUT" and len(route) == 2:
            mid = integer(route[1])
            core.execute(
                "UPDATE raw_materials SET name=?,category=?,uom=?,unit_cost=?,reorder_level=? "
                "WHERE id=? AND org_id=?",
                (body.get("name", ""), body.get("category", "Yarn"), body.get("uom", "kg"),
                 num(body.get("unit_cost")), num(body.get("reorder_level")), mid, user["org_id"]))
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown raw-materials endpoint.")

    def _suppliers(self, core, user, perms, method, route, body):
        self._require(user, "purchase_write")
        if method == "GET":
            return self._json(200, {"suppliers": rows_to_dicts(core.execute(
                "SELECT * FROM suppliers WHERE org_id=? ORDER BY name", (user["org_id"],)).fetchall())})
        if method == "POST" and len(route) == 1:
            cur = core.execute(
                "INSERT INTO suppliers(org_id,name,contact_name,phone,city,lead_time_days,category) "
                "VALUES (?,?,?,?,?,?,?)",
                (user["org_id"], body.get("name", ""), body.get("contact_name", ""),
                 body.get("phone", ""), body.get("city", ""), integer(body.get("lead_time_days"), 10),
                 body.get("category", "Yarn")))
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        raise ApiError(404, "Unknown suppliers endpoint.")

    def _purchase_orders(self, core, user, perms, method, route, body):
        self._require(user, "purchase_write")
        if method == "GET" and len(route) == 1:
            pos = rows_to_dicts(core.execute(
                "SELECT po.*, s.name supplier_name FROM purchase_orders po "
                "JOIN suppliers s ON s.id=po.supplier_id WHERE po.org_id=? ORDER BY po.id DESC",
                (user["org_id"],)).fetchall())
            for po in pos:
                po["items"] = rows_to_dicts(core.execute(
                    "SELECT poi.*, rm.name material_name, rm.code material_code FROM purchase_order_items poi "
                    "JOIN raw_materials rm ON rm.id=poi.material_id WHERE poi.po_id=?", (po["id"],)).fetchall())
                po["total"] = round(sum(i["qty"] * i["unit_cost"] for i in po["items"]), 2)
            return self._json(200, {"purchase_orders": pos})
        if method == "POST" and len(route) == 1:
            items = body.get("items") or []
            if not items:
                raise ApiError(400, "Add at least one PO line.")
            sup_id = integer(body.get("supplier_id"))
            if not core.execute("SELECT 1 FROM suppliers WHERE id=? AND org_id=?",
                                (sup_id, user["org_id"])).fetchone():
                raise ApiError(400, "Choose a supplier you created.")
            _n = core.execute("SELECT COUNT(*) c FROM purchase_orders WHERE org_id=?",
                              (user["org_id"],)).fetchone()["c"] + 1
            po_no = f"PO-{date.today().strftime('%Y%m')}-{1000 + _n}"
            while core.execute("SELECT 1 FROM purchase_orders WHERE org_id=? AND po_no=?",
                               (user["org_id"], po_no)).fetchone():
                _n += 1
                po_no = f"PO-{date.today().strftime('%Y%m')}-{1000 + _n}"
            _sup = core.execute("SELECT lead_time_days FROM suppliers WHERE id=?", (sup_id,)).fetchone()
            _expected = body.get("expected_date") or (
                date.today() + timedelta(days=(_sup["lead_time_days"] if _sup else 10) or 10)).isoformat()
            cur = core.execute(
                "INSERT INTO purchase_orders(org_id,supplier_id,po_no,order_date,expected_date,status,notes,created_at) "
                "VALUES (?,?,?,?,?, 'draft',?,?)",
                (user["org_id"], sup_id, po_no, db.today_iso(),
                 _expected, body.get("notes", ""), db.now_iso()))
            po_id = cur.lastrowid
            for it in items:
                core.execute(
                    "INSERT INTO purchase_order_items(po_id,material_id,qty,unit_cost) VALUES (?,?,?,?)",
                    (po_id, integer(it.get("material_id")), num(it.get("qty")), num(it.get("unit_cost"))))
            audit(core, user, "purchase_order_create", "purchase_order", po_id, po_no)
            core.commit()
            return self._json(201, {"id": po_id, "po_no": po_no})
        if method == "POST" and len(route) == 3 and route[2] == "receive":
            po_id = integer(route[1])
            po = core.execute("SELECT * FROM purchase_orders WHERE id=? AND org_id=?",
                              (po_id, user["org_id"])).fetchone()
            if not po:
                raise ApiError(404, "Purchase order not found.")
            received_lines = body.get("received") or []  # [{item_id, qty}]
            total_value = 0.0
            for rl in received_lines:
                item = core.execute(
                    "SELECT * FROM purchase_order_items WHERE id=? AND po_id=?",
                    (integer(rl.get("item_id")), po_id)).fetchone()
                if not item:
                    continue
                qty = num(rl.get("qty"))
                new_recv = min(float(item["received_qty"]) + qty, float(item["qty"]))
                actual = new_recv - float(item["received_qty"])
                core.execute("UPDATE purchase_order_items SET received_qty=? WHERE id=?",
                             (new_recv, item["id"]))
                core.execute("UPDATE raw_materials SET stock_qty=stock_qty+? WHERE id=?",
                             (actual, item["material_id"]))
                _bid, _bno = create_batch(core, user["org_id"], "raw", item["material_id"], actual,
                                          source_ref=po["po_no"], user_id=user["id"])
                core.execute(
                    "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts,batch_no) "
                    "VALUES (?,'raw',?, ?, 'GRN received',?,?,?)",
                    (user["org_id"], item["material_id"], actual, po["po_no"], _bno, db.now_iso()))
                wh_adjust(core, user["org_id"], "raw", item["material_id"], actual)
                total_value += actual * float(item["unit_cost"])
            remaining = core.execute(
                "SELECT COUNT(*) c FROM purchase_order_items WHERE po_id=? AND received_qty<qty",
                (po_id,)).fetchone()["c"]
            new_status = "received" if remaining == 0 else "partial"
            core.execute("UPDATE purchase_orders SET status=? WHERE id=?", (new_status, po_id))
            audit(core, user, "purchase_receive", "purchase_order", po_id, f"Rs {total_value:.2f}")
            core.commit()
            if total_value > 0:
                vault = db.connect_vault()
                try:
                    services.post_journal(vault, user["org_id"], db.today_iso(),
                                          f"Raw material receipt {po['po_no']}",
                                          [("1100", total_value, 0), ("2000", 0, total_value)],
                                          source="purchase_receipt", source_id=po_id)
                    vault.commit()
                finally:
                    vault.close()
            return self._json(200, {"ok": True, "status": new_status, "received_value": round(total_value, 2)})
        raise ApiError(404, "Unknown purchase-orders endpoint.")

    # ---- inventory --------------------------------------------------------------------------------
    def _inventory(self, core, user, perms, method, route, body, query=None):
        query = query or {}
        if method == "GET" and route == ["inventory", "ledger"]:
            target = self._target_org(user, query)
            q = ("SELECT sm.*, date(sm.ts) AS mdate FROM stock_movements sm WHERE sm.org_id=?")
            p = [target]
            itype = query.get("item_type", [None])[0]
            if itype:
                if itype not in ("raw", "finished", "retail"):
                    raise ApiError(400, "item_type must be raw, finished or retail.")
                q += " AND sm.item_type=?"
                p.append(itype)
            if query.get("item_id"):
                q += " AND sm.item_id=?"
                p.append(integer(query["item_id"][0]))
            if query.get("from"):
                q += " AND date(sm.ts)>=?"
                p.append(query["from"][0])
            if query.get("to"):
                q += " AND date(sm.ts)<=?"
                p.append(query["to"][0])
            q += " ORDER BY sm.ts ASC, sm.id ASC LIMIT 1000"
            mats = {r["id"]: r for r in core.execute(
                "SELECT id, code, name FROM raw_materials WHERE org_id=?", (target,)).fetchall()}
            designs = {r["id"]: r for r in core.execute("SELECT id, code, name FROM designs").fetchall()}
            balances = {}
            movements = []
            for r in core.execute(q, p).fetchall():
                key = (r["item_type"], r["item_id"])
                balances[key] = round(balances.get(key, 0.0) + float(r["qty_delta"]), 2)
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs.get(r["item_id"])
                movements.append({
                    "date": r["mdate"], "item_type": r["item_type"], "item_id": r["item_id"],
                    "item_code": item["code"] if item else "", "item_name": item["name"] if item else "",
                    "qty_delta": float(r["qty_delta"]), "balance": balances[key],
                    "reason": r["reason"], "ref": r["ref"],
                })
            breakdown = []
            for r in core.execute(
                "SELECT ws.*, w.name warehouse_name, sl.name location_name FROM warehouse_stock ws "
                "JOIN warehouses w ON w.id=ws.warehouse_id LEFT JOIN stock_locations sl ON sl.id=ws.location_id "
                "WHERE ws.org_id=? ORDER BY w.name, ws.item_type, ws.item_id", (target,)).fetchall():
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs.get(r["item_id"])
                breakdown.append({**dict(r), "item_code": item["code"] if item else "",
                                  "item_name": item["name"] if item else ""})
            return self._json(200, {"movements": movements, "warehouse_breakdown": breakdown,
                                    "org_id": target,
                                    "note": "Running balance is within the filtered window."})
        if method == "GET" and len(route) == 1:
            out = {"raw": [], "finished": [], "retail": [], "movements": []}
            if perms["workspace"] in ("manufacturer", "steward"):
                oid = user["org_id"] if perms["workspace"] == "manufacturer" else integer(
                    route and "0")  # steward sees own platform stock (usually empty)
                out["raw"] = rows_to_dicts(core.execute(
                    "SELECT * FROM raw_materials WHERE org_id=? ORDER BY name", (oid,)).fetchall()) \
                    if perms["workspace"] == "manufacturer" else []
                out["finished"] = rows_to_dicts(core.execute(
                    "SELECT d.id design_id, d.code, d.name, COALESCE(SUM(sm.qty_delta),0) qty "
                    "FROM designs d LEFT JOIN stock_movements sm ON sm.item_type='finished' "
                    "AND sm.item_id=d.id AND sm.org_id=d.org_id WHERE d.org_id=? "
                    "GROUP BY d.id ORDER BY d.code", (oid,)).fetchall()) \
                    if perms["workspace"] == "manufacturer" else []
            if perms["workspace"] == "retailer":
                out["retail"] = rows_to_dicts(core.execute(
                    "SELECT rs.*, d.code, d.name FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                    "WHERE rs.retailer_org_id=? ORDER BY d.code", (user["org_id"],)).fetchall())
            out["dead_stock"] = analytics.dead_stock_report(
                core, 90, user["org_id"] if perms["workspace"] == "manufacturer" else None) \
                if perms["workspace"] in ("manufacturer", "steward") else []
            out["movements"] = rows_to_dicts(core.execute(
                "SELECT * FROM stock_movements WHERE org_id=? ORDER BY id DESC LIMIT 100",
                (user["org_id"],)).fetchall())
            return self._json(200, out)
        if method == "POST" and route == ["inventory", "adjust"]:
            self._require(user, "inventory_write")
            item_type = body.get("item_type")
            item_id = integer(body.get("item_id"))
            delta = num(body.get("qty_delta"))
            if item_type not in ("raw", "finished", "retail") or delta == 0:
                raise ApiError(400, "item_type (raw/finished/retail) and a non-zero qty_delta are required.")
            if item_type == "raw" and perms["workspace"] == "manufacturer":
                core.execute("UPDATE raw_materials SET stock_qty=stock_qty+? WHERE id=? AND org_id=?",
                             (delta, item_id, user["org_id"]))
            elif item_type == "retail" and perms["workspace"] == "retailer":
                core.execute(
                    "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
                    "VALUES (?,?,?,5,?) ON CONFLICT(retailer_org_id,design_id) "
                    "DO UPDATE SET qty_on_hand=retail_stock.qty_on_hand+excluded.qty_on_hand, updated_at=excluded.updated_at",
                    (user["org_id"], item_id, integer(delta), db.now_iso()))
            elif item_type == "finished" and perms["workspace"] == "manufacturer":
                pass  # movement below is the stock record
            else:
                raise ApiError(403, "Your role cannot adjust this stock type.")
            core.execute(
                "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) "
                "VALUES (?,?,?,?,?,?,?)",
                (user["org_id"], item_type, item_id, delta, body.get("reason", "Manual adjustment"),
                 body.get("ref", ""), db.now_iso()))
            wh_adjust(core, user["org_id"], item_type, item_id, delta,
                      warehouse_id=integer(body.get("warehouse_id")) or None,
                      location_id=integer(body.get("location_id")) or None)
            audit(core, user, "inventory_adjust", "inventory", item_id, f"{item_type} {delta:g}")
            core.commit()
            return self._json(200, {"ok": True})
        raise ApiError(404, "Unknown inventory endpoint.")

    # ---- POS (CONFIDENTIAL - retailer own org only) ------------------------------------------------------
    def _pos(self, core, user, perms, method, route, query, body):
        # Hard firewall: manufacturers can never use POS endpoints.
        if not perms.get("pos_write"):
            raise ApiError(403, "POS billing is available to retailer accounts only. "
                                "Retail prices, bills and margins are confidential to the retailer.")
        oid = user["org_id"]
        vault = db.connect_vault()
        try:
            def _day_summary(date_str):
                opening_row = vault.execute(
                    "SELECT counted_cash FROM pos_day_closes WHERE retailer_org_id=? AND close_date<? "
                    "ORDER BY close_date DESC LIMIT 1", (oid, date_str)).fetchone()
                opening = float(opening_row["counted_cash"]) if opening_row else 0.0
                by_mode = {"Cash": 0.0, "Bank Transfer": 0.0, "UPI": 0.0, "Card": 0.0, "Cheque": 0.0, "Credit": 0.0}
                agg = vault.execute(
                    "SELECT payment_mode, COALESCE(SUM(total),0) s FROM pos_sales "
                    "WHERE retailer_org_id=? AND bill_date=? AND status='paid' GROUP BY payment_mode",
                    (oid, date_str)).fetchall()
                for r in agg:
                    by_mode[r["payment_mode"] if r["payment_mode"] in by_mode else "Bank Transfer"] = float(r["s"])
                totals = vault.execute(
                    "SELECT COUNT(*) c, COALESCE(SUM(total),0) tot, COALESCE(SUM(discount),0) disc, "
                    "COALESCE(SUM(tax),0) tax FROM pos_sales WHERE retailer_org_id=? AND bill_date=? AND status='paid'",
                    (oid, date_str)).fetchone()
                cn = vault.execute(
                    "SELECT COALESCE(SUM(amount),0) tot, "
                    "COALESCE(SUM(CASE WHEN payment_mode='Cash' THEN amount ELSE 0 END),0) cash "
                    "FROM pos_credit_notes WHERE retailer_org_id=? AND credit_date=?",
                    (oid, date_str)).fetchone()
                expected = round(opening + by_mode["Cash"] - float(cn["cash"]), 2)
                return {
                    "date": date_str, "opening_cash": round(opening, 2),
                    "cash_sales": round(by_mode["Cash"], 2),
                    "bank_sales": round(by_mode["Bank Transfer"] + by_mode["Cheque"], 2),
                    "upi_sales": round(by_mode["UPI"], 2), "card_sales": round(by_mode["Card"], 2),
                    "credit_sales": round(by_mode["Credit"], 2),
                    "total_sales": round(float(totals["tot"]), 2), "discounts": round(float(totals["disc"]), 2),
                    "tax_collected": round(float(totals["tax"]), 2),
                    "credit_notes_total": round(float(cn["tot"]), 2),
                    "cash_credit_notes": round(float(cn["cash"]), 2),
                    "expected_cash": expected, "bills_count": int(totals["c"]),
                }

            if route == ["pos", "next-number"] and method == "GET":
                settings = get_org_settings(core, oid)
                prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
                n = vault.execute("SELECT COUNT(*) c FROM pos_sales WHERE retailer_org_id=?", (oid,)).fetchone()["c"] + 1
                bill_no = f"{prefix}-{1000 + n}"
                while vault.execute("SELECT 1 FROM pos_sales WHERE retailer_org_id=? AND bill_no=?",
                                    (oid, bill_no)).fetchone():
                    n += 1
                    bill_no = f"{prefix}-{1000 + n}"
                closed = vault.execute(
                    "SELECT 1 FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                    (oid, db.today_iso())).fetchone() is not None
                return self._json(200, {"bill_no": bill_no, "invoice_date": db.today_iso(),
                                        "day_closed": closed,
                                        "gst_rate": settings.get("gst_rate", "5")})
            if route == ["pos", "day-close"] and method == "GET":
                date_str = parse_payment_date(query.get("date", [db.today_iso()])[0])
                summary = _day_summary(date_str)
                closed_row = vault.execute(
                    "SELECT * FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                    (oid, date_str)).fetchone()
                summary["closed"] = closed_row is not None
                if closed_row:
                    summary["close_record"] = dict(closed_row)
                return self._json(200, {"summary": summary, "confidential": True})
            if route == ["pos", "day-close"] and method == "POST":
                self._require(user, "finance_view")
                date_str = db.today_iso()  # automatic day-end date (today)
                if vault.execute("SELECT 1 FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                                 (oid, date_str)).fetchone():
                    raise ApiError(409, f"Day {date_str} is already closed. Reopen it to make corrections.")
                counted = round(num(body.get("counted_cash")), 2)
                if counted < 0:
                    raise ApiError(400, "Counted cash cannot be negative.")
                s = _day_summary(date_str)
                variance = round(counted - s["expected_cash"], 2)
                cur = vault.execute(
                    "INSERT INTO pos_day_closes(retailer_org_id,close_date,opening_cash,cash_sales,bank_sales,"
                    "upi_sales,card_sales,credit_sales,total_sales,discounts,tax_collected,credit_notes_total,"
                    "cash_credit_notes,expected_cash,counted_cash,variance,bills_count,notes,closed_by,closed_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, date_str, s["opening_cash"], s["cash_sales"], s["bank_sales"], s["upi_sales"],
                     s["card_sales"], s["credit_sales"], s["total_sales"], s["discounts"], s["tax_collected"],
                     s["credit_notes_total"], s["cash_credit_notes"], s["expected_cash"], counted, variance,
                     s["bills_count"], (body.get("notes") or "").strip()[:200], user["id"], db.now_iso()))
                vault.commit()
                audit(core, user, "pos_day_close", "pos_day_close", cur.lastrowid,
                      f"{date_str} variance={variance}")
                core.commit()
                row = dict(vault.execute("SELECT * FROM pos_day_closes WHERE id=?", (cur.lastrowid,)).fetchone())
                return self._json(201, {"close": row})
            if route == ["pos", "day-close", "reopen"] and method == "POST":
                self._require(user, "finance_view")
                date_str = parse_payment_date(body.get("close_date") or "")
                cur = vault.execute("DELETE FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                                    (oid, date_str))
                vault.commit()
                if cur.rowcount == 0:
                    raise ApiError(404, "No closed day found for that date.")
                audit(core, user, "pos_day_reopen", "pos_day_close", None, date_str)
                core.commit()
                return self._json(200, {"ok": True, "summary": _day_summary(date_str)})
            if route == ["pos", "prices"] and method == "GET":
                # The Vault is a physically separate file; join with catalogue
                # data in Python instead of cross-database SQL.
                prices = rows_to_dicts(vault.execute(
                    "SELECT * FROM retail_prices WHERE retailer_org_id=? ORDER BY design_id",
                    (oid,)).fetchall())
                designs = {d["id"]: dict(d) for d in core.execute(
                    "SELECT id,code,name,wholesale_price FROM designs").fetchall()}
                catalogue = core.execute(
                    "SELECT id,code,name,wholesale_price FROM designs WHERE status='active' ORDER BY code").fetchall()
                priced_ids = {p["design_id"] for p in prices}
                online_map = {r["design_id"]: dict(r) for r in vault.execute(
                    "SELECT design_id, online_price, active FROM online_listings WHERE org_id=?",
                    (oid,)).fetchall()}
                for p in prices:
                    d = designs.get(p["design_id"], {})
                    p["code"], p["name"] = d.get("code", ""), d.get("name", "")
                    p["margin"] = round(float(p["retail_price"]) - float(p["unit_cost"]), 2)
                    ol = online_map.get(p["design_id"], {})
                    p["online_active"] = bool(ol.get("active"))
                    p["online_price"] = ol.get("online_price", p["retail_price"])
                unpriced = [{"design_id": d["id"], "code": d["code"], "name": d["name"],
                             "wholesale_price": d["wholesale_price"]}
                            for d in catalogue if d["id"] not in priced_ids]
                return self._json(200, {"prices": prices, "unpriced_designs": unpriced,
                                        "confidential": True})
            if route == ["pos", "prices"] and method == "PUT":
                did = integer(body.get("design_id"))
                rp = num(body.get("retail_price")); uc = num(body.get("unit_cost"))
                if did <= 0 or rp <= 0:
                    raise ApiError(400, "design_id and a positive retail_price are required.")
                vault.execute(
                    "INSERT INTO retail_prices(retailer_org_id,design_id,retail_price,unit_cost,effective_from,updated_at) "
                    "VALUES (?,?,?,?,?,?) ON CONFLICT(retailer_org_id,design_id) DO UPDATE SET "
                    "retail_price=excluded.retail_price, unit_cost=excluded.unit_cost, updated_at=excluded.updated_at",
                    (oid, did, rp, uc, db.today_iso(), db.now_iso()))
                vault.commit()
                audit(core, user, "retail_price_set", "design", did, "")
                core.commit()
                return self._json(200, {"ok": True})
            if route == ["pos", "loyalty"] and method == "GET":
                rows = vault.execute(
                    "SELECT customer_name, COALESCE(SUM(points_delta),0) balance, "
                    "COALESCE(SUM(CASE WHEN points_delta>0 THEN points_delta ELSE 0 END),0) earned, "
                    "COALESCE(-SUM(CASE WHEN points_delta<0 THEN points_delta ELSE 0 END),0) redeemed "
                    "FROM loyalty_points WHERE org_id=? GROUP BY customer_name ORDER BY balance DESC",
                    (oid,)).fetchall()
                return self._json(200, {"loyalty": rows_to_dicts(rows), "confidential": True})
            if route == ["pos", "online"] and method == "PUT":
                did = integer(body.get("design_id"))
                price = vault.execute(
                    "SELECT retail_price FROM retail_prices WHERE retailer_org_id=? AND design_id=?",
                    (oid, did)).fetchone()
                if not price:
                    raise ApiError(400, "Set a retail price before putting this design online.")
                oprice = num(body.get("online_price"), float(price["retail_price"]))
                active = 1 if body.get("active") else 0
                vault.execute(
                    "INSERT INTO online_listings(org_id,design_id,online_price,active) VALUES (?,?,?,?) "
                    "ON CONFLICT(org_id,design_id) DO UPDATE SET online_price=excluded.online_price, active=excluded.active",
                    (oid, did, oprice, active))
                vault.commit()
                audit(core, user, "online_listing", "design", did, "active" if active else "off")
                core.commit()
                return self._json(200, {"ok": True, "active": bool(active), "online_price": oprice})
            if route == ["pos", "credit-notes"] and method == "GET":
                rows = []
                for r in vault.execute(
                    "SELECT cn.*, s.bill_no, s.customer_name FROM pos_credit_notes cn "
                    "JOIN pos_sales s ON s.id=cn.pos_sale_id WHERE cn.retailer_org_id=? ORDER BY cn.id DESC LIMIT 200",
                    (oid,)).fetchall():
                    d = dict(r)
                    d["items"] = rows_to_dicts(vault.execute(
                        "SELECT * FROM pos_credit_note_items WHERE credit_note_id=?", (r["id"],)).fetchall())
                    rows.append(d)
                return self._json(200, {"credit_notes": rows, "confidential": True})
            if route == ["pos", "credit-notes"] and method == "POST":
                bill = vault.execute(
                    "SELECT * FROM pos_sales WHERE id=? AND retailer_org_id=? AND status='paid'",
                    (integer(body.get("pos_sale_id")), oid)).fetchone()
                if not bill:
                    raise ApiError(400, "Choose a paid bill of your store.")
                if vault.execute("SELECT 1 FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                                 (oid, db.today_iso())).fetchone():
                    raise ApiError(409, "Today is already closed (Day-End). An admin must reopen the day first.")
                amount = round(num(body.get("amount")), 2)
                if amount <= 0:
                    raise ApiError(400, "Credit amount must be greater than zero.")
                prev_total = vault.execute(
                    "SELECT COALESCE(SUM(amount),0) s FROM pos_credit_notes WHERE pos_sale_id=?",
                    (bill["id"],)).fetchone()["s"]
                if prev_total + amount > float(bill["total"]) + 0.005:
                    raise ApiError(400, "Credit total exceeds the bill amount (including previous credit notes).")
                bill_items = {r["design_id"]: r for r in vault.execute(
                    "SELECT * FROM pos_sale_items WHERE sale_id=?", (bill["id"],)).fetchall()}
                already_qty = {}
                for r in vault.execute(
                    "SELECT i.design_id, SUM(i.qty) q FROM pos_credit_note_items i "
                    "JOIN pos_credit_notes cn ON cn.id=i.credit_note_id WHERE cn.pos_sale_id=? GROUP BY i.design_id",
                    (bill["id"],)).fetchall():
                    already_qty[r["design_id"]] = int(r["q"])
                lines = []
                for it in (body.get("items") or []):
                    did = integer(it.get("design_id"))
                    qty = integer(it.get("qty"))
                    if did not in bill_items:
                        raise ApiError(400, "Each credit line must be an item on the original bill.")
                    if qty <= 0:
                        raise ApiError(400, "Credit quantities must be greater than zero.")
                    if already_qty.get(did, 0) + qty > int(bill_items[did]["qty"]):
                        raise ApiError(400, "Credit quantity exceeds the sold quantity for an item.")
                    lines.append((did, qty, float(bill_items[did]["unit_price"]),
                                  round(float(bill_items[did]["unit_price"]) * qty, 2)))
                goods_returned = 1 if body.get("goods_returned") else 0
                if goods_returned and not lines:
                    raise ApiError(400, "Add return items when goods are being returned.")
                pay_mode = normalize_payment_mode(body.get("payment_mode") or bill["payment_mode"], "UPI")
                pay_ref = (body.get("payment_ref") or "").strip()[:60]
                settings = get_org_settings(core, oid)
                try:
                    gst_rate = float(settings.get("gst_rate", 5)) / 100.0
                except Exception:
                    gst_rate = GST_RATE
                taxable = round(amount / (1 + gst_rate), 2) if gst_rate else amount
                tax_part = round(amount - taxable, 2)
                prefix = "".join(ch for ch in str(settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
                n = vault.execute("SELECT COUNT(*) c FROM pos_credit_notes WHERE retailer_org_id=?", (oid,)).fetchone()["c"] + 1
                credit_no = f"{prefix}-CN-{1000 + n}"
                while vault.execute("SELECT 1 FROM pos_credit_notes WHERE retailer_org_id=? AND credit_no=?",
                                    (oid, credit_no)).fetchone():
                    n += 1
                    credit_no = f"{prefix}-CN-{1000 + n}"
                cdate = db.today_iso()  # automatic document date
                acct = "1000" if pay_mode == "Cash" else "1010"
                jid = services.post_journal(
                    vault, oid, cdate,
                    f"Credit note {credit_no} against {bill['bill_no']} · {pay_mode}" + (f" · Ref {pay_ref}" if pay_ref else ""),
                    [("4010", taxable, 0), ("2010", tax_part, 0), (acct, 0, amount)],
                    source="pos_credit")
                cur = vault.execute(
                    "INSERT INTO pos_credit_notes(retailer_org_id,pos_sale_id,credit_no,credit_date,reason,amount,"
                    "payment_mode,payment_ref,goods_returned,journal_id,created_by,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (oid, bill["id"], credit_no, cdate, (body.get("reason") or "").strip(), amount,
                     pay_mode, pay_ref, goods_returned, jid, user["id"], db.now_iso()))
                cn_id = cur.lastrowid
                for did, qty, up, lt in lines:
                    vault.execute(
                        "INSERT INTO pos_credit_note_items(credit_note_id,design_id,qty,unit_price,line_total) VALUES (?,?,?,?,?)",
                        (cn_id, did, qty, up, lt))
                vault.commit()
                if goods_returned:
                    for did, qty, up, lt in lines:
                        core.execute(
                            "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
                            "VALUES (?,?,?,5,?) ON CONFLICT(retailer_org_id,design_id) "
                            "DO UPDATE SET qty_on_hand=retail_stock.qty_on_hand+excluded.qty_on_hand, updated_at=excluded.updated_at",
                            (oid, did, qty, db.now_iso()))
                        wh_adjust(core, oid, "retail", did, float(qty))
                        core.execute(
                            "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
                            "source,channel,status,note,created_by,created_at,updated_at) "
                            "VALUES (?,?, 'sale',?,?,'pos_credit',?,'validated',?, ?,?,?)",
                            (oid, did, -qty, cdate, "Store", f"Credit note {credit_no} against {bill['bill_no']}",
                             user["id"], db.now_iso(), db.now_iso()))
                audit(core, user, "pos_credit_create", "pos_credit_note", cn_id, credit_no)
                core.commit()
                row = dict(vault.execute(
                    "SELECT cn.*, s.bill_no, s.customer_name FROM pos_credit_notes cn "
                    "JOIN pos_sales s ON s.id=cn.pos_sale_id WHERE cn.id=?", (cn_id,)).fetchone())
                row["items"] = rows_to_dicts(vault.execute(
                    "SELECT * FROM pos_credit_note_items WHERE credit_note_id=?", (cn_id,)).fetchall())
                return self._json(201, {"credit_note": row})
            if route == ["pos", "bills"] and method == "GET":
                bills = rows_to_dicts(vault.execute(
                    "SELECT * FROM pos_sales WHERE retailer_org_id=? ORDER BY id DESC LIMIT 200",
                    (oid,)).fetchall())
                for b in bills:
                    b["items"] = rows_to_dicts(vault.execute(
                        "SELECT * FROM pos_sale_items WHERE sale_id=?", (b["id"],)).fetchall())
                return self._json(200, {"bills": bills, "confidential": True})
            if route == ["pos", "bills"] and method == "POST":
                if vault.execute("SELECT 1 FROM pos_day_closes WHERE retailer_org_id=? AND close_date=?",
                                 (oid, db.today_iso())).fetchone():
                    raise ApiError(409, "Today is already closed (Day-End). An admin must reopen the day to bill again.")
                items = body.get("items") or []
                if not items:
                    raise ApiError(400, "Add at least one item to the bill.")
                discount = num(body.get("discount"))
                _settings = get_org_settings(core, oid)
                try:
                    gst_rate = float(_settings.get("gst_rate", 5)) / 100.0
                except Exception:
                    gst_rate = GST_RATE
                customer_name = (body.get("customer_name") or "Walk-in customer").strip()
                redeem_points = integer(body.get("redeem_points"))
                if redeem_points < 0:
                    raise ApiError(400, "Redeem points cannot be negative.")
                if redeem_points > 0:
                    bal_row = vault.execute(
                        "SELECT COALESCE(SUM(points_delta),0) b FROM loyalty_points "
                        "WHERE org_id=? AND customer_name=?", (oid, customer_name)).fetchone()
                    if redeem_points > int(bal_row["b"]):
                        raise ApiError(400, f"{customer_name} has only {int(bal_row['b'])} loyalty points.")
                    discount += redeem_points / 10.0  # 100 points = ₹10
                subtotal = cost_total = 0.0
                lines = []
                for it in items:
                    did = integer(it.get("design_id")); qty = integer(it.get("qty"), 0)
                    price = vault.execute(
                        "SELECT * FROM retail_prices WHERE retailer_org_id=? AND design_id=?",
                        (oid, did)).fetchone()
                    if not price:
                        raise ApiError(400, f"Design {did} has no retail price set. Set prices before billing.")
                    if qty <= 0:
                        raise ApiError(400, "Quantities must be positive.")
                    subtotal += float(price["retail_price"]) * qty
                    cost_total += float(price["unit_cost"]) * qty
                    d = core.execute("SELECT code,name FROM designs WHERE id=?", (did,)).fetchone()
                    lines.append((did, f"{d['code']} - {d['name']}" if d else "", qty,
                                  float(price["retail_price"]), float(price["unit_cost"]),
                                  float(price["retail_price"]) * qty))
                if discount < 0 or discount > subtotal:
                    raise ApiError(400, "Discount cannot exceed the subtotal.")
                taxable = subtotal - discount
                tax = round(taxable * gst_rate, 2)
                total = round(taxable + tax, 2)
                # bill number (prefix configurable in Business Settings, Business-style)
                _prefix = "".join(ch for ch in str(_settings.get("invoice_prefix", "BILL")) if ch.isalnum()) or "BILL"
                n = vault.execute("SELECT COUNT(*) c FROM pos_sales WHERE retailer_org_id=?",
                                  (oid,)).fetchone()["c"] + 1
                bill_no = f"{_prefix}-{1000 + n}"
                while vault.execute("SELECT 1 FROM pos_sales WHERE retailer_org_id=? AND bill_no=?",
                                    (oid, bill_no)).fetchone():
                    n += 1; bill_no = f"{_prefix}-{1000 + n}"
                pay_mode = normalize_payment_mode(body.get("payment_mode") or "UPI", "UPI")
                pay_ref = (body.get("payment_ref") or "").strip()[:60]
                cur = vault.execute(
                    "INSERT INTO pos_sales(retailer_org_id,bill_no,bill_date,customer_name,payment_mode,payment_ref,"
                    "subtotal,discount,tax,total,cost_total,status,created_by,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,'paid',?,?)",
                    (oid, bill_no, db.today_iso(), body.get("customer_name") or "Walk-in customer",
                     pay_mode, pay_ref, round(subtotal, 2), round(discount, 2),
                     tax, total, round(cost_total, 2), user["id"], db.now_iso()))
                sid = cur.lastrowid
                for did, desc, qty, up, ucost, lt in lines:
                    vault.execute(
                        "INSERT INTO pos_sale_items(sale_id,design_id,description,qty,unit_price,unit_cost,line_total) "
                        "VALUES (?,?,?,?,?,?,?)", (sid, did, desc, qty, up, ucost, lt))
                account = "1000" if pay_mode == "Cash" else "1010"
                services.post_journal(vault, oid, db.today_iso(),
                                      f"POS bill {bill_no} · {pay_mode}" + (f" · Ref {pay_ref}" if pay_ref else ""),
                                      [(account, total, 0), ("4010", 0, round(taxable, 2)),
                                       ("2010", 0, tax)], source="pos", source_id=sid)
                if cost_total > 0:
                    services.post_journal(vault, oid, db.today_iso(), f"POS COGS {bill_no}",
                                          [("5000", round(cost_total, 2), 0), ("1120", 0, round(cost_total, 2))],
                                          source="pos_cogs", source_id=sid)
                vault.commit()
                # loyalty: redeem first (100 pts = ₹10), then earn 1 pt per ₹100 for named customers
                points_earned = 0
                if customer_name and customer_name.lower() != "walk-in customer":
                    if redeem_points > 0:
                        vault.execute(
                            "INSERT INTO loyalty_points(org_id,customer_name,bill_id,points_delta,created_at) "
                            "VALUES (?,?,?,?,?)", (oid, customer_name, sid, -redeem_points, db.now_iso()))
                    points_earned = int(total // 100)
                    if points_earned > 0:
                        vault.execute(
                            "INSERT INTO loyalty_points(org_id,customer_name,bill_id,points_delta,created_at) "
                            "VALUES (?,?,?,?,?)", (oid, customer_name, sid, points_earned, db.now_iso()))
                    vault.commit()
                # shared (non-confidential) effects: demand signal + stock decrement.
                # NOTE: only quantities leave the vault - never prices/revenue.
                for did, desc, qty, up, ucost, lt in lines:
                    core.execute(
                        "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
                        "source,channel,status,note,created_by,created_at,updated_at) "
                        "VALUES (?,?, 'sale',?,?,'pos',?,'validated',?, ?,?,?)",
                        (oid, did, qty, db.today_iso(), body.get("payment_mode") or "UPI",
                         f"POS {bill_no}", user["id"], db.now_iso(), db.now_iso()))
                    core.execute(
                        "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
                        "VALUES (?,?,?,5,?) ON CONFLICT(retailer_org_id,design_id) "
                        "DO UPDATE SET qty_on_hand=retail_stock.qty_on_hand-?, updated_at=excluded.updated_at",
                        (oid, did, -qty, db.now_iso(), qty))
                audit(core, user, "pos_bill", "pos_sale", sid, bill_no)
                core.commit()
                return self._json(201, {"id": sid, "bill_no": bill_no, "subtotal": round(subtotal, 2),
                                        "discount": round(discount, 2), "tax": tax, "total": total,
                                        "points_earned": points_earned, "points_redeemed": redeem_points,
                                        "payment_mode": pay_mode, "payment_ref": pay_ref})
            if method == "POST" and len(route) == 4 and route[1] == "bills" and route[3] == "void":
                self._require(user, "finance_view")
                sid = integer(route[2])
                bill = vault.execute(
                    "SELECT * FROM pos_sales WHERE id=? AND retailer_org_id=?", (sid, oid)).fetchone()
                if not bill:
                    raise ApiError(404, "Bill not found.")
                if bill["status"] == "voided":
                    raise ApiError(400, "Bill is already voided.")
                vault.execute("UPDATE pos_sales SET status='voided' WHERE id=?", (sid,))
                taxable = round(float(bill["subtotal"]) - float(bill["discount"]), 2)
                services.post_journal(vault, oid, db.today_iso(), f"Void {bill['bill_no']}",
                                      [("4010", taxable, 0), ("2010", float(bill["tax"]), 0),
                                       ("1010", 0, float(bill["total"]))], source="pos_void", source_id=sid)
                if float(bill["cost_total"]) > 0:
                    services.post_journal(vault, oid, db.today_iso(), f"Void COGS {bill['bill_no']}",
                                          [("1120", float(bill["cost_total"]), 0),
                                           ("5000", 0, float(bill["cost_total"]))],
                                          source="pos_void_cogs", source_id=sid)
                vault.commit()
                for it in vault.execute("SELECT * FROM pos_sale_items WHERE sale_id=?", (sid,)).fetchall():
                    core.execute(
                        "UPDATE retail_stock SET qty_on_hand=qty_on_hand+?, updated_at=? "
                        "WHERE retailer_org_id=? AND design_id=?",
                        (it["qty"], db.now_iso(), oid, it["design_id"]))
                    core.execute(
                        "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
                        "source,channel,status,note,created_by,created_at,updated_at) "
                        "VALUES (?,?, 'sale',?,?,'pos_void',?,'validated',?, ?,?,?)",
                        (oid, it["design_id"], -it["qty"], db.today_iso(), "Store",
                         f"Void {bill['bill_no']}", user["id"], db.now_iso(), db.now_iso()))
                audit(core, user, "pos_void", "pos_sale", sid, bill["bill_no"])
                core.commit()
                return self._json(200, {"ok": True})
        finally:
            vault.close()
        raise ApiError(404, "Unknown POS endpoint.")

    # ---- finance (own org, admin) ---------------------------------------------------------------------
    def _finance(self, core, user, perms, method, route, query, body):
        self._require(user, "finance_view")
        oid = self._target_org(user, query)
        vault = db.connect_vault()
        try:
            if route == ["finance", "accounts"] and method == "GET":
                report = services.financial_reports(vault, oid)
                return self._json(200, {"org_id": oid, **report})
            if route == ["finance", "journal"] and method == "GET":
                journals = rows_to_dicts(vault.execute(
                    "SELECT * FROM fin_journal WHERE org_id=? ORDER BY entry_date DESC, id DESC LIMIT 200",
                    (oid,)).fetchall())
                for j in journals:
                    j["lines"] = rows_to_dicts(vault.execute(
                        "SELECT * FROM fin_lines WHERE journal_id=? ORDER BY id", (j["id"],)).fetchall())
                return self._json(200, {"journals": journals})
            if route == ["finance", "journal"] and method == "POST":
                lines = [(l.get("account_code", ""), num(l.get("debit")), num(l.get("credit")))
                         for l in (body.get("lines") or [])]
                try:
                    jid = services.post_journal(vault, oid, body.get("entry_date") or db.today_iso(),
                                                body.get("memo", "Manual journal"), lines,
                                                source="manual")
                except ValueError as exc:
                    raise ApiError(400, str(exc))
                vault.commit()
                audit(core, user, "journal_post", "journal", jid, body.get("memo", ""))
                core.commit()
                return self._json(201, {"id": jid})
            if route == ["finance", "reconcile"] and method == "GET":
                lines = rows_to_dicts(vault.execute(
                    "SELECT l.id line_id, l.account_code, l.debit, l.credit, j.entry_date, j.memo, j.source "
                    "FROM fin_lines l JOIN fin_journal j ON j.id=l.journal_id "
                    "WHERE j.org_id=? AND l.account_code IN ('1000','1010') "
                    "ORDER BY j.entry_date DESC, l.id DESC LIMIT 200", (oid,)).fetchall())
                done = {r["fin_line_id"]: dict(r) for r in vault.execute(
                    "SELECT * FROM bank_recon WHERE org_id=?", (oid,)).fetchall()}
                for ln in lines:
                    rec = done.get(ln["line_id"])
                    ln["reconciled"] = bool(rec)
                    ln["recon_ref"] = rec["ref"] if rec else ""
                    ln["statement_date"] = rec["statement_date"] if rec else ""
                return self._json(200, {"lines": lines})
            if route == ["finance", "reconcile"] and method == "POST":
                if user["role"] == "steward" and oid != user["org_id"]:
                    raise ApiError(403, "Steward cannot reconcile another organisation's bank lines.")
                line_id = integer(body.get("line_id"))
                exists = vault.execute(
                    "SELECT 1 FROM fin_lines l JOIN fin_journal j ON j.id=l.journal_id "
                    "WHERE l.id=? AND j.org_id=? AND l.account_code IN ('1000','1010')",
                    (line_id, oid)).fetchone()
                if not exists:
                    raise ApiError(400, "Choose a cash/bank journal line of your organisation.")
                vault.execute(
                    "INSERT INTO bank_recon(org_id,fin_line_id,ref,statement_date,created_at) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(fin_line_id) DO UPDATE SET ref=excluded.ref, statement_date=excluded.statement_date",
                    (oid, line_id, body.get("ref", ""), body.get("statement_date") or db.today_iso(), db.now_iso()))
                vault.commit()
                audit(core, user, "bank_reconcile", "fin_line", line_id, body.get("ref", ""))
                core.commit()
                return self._json(200, {"ok": True})
        finally:
            vault.close()
        raise ApiError(404, "Unknown finance endpoint.")

    # ---- employees & payroll ---------------------------------------------------------------------------------
    def _employees(self, core, user, perms, method, body):
        self._require(user, "payroll_view")
        vault = db.connect_vault()
        try:
            if method == "GET":
                rows = vault.execute(
                    "SELECT * FROM employees WHERE org_id=? ORDER BY name", (user["org_id"],)).fetchall()
                return self._json(200, {"employees": rows_to_dicts(rows)})
            if method == "POST":
                self._require(user, "payroll_run")
                code = (body.get("code") or "").strip()
                if not code or not (body.get("name") or "").strip():
                    raise ApiError(400, "Employee code and name are required.")
                try:
                    cur = vault.execute(
                        "INSERT INTO employees(org_id,code,name,designation,department,base_salary,hra,"
                        "allowances,deductions,joined_on,active) VALUES (?,?,?,?,?,?,?,?,?,?,1)",
                        (user["org_id"], code, body.get("name"), body.get("designation", ""),
                         body.get("department", ""), num(body.get("base_salary")), num(body.get("hra")),
                         num(body.get("allowances")), num(body.get("deductions")),
                         body.get("joined_on") or db.today_iso()))
                except Exception:
                    raise ApiError(409, "An employee with this code already exists.")
                vault.commit()
                return self._json(201, {"id": cur.lastrowid})
            if method == "PUT":
                self._require(user, "payroll_run")
                vault.execute(
                    "UPDATE employees SET name=?,designation=?,department=?,base_salary=?,hra=?,"
                    "allowances=?,deductions=?,active=? WHERE id=? AND org_id=?",
                    (body.get("name", ""), body.get("designation", ""), body.get("department", ""),
                     num(body.get("base_salary")), num(body.get("hra")), num(body.get("allowances")),
                     num(body.get("deductions")), integer(body.get("active"), 1),
                     integer(body.get("id")), user["org_id"]))
                vault.commit()
                return self._json(200, {"ok": True})
        finally:
            vault.close()
        raise ApiError(404, "Unknown employees endpoint.")

    def _payroll(self, core, user, perms, method, route, query, body):
        self._require(user, "payroll_view")
        oid = self._target_org(user, query) if method == "GET" else user["org_id"]
        vault = db.connect_vault()
        try:
            if route == ["payroll", "runs"] and method == "GET":
                return self._json(200, {"runs": rows_to_dicts(vault.execute(
                    "SELECT * FROM payroll_runs WHERE org_id=? ORDER BY period DESC", (oid,)).fetchall())})
            if method == "GET" and len(route) == 4 and route[1] == "runs" and route[3] == "payslips":
                run = vault.execute("SELECT * FROM payroll_runs WHERE id=? AND org_id=?",
                                    (integer(route[2]), oid)).fetchone()
                if not run:
                    raise ApiError(404, "Payroll run not found.")
                slips = rows_to_dicts(vault.execute(
                    "SELECT p.*, e.code, e.name, e.designation FROM payslips p "
                    "JOIN employees e ON e.id=p.employee_id WHERE p.run_id=? ORDER BY e.name",
                    (run["id"],)).fetchall())
                return self._json(200, {"run": dict(run), "payslips": slips})
            if route == ["payroll", "run"] and method == "POST":
                self._require(user, "payroll_run")
                period = (body.get("period") or date.today().strftime("%Y-%m")).strip()
                if len(period) != 7 or period[4] != "-":
                    raise ApiError(400, "Period must be YYYY-MM.")
                if vault.execute("SELECT 1 FROM payroll_runs WHERE org_id=? AND period=?",
                                 (oid, period)).fetchone():
                    raise ApiError(409, f"Payroll for {period} has already been processed.")
                emps = vault.execute(
                    "SELECT * FROM employees WHERE org_id=? AND active=1 ORDER BY name", (oid,)).fetchall()
                if not emps:
                    raise ApiError(400, "No active employees to pay.")
                total_gross = total_ded = total_net = 0.0
                slips = []
                for e in emps:
                    gross = float(e["base_salary"]) + float(e["hra"]) + float(e["allowances"])
                    ded = float(e["deductions"])
                    net = gross - ded
                    if net < 0:
                        raise ApiError(400, f"Deductions exceed gross pay for {e['name']}.")
                    slips.append((e["id"], round(gross, 2), round(ded, 2), round(net, 2)))
                    total_gross += gross; total_ded += ded; total_net += net
                jid = services.post_journal(
                    vault, oid, db.today_iso(), f"Payroll {period}",
                    [("5100", round(total_gross, 2), 0), ("1010", 0, round(total_net, 2)),
                     ("2020", 0, round(total_ded, 2))], source="payroll")
                cur = vault.execute(
                    "INSERT INTO payroll_runs(org_id,period,status,total_gross,total_deductions,total_net,"
                    "journal_id,processed_at) VALUES (?,?, 'processed',?,?,?,?,?)",
                    (oid, period, round(total_gross, 2), round(total_ded, 2),
                     round(total_net, 2), jid, db.now_iso()))
                run_id = cur.lastrowid
                vault.executemany(
                    "INSERT INTO payslips(run_id,employee_id,gross,deductions,net) VALUES (?,?,?,?,?)",
                    [(run_id, eid, g, d, n) for eid, g, d, n in slips])
                vault.commit()
                audit(core, user, "payroll_run", "payroll_run", run_id, period)
                core.commit()
                return self._json(201, {"id": run_id, "period": period, "journal_id": jid,
                                        "total_gross": round(total_gross, 2),
                                        "total_deductions": round(total_ded, 2),
                                        "total_net": round(total_net, 2), "employees_paid": len(slips),
                                        "payslips": [{"employee_id": s[0], "gross": s[1],
                                                      "deductions": s[2], "net": s[3]} for s in slips]})
        finally:
            vault.close()
        raise ApiError(404, "Unknown payroll endpoint.")

    # ---- MIS reports --------------------------------------------------------------------------------------------
    def _reports(self, core, user, perms, method, route, query):
        if method != "GET" or len(route) != 2:
            raise ApiError(404, "Unknown report.")
        rtype = route[1]
        fmt = query.get("format", ["json"])[0]
        note = "Generated from Weavewise records. Figures from retailer POS/pricing are included ONLY in the retailer's own reports."
        columns, rows = [], []
        oid = user["org_id"]
        if rtype == "ca-pack":
            # Business-style "Share with CA": one ZIP of the key books for your CA.
            target = oid if user["role"] != "steward" else self._target_org(user, query)

            def _csv(cols, data):
                buf = io.StringIO()
                w = csv.writer(buf)
                w.writerow(cols)
                w.writerows(data)
                return buf.getvalue()

            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                z.writestr("README.txt",
                           "Weavewise CA Pack\nGenerated for your chartered accountant.\n"
                           "Contains only your organisation's own records (retailer pricing/revenue "
                           "included only when the requesting organisation is that retailer).\n")
                txns = self._build_transactions(core, user, target)
                z.writestr("daybook.csv", _csv(
                    ["Date", "Type", "Description", "Party", "Amount", "Qty"],
                    [[t["date"], t["type"], t["description"], t["party"], t["amount"] or "", t["qty"] or ""] for t in txns]))
                vault = db.connect_vault()
                try:
                    jrows = vault.execute(
                        "SELECT j.entry_date, j.memo, l.account_code, l.debit, l.credit FROM fin_journal j "
                        "JOIN fin_lines l ON l.journal_id=j.id WHERE j.org_id=? ORDER BY j.entry_date, j.id",
                        (target,)).fetchall()
                    z.writestr("journal.csv", _csv(
                        ["Date", "Memo", "Account", "Debit", "Credit"],
                        [[r["entry_date"], r["memo"], r["account_code"], r["debit"], r["credit"]] for r in jrows]))
                    prows = vault.execute(
                        "SELECT period, total_gross, total_deductions, total_net FROM payroll_runs "
                        "WHERE org_id=? ORDER BY period", (target,)).fetchall()
                    z.writestr("payroll.csv", _csv(
                        ["Period", "Gross", "Deductions", "Net"],
                        [[r["period"], r["total_gross"], r["total_deductions"], r["total_net"]] for r in prows]))
                    if user["role"].startswith("retailer"):
                        brows = vault.execute(
                            "SELECT bill_no, bill_date, customer_name, subtotal, discount, tax, total, payment_mode "
                            "FROM pos_sales WHERE retailer_org_id=? AND status='paid' ORDER BY bill_date",
                            (target,)).fetchall()
                        z.writestr("pos-bills.csv", _csv(
                            ["Bill", "Date", "Customer", "Subtotal", "Discount", "Tax", "Total", "Mode"],
                            [list(r) for r in brows]))
                finally:
                    vault.close()
                if user["role"].startswith("retailer"):
                    irows = core.execute(
                        "SELECT d.code, d.name, rs.qty_on_hand FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                        "WHERE rs.retailer_org_id=?", (target,)).fetchall()
                else:
                    irows = core.execute(
                        "SELECT code, name, stock_qty FROM raw_materials WHERE org_id=?", (target,)).fetchall()
                z.writestr("inventory.csv", _csv(["Code", "Item", "Qty"], [list(r) for r in irows]))
            audit(core, user, "ca_pack", "report", None, "zip")
            core.commit()
            return self._send(200, buf.getvalue(), "application/zip",
                              {"Content-Disposition": 'attachment; filename="weavewise-ca-pack.zip"'})
        if rtype == "demand-summary":
            window = integer(query.get("window_days", ["90"])[0], 90)
            mfr = oid if perms["workspace"] == "manufacturer" else None
            result = analytics.intelligence(core, window, "design", mfr)
            columns = ["Design", "Confirmed (sales+preorders)", "Indicative (enquiries)",
                       "Retail stock", "Contributing retailers", "Suppressed"]
            rows = [[i["label"], i["confirmed_demand"], i["indicative_demand"],
                     i["retail_stock_on_hand"], i["contributing_retailers"],
                     "Yes" if i["suppressed"] else "No"] for i in result["items"]]
        elif rtype == "dead-stock":
            mfr = oid if perms["workspace"] == "manufacturer" else None
            if perms["workspace"] == "retailer":
                raise ApiError(403, "Dead-stock at finished-goods level is a manufacturer report; "
                                    "retailers see their own stock in Inventory.")
            items = analytics.dead_stock_report(core, 90, mfr)
            columns = ["Code", "Design", "Manufacturer", "Total stock", "Confirmed demand (90d)", "Risk", "Suggestion"]
            rows = [[i["code"], i["name"], i["manufacturer"], i["total_stock"],
                     i["confirmed_demand"], i["risk"], i["suggestion"]] for i in items]
        elif rtype == "sales-by-design":
            if perms["workspace"] == "retailer":
                vault = db.connect_vault()
                try:
                    # separate-file join done in Python (aggregate in vault, label from core):
                    agg = {}
                    for it in vault.execute(
                        "SELECT i.design_id, i.qty, i.line_total FROM pos_sale_items i "
                        "JOIN pos_sales s ON s.id=i.sale_id WHERE s.retailer_org_id=? AND s.status='paid'",
                        (oid,)).fetchall():
                        a = agg.setdefault(it["design_id"], {"qty": 0, "revenue": 0.0})
                        a["qty"] += it["qty"]; a["revenue"] += float(it["line_total"])
                    designs = {d["id"]: dict(d) for d in core.execute(
                        "SELECT id,code,name FROM designs").fetchall()}
                finally:
                    vault.close()
                columns = ["Code", "Design", "Units sold (POS)", "Revenue (own, confidential)"]
                rows = [[designs.get(k, {}).get("code", k), designs.get(k, {}).get("name", ""),
                         v["qty"], round(v["revenue"], 2)] for k, v in sorted(agg.items())]
                note = "Retailer-own POS revenue. This report is never shared with manufacturers."
            elif perms["workspace"] == "manufacturer":
                result = analytics.intelligence(core, 90, "design", oid)
                columns = ["Design", "Confirmed demand", "Indicative demand", "Retail stock"]
                rows = [[i["label"], i["confirmed_demand"], i["indicative_demand"],
                         i["retail_stock_on_hand"]] for i in result["items"]]
                note = "Aggregated demand units only - no retailer prices, margins or revenue."
            else:
                raise ApiError(403, "Sales-by-design is not available for platform accounts in this view.")
        elif rtype == "pos-summary":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "POS summary is confidential retailer data and cannot be "
                                    "provided to manufacturers.")
            target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
            vault = db.connect_vault()
            try:
                brows = vault.execute(
                    "SELECT bill_date, payment_mode, COUNT(*) bills, SUM(total) revenue, SUM(cost_total) cost "
                    "FROM pos_sales WHERE retailer_org_id=? AND status='paid' GROUP BY bill_date, payment_mode "
                    "ORDER BY bill_date DESC", (target,)).fetchall()
            finally:
                vault.close()
            columns = ["Date", "Payment mode", "Bills", "Revenue", "Cost", "Gross margin"]
            rows = [[r["bill_date"], r["payment_mode"], r["bills"], round(float(r["revenue"] or 0), 2),
                     round(float(r["cost"] or 0), 2),
                     round(float(r["revenue"] or 0) - float(r["cost"] or 0), 2)] for r in brows]
        elif rtype == "purchases":
            self._require(user, "purchase_write")
            prows = core.execute(
                "SELECT po.po_no, po.order_date, po.status, s.name supplier FROM purchase_orders po "
                "JOIN suppliers s ON s.id=po.supplier_id WHERE po.org_id=? ORDER BY po.id DESC",
                (oid,)).fetchall()
            totals = {}
            for r in prows:
                totals[r["po_no"]] = core.execute(
                    "SELECT COALESCE(SUM(qty*unit_cost),0) t FROM purchase_order_items poi "
                    "JOIN purchase_orders po ON po.id=poi.po_id WHERE po.po_no=?", (r["po_no"],)).fetchone()["t"]
            columns = ["PO No", "Date", "Supplier", "Status", "Value"]
            rows = [[r["po_no"], r["order_date"], r["supplier"], r["status"],
                     round(float(totals.get(r["po_no"], 0)), 2)] for r in prows]
        elif rtype == "production":
            self._require(user, "production_write")
            prows = core.execute(
                "SELECT p.po_no, p.start_date, p.due_date, p.status, p.qty, d.code, d.name "
                "FROM production_orders p JOIN designs d ON d.id=p.design_id WHERE p.org_id=? ORDER BY p.id DESC",
                (oid,)).fetchall()
            columns = ["PO No", "Start", "Due", "Status", "Qty", "Design", "Name"]
            rows = [[r["po_no"], r["start_date"], r["due_date"], r["status"], r["qty"],
                     r["code"], r["name"]] for r in prows]
        elif rtype == "payroll-summary":
            self._require(user, "payroll_view")
            target = self._target_org(user, query)
            vault = db.connect_vault()
            try:
                prows = vault.execute(
                    "SELECT period,total_gross,total_deductions,total_net,status FROM payroll_runs "
                    "WHERE org_id=? ORDER BY period DESC", (target,)).fetchall()
            finally:
                vault.close()
            columns = ["Period", "Gross", "Deductions", "Net paid", "Status"]
            rows = [[r["period"], r["total_gross"], r["total_deductions"], r["total_net"], r["status"]]
                    for r in prows]
        elif rtype == "inventory":
            if perms["workspace"] == "manufacturer":
                irows = rows_to_dicts(core.execute(
                    "SELECT code,name,stock_qty,reorder_level,uom,unit_cost FROM raw_materials WHERE org_id=?",
                    (oid,)).fetchall())
                columns = ["Code", "Material", "Stock", "Reorder level", "UoM", "Unit cost", "Stock value"]
                rows = [[r["code"], r["name"], r["stock_qty"], r["reorder_level"], r["uom"],
                         r["unit_cost"], round(float(r["stock_qty"]) * float(r["unit_cost"]), 2)] for r in irows]
            elif perms["workspace"] == "retailer":
                irows = rows_to_dicts(core.execute(
                    "SELECT d.code,d.name,rs.qty_on_hand,rs.reorder_level FROM retail_stock rs "
                    "JOIN designs d ON d.id=rs.design_id WHERE rs.retailer_org_id=? ORDER BY d.code",
                    (oid,)).fetchall())
                columns = ["Code", "Design", "Qty on hand", "Reorder level"]
                rows = [[r["code"], r["name"], r["qty_on_hand"], r["reorder_level"]] for r in irows]
            else:
                raise ApiError(403, "Inventory report not available for this role.")
        elif rtype == "day-book":
            target = self._target_org(user, query)
            txns = self._build_transactions(core, user, target)
            columns = ["Date", "Type", "Description", "Party", "Amount (₹)", "Qty"]
            rows = [[t["date"], t["type"], t["description"], t["party"],
                     "" if t["amount"] is None else t["amount"],
                     "" if t["qty"] is None else t["qty"]] for t in txns]
            note = "Business-style Day Book: every transaction type for your organisation in date order."
        elif rtype == "low-stock-summary":
            columns = ["Section", "Code", "Item", "Qty on hand", "Reorder level"]
            rows = []
            if perms["workspace"] in ("manufacturer", "steward"):
                q = ("SELECT o.name org, m.code, m.name, m.stock_qty, m.reorder_level FROM raw_materials m "
                     "JOIN orgs o ON o.id=m.org_id WHERE m.stock_qty<=m.reorder_level")
                p = []
                if perms["workspace"] == "manufacturer":
                    q += " AND m.org_id=?"; p.append(oid)
                rows += [["Raw material", r["code"], f"{r['org']} · {r['name']}", r["stock_qty"], r["reorder_level"]]
                         for r in core.execute(q, p).fetchall()]
            if perms["workspace"] in ("retailer", "steward"):
                q = ("SELECT o.name org, d.code, d.name, rs.qty_on_hand, rs.reorder_level FROM retail_stock rs "
                     "JOIN designs d ON d.id=rs.design_id JOIN orgs o ON o.id=rs.retailer_org_id "
                     "WHERE rs.qty_on_hand<=rs.reorder_level")
                p = []
                if perms["workspace"] == "retailer":
                    q += " AND rs.retailer_org_id=?"; p.append(oid)
                rows += [["Retail stock", r["code"], f"{r['org']} · {r['name']}", r["qty_on_hand"], r["reorder_level"]]
                         for r in core.execute(q, p).fetchall()]
        elif rtype == "stock-summary":
            columns = ["Section", "Code", "Item", "Qty", "Value (₹)"]
            rows = []
            _stock_target = oid
            _stock_ws = perms["workspace"]
            if user["role"] == "steward" and query.get("org_id"):
                _stock_target = self._target_org(user, query)
                _trow = core.execute("SELECT type FROM orgs WHERE id=?", (_stock_target,)).fetchone()
                _stock_ws = _trow["type"] if _trow else "steward"
            if _stock_ws == "retailer":
                vault = db.connect_vault()
                try:
                    prices = {r["design_id"]: float(r["unit_cost"]) for r in vault.execute(
                        "SELECT design_id, unit_cost FROM retail_prices WHERE retailer_org_id=?", (_stock_target,)).fetchall()}
                finally:
                    vault.close()
                for r in core.execute(
                    "SELECT d.code, d.name, rs.qty_on_hand, d.id FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                    "WHERE rs.retailer_org_id=? ORDER BY d.code", (_stock_target,)).fetchall():
                    rows.append(["Retail stock", r["code"], r["name"], r["qty_on_hand"],
                                 round(r["qty_on_hand"] * prices.get(r["id"], 0), 2)])
            elif _stock_ws == "manufacturer":
                for r in core.execute(
                    "SELECT code, name, stock_qty, unit_cost FROM raw_materials WHERE org_id=? ORDER BY code",
                    (_stock_target,)).fetchall():
                    rows.append(["Raw material", r["code"], r["name"], r["stock_qty"],
                                 round(float(r["stock_qty"]) * float(r["unit_cost"]), 2)])
                for r in core.execute(
                    "SELECT d.code, d.name, COALESCE(SUM(sm.qty_delta),0) qty, d.wholesale_price FROM designs d "
                    "LEFT JOIN stock_movements sm ON sm.item_type='finished' AND sm.item_id=d.id AND sm.org_id=d.org_id "
                    "WHERE d.org_id=? GROUP BY d.id ORDER BY d.code", (_stock_target,)).fetchall():
                    rows.append(["Finished goods", r["code"], r["name"], int(r["qty"]),
                                 round(float(r["qty"]) * float(r["wholesale_price"]), 2)])
            else:
                rows = [["Note", "", "Stock Summary is per-organisation — stewards pick an org via ?org_id=", "", ""]]
        elif rtype in ("item-profit", "category-profit"):
            if perms["workspace"] == "manufacturer":
                if rtype == "item-profit":
                    intel = analytics.intelligence(core, 90, "design", oid)
                    wmap = {d["id"]: float(d["wholesale_price"]) for d in core.execute(
                        "SELECT id, wholesale_price FROM designs WHERE org_id=?", (oid,)).fetchall()}
                    columns = ["Design", "Confirmed units", "Indicative units", "Demand value at wholesale (₹)"]
                    rows = [[i["label"], i["confirmed_demand"], i["indicative_demand"],
                             round(i["confirmed_demand"] * wmap.get(i["design_id"], 0), 2)] for i in intel["items"]]
                    note = "Manufacturer view: aggregated demand units valued at wholesale — not retailer sales revenue."
                else:
                    intel = analytics.intelligence(core, 90, "category", oid)
                    columns = ["Category", "Confirmed units", "Indicative units"]
                    rows = [[i["label"], i["confirmed_demand"], i["indicative_demand"]] for i in intel["items"]]
            elif perms["workspace"] == "retailer" or user["role"] == "steward":
                target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
                agg = {}
                vault = db.connect_vault()
                try:
                    for r in vault.execute(
                        "SELECT i.design_id, i.qty, i.line_total, i.unit_cost FROM pos_sale_items i "
                        "JOIN pos_sales s ON s.id=i.sale_id WHERE s.retailer_org_id=? AND s.status='paid'",
                        (target,)).fetchall():
                        a = agg.setdefault(r["design_id"], {"qty": 0, "rev": 0.0, "cost": 0.0})
                        a["qty"] += int(r["qty"]); a["rev"] += float(r["line_total"])
                        a["cost"] += float(r["unit_cost"]) * int(r["qty"])
                finally:
                    vault.close()
                dmap = {d["id"]: dict(d) for d in core.execute("SELECT id, code, name, weave FROM designs").fetchall()}
                if rtype == "item-profit":
                    columns = ["Code", "Item", "Qty sold", "Revenue (₹)", "Cost (₹)", "Gross profit (₹)", "Margin %"]
                    rows = []
                    for did, a in sorted(agg.items()):
                        profit = round(a["rev"] - a["cost"], 2)
                        rows.append([dmap.get(did, {}).get("code", did), dmap.get(did, {}).get("name", ""),
                                     a["qty"], round(a["rev"], 2), round(a["cost"], 2), profit,
                                     round(profit / a["rev"] * 100, 1) if a["rev"] else 0])
                    note = "Retailer-own POS item profitability (confidential to this retailer)."
                else:
                    cat = {}
                    for did, a in agg.items():
                        c = (dmap.get(did, {}).get("weave") or "Uncategorised")
                        g = cat.setdefault(c, {"qty": 0, "rev": 0.0, "cost": 0.0})
                        g["qty"] += a["qty"]; g["rev"] += a["rev"]; g["cost"] += a["cost"]
                    columns = ["Category", "Qty sold", "Revenue (₹)", "Gross profit (₹)"]
                    rows = [[c, v["qty"], round(v["rev"], 2), round(v["rev"] - v["cost"], 2)] for c, v in sorted(cat.items())]
            else:
                raise ApiError(403, "This report is not available for your role.")
        elif rtype == "party-statement":
            columns = ["Party", "Date", "Reference", "Amount (₹)", "Mode / Note"]
            if perms["workspace"] == "retailer":
                vault = db.connect_vault()
                try:
                    rows = [[r["customer_name"], r["bill_date"], r["bill_no"], round(float(r["total"]), 2), r["payment_mode"]]
                            for r in vault.execute(
                                "SELECT customer_name, bill_date, bill_no, total, payment_mode FROM pos_sales "
                                "WHERE retailer_org_id=? AND status='paid' ORDER BY bill_date, id", (oid,)).fetchall()]
                finally:
                    vault.close()
                note = "Your own POS customer statement (confidential)."
            else:
                rows = []
                for org in core.execute("SELECT id, name FROM orgs WHERE type='retailer'").fetchall():
                    q = ("SELECT d.code FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                         "WHERE rs.retailer_org_id=?")
                    p = [org["id"]]
                    if perms["workspace"] == "manufacturer":
                        q += " AND d.org_id=?"; p.append(oid)
                    for r in core.execute(q, p).fetchall():
                        rows.append([org["name"], "", r["code"], "", "Designs carried (qty hidden)"])
                note = "Party statement shows carried designs only — quantities/prices are never disclosed."
        elif rtype == "sale-purchase-by-party":
            columns = ["Party", "Type", "Bills / Orders", "Amount (₹)", "Qty / Designs"]
            if perms["workspace"] == "retailer":
                vault = db.connect_vault()
                try:
                    rows = [[r["customer_name"], "Customer (Sale)", r["bills"], round(float(r["amt"] or 0), 2), ""]
                            for r in vault.execute(
                                "SELECT customer_name, COUNT(*) bills, SUM(total) amt FROM pos_sales "
                                "WHERE retailer_org_id=? AND status='paid' GROUP BY customer_name", (oid,)).fetchall()]
                finally:
                    vault.close()
                for org in core.execute("SELECT id, name FROM orgs WHERE type='manufacturer'").fetchall():
                    carried = core.execute(
                        "SELECT COUNT(*) c FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                        "WHERE rs.retailer_org_id=? AND d.org_id=?", (oid, org["id"])).fetchone()["c"]
                    if carried:
                        rows.append([org["name"], "Supplier (Weaver)", "", "", f"{carried} design(s) stocked"])
            elif perms["workspace"] == "manufacturer":
                for r in core.execute(
                    "SELECT s.name, COUNT(DISTINCT po.id) pos, COALESCE(SUM(poi.qty*poi.unit_cost),0) amt "
                    "FROM suppliers s LEFT JOIN purchase_orders po ON po.supplier_id=s.id "
                    "LEFT JOIN purchase_order_items poi ON poi.po_id=po.id WHERE s.org_id=? GROUP BY s.id",
                    (oid,)).fetchall():
                    rows.append([r["name"], "Supplier (Raw material)", r["pos"], round(float(r["amt"]), 2), ""])
                consent = analytics.consented_retailers(core)
                for org in core.execute("SELECT id, name FROM orgs WHERE type='retailer'").fetchall():
                    if not consent.get(org["id"], {}).get("identity", False):
                        continue
                    carried = core.execute(
                        "SELECT COUNT(*) c FROM retail_stock rs JOIN designs d ON d.id=rs.design_id "
                        "WHERE rs.retailer_org_id=? AND d.org_id=?", (org["id"], oid)).fetchone()["c"]
                    if carried:
                        rows.append([org["name"], "Retailer", "", "", f"{carried} design(s) carried"])
            else:
                rows = []
        elif rtype == "discount-report":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Discount report is retailer-confidential.")
            target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
            columns = ["Date", "Bill", "Customer", "Subtotal (₹)", "Discount (₹)"]
            vault = db.connect_vault()
            try:
                rows = [[r["bill_date"], r["bill_no"], r["customer_name"], round(float(r["subtotal"]), 2),
                         round(float(r["discount"]), 2)]
                        for r in vault.execute(
                            "SELECT bill_date, bill_no, customer_name, subtotal, discount FROM pos_sales "
                            "WHERE retailer_org_id=? AND status='paid' AND discount>0 ORDER BY bill_date", (target,)).fetchall()]
            finally:
                vault.close()
        elif rtype in ("expense-report", "income-report", "cash-flow", "bank-statement",
                       "trial-balance", "profit-loss", "balance-sheet"):
            self._require(user, "finance_view")
            target = self._target_org(user, query)
            vault = db.connect_vault()
            try:
                if rtype == "expense-report":
                    columns = ["Account", "Name", "Total expense (₹)"]
                    rows = [[r["account_code"], r["name"], round(float(r["amt"]), 2)] for r in vault.execute(
                        "SELECT l.account_code, a.name, SUM(l.debit) amt FROM fin_lines l "
                        "JOIN fin_journal j ON j.id=l.journal_id JOIN fin_accounts a "
                        "ON a.org_id=j.org_id AND a.code=l.account_code WHERE j.org_id=? AND a.type='expense' "
                        "GROUP BY l.account_code ORDER BY amt DESC", (target,)).fetchall()]
                elif rtype == "income-report":
                    columns = ["Account", "Name", "Total income (₹)"]
                    rows = [[r["account_code"], r["name"], round(float(r["amt"]), 2)] for r in vault.execute(
                        "SELECT l.account_code, a.name, SUM(l.credit) amt FROM fin_lines l "
                        "JOIN fin_journal j ON j.id=l.journal_id JOIN fin_accounts a "
                        "ON a.org_id=j.org_id AND a.code=l.account_code WHERE j.org_id=? AND a.type='revenue' "
                        "GROUP BY l.account_code ORDER BY amt DESC", (target,)).fetchall()]
                elif rtype == "bank-statement":
                    bal = 0.0
                    columns = ["Date", "Memo", "Account", "Debit (₹)", "Credit (₹)", "Running balance (₹)"]
                    rows = []
                    for r in vault.execute(
                        "SELECT j.entry_date, j.memo, l.account_code, l.debit, l.credit FROM fin_journal j "
                        "JOIN fin_lines l ON l.journal_id=j.id WHERE j.org_id=? AND l.account_code IN ('1000','1010') "
                        "ORDER BY j.entry_date, j.id, l.id", (target,)).fetchall():
                        bal = round(bal + float(r["debit"]) - float(r["credit"]), 2)
                        rows.append([r["entry_date"], r["memo"], r["account_code"], r["debit"], r["credit"], bal])
                elif rtype == "cash-flow":
                    amap = {r["code"]: r["name"] for r in vault.execute(
                        "SELECT code, name FROM fin_accounts WHERE org_id=?", (target,)).fetchall()}
                    agg = {}
                    journals = {}
                    for r in vault.execute(
                        "SELECT j.id jid, l.account_code, l.debit, l.credit FROM fin_journal j "
                        "JOIN fin_lines l ON l.journal_id=j.id WHERE j.org_id=?", (target,)).fetchall():
                        journals.setdefault(r["jid"], []).append(r)
                    for lines in journals.values():
                        cash = [l for l in lines if l["account_code"] in ("1000", "1010")]
                        others = [l for l in lines if l["account_code"] not in ("1000", "1010")]
                        for l in cash:
                            key = others[0]["account_code"] if others else "—"
                            a = agg.setdefault(key, [0.0, 0.0])
                            a[0] += float(l["debit"]); a[1] += float(l["credit"])
                    columns = ["Counterpart account", "Cash in (₹)", "Cash out (₹)", "Net (₹)"]
                    rows = [[f"{k} · {amap.get(k, '')}", round(v[0], 2), round(v[1], 2), round(v[0] - v[1], 2)]
                            for k, v in sorted(agg.items())]
                    note = "Simplified cash-flow by counterpart account from your cash/bank journal lines (not a full Ind AS statement)."
                else:
                    rep = services.financial_reports(vault, target)
                    if rtype == "trial-balance":
                        columns = ["Code", "Account", "Debit balance (₹)", "Credit balance (₹)"]
                        rows = [[t["code"], t["name"], t["debit_balance"], t["credit_balance"]] for t in rep["trial_balance"]]
                    elif rtype == "profit-loss":
                        columns = ["Section", "Account", "Amount (₹)"]
                        rows = ([["Revenue", a["name"], a["balance"]] for a in rep["profit_loss"]["revenue_lines"]] +
                                [["Expense", a["name"], a["balance"]] for a in rep["profit_loss"]["expense_lines"]] +
                                [["Net profit", "", rep["profit_loss"]["net_profit"]]])
                    else:
                        columns = ["Section", "Account", "Amount (₹)"]
                        rows = ([["Asset", a["name"], a["balance"]] for a in rep["balance_sheet"]["asset_lines"]] +
                                [["Liability", a["name"], a["balance"]] for a in rep["balance_sheet"]["liability_lines"]] +
                                [["Equity", a["name"], a["balance"]] for a in rep["balance_sheet"]["equity_lines"]])
            finally:
                vault.close()
        elif rtype == "gst-summary":
            if perms["workspace"] == "retailer" or (user["role"] == "steward" and query.get("org_id")):
                target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
                dmap = {d["id"]: dict(d) for d in core.execute("SELECT id, code, name, hsn, weave FROM designs").fetchall()}
                agg = {}
                vault = db.connect_vault()
                try:
                    bills = vault.execute(
                        "SELECT id, subtotal, discount, tax FROM pos_sales WHERE retailer_org_id=? AND status='paid'",
                        (target,)).fetchall()
                    for b in bills:
                        subtotal = float(b["subtotal"]) or 1.0
                        factor = (subtotal - float(b["discount"])) / subtotal
                        for it in vault.execute(
                            "SELECT design_id, qty, line_total FROM pos_sale_items WHERE sale_id=?", (b["id"],)).fetchall():
                            d = dmap.get(it["design_id"], {})
                            key = (d.get("hsn") or "—", d.get("weave") or d.get("code") or str(it["design_id"]))
                            a = agg.setdefault(key, {"qty": 0, "taxable": 0.0, "tax": 0.0})
                            a["qty"] += int(it["qty"])
                            a["taxable"] += float(it["line_total"]) * factor
                            a["tax"] += float(b["tax"]) * (float(it["line_total"]) / subtotal)
                finally:
                    vault.close()
                columns = ["HSN", "Description", "Qty", "Taxable value (₹)", "GST collected (₹)"]
                rows = [[k[0], k[1], v["qty"], round(v["taxable"], 2), round(v["tax"], 2)] for k, v in sorted(agg.items())]
                note = "HSN-wise outward supplies from your POS bills (prototype summary — not a filed GSTR)."
            elif perms["workspace"] == "manufacturer":
                intel = analytics.intelligence(core, 90, "design", oid)
                hmap = {d["id"]: (d["hsn"] or "—") for d in core.execute(
                    "SELECT id, hsn FROM designs WHERE org_id=?", (oid,)).fetchall()}
                agg = {}
                for i in intel["items"]:
                    h = hmap.get(i["design_id"], "—")
                    a = agg.setdefault(h, [0.0, 0.0])
                    a[0] += i["confirmed_demand"]; a[1] += i["indicative_demand"]
                columns = ["HSN", "Confirmed demand units (90d)", "Indicative units (90d)"]
                rows = [[h, v[0], v[1]] for h, v in sorted(agg.items())]
                note = "Manufacturer HSN demand summary (aggregated units) — wholesale tax is tracked in your books (Tax Payable)."
            else:
                raise ApiError(403, "GST summary needs a retailer or manufacturer account.")
        elif rtype == "tax-rate-report":
            settings = get_org_settings(core, oid)
            columns = ["Tax rate %", "Taxable base (₹)", "Tax (₹)", "Note"]
            if perms["workspace"] == "retailer":
                vault = db.connect_vault()
                try:
                    r = vault.execute(
                        "SELECT COALESCE(SUM(subtotal-discount),0) base, COALESCE(SUM(tax),0) tax FROM pos_sales "
                        "WHERE retailer_org_id=? AND status='paid'", (oid,)).fetchone()
                finally:
                    vault.close()
                rows = [[settings.get("gst_rate", "5"), round(float(r["base"]), 2), round(float(r["tax"]), 2),
                         "Output GST collected on POS bills (all periods)"]]
            else:
                vault = db.connect_vault()
                try:
                    bals = services.account_balances(vault, oid)
                finally:
                    vault.close()
                rows = [[settings.get("gst_rate", "5"), "", round(bals.get("2010", {}).get("balance", 0), 2),
                         "Balance in Tax Payable (2010) from your books"]]
        elif rtype == "audit-trail":
            columns = ["When", "User", "Organisation", "Action", "Entity", "Detail"]
            if user["role"] == "steward":
                arows = core.execute(
                    "SELECT a.ts, u.full_name, o.name org, a.action, a.entity, a.detail FROM audit_log a "
                    "LEFT JOIN users u ON u.id=a.user_id LEFT JOIN orgs o ON o.id=a.org_id ORDER BY a.id DESC LIMIT 300").fetchall()
            else:
                arows = core.execute(
                    "SELECT a.ts, u.full_name, o.name org, a.action, a.entity, a.detail FROM audit_log a "
                    "LEFT JOIN users u ON u.id=a.user_id LEFT JOIN orgs o ON o.id=a.org_id "
                    "WHERE a.org_id=? ORDER BY a.id DESC LIMIT 300", (oid,)).fetchall()
            rows = [[r["ts"], r["full_name"] or "", r["org"] or "", r["action"], r["entity"], r["detail"]] for r in arows]
        elif rtype == "order-report":
            columns = ["Date", "Document", "Type", "Party", "Status", "Qty / Amount"]
            rows = []
            if perms["workspace"] == "manufacturer":
                for r in core.execute(
                    "SELECT po_no, order_date, status FROM purchase_orders WHERE org_id=?", (oid,)).fetchall():
                    rows.append([r["order_date"], r["po_no"], "Purchase Order", "", r["status"], ""])
                for r in core.execute(
                    "SELECT po_no, start_date, status, qty FROM production_orders WHERE org_id=?", (oid,)).fetchall():
                    rows.append([r["start_date"], r["po_no"], "Production Order", "", r["status"], r["qty"]])
                for r in core.execute(
                    "SELECT challan_no, challan_date, status, party_name FROM delivery_challans WHERE org_id=?",
                    (oid,)).fetchall():
                    rows.append([r["challan_date"], r["challan_no"], "Challan", r["party_name"], r["status"], ""])
            if perms["workspace"] == "manufacturer":
                for r in core.execute(
                    "SELECT po.po_no, po.order_date, po.status, ro.name retailer_name, "
                    "(SELECT COALESCE(SUM(line_total),0) FROM mfr_purchase_order_items i WHERE i.po_id=po.id) total "
                    "FROM mfr_purchase_orders po JOIN orgs ro ON ro.id=po.retailer_org_id WHERE po.manufacturer_org_id=?",
                    (oid,)).fetchall():
                    rows.append([r["order_date"], r["po_no"], "Purchase Order (from retailer)", r["retailer_name"], r["status"], round(r["total"] or 0, 2)])
            if perms["workspace"] == "retailer":
                for r in core.execute(
                    "SELECT po.po_no, po.order_date, po.status, mo.name manufacturer_name, "
                    "(SELECT COALESCE(SUM(line_total),0) FROM mfr_purchase_order_items i WHERE i.po_id=po.id) total "
                    "FROM mfr_purchase_orders po JOIN orgs mo ON mo.id=po.manufacturer_org_id WHERE po.retailer_org_id=?",
                    (oid,)).fetchall():
                    rows.append([r["order_date"], r["po_no"], "Purchase Order (to manufacturer)", r["manufacturer_name"], r["status"], round(r["total"] or 0, 2)])
                for r in core.execute(
                    "SELECT de.entry_date, d.code, de.qty FROM demand_entries de JOIN designs d ON d.id=de.design_id "
                    "WHERE de.retailer_org_id=? AND de.entry_type='preorder' ORDER BY de.entry_date DESC",
                    (oid,)).fetchall():
                    rows.append([r["entry_date"], r["code"], "Pre-order (Demand)", r["code"], "", r["qty"]])
                for r in core.execute(
                    "SELECT challan_no, challan_date, status, party_name FROM delivery_challans WHERE retailer_org_id=?",
                    (oid,)).fetchall():
                    rows.append([r["challan_date"], r["challan_no"], "Incoming Challan", r["party_name"], r["status"], ""])
            for r in core.execute(
                "SELECT doc_no, doc_date, doc_type, party_name, status FROM estimates WHERE org_id=?", (oid,)).fetchall():
                rows.append([r["doc_date"], r["doc_no"], r["doc_type"].title(), r["party_name"], r["status"], ""])
            rows.sort(key=lambda x: x[0] or "", reverse=True)
        elif rtype == "stock-transfer":
            if perms["workspace"] != "manufacturer" and user["role"] != "steward":
                raise ApiError(403, "Stock transfer (challans) is a manufacturer report.")
            columns = ["Date", "Challan", "Kind", "Party", "Design", "Qty", "Status"]
            rows = []
            q = ("SELECT c.challan_date, c.challan_no, c.kind, c.party_name, c.status, d.code, ci.qty "
                 "FROM delivery_challans c JOIN challan_items ci ON ci.challan_id=c.id JOIN designs d ON d.id=ci.design_id")
            p = []
            if perms["workspace"] == "manufacturer":
                q += " WHERE c.org_id=?"; p.append(oid)
            q += " ORDER BY c.challan_date DESC"
            rows = [[r["challan_date"], r["challan_no"], r["kind"], r["party_name"], r["code"], r["qty"], r["status"]]
                    for r in core.execute(q, p).fetchall()]
        elif rtype == "manufacturing-consumption":
            if perms["workspace"] != "manufacturer" and user["role"] != "steward":
                raise ApiError(403, "Manufacturing consumption is a manufacturer report.")
            target = oid if perms["workspace"] == "manufacturer" else self._target_org(user, query)
            columns = ["Section", "Item", "Qty", "Value (₹)"]
            rows = []
            for r in core.execute(
                "SELECT m.code, m.name, -SUM(sm.qty_delta) issued, m.unit_cost FROM stock_movements sm "
                "JOIN raw_materials m ON m.id=sm.item_id WHERE sm.org_id=? AND sm.item_type='raw' AND sm.qty_delta<0 "
                "GROUP BY m.id", (target,)).fetchall():
                rows.append(["Raw material issued", f"{r['code']} · {r['name']}", round(float(r["issued"]), 2),
                             round(float(r["issued"]) * float(r["unit_cost"]), 2)])
            for r in core.execute(
                "SELECT d.code, d.name, SUM(sm.qty_delta) qty, d.wholesale_price FROM stock_movements sm "
                "JOIN designs d ON d.id=sm.item_id WHERE sm.org_id=? AND sm.item_type='finished' AND sm.qty_delta>0 "
                "GROUP BY d.id", (target,)).fetchall():
                rows.append(["Finished goods produced", f"{r['code']} · {r['name']}", int(r["qty"]),
                             round(float(r["qty"]) * float(r["wholesale_price"]), 2)])
            if not rows:
                rows = [["Note", "No raw issues / finished receipts recorded yet (receive a PO and a production order first)", "", ""]]
        elif rtype == "sale-ageing":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Sale ageing is a retailer report.")
            target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
            columns = ["Customer (Credit bills)", "Age bucket", "Bills", "Amount (₹)"]
            agg = {}
            vault = db.connect_vault()
            try:
                for r in vault.execute(
                    "SELECT customer_name, bill_date, total FROM pos_sales WHERE retailer_org_id=? "
                    "AND status='paid' AND payment_mode='Credit'", (target,)).fetchall():
                    try:
                        age = (date.today() - date.fromisoformat(r["bill_date"])).days
                    except Exception:
                        age = 0
                    bucket = "0–30 days" if age <= 30 else ("31–60 days" if age <= 60 else ("61–90 days" if age <= 90 else "90+ days"))
                    key = (r["customer_name"], bucket)
                    a = agg.setdefault(key, [0, 0.0])
                    a[0] += 1; a[1] += float(r["total"])
            finally:
                vault.close()
            rows = [[k[0], k[1], v[0], round(v[1], 2)] for k, v in sorted(agg.items())]
            note = "Ageing of Credit-mode POS bills (prototype: bills close as paid; use for follow-up) ."
        elif rtype == "loyalty-report":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Loyalty report is retailer-only.")
            target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
            columns = ["Customer", "Points earned", "Points redeemed", "Balance"]
            vault = db.connect_vault()
            try:
                rows = [[r["customer_name"], int(r["earned"]), int(r["redeemed"]), int(r["balance"])] for r in vault.execute(
                    "SELECT customer_name, COALESCE(SUM(points_delta),0) balance, "
                    "COALESCE(SUM(CASE WHEN points_delta>0 THEN points_delta ELSE 0 END),0) earned, "
                    "COALESCE(-SUM(CASE WHEN points_delta<0 THEN points_delta ELSE 0 END),0) redeemed "
                    "FROM loyalty_points WHERE org_id=? GROUP BY customer_name ORDER BY balance DESC", (target,)).fetchall()]
            finally:
                vault.close()
        elif rtype in ("intelligence-trend", "sell-through", "stock-cover", "demand-heatmap",
                       "enquiry-conversion", "forecast-history", "production-vs-demand",
                       "supplier-performance", "retailer-coverage"):
            # ---- Detailed Textile Intelligence reports (aggregated, consent-based) ----
            mfr_filter = oid if perms["workspace"] == "manufacturer" else None
            if user["role"] == "steward" and query.get("manufacturer_org_id"):
                mfr_filter = integer(query["manufacturer_org_id"][0])
            if rtype == "forecast-history":
                if perms["workspace"] != "manufacturer" and user["role"] != "steward":
                    raise ApiError(403, "Forecast history is a manufacturer report.")
                columns = ["Date", "Design", "Action", "Suggested range", "Confidence", "Score", "Your decision", "Qty decided"]
                q = ("SELECT r.run_date, d.code, r.action, r.suggested_min, r.suggested_max, r.confidence, "
                     "r.score, r.status, r.decision_qty FROM recommendations r JOIN designs d ON d.id=r.design_id")
                p = []
                if perms["workspace"] == "manufacturer":
                    q += " WHERE r.org_id=?"; p.append(oid)
                q += " ORDER BY r.id DESC"
                rows = [[r["run_date"], r["code"], r["action"], f"{r['suggested_min']}–{r['suggested_max']}",
                         r["confidence"], r["score"], r["status"], r["decision_qty"] or ""]
                        for r in core.execute(q, p).fetchall()]
            elif rtype == "supplier-performance":
                if perms["workspace"] != "manufacturer" and user["role"] != "steward":
                    raise ApiError(403, "Supplier performance is a manufacturer report.")
                columns = ["Supplier", "City", "Orders", "Ordered value (₹)", "Received value (₹)", "Last order"]
                q = ("SELECT s.name, s.city, COUNT(DISTINCT po.id) orders, "
                     "COALESCE(SUM(poi.qty*poi.unit_cost),0) ordered, "
                     "COALESCE(SUM(poi.received_qty*poi.unit_cost),0) received, MAX(po.order_date) lastd "
                     "FROM suppliers s LEFT JOIN purchase_orders po ON po.supplier_id=s.id "
                     "LEFT JOIN purchase_order_items poi ON poi.po_id=po.id")
                p = []
                if perms["workspace"] == "manufacturer":
                    q += " WHERE s.org_id=?"; p.append(oid)
                q += " GROUP BY s.id ORDER BY ordered DESC"
                rows = [[r["name"], r["city"], r["orders"], round(float(r["ordered"]), 2),
                         round(float(r["received"]), 2), r["lastd"] or ""] for r in core.execute(q, p).fetchall()]
            elif rtype == "production-vs-demand":
                if perms["workspace"] != "manufacturer" and user["role"] != "steward":
                    raise ApiError(403, "Production-vs-demand is a manufacturer report.")
                columns = ["Design", "Produced (all orders)", "Confirmed demand 90d", "Retail stock", "Finished stock", "Gap (confirmed − retail stock)"]
                rows = []
                intel = analytics.intelligence(core, 90, "design", mfr_filter)
                by_id = {i["design_id"]: i for i in intel["items"]}
                dq = "SELECT * FROM designs WHERE status='active'"
                dp = []
                if mfr_filter:
                    dq += " AND org_id=?"; dp.append(mfr_filter)
                for d in core.execute(dq, dp).fetchall():
                    a = by_id.get(d["id"], {})
                    produced = core.execute(
                        "SELECT COALESCE(SUM(qty),0) s FROM production_orders WHERE design_id=? AND org_id=? AND status<>'cancelled'",
                        (d["id"], d["org_id"])).fetchone()["s"]
                    finished = core.execute(
                        "SELECT COALESCE(SUM(qty_delta),0) s FROM stock_movements WHERE org_id=? AND item_type='finished' AND item_id=?",
                        (d["org_id"], d["id"])).fetchone()["s"]
                    conf = a.get("confirmed_demand", 0) if not a.get("suppressed") else 0
                    retail_stock = a.get("retail_stock_on_hand", 0) if not a.get("suppressed") else 0
                    rows.append([f"{d['code']} · {d['name']}", int(produced), conf, retail_stock,
                                 int(max(float(finished or 0), 0)), round(float(conf) - float(retail_stock), 1)])
            elif rtype == "retailer-coverage":
                columns = ["Retailer", "City", "Designs carried", "Demand entries", "Last activity"]
                rows = []
                consent = analytics.consented_retailers(core)
                for org in core.execute("SELECT * FROM orgs WHERE type='retailer' ORDER BY name").fetchall():
                    carried_q = ("SELECT COUNT(DISTINCT rs.design_id) c FROM retail_stock rs "
                                 "JOIN designs d ON d.id=rs.design_id WHERE rs.retailer_org_id=?")
                    cp = [org["id"]]
                    if mfr_filter:
                        carried_q += " AND d.org_id=?"; cp.append(mfr_filter)
                    carried = core.execute(carried_q, cp).fetchone()["c"]
                    if perms["workspace"] == "manufacturer" and not consent.get(org["id"], {}).get("identity", False):
                        continue
                    if user["role"] == "steward":
                        agg = core.execute(
                            "SELECT COUNT(*) c, MAX(entry_date) lastd FROM demand_entries WHERE retailer_org_id=?",
                            (org["id"],)).fetchone()
                        rows.append([org["name"], org["city"], carried, agg["c"], agg["lastd"] or "—"])
                    else:
                        rows.append([org["name"], org["city"], carried, "hidden", "hidden"])
                note = ("Retailer coverage. Manufacturers see carried-design counts for consenting "
                        "retailers only; activity detail is steward-only.")
            else:
                intel = analytics.intelligence(core, 90, "design", mfr_filter)
                items = [i for i in intel["items"]]
                dmap = {d["id"]: dict(d) for d in core.execute(
                    "SELECT id, code, name, weave, hsn, colors, org_id FROM designs").fetchall()}
                if rtype == "intelligence-trend":
                    columns = ["Design", "Month", "Confirmed (sales+pre-orders)", "Indicative (enquiries)"]
                    rows = []
                    for i in items:
                        if i["suppressed"]:
                            rows.append([i["label"], "", "No contributing retailers", ""])
                            continue
                        for s in i["monthly_series"]:
                            rows.append([i["label"], s["month"], s["confirmed"], s["indicative"]])
                elif rtype == "sell-through":
                    columns = ["Design", "Sold (90d)", "In retail stock", "Sell-through %", "Signal"]
                    rows = []
                    for i in items:
                        if i["suppressed"]:
                            rows.append([i["label"], "Suppressed", "", "", "No contributing retailers"]); continue
                        denom = float(i["sales"]) + float(i["retail_stock_on_hand"])
                        pct = round(float(i["sales"]) / denom * 100, 1) if denom else 0
                        signal = ("Fast-moving" if pct >= 70 else
                                  "Dead stock — no sales" if i["sales"] == 0 and i["retail_stock_on_hand"] > 0 else
                                  "Slow-moving" if pct < 20 else "Steady")
                        rows.append([i["label"], i["sales"], i["retail_stock_on_hand"], pct, signal])
                elif rtype == "stock-cover":
                    columns = ["Design", "Retail stock", "Finished stock", "Monthly confirmed", "Days of cover", "Risk"]
                    rows = []
                    for i in items:
                        d = dmap.get(i["design_id"], {})
                        finished = core.execute(
                            "SELECT COALESCE(SUM(qty_delta),0) s FROM stock_movements WHERE org_id=? "
                            "AND item_type='finished' AND item_id=?",
                            (d.get("org_id", 0), i["design_id"])).fetchone()["s"] if d else 0
                        monthly = (i["confirmed_demand"] / 3.0) if not i["suppressed"] else 0
                        total_stock = (i["retail_stock_on_hand"] if not i["suppressed"] else 0) + max(float(finished or 0), 0)
                        cover = round(total_stock / monthly * 30) if monthly > 0 else "—"
                        risk = ("Dead stock" if total_stock > 0 and monthly == 0 else
                                "Overstocked" if isinstance(cover, int) and cover > 120 else
                                "Watch" if isinstance(cover, int) and cover > 60 else "Healthy")
                        rows.append([i["label"], i["retail_stock_on_hand"] if not i["suppressed"] else "Suppressed",
                                     int(max(float(finished or 0), 0)), round(float(monthly), 1), cover, risk])
                elif rtype == "demand-heatmap":
                    columns = ["Category", "Colour", "Confirmed (90d)", "Indicative (90d)", "Designs"]
                    agg = {}
                    for i in items:
                        if i["suppressed"]:
                            continue
                        d = dmap.get(i["design_id"], {})
                        try:
                            cols = json.loads(d.get("colors") or "[]")
                        except Exception:
                            cols = []
                        for c in (cols or ["(unspecified)"]):
                            key = (d.get("weave") or "—", c)
                            a = agg.setdefault(key, {"conf": 0.0, "ind": 0.0, "designs": []})
                            a["conf"] += float(i["confirmed_demand"]); a["ind"] += float(i["indicative_demand"])
                            a["designs"].append(d.get("code", ""))
                    rows = [[k[0], k[1], round(v["conf"], 1), round(v["ind"], 1), ", ".join(sorted(set(v["designs"])))]
                            for k, v in sorted(agg.items(), key=lambda kv: -kv[1]["conf"])]
                    note = "Category × colour heatmap. Multi-colour designs count once per colour, so totals can exceed the overall confirmed total."
                elif rtype == "enquiry-conversion":
                    columns = ["Design", "Enquiries (90d)", "Pre-orders (90d)", "Sales (90d)", "Enquiry→pre-order %", "Sales per 100 enquiries"]
                    rows = []
                    for i in items:
                        if i["suppressed"]:
                            rows.append([i["label"], "No contributing retailers", "", "", "", ""]); continue
                        enq = float(i["enquiries"]) or 0
                        rows.append([i["label"], i["enquiries"], i["preorders"], i["sales"],
                                     round(float(i["preorders"]) / enq * 100, 1) if enq else "—",
                                     round(float(i["sales"]) / enq * 100, 1) if enq else "—"])
        elif rtype in ("wholesale-sales", "purchase-bills"):
            if rtype == "wholesale-sales" and perms["workspace"] not in ("manufacturer",) and user["role"] != "steward":
                raise ApiError(403, "Wholesale sales report is for manufacturers.")
            if rtype == "purchase-bills" and perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Purchase bills report is for retailers.")
            if user["role"] == "steward":
                columns = ["Seller", "Retailer", "Invoices", "Total billed (₹)", "Collected (₹)", "Pending (₹)"]
                rows = [[r["seller"], r["buyer"], r["n"], round(float(r["tot"]), 2),
                         round(float(r["paid"]), 2), round(float(r["tot"]) - float(r["paid"]), 2)]
                        for r in core.execute(
                            "SELECT so.name seller, ro.name buyer, COUNT(*) n, SUM(w.total) tot, "
                            "SUM(CASE WHEN w.buyer_paid_at IS NOT NULL THEN w.total ELSE 0 END) paid "
                            "FROM wholesale_invoices w JOIN orgs so ON so.id=w.org_id "
                            "JOIN orgs ro ON ro.id=w.recipient_org_id GROUP BY w.org_id, w.recipient_org_id").fetchall()]
            elif rtype == "wholesale-sales":
                columns = ["Retailer", "Invoices", "Total billed (₹)", "Collected (₹)", "Pending (₹)"]
                rows = [[r["buyer"], r["n"], round(float(r["tot"]), 2), round(float(r["paid"]), 2),
                         round(float(r["tot"]) - float(r["paid"]), 2)]
                        for r in core.execute(
                            "SELECT ro.name buyer, COUNT(*) n, SUM(w.total) tot, "
                            "SUM(CASE WHEN w.buyer_paid_at IS NOT NULL THEN w.total ELSE 0 END) paid "
                            "FROM wholesale_invoices w JOIN orgs ro ON ro.id=w.recipient_org_id "
                            "WHERE w.org_id=? GROUP BY w.recipient_org_id", (oid,)).fetchall()]
            else:
                columns = ["Manufacturer", "Invoices", "Total purchases (₹)", "Paid (₹)", "Pending (₹)"]
                rows = [[r["seller"], r["n"], round(float(r["tot"]), 2), round(float(r["paid"]), 2),
                         round(float(r["tot"]) - float(r["paid"]), 2)]
                        for r in core.execute(
                            "SELECT so.name seller, COUNT(*) n, SUM(w.total) tot, "
                            "SUM(CASE WHEN w.buyer_paid_at IS NOT NULL THEN w.total ELSE 0 END) paid "
                            "FROM wholesale_invoices w JOIN orgs so ON so.id=w.org_id "
                            "WHERE w.recipient_org_id=? GROUP BY w.org_id", (oid,)).fetchall()]
        elif rtype == "warehouse-stock":
            target = self._target_org(user, query)
            columns = ["Warehouse", "Location", "Type", "Code", "Item", "Qty"]
            mats = {r["id"]: r for r in core.execute(
                "SELECT id, code, name FROM raw_materials WHERE org_id=?", (target,)).fetchall()}
            designs = {r["id"]: r for r in core.execute("SELECT id, code, name FROM designs").fetchall()}
            rows = []
            for r in core.execute(
                "SELECT w.name warehouse, sl.name location, ws.item_type, ws.item_id, ws.qty "
                "FROM warehouse_stock ws JOIN warehouses w ON w.id=ws.warehouse_id "
                "LEFT JOIN stock_locations sl ON sl.id=ws.location_id WHERE ws.org_id=? "
                "ORDER BY w.name, ws.item_type, ws.item_id", (target,)).fetchall():
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs.get(r["item_id"])
                rows.append([r["warehouse"], r["location"] or "(default)", r["item_type"],
                             item["code"] if item else "", item["name"] if item else "", float(r["qty"])])
            if not rows:
                rows = [["Note", "", "", "", "No warehouse stock tracked yet — create a warehouse above, then receive/transfer stock.", ""]]
        elif rtype == "stock-ledger":
            target = self._target_org(user, query)
            columns = ["Date", "Item", "Type", "Change", "Balance (window)", "Reason", "Ref"]
            mats = {r["id"]: r for r in core.execute(
                "SELECT id, code, name FROM raw_materials WHERE org_id=?", (target,)).fetchall()}
            designs = {r["id"]: r for r in core.execute("SELECT id, code, name FROM designs").fetchall()}
            balances = {}
            rows = []
            for r in core.execute(
                "SELECT sm.*, date(sm.ts) mdate FROM stock_movements sm WHERE sm.org_id=? ORDER BY sm.ts ASC, sm.id ASC",
                (target,)).fetchall():
                key = (r["item_type"], r["item_id"])
                balances[key] = round(balances.get(key, 0.0) + float(r["qty_delta"]), 2)
                item = mats.get(r["item_id"]) if r["item_type"] == "raw" else designs.get(r["item_id"])
                rows.append([r["mdate"], f"{item['code'] if item else ''} {item['name'] if item else ''}".strip(),
                             r["item_type"], float(r["qty_delta"]), balances[key], r["reason"], r["ref"]])
            rows.reverse()
        elif rtype == "way-bills":
            columns = ["Way Bill No", "Generated", "Source", "From", "To", "Vehicle", "Doc value (₹)", "Valid until", "Status"]
            if user["role"] == "steward":
                wrows = core.execute("SELECT * FROM waybills ORDER BY id DESC LIMIT 300").fetchall()
            else:
                wrows = core.execute(
                    "SELECT wb.* FROM waybills wb WHERE wb.org_id=? "
                    "OR (wb.source_type='wholesale_invoice' AND EXISTS (SELECT 1 FROM wholesale_invoices w WHERE w.id=wb.source_id AND w.recipient_org_id=?)) "
                    "OR (wb.source_type='challan' AND EXISTS (SELECT 1 FROM delivery_challans c WHERE c.id=wb.source_id AND c.retailer_org_id=?)) "
                    "ORDER BY wb.id DESC LIMIT 300", (oid, oid, oid)).fetchall()
            rows = [[r["waybill_no"], (r["generated_at"] or "")[:10], r["source_type"], r["from_place"],
                     r["to_place"], r["vehicle_no"], round(float(r["doc_value"]), 2), r["valid_until"], r["status"]]
                    for r in wrows]
        elif rtype == "credit-notes":
            columns = ["Source", "Date", "Number", "Party", "Reason", "Amount (₹)", "Status"]
            rows = []
            if perms["workspace"] == "manufacturer" or user["role"] == "steward":
                q = ("SELECT cn.credit_date, cn.credit_no, cn.reason, cn.total, cn.accepted_at, "
                     "so.name seller, ro.name buyer, cn.org_id seller_id FROM wholesale_credit_notes cn "
                     "JOIN orgs so ON so.id=cn.org_id JOIN orgs ro ON ro.id=cn.recipient_org_id")
                p = []
                if user["role"] != "steward":
                    q += " WHERE cn.org_id=?"; p.append(oid)
                for r in core.execute(q + " ORDER BY cn.credit_date DESC", p).fetchall():
                    rows.append(["Wholesale", r["credit_date"], r["credit_no"],
                                 r["buyer"] if r["seller_id"] == oid else r["seller"],
                                 r["reason"], round(float(r["total"]), 2),
                                 "Accepted" if r["accepted_at"] else "Issued"])
            if perms["workspace"] == "retailer" or user["role"] == "steward":
                target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
                vault = db.connect_vault()
                try:
                    for r in vault.execute(
                        "SELECT cn.credit_date, cn.credit_no, cn.reason, cn.amount, s.customer_name "
                        "FROM pos_credit_notes cn JOIN pos_sales s ON s.id=cn.pos_sale_id "
                        "WHERE cn.retailer_org_id=? ORDER BY cn.credit_date DESC", (target,)).fetchall():
                        rows.append(["POS", r["credit_date"], r["credit_no"], r["customer_name"],
                                     r["reason"], round(float(r["amount"]), 2), "Issued"])
                finally:
                    vault.close()
            if perms["workspace"] == "retailer" and user["role"] != "steward":
                for r in core.execute(
                    "SELECT cn.credit_date, cn.credit_no, cn.reason, cn.total, cn.accepted_at, so.name seller "
                    "FROM wholesale_credit_notes cn JOIN orgs so ON so.id=cn.org_id "
                    "WHERE cn.recipient_org_id=? ORDER BY cn.credit_date DESC", (oid,)).fetchall():
                    rows.append(["Wholesale", r["credit_date"], r["credit_no"], r["seller"],
                                 r["reason"], round(float(r["total"]), 2),
                                 "Accepted" if r["accepted_at"] else "Issued"])
        elif rtype == "day-close":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Day-end closing is a retailer POS report.")
            target = oid if perms["workspace"] == "retailer" else self._target_org(user, query)
            columns = ["Date", "Opening cash", "Cash sales", "Bank/UPI/Card/Credit sales", "Total sales",
                       "Credit notes", "Expected cash", "Counted cash", "Variance", "Bills"]
            vault = db.connect_vault()
            try:
                rows = [[r["close_date"], round(float(r["opening_cash"]), 2), round(float(r["cash_sales"]), 2),
                         round(float(r["bank_sales"]) + float(r["upi_sales"]) + float(r["card_sales"]) + float(r["credit_sales"]), 2),
                         round(float(r["total_sales"]), 2), round(float(r["credit_notes_total"]), 2),
                         round(float(r["expected_cash"]), 2), round(float(r["counted_cash"]), 2),
                         round(float(r["variance"]), 2), r["bills_count"]]
                        for r in vault.execute(
                            "SELECT * FROM pos_day_closes WHERE retailer_org_id=? ORDER BY close_date DESC",
                            (target,)).fetchall()]
            finally:
                vault.close()
            note = "Retailer day-end closings (own organisation only)."
        else:
            raise ApiError(400, f"Unknown report type '{rtype}'.")
        audit(core, user, "mis_report", "report", None, rtype)
        core.commit()
        if fmt == "csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(columns)
            w.writerows(rows)
            return self._send(200, buf.getvalue().encode(),
                              "text/csv; charset=utf-8",
                              {"Content-Disposition": f'attachment; filename="weavewise-{rtype}.csv"'})
        return self._json(200, {"type": rtype, "generated_at": db.now_iso(),
                                "columns": columns, "rows": rows, "note": note})

    # ---- governance ------------------------------------------------------------------------------------------------
    def _governance(self, core, user, perms, method, route, body):
        sub = route[1] if len(route) > 1 else ""
        if sub == "consents" and method == "GET":
            if perms["workspace"] != "retailer" and user["role"] != "steward":
                raise ApiError(403, "Consents are managed by retailers (and the steward).")
            oid = user["org_id"] if perms["workspace"] == "retailer" else integer(body.get("org_id") or 0) or user["org_id"]
            rows = core.execute("SELECT * FROM consents WHERE retailer_org_id=?", (oid,)).fetchall()
            return self._json(200, {"consents": rows_to_dicts(rows), "org_id": oid,
                                    "scopes": list(services.CONSENT_SCOPES)})
        if sub == "consents" and method == "PUT":
            self._require(user, "consent_write")
            scope = body.get("scope", "")
            if scope not in services.CONSENT_SCOPES:
                raise ApiError(400, "Unknown consent scope.")
            granted = 1 if body.get("granted") else 0
            core.execute(
                "INSERT INTO consents(retailer_org_id,scope,granted,updated_at,updated_by,version,notes) "
                "VALUES (?,?,?,?,?,?,?) ON CONFLICT(retailer_org_id,scope) DO UPDATE SET "
                "granted=excluded.granted, updated_at=excluded.updated_at, updated_by=excluded.updated_by, "
                "version=consents.version+1, notes=excluded.notes",
                (user["org_id"], scope, granted, db.now_iso(), user["id"], 1, body.get("notes", "")))
            if scope == "identity_visibility":
                status = "granted" if granted else "revoked"
                core.execute(
                    "UPDATE access_grants SET status=?, updated_at=? WHERE retailer_org_id=? AND permission='identity_visibility'",
                    (status, db.now_iso(), user["org_id"]))
            audit(core, user, "consent_update", "consent", None, f"{scope}={'granted' if granted else 'withdrawn'}")
            core.commit()
            return self._json(200, {"ok": True})
        if sub == "access" and method == "GET":
            self._require(user, "consent_write")
            rows = core.execute(
                "SELECT ag.*, o.name manufacturer_name FROM access_grants ag JOIN orgs o "
                "ON o.id=ag.manufacturer_org_id WHERE ag.retailer_org_id=? ORDER BY o.name",
                (user["org_id"],)).fetchall()
            manufacturers = core.execute(
                "SELECT id,name,city,state FROM orgs WHERE type='manufacturer' ORDER BY name").fetchall()
            return self._json(200, {"access_grants": rows_to_dicts(rows),
                                    "manufacturers": rows_to_dicts(manufacturers)})
        if sub == "access" and method == "PUT":
            self._require(user, "consent_write")
            mid = integer(body.get("manufacturer_org_id"))
            granted = bool(body.get("granted"))
            org = core.execute("SELECT * FROM orgs WHERE id=? AND type='manufacturer'", (mid,)).fetchone()
            if not org:
                raise ApiError(400, "Choose a manufacturer organisation.")
            core.execute(
                "INSERT INTO access_grants(retailer_org_id,manufacturer_org_id,permission,status,updated_at) "
                "VALUES (?,?, 'identity_visibility',?,?) ON CONFLICT(retailer_org_id,manufacturer_org_id,permission) "
                "DO UPDATE SET status=excluded.status, updated_at=excluded.updated_at",
                (user["org_id"], mid, "granted" if granted else "revoked", db.now_iso()))
            audit(core, user, "access_update", "access_grant", mid, "granted" if granted else "revoked")
            core.commit()
            return self._json(200, {"ok": True})
        if sub == "corrections" and method == "GET":
            q = ("SELECT cr.*, o.name retailer_name FROM correction_requests cr "
                 "JOIN orgs o ON o.id=cr.retailer_org_id")
            params = []
            if user["role"] != "steward":
                q += " WHERE cr.retailer_org_id=?"
                params.append(user["org_id"])
            q += " ORDER BY cr.id DESC LIMIT 100"
            return self._json(200, {"corrections": rows_to_dicts(core.execute(q, params).fetchall())})
        if sub == "corrections" and method == "POST" and len(route) == 2:
            if perms["workspace"] not in ("retailer", "steward"):
                raise ApiError(403, "Retailers raise corrections on their own demand data.")
            if not (body.get("reason") or "").strip():
                raise ApiError(400, "Please explain what needs correcting.")
            cur = core.execute(
                "INSERT INTO correction_requests(demand_entry_id,retailer_org_id,raised_by,field,"
                "current_value,proposed_value,reason,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (integer(body.get("demand_entry_id")) or None, user["org_id"], user["id"],
                 body.get("field", "qty"), body.get("current_value", ""),
                 body.get("proposed_value", ""), body.get("reason", ""), "open", db.now_iso()))
            audit(core, user, "correction_open", "correction", cur.lastrowid, body.get("field", ""))
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        if sub == "corrections" and method == "POST" and len(route) == 4 and route[3] == "resolve":
            if user["role"] != "steward":
                raise ApiError(403, "Only the platform steward resolves corrections.")
            cid = integer(route[2])
            core.execute(
                "UPDATE correction_requests SET status=?, resolution=?, resolved_by=?, resolved_at=? WHERE id=?",
                (body.get("status", "resolved"), body.get("resolution", ""), user["id"], db.now_iso(), cid))
            audit(core, user, "correction_resolve", "correction", cid, body.get("status", "resolved"))
            core.commit()
            return self._json(200, {"ok": True})
        if sub == "withdraw" and method == "POST":
            self._require(user, "consent_write")
            for scope in services.CONSENT_SCOPES:
                core.execute(
                    "INSERT INTO consents(retailer_org_id,scope,granted,updated_at,updated_by,version) "
                    "VALUES (?,?,0,?,?,1) ON CONFLICT(retailer_org_id,scope) DO UPDATE SET "
                    "granted=0, updated_at=excluded.updated_at, updated_by=excluded.updated_by, version=consents.version+1",
                    (user["org_id"], scope, db.now_iso(), user["id"]))
            core.execute(
                "UPDATE access_grants SET status='revoked', updated_at=? WHERE retailer_org_id=?",
                (db.now_iso(), user["org_id"]))
            audit(core, user, "participation_withdrawn", "org", user["org_id"],
                  "All consents withdrawn; excluded from future aggregates.")
            core.commit()
            return self._json(200, {"ok": True,
                                    "message": "Participation withdrawn. Your data will be excluded from future shared aggregates and your identity hidden from new intelligence views."})
        if sub == "feedback" and method == "GET":
            q = "SELECT f.*, o.name org_name FROM feedback f JOIN orgs o ON o.id=f.org_id"
            params = []
            if user["role"] != "steward":
                q += " WHERE f.org_id=?"
                params.append(user["org_id"])
            q += " ORDER BY f.id DESC LIMIT 100"
            return self._json(200, {"feedback": rows_to_dicts(core.execute(q, params).fetchall())})
        if sub == "feedback" and method == "POST" and len(route) == 2:
            if not (body.get("message") or "").strip():
                raise ApiError(400, "Feedback message is required.")
            cur = core.execute(
                "INSERT INTO feedback(org_id,user_id,category,message,status,created_at) VALUES (?,?,?,?, 'open',?)",
                (user["org_id"], user["id"], body.get("category", "General"), body.get("message", ""), db.now_iso()))
            audit(core, user, "feedback_open", "feedback", cur.lastrowid, body.get("category", "General"))
            core.commit()
            return self._json(201, {"id": cur.lastrowid})
        if sub == "feedback" and method == "POST" and len(route) == 4 and route[3] == "respond":
            if user["role"] != "steward":
                raise ApiError(403, "Only the platform steward responds to feedback.")
            fid = integer(route[2])
            core.execute(
                "UPDATE feedback SET response=?, status=?, responded_at=? WHERE id=?",
                (body.get("response", ""), body.get("status", "closed"), db.now_iso(), fid))
            audit(core, user, "feedback_respond", "feedback", fid, "")
            core.commit()
            return self._json(200, {"ok": True})
        if sub == "data-use" and method == "GET":
            if user["role"] == "steward":
                rows = core.execute(
                    "SELECT a.*, u.full_name, o.name org_name FROM audit_log a "
                    "LEFT JOIN users u ON u.id=a.user_id LEFT JOIN orgs o ON o.id=a.org_id "
                    "ORDER BY a.id DESC LIMIT 150").fetchall()
            else:
                rows = core.execute(
                    "SELECT a.*, u.full_name, o.name org_name FROM audit_log a "
                    "LEFT JOIN users u ON u.id=a.user_id LEFT JOIN orgs o ON o.id=a.org_id "
                    "WHERE a.org_id=? ORDER BY a.id DESC LIMIT 150", (user["org_id"],)).fetchall()
            return self._json(200, {"records": rows_to_dicts(rows),
                                    "note": "Transparent record of actions in Weavewise involving your organisation."})
        raise ApiError(404, "Unknown governance endpoint.")

    def _steward_queue(self, core, user):
        if user["role"] != "steward":
            raise ApiError(403, "Steward workspace only.")
        return self._json(200, {
            "pending_validations": rows_to_dicts(core.execute(
                "SELECT de.*, d.code design_code, o.name retailer_name FROM demand_entries de "
                "JOIN designs d ON d.id=de.design_id JOIN orgs o ON o.id=de.retailer_org_id "
                "WHERE de.status='submitted' ORDER BY de.id DESC").fetchall()),
            "open_corrections": core.execute(
                "SELECT COUNT(*) c FROM correction_requests WHERE status='open'").fetchone()["c"],
            "open_feedback": core.execute(
                "SELECT COUNT(*) c FROM feedback WHERE status='open'").fetchone()["c"],
        })


class _DualStackServer(ThreadingHTTPServer):
    """IPv6 socket with v6-only disabled, so one listener serves both IPv6
    and IPv4 LAN clients (clients using the Host's PC name often resolve to
    IPv6 first — an IPv4-only bind makes those connections time out)."""

    address_family = socket.AF_INET6

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
        except (AttributeError, OSError):
            pass
        super().server_bind()


def make_server(host="127.0.0.1", port=8765):
    db.init_databases()
    if host in ("0.0.0.0", ""):
        try:
            return _DualStackServer(("::", port), Handler)
        except OSError:
            pass  # IPv6 unavailable/disabled - fall back to IPv4 wildcard
    return ThreadingHTTPServer((host, port), Handler)


def _adapter_ipv4_addresses():
    """All Preferred IPv4 addresses assigned to adapters, via the Windows
    IP Helper API (GetIpAddrTable). Hostname resolution often returns only
    the single Preferred address and misses others on multi-adapter PCs."""
    if os.name != "nt":
        return []
    try:
        import ctypes
        import struct
        iphlpapi = ctypes.windll.iphlpapi
        size = ctypes.c_ulong(0)
        iphlpapi.GetIpAddrTable(None, ctypes.byref(size), 0)  # sizing call
        if not size.value:
            return []
        buf = ctypes.create_string_buffer(size.value)
        if iphlpapi.GetIpAddrTable(buf, ctypes.byref(size), 0) != 0:
            return []
        raw = buf.raw
        count = struct.unpack_from("<I", raw, 0)[0]
        out = []
        for i in range(count):
            off = 4 + i * 24  # MIB_IPADDRTABLE header + MIB_IPADDRROW (24 bytes)
            out.append(socket.inet_ntoa(raw[off:off + 4]))
        return out
    except Exception:
        return []


def all_ipv4_addresses():
    """Every IPv4 assigned to any adapter, including Tentative/Duplicate
    states that Preferred-only APIs (and hostname resolution) hide — e.g. a
    DHCP address Windows marks Duplicate due to an IP conflict. Uses
    PowerShell Get-NetIPAddress (ships with Windows)."""
    if os.name != "nt":
        return []
    try:
        import subprocess as _sp
        ps = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32",
                          "WindowsPowerShell", "v1.0", "powershell.exe")
        proc = _sp.run(
            [ps, "-NoProfile", "-NonInteractive", "-Command",
             "Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue "
             "| Select-Object -ExpandProperty IPAddress"],
            capture_output=True, text=True, timeout=8,
            creationflags=getattr(_sp, "CREATE_NO_WINDOW", 0))
        ips = []
        for line in (proc.stdout or "").splitlines():
            ip = line.strip()
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
        return ips
    except Exception:
        return []


DISCOVERY_PORT = 8768
DISCOVERY_REQUEST = "WEAVEWISE_DISCOVER_V1"


def start_discovery(get_port, port=DISCOVERY_PORT):
    """UDP discovery responder: client PCs broadcast DISCOVERY_REQUEST and
    the Host answers with its current address - so when DHCP reassigns the
    Host's IP, clients rediscover it automatically instead of failing on a
    stale saved address. `get_port` is a callable returning the HTTP port
    (read per-reply, so server restarts are reflected). Returns the thread."""
    def _serve():
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", port))
            while True:
                try:
                    data, addr = sock.recvfrom(1024)
                except OSError:
                    break
                if data.decode("utf-8", "ignore").startswith(DISCOVERY_REQUEST):
                    try:
                        # Field 5 carries the per-launch app token (when set) so
                        # native client apps can present it and open the app
                        # window; browsers on client PCs stay revoked.
                        reply = (f"WEAVEWISE_HOST_V1|{socket.gethostname()}|"
                                 f"{get_port()}|{VERSION}|{APP_TOKEN}")
                        sock.sendto(reply.encode(), addr)
                    except OSError:
                        pass
        except OSError:
            return
        finally:
            sock.close()

    thread = threading.Thread(target=_serve, daemon=True, name="weavewise-discovery")
    thread.start()
    return thread


def lan_ipv4_addresses():
    """Best-effort list of this machine's LAN IPv4 addresses (no traffic sent
    beyond a UDP 'connect' probe used to pick the primary route).

    Routable (DHCP) addresses come first; link-local 169.254.x.x addresses
    (shown when Wi-Fi/LAN is disconnected) are included last so callers can
    present them flagged instead of hiding all addressing information."""
    found = []

    def add(ip):
        if ip and not ip.startswith("127.") and ip not in found:
            found.append(ip)

    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))  # no packets sent (UDP), picks route
            add(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    for ip in _adapter_ipv4_addresses():
        add(ip)
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            add(ip)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    routable = [ip for ip in found if not ip.startswith("169.254.")]
    link_local = [ip for ip in found if ip.startswith("169.254.")]
    return routable + link_local


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    port = int(os.environ.get("WEAVEWISE_PORT", "8765"))
    # LAN deployment by default: reachable from other PCs on the local network.
    # Set WEAVEWISE_BIND=127.0.0.1 to restrict to this machine only.
    host = os.environ.get("WEAVEWISE_BIND", "0.0.0.0")
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            port = int(argv[i + 1])
        if a == "--host" and i + 1 < len(argv):
            host = argv[i + 1]
    server = None
    actual = port
    last_exc = None
    for candidate in range(port, port + 10):
        try:
            server = make_server(host, candidate)
            actual = candidate
            break
        except OSError as exc:  # port busy (another instance) - probe the next one
            last_exc = exc
    if server is None:
        raise last_exc if last_exc else RuntimeError("Could not bind any port")
    print(f"Weavewise running at http://{host}:{actual}  (Ctrl+C to stop)", flush=True)
    if host in ("0.0.0.0", ""):
        start_discovery(lambda: actual)
        ips = lan_ipv4_addresses()
        if ips:
            for ip in ips:
                print(f"  On your local network: http://{ip}:{actual}", flush=True)
        else:
            print("  WARNING: no LAN IPv4 address found - this PC may not be connected "
                  "to the network, so other PCs cannot reach it.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nWeavewise stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
