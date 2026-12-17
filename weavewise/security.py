"""Authentication, password hashing and authorisation helpers."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

ITERATIONS = 180_000
SESSION_DAYS = 7

ROLE_LABELS = {
    "manufacturer_admin": "Manufacturer · Owner",
    "manufacturer_staff": "Manufacturer · Team",
    "retailer_admin": "Retailer · Owner",
    "retailer_staff": "Retailer · Staff",
    "steward": "Platform Steward",
}


def hash_password(password: str, salt: str | None = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _algo, iterations, salt, expected = stored.split("$")
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
        return hmac.compare_digest(digest.hex(), expected)
    except (ValueError, TypeError):
        return False


def new_session() -> tuple[str, str]:
    token = secrets.token_urlsafe(32)
    expires = datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)
    return token, expires.replace(microsecond=0).isoformat()


def valid_email(email: str) -> bool:
    if not email or "@" not in email or " " in email:
        return False
    local, _, domain = email.partition("@")
    return bool(local) and "." in domain and not domain.startswith(".")


def password_problem(password: str) -> str | None:
    if len(password or "") < 8:
        return "Password must be at least 8 characters."
    if password.lower() in {"password", "12345678", "weavewise"}:
        return "Choose a less common password."
    return None


# Granular, admin-definable privileges (per-user overrides stored on the user row).
# governance_admin is deliberately NOT editable: it is steward-only by role.
PRIVILEGE_CATALOGUE = {
    "catalogue_write": ("Design Catalogue", "Create and edit textile designs in the catalogue"),
    "demand_write": ("Demand Board", "Submit sales, stock, enquiries, pre-orders and reorders"),
    "production_write": ("Production Planner", "Run suggestions, decide production, manage orders"),
    "purchase_write": ("Raw Materials & Purchases", "Manage materials, suppliers and purchase orders"),
    "pos_write": ("POS Billing", "Operate the billing counter and set retail prices"),
    "inventory_write": ("Inventory", "Adjust stock levels and movements"),
    "finance_view": ("Finance & Accounts", "View journals, trial balance, P&L and balance sheet"),
    "margin_view": ("Margins (own org)", "See own retail margins and POS profitability"),
    "payroll_view": ("Payroll (view)", "View employees, runs and payslips"),
    "payroll_run": ("Payroll (process)", "Add employees and process payroll runs"),
    "consent_write": ("Consent & Governance", "Change sharing consents and access permissions"),
}


def parse_overrides(raw) -> dict:
    if not raw:
        return {}
    if isinstance(raw, dict):
        return {k: bool(v) for k, v in raw.items() if k in PRIVILEGE_CATALOGUE}
    try:
        import json as _json
        data = _json.loads(raw)
        return {k: bool(v) for k, v in data.items() if k in PRIVILEGE_CATALOGUE} if isinstance(data, dict) else {}
    except Exception:
        return {}


def permissions_for(role: str, override=None) -> dict:
    """Capability flags consumed by both the API and the interface.

    Effective privileges = role defaults merged with the user's admin-defined
    overrides (governance_admin and workspace/role_label can never be overridden).
    """
    is_mfr = role.startswith("manufacturer")
    is_ret = role.startswith("retailer")
    admin = role.endswith("_admin")
    steward = role == "steward"
    base = {
        "role_label": ROLE_LABELS.get(role, role),
        "workspace": "steward" if steward else ("manufacturer" if is_mfr else "retailer"),
        "catalogue_write": is_mfr,
        "demand_write": is_ret,
        "production_write": is_mfr,
        "purchase_write": is_mfr,
        "pos_write": is_ret,
        "inventory_write": is_mfr or is_ret,
        "finance_view": admin or steward,
        "margin_view": (is_ret and admin) or steward,
        "payroll_view": admin or steward,
        "payroll_run": admin or steward,
        "governance_admin": steward,
        "consent_write": is_ret,
        "aggregate_threshold": 1,
    }
    for key, val in parse_overrides(override).items():
        base[key] = val
    return base
