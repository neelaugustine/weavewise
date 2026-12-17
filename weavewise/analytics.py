"""Transparent, rules-based demand intelligence (no opaque AI claims).

Pipeline, exactly as shown in the Weavewise illustration:
Retailer inputs -> Validation -> Aggregation (consented retailers only;
figures shown from the first contributing retailer - no minimum-count
suppression, per deployment policy) ->
Transparent analysis -> Producer planning (advisory, human decides).

Confidentiality: this module reads ONLY the core (shared) database. It never
opens the Confidential Vault, so retail prices, margins and revenue can
physically not leak into manufacturer views through this code path.
Retailer *identity* (name) is shared only where the retailer consented /
granted access; quantities are always aggregated across retailers.
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from datetime import date, timedelta

AGGREGATE_THRESHOLD = 1  # show figures from a single contributing retailer (no suppression)


def _window_start(days: int) -> str:
    return (date.today() - timedelta(days=max(int(days), 1))).isoformat()


def consented_retailers(core: sqlite3.Connection) -> dict:
    """org_id -> {'aggregate': bool, 'identity': bool} from consent + access grants."""
    out: dict[int, dict] = {}
    for r in core.execute(
        "SELECT retailer_org_id, scope, granted FROM consents"
    ).fetchall():
        d = out.setdefault(r["retailer_org_id"], {"aggregate": False, "identity": False})
        if r["scope"] == "aggregate_demand":
            d["aggregate"] = bool(r["granted"])
        if r["scope"] == "identity_visibility":
            d["identity"] = bool(r["granted"])
    # Per-manufacturer access grants may add identity visibility, but an
    # explicit consent withdrawal (identity_visibility = 0) always wins.
    explicitly_hidden = {oid for oid, c in out.items() if not c["identity"]}
    for r in core.execute(
        "SELECT retailer_org_id FROM access_grants WHERE status='granted' "
        "AND permission='identity_visibility'"
    ).fetchall():
        if r["retailer_org_id"] in explicitly_hidden:
            continue
        d = out.setdefault(r["retailer_org_id"], {"aggregate": False, "identity": False})
        d["identity"] = True
    return out


def _design_row(core, design_id):
    return core.execute("SELECT * FROM designs WHERE id=?", (design_id,)).fetchone()


def aggregate_for_design(core, design_id, window_days=90):
    """Aggregated (never per-retailer) demand signals for one design."""
    since = _window_start(window_days)
    consent = consented_retailers(core)
    allowed = {oid for oid, c in consent.items() if c["aggregate"]}
    # retailers with no consent row yet are treated as NOT sharing (opt-in)
    rows = core.execute(
        "SELECT retailer_org_id, entry_type, qty, entry_date FROM demand_entries "
        "WHERE design_id=? AND entry_date>=? AND status IN ('submitted','validated')",
        (design_id, since),
    ).fetchall()
    rows = [r for r in rows if r["retailer_org_id"] in allowed]
    contributors = sorted({r["retailer_org_id"] for r in rows})
    org_names = {}
    if contributors:
        for org in core.execute(
            f"SELECT id, name FROM orgs WHERE id IN ({','.join('?'*len(contributors))})",
            contributors,
        ).fetchall():
            org_names[org["id"]] = org["name"]

    def total(types):
        return round(sum(r["qty"] for r in rows if r["entry_type"] in types), 1)

    monthly: dict[str, dict] = defaultdict(lambda: {"confirmed": 0.0, "indicative": 0.0})
    for r in rows:
        key = (r["entry_date"] or "")[:7]
        if r["entry_type"] in ("sale", "preorder"):
            monthly[key]["confirmed"] += r["qty"]
        elif r["entry_type"] == "enquiry":
            monthly[key]["indicative"] += r["qty"]
    series = [{"month": k, "confirmed": round(v["confirmed"], 1),
               "indicative": round(v["indicative"], 1)}
              for k, v in sorted(monthly.items())]

    stock_row = core.execute(
        "SELECT COALESCE(SUM(qty_on_hand),0) s FROM retail_stock "
        "WHERE design_id=? AND retailer_org_id IN "
        f"({','.join('?'*len(allowed)) if allowed else 'SELECT NULL'})",
        ([design_id] + sorted(allowed)) if allowed else [design_id],
    ).fetchone()
    suppressed = len(contributors) < AGGREGATE_THRESHOLD
    identity_visible = [org_names[o] for o in contributors
                        if consent.get(o, {}).get("identity", False)]
    return {
        "design_id": design_id,
        "window_days": window_days,
        "since": since,
        "suppressed": suppressed,
        "contributing_retailers": 0 if suppressed else len(contributors),
        "contributing_retailer_names": [] if suppressed else identity_visible,
        "sales": 0 if suppressed else total(("sale",)),
        "preorders": 0 if suppressed else total(("preorder",)),
        "enquiries": 0 if suppressed else total(("enquiry",)),
        "reorders": 0 if suppressed else total(("reorder",)),
        "confirmed_demand": 0 if suppressed else total(("sale", "preorder")),
        "indicative_demand": 0 if suppressed else total(("enquiry",)),
        "retail_stock_on_hand": 0 if suppressed else int(stock_row["s"] or 0),
        "monthly_series": [] if suppressed else series,
    }


def intelligence(core, window_days=90, group_by="design", manufacturer_org_id=None):
    """Shared Demand Intelligence: aggregated view by design / category / colour."""
    q = "SELECT * FROM designs WHERE status='active'"
    params = []
    if manufacturer_org_id:
        q += " AND org_id=?"; params.append(manufacturer_org_id)
    designs = core.execute(q, params).fetchall()
    per_design = [aggregate_for_design(core, d["id"], window_days) for d in designs]
    meta = {d["id"]: d for d in designs}

    if group_by == "design":
        items = []
        for a in per_design:
            d = meta[a["design_id"]]
            items.append({
                "key": d["code"], "label": f"{d['code']} - {d['name']}",
                "design_id": d["id"], "code": d["code"], "name": d["name"],
                "fabric": d["fabric"], "category": d["weave"] or "",
                "weave": d["weave"], "colors": d["colors"],
                "manufacturer_org_id": d["org_id"],
                **{k: a[k] for k in ("suppressed", "contributing_retailers",
                    "contributing_retailer_names", "sales", "preorders", "enquiries",
                    "reorders", "confirmed_demand", "indicative_demand",
                    "retail_stock_on_hand", "monthly_series")},
            })
        return {"group_by": "design", "window_days": window_days, "items": items}

    groups: dict[str, dict] = defaultdict(lambda: {
        "confirmed_demand": 0.0, "indicative_demand": 0.0, "sales": 0.0,
        "preorders": 0.0, "enquiries": 0.0, "retail_stock_on_hand": 0,
        "designs": [], "_retailers": set(), "suppressed_designs": 0})
    for a in per_design:
        d = meta[a["design_id"]]
        keys = []
        if group_by == "category":
            keys = [d["weave"] or d["fabric"] or "(uncategorised)"]
        elif group_by == "colour":
            try:
                import json as _j
                keys = _j.loads(d["colors"] or "[]") or ["(unspecified)"]
            except Exception:
                keys = ["(unspecified)"]
        for k in keys:
            g = groups[k]
            if a["suppressed"]:
                g["suppressed_designs"] += 1
                continue
            g["designs"].append(d["code"])
            for f in ("confirmed_demand", "indicative_demand", "sales", "preorders",
                      "enquiries", "retail_stock_on_hand"):
                g[f] += a[f]
            g["_retailers"].add(a["contributing_retailers"])
    items = []
    for k, g in sorted(groups.items()):
        items.append({
            "key": k, "label": k, "designs": g["designs"],
            "suppressed_designs": g["suppressed_designs"],
            "confirmed_demand": round(g["confirmed_demand"], 1),
            "indicative_demand": round(g["indicative_demand"], 1),
            "sales": round(g["sales"], 1), "preorders": round(g["preorders"], 1),
            "enquiries": round(g["enquiries"], 1),
            "retail_stock_on_hand": int(g["retail_stock_on_hand"]),
            "contributing_retailers": max(g["_retailers"]) if g["_retailers"] else 0,
        })
    return {"group_by": group_by, "window_days": window_days, "items": items}


def _round_moq(qty, moq):
    moq = max(int(moq or 1), 1)
    if qty <= 0:
        return 0
    return int(round(qty / moq) * moq) or moq


def recommend(core, design_id, window_days=30, capacity=80):
    """Rules-based production suggestion. Returns dict incl. explanation + confidence.

    Rules (documented in the UI and README, deliberately transparent):
      monthly_confirmed   = confirmed demand normalised to 30 days
      monthly_indicative  = enquires normalised to 30 days
      gross_need          = monthly_confirmed + 0.35 * monthly_indicative
      net_need            = max(gross_need - 0.5 * retail_stock_on_hand, 0)
      suggested range     = net_need rounded to MOQ, x0.85 .. x1.15, capped at capacity
      STOP if confirmed == 0 and stock already covers indicative interest.
    """
    design = _design_row(core, design_id)
    if design is None:
        return None
    agg = aggregate_for_design(core, design_id, window_days)
    months = max(window_days / 30.0, 0.25)
    monthly_confirmed = agg["confirmed_demand"] / months
    monthly_indicative = agg["indicative_demand"] / months
    stock = agg["retail_stock_on_hand"]
    gross = monthly_confirmed + 0.35 * monthly_indicative
    net = max(gross - 0.5 * stock, 0.0)
    moq = design["moq"] or 25
    cap = max(int(capacity or 0), 0)

    if agg["suppressed"]:
        action, smin, smax, score, confidence = "INSUFFICIENT_DATA", 0, 0, 0, "Low"
        explanation = ("No contributing retailer yet: no demand has been reported for "
                       "this design in the window, so there is no signal to plan from.")
    elif agg["confirmed_demand"] == 0 and stock >= monthly_indicative and monthly_indicative > 0:
        action, smin, smax, score, confidence = "STOP", 0, 0, 5, "High"
        explanation = (f"No confirmed sales/pre-orders in the window, and {stock} units are "
                       f"already in retail stock against ~{monthly_indicative:.0f}/month of "
                       "enquiries. Producing more risks dead stock - pause and review.")
    elif agg["confirmed_demand"] == 0:
        action, smin, smax, score, confidence = "EXPLORE", 0, _round_moq(moq, moq), 35, "Low"
        explanation = ("Only indicative interest (enquiries), no confirmed demand yet. "
                       "Consider a single MOQ batch only if capacity is free.")
    else:
        smin = _round_moq(net * 0.85, moq)
        smax = _round_moq(net * 1.15, moq)
        if cap > 0:
            smax = min(smax, _round_moq_down(cap, moq) or cap)
            smin = min(smin, smax)
        if net <= 0:
            action = "REDUCE"
            explanation = (f"Confirmed demand (~{monthly_confirmed:.0f}/month) is already "
                           f"covered by {stock} units in retail stock. Produce little or "
                           "nothing this cycle and sell down stock first.")
        elif monthly_indicative >= monthly_confirmed:
            action = "PRODUCE"
            explanation = (f"Strong confirmed demand (~{monthly_confirmed:.0f}/month) plus "
                           f"indicative interest (~{monthly_indicative:.0f}/month enquiries, "
                           f"discounted 65%). Net need after half the {stock} units in stock.")
        else:
            action = "PRODUCE"
            explanation = (f"Based on {agg['confirmed_demand']:.0f} confirmed units "
                           f"(sales + pre-orders) and {agg['indicative_demand']:.0f} enquiries "
                           f"over {window_days} days from {agg['contributing_retailers']} "
                           f"retailers, less half of the {stock} units already in stock.")
        # confidence / score - transparent points system
        score = 30
        if agg["contributing_retailers"] >= 3:
            score += 25
        elif agg["contributing_retailers"] == 2:
            score += 12
        if agg["confirmed_demand"] >= 50:
            score += 25
        elif agg["confirmed_demand"] >= 20:
            score += 12
        vals = [p["confirmed"] for p in agg["monthly_series"]]
        if len(vals) >= 2 and all(v > 0 for v in vals):
            score += 20
        score = min(score, 100)
        confidence = "High" if score >= 75 else ("Medium" if score >= 45 else "Low")
        if cap > 0 and smax >= cap:
            explanation += f" Capped at your monthly capacity of {cap} units."
    rules = {
        "window_days": window_days, "monthly_confirmed": round(monthly_confirmed, 1),
        "monthly_indicative": round(monthly_indicative, 1),
        "indicative_weight": 0.35, "stock_credit": 0.5,
        "retail_stock_on_hand": stock, "capacity": cap, "moq": moq,
        "contributing_retailers": agg["contributing_retailers"],
        "confirmed_demand": agg["confirmed_demand"],
        "indicative_demand": agg["indicative_demand"],
        "threshold_retailers": AGGREGATE_THRESHOLD,
    }
    return {
        "design_id": design_id, "code": design["code"], "name": design["name"],
        "action": action, "suggested_min": int(smin), "suggested_max": int(smax),
        "confidence": confidence, "score": int(score),
        "summary": explanation, "rules": rules, "aggregate": agg,
        "lead_time_days": design["lead_time_days"],
    }


def _round_moq_down(qty, moq):
    moq = max(int(moq or 1), 1)
    return int(qty // moq * moq)


def dead_stock_report(core, window_days=90, manufacturer_org_id=None):
    """Designs accumulating stock with little/no confirmed movement."""
    q = "SELECT d.*, o.name AS manufacturer FROM designs d JOIN orgs o ON o.id=d.org_id WHERE d.status='active'"
    params = []
    if manufacturer_org_id:
        q += " AND d.org_id=?"; params.append(manufacturer_org_id)
    out = []
    for d in core.execute(q, params).fetchall():
        agg = aggregate_for_design(core, d["id"], window_days)
        # finished-goods stock from movements (may be 0 if untracked)
        finished = core.execute(
            "SELECT COALESCE(SUM(qty_delta),0) s FROM stock_movements "
            "WHERE org_id=? AND item_type='finished' AND item_id=?", (d["org_id"], d["id"])
        ).fetchone()["s"]
        total_stock = int(agg["retail_stock_on_hand"] + max(float(finished or 0), 0))
        confirmed = agg["confirmed_demand"]
        risk = None
        if total_stock > 0 and confirmed == 0 and agg["indicative_demand"] == 0:
            risk = "Dead stock - no demand signal"
        elif total_stock > 0 and confirmed > 0 and total_stock > confirmed * 2:
            risk = "Overstock - stock > 2x window demand"
        elif total_stock > 0 and confirmed == 0:
            risk = "Slow-moving - enquiries only"
        if risk:
            out.append({
                "design_id": d["id"], "code": d["code"], "name": d["name"],
                "manufacturer": d["manufacturer"], "total_stock": total_stock,
                "retail_stock": agg["retail_stock_on_hand"],
                "finished_stock": int(max(float(finished or 0), 0)),
                "confirmed_demand": confirmed, "indicative_demand": agg["indicative_demand"],
                "window_days": window_days, "risk": risk,
                "suggestion": "Stop production, consider discount/return-to-loom review" 
                              if "Dead" in risk else "Reduce next production cycle",
            })
    return out
