"""Demo seed data. All market figures are synthetic (as in the illustration).

Demo accounts (password for every demo account: Weavewise@123)
  steward@weavewise.example        Platform Steward
  owner@kaveri.example             Kaveri Weavers Cooperative (manufacturer)
  owner@heritage.example           Handloom Heritage Mills (manufacturer)
  shop@chennaisilk.example         Chennai Silk House (retailer)
  shop@jaipurcraft.example         Jaipur Craft Store (retailer)
  shop@blrtextiles.example         Bengaluru Textiles (retailer)
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta

from .db import now_iso, today_iso
from .security import hash_password
from . import services

DEMO_PASSWORD = "Weavewise@123"


def _org(core, name, typ, city, state):
    cur = core.execute(
        "INSERT INTO orgs(name,type,city,state,contact_email,created_at) VALUES (?,?,?,?,?,?)",
        (name, typ, city, state, "", now_iso()),
    )
    return cur.lastrowid


def _user(core, org_id, email, name, role):
    core.execute(
        "INSERT INTO users(org_id,email,password_hash,full_name,role,created_at) VALUES (?,?,?,?,?,?)",
        (org_id, email, hash_password(DEMO_PASSWORD), name, role, now_iso()),
    )


def _d(days_ago):
    return (date.today() - timedelta(days=days_ago)).isoformat()


def populate(core: sqlite3.Connection, vault: sqlite3.Connection,
             include_platform: bool = True) -> None:
    # ---- organisations & users -------------------------------------------------
    if include_platform:
        platform = _org(core, "Weavewise Commons (Platform)", "platform", "-", "-")
        _user(core, platform, "steward@weavewise.example", "Meera Nair (Steward)", "steward")
    else:
        # demo-only reseed: reuse the existing platform org / steward account
        row = core.execute(
            "SELECT id FROM orgs WHERE type='platform' ORDER BY id LIMIT 1").fetchone()
        if row is None:
            raise RuntimeError("No platform organisation found for demo reseed.")
        platform = row[0]
    kaveri = _org(core, "Kaveri Weavers Cooperative", "manufacturer", "Kanchipuram", "Tamil Nadu")
    heritage = _org(core, "Handloom Heritage Mills", "manufacturer", "Shantipur", "West Bengal")
    chennai = _org(core, "Chennai Silk House", "retailer", "Chennai", "Tamil Nadu")
    jaipur = _org(core, "Jaipur Craft Store", "retailer", "Jaipur", "Rajasthan")
    blr = _org(core, "Bengaluru Textiles", "retailer", "Bengaluru", "Karnataka")
    _user(core, kaveri, "owner@kaveri.example", "Arun Kaveri", "manufacturer_admin")
    _user(core, kaveri, "loom@kaveri.example", "Divya Selvan", "manufacturer_staff")
    _user(core, heritage, "owner@heritage.example", "Priya Banerjee", "manufacturer_admin")
    _user(core, chennai, "shop@chennaisilk.example", "Ramesh Iyer", "retailer_admin")
    _user(core, jaipur, "shop@jaipurcraft.example", "Sunita Sharma", "retailer_admin")
    _user(core, blr, "shop@blrtextiles.example", "Kiran Rao", "retailer_admin")

    # Demo dataset stays separate: seeded organisations/accounts are flagged demo;
    # organisations registered later in the system remain live (is_demo = 0).
    _demo_orgs = (kaveri, heritage, chennai, jaipur, blr)
    core.executemany("UPDATE orgs SET is_demo=1 WHERE id=?", [(oid,) for oid in _demo_orgs])
    core.executemany("UPDATE users SET is_demo_account=1 WHERE org_id=?", [(oid,) for oid in _demo_orgs])
    # the seeded steward account uses the public demo password too: flag it demo
    # so it can never manage (create/deactivate) real user accounts
    core.execute("UPDATE orgs SET is_demo=1 WHERE id=?", (platform,))
    core.execute("UPDATE users SET is_demo_account=1 WHERE org_id=?", (platform,))

    _chart_orgs = ((platform,) if include_platform else ()) + (kaveri, heritage, chennai, jaipur, blr)
    for oid in _chart_orgs:
        services.seed_chart_of_accounts(vault, oid)
    for rid in (chennai, jaipur, blr):
        services.seed_consents(core, rid, granted=True)
        for mid in (kaveri, heritage):
            core.execute(
                "INSERT OR IGNORE INTO access_grants(retailer_org_id,manufacturer_org_id,"
                "permission,status,updated_at) VALUES (?,?, 'identity_visibility','granted',?)",
                (rid, mid, now_iso()),
            )

    # ---- opening capital journals (each org's own books) -------------------------
    _opening = ((kaveri, 500000), (heritage, 400000), (chennai, 300000),
                (jaipur, 200000), (blr, 250000))
    if include_platform:
        _opening += ((platform, 100000),)
    for oid, amt in _opening:
        services.post_journal(vault, oid, _d(240), "Opening capital",
                              [("1010", amt, 0), ("3000", 0, amt)], source="opening")

    # ---- designs (catalogue) ------------------------------------------------------
    # code, org, name, fabric, weave(category), colors, wholesale, moq, lead, availability
    designs = [
        ("WW-D128", kaveri, "Ikat Ripple", "Cotton (Handloom)", "Ikat", ["Maroon", "Ivory"], 700, 25, 18, "Available"),
        ("WW-D129", kaveri, "Indigo Bandha", "Cotton (Handloom)", "Ikat", ["Indigo", "White"], 680, 25, 21, "Available"),
        ("WW-D130", kaveri, "Mustard Temple", "Cotton-Silk", "Temple Border", ["Mustard", "Maroon"], 820, 20, 14, "Available"),
        ("WW-D140", heritage, "Jamdani Meadow", "Mulmul Cotton", "Jamdani", ["Sage", "Ivory"], 760, 30, 25, "Made to order"),
        ("WW-D141", heritage, "River Checks", "Khadi Cotton", "Checks", ["Teal", "Sand"], 540, 50, 12, "Available"),
        ("WW-D150", heritage, "Old Rose Stripe", "Cotton (Handloom)", "Stripes", ["Rose", "Cream"], 610, 25, 20, "Available"),
    ]
    design_ids = {}
    for code, org, name, fabric, weave, colors, price, moq, lead, avail in designs:
        cur = core.execute(
            "INSERT INTO designs(org_id,code,name,fabric,weave,colors,wholesale_price,moq,"
            "lead_time_days,availability,status,description,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?, 'active', ?, ?, ?)",
            (org, code, name, fabric, weave, json.dumps(colors), price, moq, lead, avail,
             f"Handloom {name} from participating producer group.", now_iso(), now_iso()),
        )
        design_ids[code] = cur.lastrowid
        core.execute("UPDATE designs SET hsn=? WHERE id=?",
                     ({"Ikat": "5208", "Jamdani": "5209", "Stripes": "5208"}.get(weave, "5208"), cur.lastrowid))

    # ---- demand entries: last ~3 months, 3 retailers (synthetic) --------------------
    # (design, retailer, days_ago, sale, enquiry, preorder)
    demand_plan = [
        ("WW-D128", chennai, 75, 30, 12, 4), ("WW-D128", chennai, 45, 38, 15, 8), ("WW-D128", chennai, 12, 42, 18, 12),
        ("WW-D128", jaipur, 60, 22, 20, 5), ("WW-D128", jaipur, 20, 25, 14, 6),
        ("WW-D128", blr, 30, 18, 9, 3),
        ("WW-D129", chennai, 40, 26, 10, 6), ("WW-D129", blr, 15, 20, 8, 4),
        ("WW-D130", jaipur, 25, 16, 22, 9), ("WW-D130", chennai, 50, 12, 6, 2),
        ("WW-D140", blr, 35, 14, 7, 5), ("WW-D140", jaipur, 10, 11, 5, 3),
        ("WW-D141", chennai, 18, 31, 4, 0),
        # WW-D150: stocked but barely selling -> dead-stock example
        # (two retailers report it, so the aggregate passes the >=2 privacy threshold)
        ("WW-D150", chennai, 80, 2, 1, 0), ("WW-D150", jaipur, 70, 0, 1, 0),
    ]
    for code, rid, ago, sale, enq, pre in demand_plan:
        for etype, qty in (("sale", sale), ("enquiry", enq), ("preorder", pre)):
            if qty:
                core.execute(
                    "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,"
                    "entry_date,source,channel,status,created_by,created_at,updated_at) "
                    "VALUES (?,?,?,?,?,'manual','Store','validated',NULL,?,?)",
                    (rid, design_ids[code], etype, qty, _d(ago), now_iso(), now_iso()),
                )
        core.execute(
            "INSERT INTO demand_entries(retailer_org_id,design_id,entry_type,qty,entry_date,"
            "source,channel,status,note,created_at,updated_at) "
            "VALUES (?,?,'reorder',?,?, '','Store','validated','Regular replenishment',?,?)",
            (rid, design_ids[code], max(sale // 2, 0), _d(ago), now_iso(), now_iso()),
        )

    # ---- retail stock ---------------------------------------------------------------
    stock = [
        (chennai, "WW-D128", 16), (jaipur, "WW-D128", 9), (blr, "WW-D128", 7),
        (chennai, "WW-D129", 12), (blr, "WW-D129", 6), (jaipur, "WW-D130", 14),
        (chennai, "WW-D130", 5), (blr, "WW-D140", 8), (jaipur, "WW-D140", 4),
        (chennai, "WW-D141", 20), (chennai, "WW-D150", 60), (jaipur, "WW-D150", 25),
    ]
    for rid, code, qty in stock:
        core.execute(
            "INSERT INTO retail_stock(retailer_org_id,design_id,qty_on_hand,reorder_level,updated_at) "
            "VALUES (?,?,?,5,?)", (rid, design_ids[code], qty, now_iso()),
        )

    # ---- raw materials, suppliers, a received PO -------------------------------------
    materials = [
        ("RM-YARN30", "Cotton yarn 30s combed", "Yarn", "kg", 185, 420, 100),
        ("RM-YARN40", "Cotton yarn 40s", "Yarn", "kg", 230, 180, 80),
        ("RM-DYE-IND", "Indigo dye", "Dye", "kg", 640, 38, 15),
        ("RM-DYE-MAR", "Madder (maroon) dye", "Dye", "kg", 520, 44, 15),
        ("RM-ZARI", "Zari thread", "Thread", "bobbin", 95, 260, 60),
    ]
    mat_ids = {}
    for code, name, cat, uom, cost, stk, reorder in materials:
        cur = core.execute(
            "INSERT INTO raw_materials(org_id,code,name,category,uom,unit_cost,stock_qty,reorder_level) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (kaveri, code, name, cat, uom, cost, stk, reorder),
        )
        mat_ids[code] = cur.lastrowid
    cur = core.execute(
        "INSERT INTO suppliers(org_id,name,contact_name,phone,city,lead_time_days,category) "
        "VALUES (?,?,?,?,?,7,'Yarn')", (kaveri, "Erode Yarn Traders", "Muthu Karuppan", "98430-00000", "Erode"),
    )
    sup = cur.lastrowid
    cur = core.execute(
        "INSERT INTO purchase_orders(org_id,supplier_id,po_no,order_date,expected_date,status,created_at) "
        "VALUES (?,?,?,?,?, 'received', ?)", (kaveri, sup, "PO-2026-001", _d(20), _d(12), now_iso()),
    )
    po = cur.lastrowid
    core.execute(
        "INSERT INTO purchase_order_items(po_id,material_id,qty,unit_cost,received_qty) VALUES (?,?,?,?,?)",
        (po, mat_ids["RM-YARN30"], 150, 185, 150),
    )
    core.execute(
        "INSERT INTO stock_movements(org_id,item_type,item_id,qty_delta,reason,ref,ts) "
        "VALUES (?,'finished',?, 45,'Production received - WW-D150 batch','PO-PROD-OLD',?)",
        (heritage, design_ids["WW-D150"], _d(70)),
    )

    # ---- employees (each org's own payroll - confidential vault) ----------------------
    staff = [
        (kaveri, "EMP-01", "Arun Kaveri", "Cooperative Head", "Management", 45000),
        (kaveri, "EMP-02", "Divya Selvan", "Master Weaver", "Production", 32000),
        (kaveri, "EMP-03", "Suresh Kumar", "Dye Master", "Production", 28000),
        (chennai, "EMP-01", "Ramesh Iyer", "Store Owner", "Retail", 40000),
        (chennai, "EMP-02", "Anitha Raj", "Sales Executive", "Retail", 22000),
        (jaipur, "EMP-01", "Sunita Sharma", "Store Owner", "Retail", 38000),
        (blr, "EMP-01", "Kiran Rao", "Store Owner", "Retail", 36000),
    ]
    for oid, code, name, desig, dept, base in staff:
        vault.execute(
            "INSERT INTO employees(org_id,code,name,designation,department,base_salary,hra,"
            "allowances,deductions,joined_on,active) VALUES (?,?,?,?,?,?,5000,3000,2000,?,1)",
            (oid, code, name, desig, dept, base, _d(400)),
        )

    # ---- CONFIDENTIAL vault seed: retail prices + a few POS bills ----------------------
    # These rows live ONLY in weavewise_confidential.db and are never read by
    # manufacturer-facing endpoints.
    prices = {
        "WW-D128": (950, 700), "WW-D129": (920, 680), "WW-D130": (1150, 820),
        "WW-D140": (1080, 760), "WW-D141": (760, 540), "WW-D150": (850, 610),
    }
    for rid in (chennai, jaipur, blr):
        for code, (rp, cost) in prices.items():
            vault.execute(
                "INSERT OR IGNORE INTO retail_prices(retailer_org_id,design_id,retail_price,"
                "unit_cost,effective_from,updated_at) VALUES (?,?,?,?,?,?)",
                (rid, design_ids[code], rp, cost, _d(120), now_iso()),
            )
    # two historical POS bills for Chennai (their own confidential records)
    for bill_no, ago, items in (
        ("BILL-1001", 3, [("WW-D128", 2)]),
        ("BILL-1002", 1, [("WW-D141", 1), ("WW-D129", 1)]),
    ):
        subtotal, cost_total, lines = 0.0, 0.0, []
        for code, qty in items:
            rp, cost = prices[code]
            subtotal += rp * qty; cost_total += cost * qty
            lines.append((code, qty, rp, cost))
        tax = round(subtotal * 0.05, 2)
        total = round(subtotal + tax, 2)
        cur = vault.execute(
            "INSERT INTO pos_sales(retailer_org_id,bill_no,bill_date,subtotal,discount,tax,total,"
            "cost_total,status,created_at) VALUES (?,?,?, ?,0,?,?,?,'paid',?)",
            (chennai, bill_no, _d(ago), subtotal, tax, total, cost_total, now_iso()),
        )
        sid = cur.lastrowid
        for code, qty, rp, cost in lines:
            vault.execute(
                "INSERT INTO pos_sale_items(sale_id,design_id,description,qty,unit_price,unit_cost,line_total) "
                "VALUES (?,?,?,?,?,?,?)", (sid, design_ids[code], code, qty, rp, cost, rp * qty),
            )
        services.post_journal(
            vault, chennai, _d(ago), f"POS bill {bill_no}",
            [("1010", total, 0), ("4010", 0, subtotal), ("2010", 0, tax)],
            source="pos", source_id=sid)
        services.post_journal(
            vault, chennai, _d(ago), f"POS COGS {bill_no}",
            [("5000", cost_total, 0), ("1120", 0, cost_total)],
            source="pos_cogs", source_id=sid)

    core.commit()
    vault.commit()


def reseed_demo(core: sqlite3.Connection, vault: sqlite3.Connection) -> None:
    """Recreate the demo/sample dataset for the demo accounts ONLY.

    Refuses to run if demo organisations already exist (purge them first).
    Live organisations and everything entered through the app (is_demo = 0)
    are never touched: the platform/steward account is reused as-is and all
    seeded rows belong to freshly created demo organisations (is_demo = 1).
    """
    existing = core.execute(
        "SELECT COUNT(*) FROM orgs WHERE is_demo=1 AND type<>'platform'").fetchone()[0]
    if existing:
        raise SystemExit(
            f"Demo organisations already exist ({existing}). "
            "Delete the demo data first, then reseed.")
    populate(core, vault, include_platform=False)


if __name__ == "__main__":
    # Recreate demo sample data only:  python -m weavewise.seed
    # Targets the databases resolved by weavewise.db (WEAVEWISE_HOME aware).
    from . import db

    db.init_databases()
    _core, _vault = db.connect_core(), db.connect_vault()
    try:
        reseed_demo(_core, _vault)
        print("Demo sample data recreated for demo accounts only. "
              "Live (non-demo) data was not touched.")
    finally:
        _core.close()
        _vault.close()
