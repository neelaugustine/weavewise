"""Shared business services: chart of accounts, double-entry posting, org bootstrap.

Confidentiality invariant: functions here that touch the Vault are only ever
called with the *caller's own* organisation id (enforced again in server.py).
Manufacturer-facing code paths never import or query retailer POS/pricing.
"""

from __future__ import annotations

import json
import sqlite3

from .db import now_iso, today_iso

# code, name, type
DEFAULT_ACCOUNTS = [
    ("1000", "Cash", "asset"),
    ("1010", "Bank Account", "asset"),
    ("1020", "Accounts Receivable", "asset"),
    ("1100", "Raw Material Inventory", "asset"),
    ("1110", "Finished Goods Inventory", "asset"),
    ("1120", "Retail Inventory", "asset"),
    ("2000", "Accounts Payable", "liability"),
    ("2010", "Tax Payable (GST)", "liability"),
    ("2020", "Payroll Payable", "liability"),
    ("3000", "Owner's Capital", "equity"),
    ("4000", "Wholesale Sales", "revenue"),
    ("4010", "Retail Sales", "revenue"),
    ("4020", "Other Income", "revenue"),
    ("5000", "Cost of Goods Sold", "expense"),
    ("5100", "Salaries & Wages", "expense"),
    ("5200", "Rent", "expense"),
    ("5300", "Utilities", "expense"),
    ("5400", "Marketing & Selling", "expense"),
    ("5500", "Travel & Conveyance", "expense"),
    ("5900", "Other Expenses", "expense"),
]

CONSENT_SCOPES = [
    "aggregate_demand",
    "identity_visibility",
    "benchmarking",
    "product_feedback",
]


def seed_chart_of_accounts(vault: sqlite3.Connection, org_id: int) -> None:
    vault.executemany(
        "INSERT OR IGNORE INTO fin_accounts(org_id, code, name, type) VALUES (?,?,?,?)",
        [(org_id, c, n, t) for c, n, t in DEFAULT_ACCOUNTS],
    )


def seed_consents(core: sqlite3.Connection, retailer_org_id: int, granted: bool = True) -> None:
    for scope in CONSENT_SCOPES:
        core.execute(
            "INSERT OR IGNORE INTO consents(retailer_org_id, scope, granted, updated_at) "
            "VALUES (?,?,?,?)",
            (retailer_org_id, scope, 1 if granted else 0, now_iso()),
        )


def post_journal(vault, org_id, entry_date, memo, lines, source="manual", source_id=None):
    """Post a balanced double-entry journal. lines = [(account_code, debit, credit)]."""
    total_d = round(sum(float(d) for _, d, _ in lines), 2)
    total_c = round(sum(float(c) for _, _, c in lines), 2)
    if not lines or total_d <= 0 or abs(total_d - total_c) > 0.005:
        raise ValueError(f"Journal must balance (debits {total_d} != credits {total_c}).")
    for code, d, c in lines:
        if float(d) < 0 or float(c) < 0:
            raise ValueError("Journal amounts cannot be negative.")
        if float(d) > 0 and float(c) > 0:
            raise ValueError("A journal line cannot be both debit and credit.")
    cur = vault.execute(
        "INSERT INTO fin_journal(org_id, entry_date, memo, source, source_id, created_at) "
        "VALUES (?,?,?,?,?,?)",
        (org_id, entry_date or today_iso(), memo, source, source_id, now_iso()),
    )
    jid = cur.lastrowid
    vault.executemany(
        "INSERT INTO fin_lines(journal_id, account_code, debit, credit) VALUES (?,?,?,?)",
        [(jid, code, round(float(d), 2), round(float(c), 2)) for code, d, c in lines],
    )
    return jid


def account_balances(vault, org_id):
    """Return {code: {name,type,debit,credit,balance}}; balance signed normal-side positive."""
    rows = vault.execute(
        "SELECT a.code, a.name, a.type, COALESCE(SUM(l.debit),0) d, COALESCE(SUM(l.credit),0) c "
        "FROM fin_accounts a LEFT JOIN fin_lines l "
        "  ON l.account_code=a.code AND l.journal_id IN (SELECT id FROM fin_journal WHERE org_id=?) "
        "WHERE a.org_id=? GROUP BY a.code ORDER BY a.code",
        (org_id, org_id),
    ).fetchall()
    out = {}
    for r in rows:
        debit_side = r["type"] in ("asset", "expense")
        bal = (r["d"] - r["c"]) if debit_side else (r["c"] - r["d"])
        out[r["code"]] = {
            "code": r["code"], "name": r["name"], "type": r["type"],
            "debit": round(r["d"], 2), "credit": round(r["c"], 2),
            "balance": round(bal, 2),
        }
    return out


def financial_reports(vault, org_id):
    bals = account_balances(vault, org_id)
    trial = [
        {"code": v["code"], "name": v["name"], "type": v["type"],
         "debit_balance": round(max(v["debit"] - v["credit"], 0), 2),
         "credit_balance": round(max(v["credit"] - v["debit"], 0), 2)}
        for v in bals.values()
    ]
    revenue = sum(v["balance"] for v in bals.values() if v["type"] == "revenue")
    expenses = sum(v["balance"] for v in bals.values() if v["type"] == "expense")
    assets = sum(v["balance"] for v in bals.values() if v["type"] == "asset")
    liabilities = sum(v["balance"] for v in bals.values() if v["type"] == "liability")
    equity = sum(v["balance"] for v in bals.values() if v["type"] == "equity")
    profit = round(revenue - expenses, 2)
    pnl = {
        "revenue_lines": [v for v in bals.values() if v["type"] == "revenue"],
        "expense_lines": [v for v in bals.values() if v["type"] == "expense"],
        "total_revenue": round(revenue, 2),
        "total_expenses": round(expenses, 2),
        "net_profit": profit,
    }
    balance_sheet = {
        "asset_lines": [v for v in bals.values() if v["type"] == "asset"],
        "liability_lines": [v for v in bals.values() if v["type"] == "liability"],
        "equity_lines": [v for v in bals.values() if v["type"] == "equity"] +
                        [{"code": "3200", "name": "Retained Earnings (current profit)",
                          "type": "equity", "balance": profit}],
        "total_assets": round(assets, 2),
        "total_liabilities": round(liabilities, 2),
        "total_equity_incl_profit": round(equity + profit, 2),
        "balanced": abs(assets - (liabilities + equity + profit)) < 0.01,
    }
    return {"trial_balance": trial, "profit_loss": pnl, "balance_sheet": balance_sheet,
            "accounts": list(bals.values())}


def parse_colors(raw: str):
    try:
        v = json.loads(raw or "[]")
        return v if isinstance(v, list) else []
    except Exception:
        return []


def to_json_list(v):
    return json.dumps(v or [])
