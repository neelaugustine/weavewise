"""Database layer for Weavewise.

Two physically separate SQLite databases are maintained:

* ``weavewise_core.db``  - collaborative operational data (accounts, designs,
  catalogue, demand submissions, aggregation inputs, production, raw material,
  governance records).  This is the data that may be shared between
  manufacturers and retailers.
* ``weavewise_confidential.db`` - the Confidential Vault.  Retail prices,
  discounts, cost, margins, revenue, POS bills and every tenant's own ledger
  and payroll live here.  Manufacturer requests never read this file at all.

The separation is enforced in code: :func:`connect_core` and
:func:`connect_vault` are only ever opened by the service layer, and the API
layer only enters the vault for the requesting tenant's own organisation.
"""

from __future__ import annotations

import os
import sqlite3
import sys
from datetime import datetime, timezone

def _resolve_base_dir() -> str:
    """Application root that holds ``data\\``.

    * ``WEAVEWISE_HOME`` env var wins (deployment/tests).
    * Frozen (PyInstaller exe): the folder containing the exe — the installer
      places the app in a per-user writable directory, so databases survive
      restarts (PyInstaller's temp extraction folder would not).
    * Source run: the project root (parent of this package).
    """
    override = os.environ.get("WEAVEWISE_HOME")
    if override:
        return os.path.abspath(override)
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


BASE_DIR = _resolve_base_dir()
DATA_DIR = os.path.join(BASE_DIR, "data")
CORE_PATH = os.path.join(DATA_DIR, "weavewise_core.db")
VAULT_PATH = os.path.join(DATA_DIR, "weavewise_confidential.db")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def today_iso() -> str:
    return datetime.now().date().isoformat()


def _connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, timeout=15, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 8000")
    return conn


def connect_core() -> sqlite3.Connection:
    return _connect(CORE_PATH)


def connect_vault() -> sqlite3.Connection:
    return _connect(VAULT_PATH)


CORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS orgs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    name          TEXT NOT NULL,
    type          TEXT NOT NULL CHECK (type IN ('manufacturer','retailer','platform')),
    city          TEXT NOT NULL DEFAULT '',
    state         TEXT NOT NULL DEFAULT '',
    gstin         TEXT NOT NULL DEFAULT '',
    contact_name  TEXT NOT NULL DEFAULT '',
    contact_email TEXT NOT NULL DEFAULT '',
    contact_phone TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'active',
    is_demo       INTEGER NOT NULL DEFAULT 0,
    logo_path     TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id        INTEGER NOT NULL REFERENCES orgs(id),
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN
                  ('manufacturer_admin','manufacturer_staff','retailer_admin',
                   'retailer_staff','steward')),
    is_active     INTEGER NOT NULL DEFAULT 1,
    permissions_override TEXT NOT NULL DEFAULT '',
    is_demo_account INTEGER NOT NULL DEFAULT 0,
    avatar_path   TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    last_login    TEXT
);

CREATE TABLE IF NOT EXISTS sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    user_agent TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS audit_log (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        TEXT NOT NULL,
    user_id   INTEGER,
    org_id    INTEGER,
    action    TEXT NOT NULL,
    entity    TEXT NOT NULL DEFAULT '',
    entity_id INTEGER,
    detail    TEXT NOT NULL DEFAULT '',
    ip        TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log(ts DESC);

CREATE TABLE IF NOT EXISTS designs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id          INTEGER NOT NULL REFERENCES orgs(id),
    code            TEXT NOT NULL,
    name            TEXT NOT NULL,
    fabric          TEXT NOT NULL,
    weave           TEXT NOT NULL DEFAULT '',
    finish          TEXT NOT NULL DEFAULT '',
    gsm             INTEGER NOT NULL DEFAULT 0,
    width_cm        INTEGER NOT NULL DEFAULT 0,
    hsn             TEXT NOT NULL DEFAULT '',
    image_path      TEXT NOT NULL DEFAULT '',
    colors          TEXT NOT NULL DEFAULT '[]',
    wholesale_price REAL NOT NULL DEFAULT 0,
    moq             INTEGER NOT NULL DEFAULT 50,
    lead_time_days  INTEGER NOT NULL DEFAULT 21,
    availability    TEXT NOT NULL DEFAULT 'Made to order',
    status          TEXT NOT NULL DEFAULT 'active',
    description     TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (org_id, code)
);

CREATE TABLE IF NOT EXISTS raw_materials (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id        INTEGER NOT NULL REFERENCES orgs(id),
    code          TEXT NOT NULL,
    name          TEXT NOT NULL,
    category      TEXT NOT NULL DEFAULT 'Yarn',
    uom           TEXT NOT NULL DEFAULT 'kg',
    unit_cost     REAL NOT NULL DEFAULT 0,
    stock_qty     REAL NOT NULL DEFAULT 0,
    reorder_level REAL NOT NULL DEFAULT 0,
    UNIQUE (org_id, code)
);

CREATE TABLE IF NOT EXISTS suppliers (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id        INTEGER NOT NULL REFERENCES orgs(id),
    name          TEXT NOT NULL,
    contact_name  TEXT NOT NULL DEFAULT '',
    phone         TEXT NOT NULL DEFAULT '',
    city          TEXT NOT NULL DEFAULT '',
    lead_time_days INTEGER NOT NULL DEFAULT 10,
    category      TEXT NOT NULL DEFAULT 'Yarn'
);

CREATE TABLE IF NOT EXISTS purchase_orders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id        INTEGER NOT NULL REFERENCES orgs(id),
    supplier_id   INTEGER NOT NULL REFERENCES suppliers(id),
    po_no         TEXT NOT NULL,
    order_date    TEXT NOT NULL,
    expected_date TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'draft',
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS purchase_order_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id       INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
    material_id INTEGER NOT NULL REFERENCES raw_materials(id),
    qty         REAL NOT NULL,
    unit_cost   REAL NOT NULL,
    received_qty REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS production_orders (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id            INTEGER NOT NULL REFERENCES orgs(id),
    design_id         INTEGER NOT NULL REFERENCES designs(id),
    po_no             TEXT NOT NULL,
    qty               INTEGER NOT NULL,
    status            TEXT NOT NULL DEFAULT 'planned',
    start_date        TEXT NOT NULL,
    due_date          TEXT NOT NULL,
    recommendation_id INTEGER,
    notes             TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id    INTEGER NOT NULL REFERENCES orgs(id),
    item_type TEXT NOT NULL CHECK (item_type IN ('raw','finished','retail')),
    item_id   INTEGER NOT NULL,
    qty_delta REAL NOT NULL,
    reason    TEXT NOT NULL,
    ref       TEXT NOT NULL DEFAULT '',
    ts        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS retail_stock (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL REFERENCES orgs(id),
    design_id       INTEGER NOT NULL REFERENCES designs(id),
    qty_on_hand     INTEGER NOT NULL DEFAULT 0,
    reorder_level   INTEGER NOT NULL DEFAULT 10,
    updated_at      TEXT NOT NULL,
    UNIQUE (retailer_org_id, design_id)
);

CREATE TABLE IF NOT EXISTS demand_entries (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL REFERENCES orgs(id),
    design_id       INTEGER NOT NULL REFERENCES designs(id),
    entry_type      TEXT NOT NULL CHECK (entry_type IN
                    ('sale','stock','enquiry','preorder','reorder')),
    qty             REAL NOT NULL,
    entry_date      TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'manual',
    channel         TEXT NOT NULL DEFAULT 'Store',
    status          TEXT NOT NULL DEFAULT 'submitted',
    note            TEXT NOT NULL DEFAULT '',
    validation_note TEXT NOT NULL DEFAULT '',
    validated_by    INTEGER,
    validated_at    TEXT,
    created_by      INTEGER REFERENCES users(id),
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_demand_org ON demand_entries(retailer_org_id, entry_date);
CREATE INDEX IF NOT EXISTS idx_demand_design ON demand_entries(design_id, entry_date);

CREATE TABLE IF NOT EXISTS recommendations (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id         INTEGER NOT NULL REFERENCES orgs(id),
    design_id      INTEGER NOT NULL REFERENCES designs(id),
    run_date       TEXT NOT NULL,
    window_weeks   INTEGER NOT NULL,
    action         TEXT NOT NULL,
    suggested_min  INTEGER NOT NULL,
    suggested_max  INTEGER NOT NULL,
    confidence     TEXT NOT NULL,
    score          INTEGER NOT NULL,
    rules_json     TEXT NOT NULL,
    summary        TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'proposed',
    decided_by     INTEGER,
    decided_at     TEXT,
    decision_qty   INTEGER,
    decision_note  TEXT NOT NULL DEFAULT '',
    production_order_id INTEGER
);

CREATE TABLE IF NOT EXISTS consents (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL REFERENCES orgs(id),
    scope           TEXT NOT NULL CHECK (scope IN
                    ('aggregate_demand','identity_visibility','benchmarking','product_feedback')),
    granted         INTEGER NOT NULL DEFAULT 1,
    updated_at      TEXT NOT NULL,
    updated_by      INTEGER,
    version         INTEGER NOT NULL DEFAULT 1,
    notes           TEXT NOT NULL DEFAULT '',
    UNIQUE (retailer_org_id, scope)
);

CREATE TABLE IF NOT EXISTS access_grants (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id     INTEGER NOT NULL REFERENCES orgs(id),
    manufacturer_org_id INTEGER NOT NULL REFERENCES orgs(id),
    permission          TEXT NOT NULL DEFAULT 'identity_visibility',
    status              TEXT NOT NULL DEFAULT 'granted',
    updated_at          TEXT NOT NULL,
    UNIQUE (retailer_org_id, manufacturer_org_id, permission)
);

CREATE TABLE IF NOT EXISTS correction_requests (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    demand_entry_id INTEGER REFERENCES demand_entries(id) ON DELETE SET NULL,
    retailer_org_id INTEGER NOT NULL REFERENCES orgs(id),
    raised_by      INTEGER REFERENCES users(id),
    field          TEXT NOT NULL,
    current_value  TEXT NOT NULL DEFAULT '',
    proposed_value TEXT NOT NULL DEFAULT '',
    reason         TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open',
    resolution     TEXT NOT NULL DEFAULT '',
    resolved_by    INTEGER,
    created_at     TEXT NOT NULL,
    resolved_at    TEXT
);

CREATE TABLE IF NOT EXISTS feedback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id      INTEGER NOT NULL REFERENCES orgs(id),
    user_id     INTEGER REFERENCES users(id),
    category    TEXT NOT NULL DEFAULT 'General',
    message     TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    response    TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    responded_at TEXT
);

-- Business-style documents shared in core (own-org access enforced in server.py):
-- delivery/job-work challans and estimates/quotations/proforma.
CREATE TABLE IF NOT EXISTS delivery_challans (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id        INTEGER NOT NULL REFERENCES orgs(id),
    kind          TEXT NOT NULL DEFAULT 'delivery' CHECK (kind IN ('delivery','jobwork')),
    challan_no    TEXT NOT NULL,
    party_name    TEXT NOT NULL DEFAULT '',
    retailer_org_id INTEGER,
    challan_date  TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'issued',
    notes         TEXT NOT NULL DEFAULT '',
    created_by    INTEGER,
    created_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS challan_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    challan_id  INTEGER NOT NULL REFERENCES delivery_challans(id) ON DELETE CASCADE,
    design_id   INTEGER NOT NULL REFERENCES designs(id),
    qty         REAL NOT NULL,
    returned_qty REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS estimates (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id    INTEGER NOT NULL REFERENCES orgs(id),
    doc_type  TEXT NOT NULL DEFAULT 'estimate' CHECK (doc_type IN ('estimate','quotation','proforma')),
    doc_no    TEXT NOT NULL,
    party_name TEXT NOT NULL DEFAULT '',
    doc_date  TEXT NOT NULL,
    status    TEXT NOT NULL DEFAULT 'draft',
    notes     TEXT NOT NULL DEFAULT '',
    created_by INTEGER,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS estimate_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    estimate_id INTEGER NOT NULL REFERENCES estimates(id) ON DELETE CASCADE,
    design_id   INTEGER NOT NULL REFERENCES designs(id),
    qty         REAL NOT NULL,
    unit_price  REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS org_settings (
    org_id INTEGER NOT NULL REFERENCES orgs(id),
    key    TEXT NOT NULL,
    value  TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (org_id, key)
);

-- Direct organisation-to-organisation messages (retailer <-> manufacturer).
-- thread_id groups a conversation (root message id); is_read flags recipient reads.
CREATE TABLE IF NOT EXISTS messages (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id           INTEGER NOT NULL REFERENCES orgs(id),
    recipient_org_id INTEGER NOT NULL REFERENCES orgs(id),
    sender_user_id   INTEGER REFERENCES users(id),
    subject          TEXT NOT NULL DEFAULT '',
    body             TEXT NOT NULL,
    thread_id        INTEGER NOT NULL,
    is_read          INTEGER NOT NULL DEFAULT 0,
    created_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wholesale_invoices (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id           INTEGER NOT NULL REFERENCES orgs(id),
    recipient_org_id INTEGER NOT NULL REFERENCES orgs(id),
    invoice_no       TEXT NOT NULL,
    invoice_date     TEXT NOT NULL,
    payment_mode     TEXT NOT NULL DEFAULT 'Bank',
    subtotal         REAL NOT NULL DEFAULT 0,
    discount         REAL NOT NULL DEFAULT 0,
    tax              REAL NOT NULL DEFAULT 0,
    total            REAL NOT NULL DEFAULT 0,
    notes            TEXT NOT NULL DEFAULT '',
    received_at      TEXT,
    buyer_paid_at    TEXT,
    seller_paid_recorded_at TEXT,
    buyer_paid_mode  TEXT NOT NULL DEFAULT '',
    buyer_paid_ref   TEXT NOT NULL DEFAULT '',
    seller_paid_mode TEXT NOT NULL DEFAULT '',
    seller_paid_ref  TEXT NOT NULL DEFAULT '',
    created_by       INTEGER,
    created_at       TEXT NOT NULL,
    UNIQUE (org_id, invoice_no)
);
CREATE TABLE IF NOT EXISTS wholesale_credit_notes (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id            INTEGER NOT NULL REFERENCES orgs(id),
    recipient_org_id  INTEGER NOT NULL REFERENCES orgs(id),
    wholesale_invoice_id INTEGER NOT NULL REFERENCES wholesale_invoices(id),
    credit_no         TEXT NOT NULL,
    credit_date       TEXT NOT NULL,
    reason            TEXT NOT NULL DEFAULT '',
    goods_returned    INTEGER NOT NULL DEFAULT 0,
    subtotal          REAL NOT NULL DEFAULT 0,
    tax               REAL NOT NULL DEFAULT 0,
    total             REAL NOT NULL DEFAULT 0,
    accepted_at       TEXT,
    created_by        INTEGER,
    created_at        TEXT NOT NULL,
    UNIQUE (org_id, credit_no)
);
CREATE TABLE IF NOT EXISTS wholesale_credit_note_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    credit_note_id INTEGER NOT NULL REFERENCES wholesale_credit_notes(id) ON DELETE CASCADE,
    design_id   INTEGER NOT NULL REFERENCES designs(id),
    qty         REAL NOT NULL,
    unit_price  REAL NOT NULL,
    line_total  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS wholesale_invoice_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    invoice_id INTEGER NOT NULL REFERENCES wholesale_invoices(id) ON DELETE CASCADE,
    design_id  INTEGER NOT NULL REFERENCES designs(id),
    qty        REAL NOT NULL,
    unit_price REAL NOT NULL,
    line_total REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS mfr_purchase_orders (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id      INTEGER NOT NULL REFERENCES orgs(id),
    manufacturer_org_id  INTEGER NOT NULL REFERENCES orgs(id),
    po_no                TEXT NOT NULL,
    order_date           TEXT NOT NULL,
    expected_date        TEXT NOT NULL DEFAULT '',
    status               TEXT NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending','accepted','rejected','cancelled','invoiced')),
    notes                TEXT NOT NULL DEFAULT '',
    response_note        TEXT NOT NULL DEFAULT '',
    wholesale_invoice_id INTEGER REFERENCES wholesale_invoices(id),
    created_by           INTEGER,
    created_at           TEXT NOT NULL,
    UNIQUE (retailer_org_id, po_no)
);
CREATE TABLE IF NOT EXISTS mfr_purchase_order_items (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    po_id      INTEGER NOT NULL REFERENCES mfr_purchase_orders(id) ON DELETE CASCADE,
    design_id  INTEGER NOT NULL REFERENCES designs(id),
    qty        REAL NOT NULL,
    unit_rate  REAL NOT NULL,
    line_total REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS warehouses (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id    INTEGER NOT NULL REFERENCES orgs(id),
    name      TEXT NOT NULL,
    code      TEXT NOT NULL DEFAULT '',
    city      TEXT NOT NULL DEFAULT '',
    address   TEXT NOT NULL DEFAULT '',
    wh_type   TEXT NOT NULL DEFAULT 'godown',
    is_default INTEGER NOT NULL DEFAULT 0,
    active    INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    UNIQUE (org_id, name)
);
CREATE TABLE IF NOT EXISTS stock_locations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL REFERENCES orgs(id),
    warehouse_id INTEGER NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    name         TEXT NOT NULL,
    code         TEXT NOT NULL DEFAULT '',
    UNIQUE (warehouse_id, name)
);
CREATE TABLE IF NOT EXISTS warehouse_stock (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL REFERENCES orgs(id),
    warehouse_id INTEGER NOT NULL REFERENCES warehouses(id) ON DELETE CASCADE,
    location_id  INTEGER REFERENCES stock_locations(id) ON DELETE SET NULL,
    item_type    TEXT NOT NULL CHECK (item_type IN ('raw','finished','retail')),
    item_id      INTEGER NOT NULL,
    qty          REAL NOT NULL DEFAULT 0,
    UNIQUE (org_id, warehouse_id, location_id, item_type, item_id)
);
CREATE TABLE IF NOT EXISTS stock_transfers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id          INTEGER NOT NULL REFERENCES orgs(id),
    transfer_no     TEXT NOT NULL,
    from_warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
    to_warehouse_id   INTEGER NOT NULL REFERENCES warehouses(id),
    transfer_date   TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'completed',
    notes           TEXT NOT NULL DEFAULT '',
    created_by      INTEGER,
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_transfer_items (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    transfer_id  INTEGER NOT NULL REFERENCES stock_transfers(id) ON DELETE CASCADE,
    item_type    TEXT NOT NULL,
    item_id      INTEGER NOT NULL,
    from_location_id INTEGER,
    to_location_id   INTEGER,
    qty          REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS waybills (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL REFERENCES orgs(id),
    source_type  TEXT NOT NULL CHECK (source_type IN ('wholesale_invoice','challan','transfer')),
    source_id    INTEGER NOT NULL,
    waybill_no   TEXT NOT NULL UNIQUE,
    vehicle_no   TEXT NOT NULL DEFAULT '',
    transporter_name TEXT NOT NULL DEFAULT '',
    distance_km  REAL NOT NULL DEFAULT 0,
    from_place   TEXT NOT NULL DEFAULT '',
    to_place     TEXT NOT NULL DEFAULT '',
    doc_value    REAL NOT NULL DEFAULT 0,
    generated_at TEXT NOT NULL,
    valid_until  TEXT NOT NULL,
    notes        TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'generated',
    created_by   INTEGER,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS entity_notes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id      INTEGER NOT NULL REFERENCES orgs(id),
    entity_type TEXT NOT NULL,
    entity_id   INTEGER NOT NULL,
    body        TEXT NOT NULL,
    created_by  INTEGER,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_entity ON entity_notes(entity_type, entity_id, id);
CREATE TABLE IF NOT EXISTS batches (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id            INTEGER NOT NULL REFERENCES orgs(id),
    batch_no          TEXT NOT NULL,
    item_type         TEXT NOT NULL CHECK (item_type IN ('finished','raw')),
    item_id           INTEGER NOT NULL,
    qty               REAL NOT NULL DEFAULT 0,
    qc_status         TEXT NOT NULL DEFAULT 'pending' CHECK (qc_status IN ('pending','passed','failed','hold')),
    qc_notes          TEXT NOT NULL DEFAULT '',
    production_order_id INTEGER,
    source_ref        TEXT NOT NULL DEFAULT '',
    produced_date     TEXT NOT NULL DEFAULT '',
    created_by        INTEGER,
    created_at        TEXT NOT NULL,
    UNIQUE (org_id, batch_no)
);
CREATE INDEX IF NOT EXISTS idx_messages_thread ON messages(thread_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_recipient ON messages(recipient_org_id, is_read);
"""

VAULT_SCHEMA = """
-- Confidential Vault: retailer pricing / revenue / margin and tenant-private
-- finance.  Never joined with the shared collaboration database in code.

CREATE TABLE IF NOT EXISTS retail_prices (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL,
    design_id       INTEGER NOT NULL,
    retail_price    REAL NOT NULL,
    unit_cost       REAL NOT NULL,
    effective_from  TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    UNIQUE (retailer_org_id, design_id)
);

CREATE TABLE IF NOT EXISTS pos_sales (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL,
    bill_no         TEXT NOT NULL,
    bill_date       TEXT NOT NULL,
    customer_name   TEXT NOT NULL DEFAULT 'Walk-in customer',
    payment_mode    TEXT NOT NULL DEFAULT 'UPI',
    payment_ref     TEXT NOT NULL DEFAULT '',
    notes           TEXT NOT NULL DEFAULT '',
    subtotal        REAL NOT NULL,
    discount        REAL NOT NULL DEFAULT 0,
    tax             REAL NOT NULL DEFAULT 0,
    total           REAL NOT NULL,
    cost_total      REAL NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'paid',
    created_by      INTEGER,
    created_at      TEXT NOT NULL,
    UNIQUE (retailer_org_id, bill_no)
);

CREATE TABLE IF NOT EXISTS pos_sale_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sale_id     INTEGER NOT NULL REFERENCES pos_sales(id) ON DELETE CASCADE,
    design_id   INTEGER NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    qty         INTEGER NOT NULL,
    unit_price  REAL NOT NULL,
    unit_cost   REAL NOT NULL,
    line_total  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS pos_credit_notes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL,
    pos_sale_id     INTEGER NOT NULL REFERENCES pos_sales(id),
    credit_no       TEXT NOT NULL,
    credit_date     TEXT NOT NULL,
    reason          TEXT NOT NULL DEFAULT '',
    amount          REAL NOT NULL DEFAULT 0,
    payment_mode    TEXT NOT NULL DEFAULT '',
    payment_ref     TEXT NOT NULL DEFAULT '',
    goods_returned  INTEGER NOT NULL DEFAULT 0,
    journal_id      INTEGER,
    created_by      INTEGER,
    created_at      TEXT NOT NULL,
    UNIQUE (retailer_org_id, credit_no)
);
CREATE TABLE IF NOT EXISTS pos_credit_note_items (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    credit_note_id  INTEGER NOT NULL REFERENCES pos_credit_notes(id) ON DELETE CASCADE,
    design_id       INTEGER NOT NULL,
    qty             INTEGER NOT NULL,
    unit_price      REAL NOT NULL DEFAULT 0,
    line_total      REAL NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS pos_day_closes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    retailer_org_id INTEGER NOT NULL,
    close_date      TEXT NOT NULL,
    opening_cash    REAL NOT NULL DEFAULT 0,
    cash_sales      REAL NOT NULL DEFAULT 0,
    bank_sales      REAL NOT NULL DEFAULT 0,
    upi_sales       REAL NOT NULL DEFAULT 0,
    card_sales      REAL NOT NULL DEFAULT 0,
    credit_sales    REAL NOT NULL DEFAULT 0,
    total_sales     REAL NOT NULL DEFAULT 0,
    discounts       REAL NOT NULL DEFAULT 0,
    tax_collected   REAL NOT NULL DEFAULT 0,
    credit_notes_total REAL NOT NULL DEFAULT 0,
    cash_credit_notes REAL NOT NULL DEFAULT 0,
    expected_cash   REAL NOT NULL DEFAULT 0,
    counted_cash    REAL NOT NULL DEFAULT 0,
    variance        REAL NOT NULL DEFAULT 0,
    bills_count     INTEGER NOT NULL DEFAULT 0,
    notes           TEXT NOT NULL DEFAULT '',
    closed_by       INTEGER,
    closed_at       TEXT NOT NULL,
    UNIQUE (retailer_org_id, close_date)
);

CREATE TABLE IF NOT EXISTS fin_accounts (
    org_id       INTEGER NOT NULL,
    code         TEXT NOT NULL,
    name         TEXT NOT NULL,
    type         TEXT NOT NULL CHECK (type IN ('asset','liability','equity','revenue','expense')),
    PRIMARY KEY (org_id, code)
);

CREATE TABLE IF NOT EXISTS fin_journal (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL,
    entry_date   TEXT NOT NULL,
    memo         TEXT NOT NULL,
    source       TEXT NOT NULL DEFAULT 'manual',
    source_id    INTEGER,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_journal_org ON fin_journal(org_id, entry_date);

CREATE TABLE IF NOT EXISTS fin_lines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    journal_id   INTEGER NOT NULL REFERENCES fin_journal(id) ON DELETE CASCADE,
    account_code TEXT NOT NULL,
    debit        REAL NOT NULL DEFAULT 0,
    credit       REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_lines_journal ON fin_lines(journal_id);

CREATE TABLE IF NOT EXISTS employees (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL,
    code         TEXT NOT NULL,
    name         TEXT NOT NULL,
    designation  TEXT NOT NULL,
    department   TEXT NOT NULL DEFAULT '',
    base_salary  REAL NOT NULL DEFAULT 0,
    hra          REAL NOT NULL DEFAULT 0,
    allowances   REAL NOT NULL DEFAULT 0,
    deductions   REAL NOT NULL DEFAULT 0,
    joined_on    TEXT NOT NULL,
    active       INTEGER NOT NULL DEFAULT 1,
    UNIQUE (org_id, code)
);

CREATE TABLE IF NOT EXISTS payroll_runs (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id           INTEGER NOT NULL,
    period           TEXT NOT NULL,
    status           TEXT NOT NULL DEFAULT 'processed',
    total_gross      REAL NOT NULL DEFAULT 0,
    total_deductions REAL NOT NULL DEFAULT 0,
    total_net        REAL NOT NULL DEFAULT 0,
    journal_id       INTEGER,
    processed_at     TEXT NOT NULL,
    UNIQUE (org_id, period)
);

CREATE TABLE IF NOT EXISTS payslips (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES payroll_runs(id) ON DELETE CASCADE,
    employee_id INTEGER NOT NULL,
    gross       REAL NOT NULL,
    deductions  REAL NOT NULL,
    net         REAL NOT NULL
);

-- Business-style money vouchers, bank reconciliation, loyalty & online store.
CREATE TABLE IF NOT EXISTS party_payments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id      INTEGER NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('receipt','payment','expense','income')),
    party_name  TEXT NOT NULL DEFAULT '',
    amount      REAL NOT NULL,
    mode        TEXT NOT NULL DEFAULT 'Bank',
    account_code TEXT NOT NULL DEFAULT '5900',
    entry_date  TEXT NOT NULL,
    note        TEXT NOT NULL DEFAULT '',
    journal_id  INTEGER,
    created_by  INTEGER,
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bank_recon (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id         INTEGER NOT NULL,
    fin_line_id    INTEGER NOT NULL UNIQUE,
    ref            TEXT NOT NULL DEFAULT '',
    statement_date TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS loyalty_points (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    org_id       INTEGER NOT NULL,
    customer_name TEXT NOT NULL,
    bill_id      INTEGER,
    points_delta INTEGER NOT NULL,
    created_at   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS online_listings (
    org_id       INTEGER NOT NULL,
    design_id    INTEGER NOT NULL,
    online_price REAL NOT NULL,
    active       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (org_id, design_id)
);
"""


def init_databases() -> bool:
    """Create both databases if needed.  Returns True when freshly created."""
    os.makedirs(DATA_DIR, exist_ok=True)
    fresh = not os.path.exists(CORE_PATH)

    core = connect_core()
    core.executescript(CORE_SCHEMA)
    # lightweight migration for DBs created before the HSN column existed
    design_cols = [r[1] for r in core.execute("PRAGMA table_info(designs)").fetchall()]
    if "hsn" not in design_cols:
        core.execute("ALTER TABLE designs ADD COLUMN hsn TEXT NOT NULL DEFAULT ''")
    if "image_path" not in design_cols:
        core.execute("ALTER TABLE designs ADD COLUMN image_path TEXT NOT NULL DEFAULT ''")
    user_cols = [r[1] for r in core.execute("PRAGMA table_info(users)").fetchall()]
    if "permissions_override" not in user_cols:
        core.execute("ALTER TABLE users ADD COLUMN permissions_override TEXT NOT NULL DEFAULT ''")
    if "is_demo_account" not in user_cols:
        core.execute("ALTER TABLE users ADD COLUMN is_demo_account INTEGER NOT NULL DEFAULT 0")
    if "avatar_path" not in user_cols:
        core.execute("ALTER TABLE users ADD COLUMN avatar_path TEXT NOT NULL DEFAULT ''")
    org_cols = [r[1] for r in core.execute("PRAGMA table_info(orgs)").fetchall()]
    if "is_demo" not in org_cols:
        core.execute("ALTER TABLE orgs ADD COLUMN is_demo INTEGER NOT NULL DEFAULT 0")
    if "logo_path" not in org_cols:
        core.execute("ALTER TABLE orgs ADD COLUMN logo_path TEXT NOT NULL DEFAULT ''")
    wb_cols = [r[1] for r in core.execute("PRAGMA table_info(waybills)").fetchall()]
    if wb_cols and "notes" not in wb_cols:
        core.execute("ALTER TABLE waybills ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
    ws_cols = [r[1] for r in core.execute("PRAGMA table_info(wholesale_invoices)").fetchall()]
    for _col in ("buyer_paid_mode", "buyer_paid_ref", "seller_paid_mode", "seller_paid_ref"):
        if ws_cols and _col not in ws_cols:
            core.execute(f"ALTER TABLE wholesale_invoices ADD COLUMN {_col} TEXT NOT NULL DEFAULT ''")
    _batch_migrations = [
        ("production_orders", "batch_id", "INTEGER"),
        ("stock_movements", "batch_no", "TEXT NOT NULL DEFAULT ''"),
        ("wholesale_invoice_items", "batch_no", "TEXT NOT NULL DEFAULT ''"),
    ]
    for _tbl, _col, _decl in _batch_migrations:
        _cols = [r[1] for r in core.execute(f"PRAGMA table_info({_tbl})").fetchall()]
        if _cols and _col not in _cols:
            core.execute(f"ALTER TABLE {_tbl} ADD COLUMN {_col} {_decl}")
    core.commit()

    vault = connect_vault()
    vault.executescript(VAULT_SCHEMA)
    pos_cols = [r[1] for r in vault.execute("PRAGMA table_info(pos_sales)").fetchall()]
    if pos_cols and "payment_ref" not in pos_cols:
        vault.execute("ALTER TABLE pos_sales ADD COLUMN payment_ref TEXT NOT NULL DEFAULT ''")
    if pos_cols and "notes" not in pos_cols:
        vault.execute("ALTER TABLE pos_sales ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
    _psi_cols = [r[1] for r in vault.execute("PRAGMA table_info(pos_sale_items)").fetchall()]
    if _psi_cols and "batch_no" not in _psi_cols:
        vault.execute("ALTER TABLE pos_sale_items ADD COLUMN batch_no TEXT NOT NULL DEFAULT ''")
    vault.commit()

    if fresh:
        from . import seed

        seed.populate(core, vault)

    core.close()
    vault.close()
    return fresh


def db_files() -> dict:
    return {
        "core": CORE_PATH,
        "vault": VAULT_PATH,
        "core_exists": os.path.exists(CORE_PATH),
        "vault_exists": os.path.exists(VAULT_PATH),
    }
