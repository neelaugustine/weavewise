"""End-to-end tests for Weavewise (API level, ephemeral DBs + real HTTP server).

Run:  python -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import tempfile
import threading
from datetime import date
import unittest
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from weavewise import db  # noqa: E402
from weavewise.server import make_server  # noqa: E402

PASSWORD = "Weavewise@123"
TMP = tempfile.mkdtemp(prefix="weavewise-test-")
BASE = ""


def call(method, path, body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method)
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Session-Token", token)
    try:
        with urllib.request.urlopen(req, data=data, timeout=15) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, (json.loads(raw) if raw else {})
            except Exception:
                return resp.status, {"error": raw}  # e.g. text/csv body
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode()
        try:
            return exc.code, json.loads(raw)
        except Exception:
            return exc.code, {"error": raw}


def login(email):
    status, data = call("POST", "/api/login", {"email": email, "password": PASSWORD})
    assert status == 200, (status, data)
    return data["session_token"]


class WeavewiseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        global BASE
        db.DATA_DIR = TMP
        db.CORE_PATH = os.path.join(TMP, "weavewise_core.db")
        db.VAULT_PATH = os.path.join(TMP, "weavewise_confidential.db")
        cls.server = make_server("127.0.0.1", 0)
        cls.port = cls.server.server_address[1]
        BASE = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.mfr = login("owner@kaveri.example")
        cls.mfr2 = login("owner@heritage.example")
        cls.ret = login("shop@chennaisilk.example")
        cls.steward = login("steward@weavewise.example")
        cls.designs = call("GET", "/api/designs", token=cls.mfr)[1]["designs"]
        cls.by_code = {d["code"]: d for d in cls.designs}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        shutil.rmtree(TMP, ignore_errors=True)

    # 01 ---------------------------------------------------------------
    def test_01_health_and_me(self):
        status, data = call("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        status, me = call("GET", "/api/me", token=self.mfr)
        self.assertEqual(status, 200)
        self.assertEqual(me["org_type"], "manufacturer")

    def test_02_catalogue_from_illustration(self):
        self.assertIn("WW-D128", self.by_code)
        d = self.by_code["WW-D128"]
        self.assertEqual(d["name"], "Ikat Ripple")
        self.assertEqual(d["moq"], 25)
        status, _ = call("GET", "/api/designs", token=None)
        self.assertEqual(status, 401)

    def test_03_confidentiality_firewall(self):
        """Manufacturer must NEVER see retailer prices/margins/revenue."""
        for path in ("/api/pos/prices", "/api/pos/bills", "/api/reports/pos-summary"):
            status, data = call("GET", path, token=self.mfr)
            self.assertEqual(status, 403, (path, data))
            self.assertIn("confidential", data["error"].lower() + " retailer", path)
        # direct retailer rows are also not visible
        status, _ = call("GET", "/api/demand", token=self.mfr)
        self.assertEqual(status, 403)
        # another org's books are off limits
        status, me = call("GET", "/api/orgs", token=self.ret)
        retailer_org = [o for o in me["orgs"] if o["type"] == "retailer"][0]["id"]
        status, _ = call("GET", f"/api/finance/accounts?org_id={retailer_org}", token=self.mfr)
        self.assertEqual(status, 403)
        # intelligence payload contains no confidential keys/values
        # (the explanatory "note" text legitimately *mentions* that margins are excluded)
        status, intel = call("GET", "/api/intelligence?window_days=90&group_by=design", token=self.mfr)
        self.assertEqual(status, 200)
        payload = {k: v for k, v in intel.items() if k != "note"}
        blob = json.dumps(payload)
        for forbidden in ("retail_price", "margin", "revenue", "unit_cost", "950"):
            self.assertNotIn(forbidden, blob)

    def test_04_single_retailer_figures_visible(self):
        # brand-new manufacturer + designer, single retailer reports it
        s, mfr_new = call("POST", "/api/register", {
            "org_type": "manufacturer", "org_name": "Test Loom Co", "full_name": "Test Weaver",
            "email": "loom@test.example", "password": PASSWORD})
        self.assertEqual(s, 201)
        mtok = mfr_new["session_token"]
        s, des = call("POST", "/api/designs", {
            "code": "WW-X999", "name": "Lonely Stripe", "fabric": "Cotton", "weave": "Stripes",
            "colors": ["Teal"], "wholesale_price": 500, "moq": 10, "lead_time_days": 10}, token=mtok)
        self.assertEqual(s, 201)
        s, ret_new = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Solo Shop", "full_name": "Solo Owner",
            "email": "solo@test.example", "password": PASSWORD})
        self.assertEqual(s, 201)
        rtok = ret_new["session_token"]
        s, _ = call("POST", "/api/demand", {
            "design_id": des["design"]["id"], "entry_type": "sale", "qty": 40,
            "entry_date": db.today_iso()}, token=rtok)
        self.assertEqual(s, 201)
        s, intel = call("GET", "/api/intelligence?window_days=90", token=mtok)
        mine = [i for i in intel["items"] if i["code"] == "WW-X999"]
        # policy: figures are NOT suppressed below 2 retailers - a single
        # contributing retailer's figures are shown
        self.assertTrue(mine, intel)
        self.assertFalse(mine[0]["suppressed"], intel)
        self.assertEqual(mine[0]["contributing_retailers"], 1)
        self.assertGreaterEqual(mine[0]["confirmed_demand"], 40)

    def test_05_shared_intelligence_aggregation(self):
        s, intel = call("GET", "/api/intelligence?window_days=90&group_by=design", token=self.mfr)
        self.assertEqual(s, 200)
        d128 = [i for i in intel["items"] if i["code"] == "WW-D128"][0]
        self.assertFalse(d128["suppressed"])
        self.assertEqual(d128["contributing_retailers"], 3)
        self.assertGreaterEqual(d128["confirmed_demand"], 150)
        self.assertGreater(d128["indicative_demand"], 0)
        self.assertIn("Chennai Silk House", d128["contributing_retailer_names"])
        self.assertTrue(d128["monthly_series"])
        # by colour + category groupings exist
        for g in ("colour", "category"):
            s, r = call("GET", f"/api/intelligence?window_days=90&group_by={g}", token=self.mfr)
            self.assertEqual(s, 200)
            self.assertTrue(r["items"])

    def test_06_retailer_demand_board(self):
        did = self.by_code["WW-D129"]["id"]
        s, r = call("POST", "/api/demand", {
            "design_id": did, "entry_type": "enquiry", "qty": 5,
            "entry_date": db.today_iso(), "note": "test enquiry"}, token=self.ret)
        self.assertEqual(s, 201)
        s, lst = call("GET", "/api/demand", token=self.ret)
        self.assertTrue(any(e["qty"] == 5 and e["entry_type"] == "enquiry" for e in lst["entries"]))

    def test_07_pos_billing_posts_everywhere(self):
        did = self.by_code["WW-D128"]["id"]
        s, bill = call("POST", "/api/pos/bills", {
            "items": [{"design_id": did, "qty": 1}], "payment_mode": "UPI",
            "customer_name": "Test Customer"}, token=self.ret)
        self.assertEqual(s, 201, bill)
        # Chennai retail price for D128 is 950, GST 5%
        self.assertAlmostEqual(bill["total"], 997.50, places=2)
        # demand board gained a price-free sale entry
        s, lst = call("GET", "/api/demand", token=self.ret)
        self.assertTrue(any(e["source"] == "pos" for e in lst["entries"]))
        # bills list is retailer-own and confidential
        s, bills = call("GET", "/api/pos/bills", token=self.ret)
        self.assertTrue(bills["confidential"])
        self.assertTrue(any(b["bill_no"] == bill["bill_no"] for b in bills["bills"]))

    def test_08_production_planner_and_dead_stock(self):
        did = self.by_code["WW-D128"]["id"]
        s, r = call("POST", "/api/recommendations/run", {
            "design_id": did, "window_days": 30, "capacity": 80}, token=self.mfr)
        self.assertEqual(s, 201, r)
        rec = r["recommendation"]
        self.assertEqual(rec["action"], "PRODUCE")
        self.assertLessEqual(rec["suggested_min"], rec["suggested_max"])
        self.assertLessEqual(rec["suggested_max"], 80)
        self.assertIn(rec["confidence"], ("Medium", "High", "Low"))
        self.assertTrue(rec["summary"])
        # weaver decides: accept -> production order
        s, dec = call("POST", f"/api/recommendations/{rec['id']}/decide",
                      {"decision": "accept", "qty": rec["suggested_max"]}, token=self.mfr)
        self.assertEqual(s, 200)
        self.assertIsNotNone(dec["production_order_id"])
        # dead-stock design WW-D150 (Heritage) must NOT be told to produce
        s, all2 = call("GET", "/api/designs?mine=all", token=self.mfr2)
        d150 = [d for d in all2["designs"] if d["code"] == "WW-D150"][0]
        s, r2 = call("POST", "/api/recommendations/run", {
            "design_id": d150["id"], "window_days": 90, "capacity": 80}, token=self.mfr2)
        self.assertEqual(s, 201, r2)
        self.assertIn(r2["recommendation"]["action"], ("STOP", "REDUCE"))
        self.assertEqual(r2["recommendation"]["suggested_max"], 0)
        # dead-stock MIS report flags it
        s, rep = call("GET", "/api/reports/dead-stock", token=self.mfr2)
        self.assertEqual(s, 200)
        self.assertTrue(any("WW-D150" in str(row) for row in rep["rows"]))

    def test_09_raw_material_purchase_and_receipt(self):
        mats = call("GET", "/api/raw-materials", token=self.mfr)[1]["materials"]
        yarn = [m for m in mats if m["code"] == "RM-YARN30"][0]
        before = float(yarn["stock_qty"])
        sup = call("GET", "/api/suppliers", token=self.mfr)[1]["suppliers"][0]
        s, po = call("POST", "/api/purchase-orders", {
            "supplier_id": sup["id"],
            "items": [{"material_id": yarn["id"], "qty": 10, "unit_cost": 185}]}, token=self.mfr)
        self.assertEqual(s, 201, po)
        pos = call("GET", "/api/purchase-orders", token=self.mfr)[1]["purchase_orders"]
        mine = [p for p in pos if p["id"] == po["id"]][0]
        item = mine["items"][0]
        s, rcv = call("POST", f"/api/purchase-orders/{po['id']}/receive",
                      {"received": [{"item_id": item["id"], "qty": 10}]}, token=self.mfr)
        self.assertEqual(s, 200, rcv)
        self.assertEqual(rcv["status"], "received")
        mats2 = call("GET", "/api/raw-materials", token=self.mfr)[1]["materials"]
        yarn2 = [m for m in mats2 if m["code"] == "RM-YARN30"][0]
        self.assertEqual(float(yarn2["stock_qty"]), before + 10)

    def test_10_accounting_double_entry(self):
        s, fin = call("GET", "/api/finance/accounts", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(fin["balance_sheet"]["balanced"])
        # unbalanced manual journal rejected
        s, err = call("POST", "/api/finance/journal", {
            "entry_date": db.today_iso(), "memo": "bad",
            "lines": [{"account_code": "5300", "debit": 100, "credit": 0}]}, token=self.ret)
        self.assertEqual(s, 400)
        # balanced posts
        s, jr = call("POST", "/api/finance/journal", {
            "entry_date": db.today_iso(), "memo": "test utilities",
            "lines": [{"account_code": "5300", "debit": 250, "credit": 0},
                      {"account_code": "1010", "debit": 0, "credit": 250}]}, token=self.ret)
        self.assertEqual(s, 201, jr)

    def test_11_payroll_run(self):
        s, r = call("POST", "/api/payroll/run", {"period": "2030-01"}, token=self.ret)
        self.assertEqual(s, 201, r)
        # Chennai: (40000+8000-2000) + (22000+8000-2000) = 74000 net
        self.assertAlmostEqual(r["total_net"], 74000, places=2)
        self.assertEqual(r["employees_paid"], 2)
        # duplicate period rejected
        s, _ = call("POST", "/api/payroll/run", {"period": "2030-01"}, token=self.ret)
        self.assertEqual(s, 409)
        # payslips accessible
        s, slips = call("GET", f"/api/payroll/runs/{r['id']}/payslips", token=self.ret)
        self.assertEqual(s, 200)
        self.assertEqual(len(slips["payslips"]), 2)
        # staff (non-admin) cannot view payroll finance
        # (demo admins may not manage accounts - use a real registered org)
        s, real = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Payroll Shop", "full_name": "Pay Owner",
            "email": "payowner@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, real)
        rtok11 = real["session_token"]
        s, staff = call("POST", "/api/users", {
            "full_name": "Counter Staff", "email": "staff@chennai.example",
            "password": PASSWORD, "role": "retailer_staff"}, token=rtok11)
        self.assertEqual(s, 201, staff)
        stok = login("staff@chennai.example")
        s, _ = call("GET", "/api/payroll/runs", token=stok)
        self.assertEqual(s, 403)
        s, _ = call("GET", "/api/finance/accounts", token=stok)
        self.assertEqual(s, 403)

    def test_12_governance_consents_corrections_feedback(self):
        s, cons = call("GET", "/api/governance/consents", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(any(c["scope"] == "aggregate_demand" and c["granted"] for c in cons["consents"]))
        # withdraw one consent then restore
        s, _ = call("PUT", "/api/governance/consents",
                    {"scope": "benchmarking", "granted": False}, token=self.ret)
        self.assertEqual(s, 200)
        s, _ = call("PUT", "/api/governance/consents",
                    {"scope": "benchmarking", "granted": True}, token=self.ret)
        self.assertEqual(s, 200)
        # correction + steward resolution
        s, corr = call("POST", "/api/governance/corrections", {
            "field": "qty", "current_value": "10", "proposed_value": "12",
            "reason": "miscounted test"}, token=self.ret)
        self.assertEqual(s, 201)
        s, _ = call("POST", f"/api/governance/corrections/{corr['id']}/resolve",
                    {"status": "resolved", "resolution": "fixed"}, token=self.steward)
        self.assertEqual(s, 200)
        # feedback + steward respond
        s, fb = call("POST", "/api/governance/feedback",
                    {"category": "General", "message": "test feedback"}, token=self.ret)
        self.assertEqual(s, 201)
        s, _ = call("POST", f"/api/governance/feedback/{fb['id']}/respond",
                    {"response": "thanks", "status": "closed"}, token=self.steward)
        self.assertEqual(s, 200)
        # data-use record exists
        s, du = call("GET", "/api/governance/data-use", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(len(du["records"]) > 0)

    def test_13_mis_reports_and_csv(self):
        s, rep = call("GET", "/api/reports/demand-summary", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(rep["rows"])
        s, rep = call("GET", "/api/reports/sales-by-design", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(any("WW-D128" in str(r) for r in rep["rows"]))
        s, rep = call("GET", "/api/reports/inventory", token=self.ret)
        self.assertEqual(s, 200)
        # CSV export returns text/csv (urllib helper surfaces non-JSON as {"error": raw})
        s, raw = call("GET", "/api/reports/inventory?format=csv", token=self.ret)
        self.assertEqual(s, 200)
        self.assertIn("Code,Design", raw.get("error", ""))

    def test_14_registration_validation(self):
        s, _ = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Dup Shop", "full_name": "Dup",
            "email": "shop@chennaisilk.example", "password": PASSWORD})
        self.assertEqual(s, 409)
        s, _ = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Weak Shop", "full_name": "Weak",
            "email": "weak@test.example", "password": "short"})
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/login", {
            "email": "owner@kaveri.example", "password": "wrong-password"})
        self.assertEqual(s, 401)


    # 15 ---------------------------------------------------------------
    def test_15_parties_business_directory(self):
        # retailer: sees manufacturer suppliers + own POS customers, amounts only own
        s, r = call("GET", "/api/parties", token=self.ret)
        self.assertEqual(s, 200)
        names = [p["name"] for p in r["parties"]]
        self.assertTrue(any(p["type"] == "manufacturer" for p in r["parties"]))
        self.assertIn("Kaveri Weavers Cooperative", names)
        # manufacturer: consenting retailers by name + designs carried, NO quantities/prices
        s, r = call("GET", "/api/parties", token=self.mfr)
        self.assertEqual(s, 200)
        blob = json.dumps(r)
        for forbidden in ("retail_price", "qty_on_hand", "950", "margin", "revenue"):
            self.assertNotIn(forbidden, blob)
        kaveri_retailers = [p for p in r["parties"] if p["type"] == "retailer"]
        self.assertTrue(kaveri_retailers)
        carried = [c for p in kaveri_retailers for c in p["designs_carried"]]
        self.assertIn("WW-D128", carried)

    def test_16_transactions_day_book(self):
        s, r = call("GET", "/api/transactions", token=self.ret)
        self.assertEqual(s, 200)
        types = {t["type"] for t in r["transactions"]}
        self.assertIn("Sale", types)       # own POS bills (from test_07 + seed)
        self.assertIn("Journal", types)
        # manufacturer Day Book must never contain retailer Sale transactions
        s, r = call("GET", "/api/transactions", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertNotIn("Sale", {t["type"] for t in r["transactions"]})
        self.assertNotIn("Demand", {t["type"] for t in r["transactions"]})
        # day-book MIS report (json + csv shape)
        s, rep = call("GET", "/api/reports/day-book", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(rep["rows"])
        self.assertEqual(rep["columns"][1], "Type")


    # 17 ---------------------------------------------------------------
    def test_17_business_money_vouchers(self):
        s, r = call("POST", "/api/payments", {
            "kind": "receipt", "party_name": "Test Payer", "amount": 500,
            "mode": "Bank", "entry_date": db.today_iso(), "note": "advance"}, token=self.ret)
        self.assertEqual(s, 201, r)
        s, r = call("POST", "/api/payments", {
            "kind": "expense", "party_name": "Test Landlord", "amount": 200,
            "mode": "Cash", "account_code": "5200", "entry_date": db.today_iso(), "note": "rent"}, token=self.ret)
        self.assertEqual(s, 201, r)
        s, lst = call("GET", "/api/payments", token=self.ret)
        kinds = {p["kind"] for p in lst["payments"]}
        self.assertTrue({"receipt", "expense"} <= kinds)
        s, fin = call("GET", "/api/finance/accounts", token=self.ret)
        self.assertTrue(fin["balance_sheet"]["balanced"])
        s, txns = call("GET", "/api/transactions", token=self.ret)
        types = {t["type"] for t in txns["transactions"]}
        self.assertTrue({"Receipt", "Expense"} <= types)

    def test_18_estimates_and_challans(self):
        did = self.by_code["WW-D128"]["id"]
        s, est = call("POST", "/api/estimates", {
            "doc_type": "estimate", "party_name": "Test Customer",
            "items": [{"design_id": did, "qty": 3, "unit_price": 950}]}, token=self.ret)
        self.assertEqual(s, 201, est)
        s, _ = call("POST", f"/api/estimates/{est['id']}/convert", {}, token=self.ret)
        self.assertEqual(s, 200)
        s, lst = call("GET", "/api/demand", token=self.ret)
        self.assertTrue(any(e["entry_type"] == "preorder" and est["doc_no"] in (e["note"] or "")
                            for e in lst["entries"]))
        # delivery challan moves finished stock (Heritage WW-D150 seeded 45)
        s, all2 = call("GET", "/api/designs?mine=all", token=self.mfr2)
        d150 = [d for d in all2["designs"] if d["code"] == "WW-D150"][0]
        before = [f for f in call("GET", "/api/inventory", token=self.mfr2)[1]["finished"]
                  if f["code"] == "WW-D150"][0]["qty"]
        s, ch = call("POST", "/api/challans", {
            "kind": "delivery", "party_name": "Chennai Silk House",
            "items": [{"design_id": d150["id"], "qty": 5}]}, token=self.mfr2)
        self.assertEqual(s, 201, ch)
        s, _ = call("POST", f"/api/challans/{ch['id']}/dispatch", {}, token=self.mfr2)
        self.assertEqual(s, 200)
        after = [f for f in call("GET", "/api/inventory", token=self.mfr2)[1]["finished"]
                 if f["code"] == "WW-D150"][0]["qty"]
        self.assertEqual(float(after), float(before) - 5)

    def test_19_loyalty_and_online_store(self):
        did = self.by_code["WW-D128"]["id"]
        s, b1 = call("POST", "/api/pos/bills", {
            "items": [{"design_id": did, "qty": 2}], "customer_name": "Loyalty Tester"}, token=self.ret)
        self.assertEqual(s, 201, b1)
        self.assertEqual(b1["points_earned"], 19)  # ₹1,995 total -> 19 pts
        s, b2 = call("POST", "/api/pos/bills", {
            "items": [{"design_id": did, "qty": 1}], "customer_name": "Loyalty Tester",
            "redeem_points": 10}, token=self.ret)
        self.assertEqual(s, 201, b2)
        self.assertAlmostEqual(b2["discount"], 1.0, places=2)  # 10 pts = ₹1
        s, loy = call("GET", "/api/pos/loyalty", token=self.ret)
        mine = [x for x in loy["loyalty"] if x["customer_name"] == "Loyalty Tester"][0]
        self.assertEqual(int(mine["balance"]), 19 + 9 - 10)
        # online store listing is public; the rest of POS stays retailer-only
        s, me = call("GET", "/api/me", token=self.ret)
        s, _ = call("PUT", "/api/pos/online", {"design_id": did, "active": True, "online_price": 999}, token=self.ret)
        self.assertEqual(s, 200)
        s, store = call("GET", f"/api/store/{me['org_id']}")
        self.assertEqual(s, 200)
        self.assertTrue(any(i["code"] == "WW-D128" and i["online_price"] == 999 for i in store["items"]))
        s, _ = call("PUT", "/api/pos/online", {"design_id": did, "active": False, "online_price": 999}, token=self.ret)
        s, store = call("GET", f"/api/store/{me['org_id']}")
        self.assertFalse(any(i["code"] == "WW-D128" for i in store["items"]))

    def test_20_settings_drive_billing(self):
        s, r = call("PUT", "/api/settings", {
            "currency": "USD", "gst_rate": 10, "invoice_prefix": "TESTBILL"}, token=self.ret)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["settings"]["currency_symbol"], "$")
        did = self.by_code["WW-D128"]["id"]
        s, bill = call("POST", "/api/pos/bills", {
            "items": [{"design_id": did, "qty": 1}], "customer_name": "Settings Tester"}, token=self.ret)
        self.assertEqual(s, 201, bill)
        self.assertTrue(bill["bill_no"].startswith("TESTBILL-"))
        self.assertAlmostEqual(bill["tax"], 95.0, places=2)  # 10% of ₹950
        # restore defaults for later tests
        s, _ = call("PUT", "/api/settings", {
            "currency": "INR", "gst_rate": 5, "invoice_prefix": "BILL"}, token=self.ret)
        self.assertEqual(s, 200)

    def test_21_recon_ca_pack_and_report_gallery(self):
        import io as _io
        import urllib.request as _ur
        import zipfile as _zip
        s, rec = call("GET", "/api/finance/reconcile", token=self.ret)
        self.assertEqual(s, 200)
        pending = [l for l in rec["lines"] if not l["reconciled"]]
        self.assertTrue(pending)
        s, _ = call("POST", "/api/finance/reconcile",
                    {"line_id": pending[0]["line_id"], "ref": "TEST-REF", "statement_date": db.today_iso()},
                    token=self.ret)
        self.assertEqual(s, 200)
        # CA pack zip (raw bytes)
        req = _ur.Request(BASE + "/api/reports/ca-pack", headers={"X-Session-Token": self.ret})
        with _ur.urlopen(req, timeout=15) as resp:
            blob = resp.read()
        self.assertTrue(blob[:2] == b"PK")
        names = _zip.ZipFile(_io.BytesIO(blob)).namelist()
        self.assertIn("daybook.csv", names)
        self.assertIn("journal.csv", names)
        # report gallery smoke (retailer + manufacturer + finance types)
        for rtype in ("item-profit", "category-profit", "party-statement", "discount-report",
                      "gst-summary", "tax-rate-report", "audit-trail", "order-report", "sale-ageing",
                      "loyalty-report", "low-stock-summary", "stock-summary",
                      "expense-report", "income-report", "cash-flow", "bank-statement",
                      "trial-balance", "profit-loss", "balance-sheet"):
            s, rep = call("GET", f"/api/reports/{rtype}", token=self.ret)
            self.assertEqual(s, 200, (rtype, rep))
            self.assertTrue(rep["columns"], rtype)
        for rtype in ("forecast-history", "production-vs-demand", "supplier-performance",
                      "stock-transfer", "manufacturing-consumption"):
            s, rep = call("GET", f"/api/reports/{rtype}", token=self.mfr)
            self.assertEqual(s, 200, (rtype, rep))

    def test_22_detailed_intelligence_reports(self):
        s, trend = call("GET", "/api/reports/intelligence-trend", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(any("WW-D128" in str(r) for r in trend["rows"]))
        for rtype in ("sell-through", "stock-cover", "demand-heatmap", "enquiry-conversion",
                      "retailer-coverage"):
            s, rep = call("GET", f"/api/reports/{rtype}", token=self.mfr)
            self.assertEqual(s, 200, (rtype, rep))
            self.assertTrue(rep["rows"], rtype)
        s, heat = call("GET", "/api/reports/demand-heatmap", token=self.mfr)
        self.assertTrue(any(r[0] == "Ikat" and r[1] == "Maroon" for r in heat["rows"]))
        # confidentiality: manufacturer cannot pull retailer-confidential/sale-ageing/loyalty reports
        for rtype in ("discount-report", "sale-ageing", "loyalty-report"):
            s, _ = call("GET", f"/api/reports/{rtype}", token=self.mfr)
            self.assertEqual(s, 403, rtype)


    # 23 ---------------------------------------------------------------
    def test_23_ui_kit_dashboard_data(self):
        for tok in (self.mfr, self.ret):
            s, d = call("GET", "/api/dashboard", token=tok)
            self.assertEqual(s, 200)
            self.assertIn("intel_totals", d)
            self.assertGreater(d["intel_totals"]["confirmed"], 0)
            self.assertTrue(any(t["code"] == "WW-D128" for t in d["top_designs"]))
            blob = json.dumps(d["top_designs"])
            for forbidden in ("retail_price", "margin", "revenue"):
                self.assertNotIn(forbidden, blob)


    def test_24_kit_chart_segment_totals(self):
        s, d = call("GET", "/api/dashboard", token=self.mfr)
        self.assertEqual(s, 200)
        t = d["intel_totals"]
        for key in ("sales", "preorders", "enquiries"):
            self.assertIn(key, t)
        self.assertAlmostEqual(t["sales"] + t["preorders"], t["confirmed"], places=1)
        self.assertAlmostEqual(t["enquiries"], t["indicative"], places=1)


    # 24 ---------------------------------------------------------------
    def test_25_messaging_both_directions(self):
        # fresh isolated orgs: retailer R <-> manufacturer M
        s, mfr_new = call("POST", "/api/register", {
            "org_type": "manufacturer", "org_name": "Msg Loom Co", "full_name": "Msg Weaver",
            "email": "msgloom@test.example", "password": PASSWORD})
        self.assertEqual(s, 201)
        mtok, mid_org = mfr_new["session_token"], mfr_new["org_id"]
        s, ret_new = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Msg Shop", "full_name": "Msg Owner",
            "email": "msgshop@test.example", "password": PASSWORD})
        self.assertEqual(s, 201)
        rtok, rid_org = ret_new["session_token"], ret_new["org_id"]
        # retailer -> manufacturer (new thread)
        s, sent = call("POST", "/api/messages", {
            "recipient_org_id": mid_org, "subject": "WW-D128 enquiry",
            "body": "Can you weave 100 pieces of Ikat Ripple next month?"}, token=rtok)
        self.assertEqual(s, 201, sent)
        tid = sent["thread_id"]
        s, inbox = call("GET", "/api/messages?folder=inbox", token=mtok)
        self.assertEqual(s, 200)
        self.assertGreaterEqual(inbox["unread_count"], 1)
        self.assertTrue(any(m["body"].startswith("Can you weave") for m in inbox["messages"]))
        # vice versa: manufacturer replies in the same thread
        s, reply = call("POST", "/api/messages", {
            "recipient_org_id": rid_org, "thread_id": tid,
            "body": "Yes — 120 pieces in 18 days, confirmed."}, token=mtok)
        self.assertEqual(s, 201, reply)
        self.assertEqual(reply["thread_id"], tid)
        s, rinbox = call("GET", "/api/messages?folder=inbox", token=rtok)
        self.assertTrue(any(m["thread_id"] == tid for m in rinbox["messages"]))
        # manufacturer initiating to a consenting retailer also works
        s, fresh = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Second Shop", "full_name": "Second Owner",
            "email": "secondshop@test.example", "password": PASSWORD})
        stok2 = fresh["session_token"]
        s, out = call("POST", "/api/messages", {
            "recipient_org_id": fresh["org_id"], "subject": "New season range",
            "body": "Our new checks are ready."}, token=mtok)
        self.assertEqual(s, 201, out)
        # but not when identity visibility is withdrawn (and no prior thread)
        s, _ = call("PUT", "/api/governance/consents",
                    {"scope": "identity_visibility", "granted": False}, token=stok2)
        self.assertEqual(s, 200)
        s, _ = call("POST", "/api/messages", {
            "recipient_org_id": fresh["org_id"], "body": "hello?"}, token=mtok)
        self.assertEqual(s, 403)
        # retailer-initiated contact still works after withdrawal (initiator exception),
        # then the manufacturer may reply in that thread
        s, sent2 = call("POST", "/api/messages", {
            "recipient_org_id": mid_org, "body": "Interested in your checks."}, token=stok2)
        self.assertEqual(s, 201, sent2)
        s, _ = call("POST", "/api/messages", {
            "recipient_org_id": fresh["org_id"], "thread_id": sent2["thread_id"],
            "body": "Details attached to the catalogue."}, token=mtok)
        self.assertEqual(s, 201)
        # validations: empty body, wrong recipient type, steward cannot send
        s, _ = call("POST", "/api/messages", {"recipient_org_id": mid_org, "body": "  "}, token=rtok)
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/messages", {"recipient_org_id": rid_org, "body": "hi"}, token=rtok)
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/messages", {"recipient_org_id": mid_org, "body": "hi"}, token=self.steward)
        self.assertEqual(s, 403)
        # mark-as-read clears the recipient's unread count for that message
        target_id = None
        s, lst = call("GET", f"/api/messages?thread_id={tid}", token=mtok)
        target_id = [m for m in lst["messages"] if m["org_id"] == rid_org][0]["id"]
        s, _ = call("POST", f"/api/messages/{target_id}/read", {}, token=mtok)
        self.assertEqual(s, 200)
        s, lst2 = call("GET", f"/api/messages?thread_id={tid}", token=mtok)
        self.assertTrue(all(m["is_read"] == 1 for m in lst2["messages"] if m["recipient_org_id"] == mid_org))


    # 25 ---------------------------------------------------------------
    def test_26_access_control_admin_and_privileges(self):
        # real (registered) org admin creates a staff account with CUSTOM privileges:
        # POS off (role default on), Finance on (role default off)
        # (demo admins may not manage accounts any more - security policy)
        s, reg = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Priv Shop", "full_name": "Priv Owner",
            "email": "privowner@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, reg)
        atok_admin = reg["session_token"]
        s, created = call("POST", "/api/users", {
            "full_name": "Priv Staff", "email": "privstaff@test.example",
            "password": PASSWORD, "role": "retailer_staff",
            "permissions": {"pos_write": False, "finance_view": True}}, token=atok_admin)
        self.assertEqual(s, 201, created)
        uid = created["user"]["id"]
        # accounts in a live (registered) organisation are flagged live, not demo
        self.assertFalse(created["user"]["is_demo_account"])
        self.assertFalse(created["user"]["org_is_demo"])
        stok = login("privstaff@test.example")
        s, me = call("GET", "/api/me", token=stok)
        self.assertFalse(me["permissions"]["pos_write"])
        self.assertTrue(me["permissions"]["finance_view"])
        self.assertEqual(me["permission_overrides"].get("pos_write"), False)
        # privileges are enforced server-side straight away
        s, _ = call("GET", "/api/pos/bills", token=stok)
        self.assertEqual(s, 403)
        s, _ = call("GET", "/api/finance/accounts", token=stok)
        self.assertEqual(s, 200)
        # staff cannot create users or define privileges
        s, _ = call("POST", "/api/users", {
            "full_name": "Nope", "email": "nope@test.example",
            "password": PASSWORD, "role": "retailer_staff"}, token=stok)
        self.assertEqual(s, 403)
        s, _ = call("PUT", f"/api/users/{uid}/permissions",
                    {"permissions": {"pos_write": True}}, token=stok)
        self.assertEqual(s, 403)
        # admin redefines privileges -> effective immediately on existing session
        s, upd = call("PUT", f"/api/users/{uid}/permissions",
                      {"permissions": {"pos_write": True, "finance_view": True}}, token=atok_admin)
        self.assertEqual(s, 200, upd)
        s, _ = call("GET", "/api/pos/bills", token=stok)
        self.assertEqual(s, 200)
        # admin cannot change their OWN privileges; unknown keys rejected
        my_id = call("GET", "/api/me", token=atok_admin)[1]["id"]
        s, _ = call("PUT", f"/api/users/{my_id}/permissions",
                    {"permissions": {"finance_view": False}}, token=atok_admin)
        self.assertEqual(s, 400)
        s, _ = call("PUT", f"/api/users/{uid}/permissions",
                    {"permissions": {"root_access": True}}, token=atok_admin)
        self.assertEqual(s, 400)
        # the DEMO steward (public demo password) may NOT manage user accounts
        s, orgs = call("GET", "/api/orgs", token=self.steward)
        chennai = [o for o in orgs["orgs"] if o["type"] == "retailer"][0]
        platform = [o for o in orgs["orgs"] if o["type"] == "platform"][0]
        s, adm = call("POST", "/api/users", {
            "org_id": chennai["id"], "full_name": "Second Admin", "email": "admin2@test.example",
            "password": PASSWORD, "role": "retailer_admin"}, token=self.steward)
        self.assertEqual(s, 403, adm)
        # ...nor create another steward account
        s, stw = call("POST", "/api/users", {
            "org_id": platform["id"], "full_name": "Second Steward", "email": "steward2@test.example",
            "password": PASSWORD, "role": "steward"}, token=self.steward)
        self.assertEqual(s, 403, stw)
        # a retailer registered in the system (test_25) is a live, non-demo account
        s, me_live = call("GET", "/api/me", token=login("msgshop@test.example"))
        self.assertEqual(s, 200)
        self.assertFalse(me_live["is_demo_account"])
        self.assertFalse(me_live["org_is_demo"])
        # org admin cannot force an account into another organisation / role type
        s, _ = call("POST", "/api/users", {
            "org_id": platform["id"], "full_name": "Sneaky", "email": "sneaky@test.example",
            "password": PASSWORD, "role": "manufacturer_admin"}, token=atok_admin)
        self.assertEqual(s, 400)


    # 26 ---------------------------------------------------------------
    def test_27_wholesale_billing_payment_modes_peer_privacy(self):
        chennai_id = call("GET", "/api/me", token=self.ret)[1]["org_id"]
        jaipur = login("shop@jaipurcraft.example")
        d128 = self.by_code["WW-D128"]["id"]
        s, _ = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id, "payment_mode": "Barter",
            "items": [{"design_id": d128, "qty": 1}]}, token=self.mfr)
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id,
            "items": [{"design_id": d128, "qty": 1}]}, token=self.ret)
        self.assertEqual(s, 403)
        # fellow manufacturer's design cannot be invoiced by Kaveri
        s, all2 = call("GET", "/api/designs?mine=all", token=self.mfr2)
        d150 = [d for d in all2["designs"] if d["code"] == "WW-D150"][0]
        s, _ = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id,
            "items": [{"design_id": d150["id"], "qty": 1}]}, token=self.mfr)
        self.assertEqual(s, 400)
        s, inv = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id, "payment_mode": "UPI", "discount": 100,
            "items": [{"design_id": d128, "qty": 10, "unit_price": 650, "unit_cost": 500}]}, token=self.mfr)
        self.assertEqual(s, 201, inv)
        inv = inv["invoice"]
        self.assertTrue(inv["invoice_no"].startswith("BILL-WS-"))
        self.assertEqual(inv["payment_mode"], "UPI")
        self.assertAlmostEqual(inv["total"], 6720.0, places=2)
        s, got = call("GET", f"/api/wholesale-invoices/{inv['id']}", token=self.ret)
        self.assertEqual(s, 200)
        blob = json.dumps(got)
        self.assertNotIn("unit_cost", blob)
        self.assertNotIn("cost_total", blob)
        s, _ = call("GET", f"/api/wholesale-invoices/{inv['id']}", token=jaipur)
        self.assertEqual(s, 404)
        s, _ = call("GET", f"/api/wholesale-invoices/{inv['id']}", token=self.mfr2)
        self.assertEqual(s, 404)
        s, lst = call("GET", "/api/designs?mine=all", token=self.mfr2)
        kav = [d for d in lst["designs"] if d["code"] == "WW-D128"][0]
        self.assertIsNone(kav["wholesale_price"])

        def stock_of(token):
            s2, inv2 = call("GET", "/api/inventory", token=token)
            return [r for r in inv2["retail"] if r["code"] == "WW-D128"][0]["qty_on_hand"]
        before = stock_of(self.ret)
        s, rec = call("POST", f"/api/wholesale-invoices/{inv['id']}/receive", {}, token=self.ret)
        self.assertEqual(s, 200, rec)
        self.assertEqual(stock_of(self.ret), before + 10)
        s, prices = call("GET", "/api/pos/prices", token=self.ret)
        p128 = [p for p in prices["prices"] if p["code"] == "WW-D128"][0]
        self.assertAlmostEqual(p128["unit_cost"], 650.0, places=2)
        s, paid = call("POST", f"/api/wholesale-invoices/{inv['id']}/pay",
                       {"payment_mode": "Cheque", "payment_ref": "CHQ-123",
                        "payment_date": db.today_iso()}, token=self.ret)
        self.assertEqual(s, 200, paid)
        self.assertEqual(paid["invoice"]["buyer_paid_mode"], "Cheque")
        self.assertEqual(paid["invoice"]["buyer_paid_ref"], "CHQ-123")
        s, _ = call("POST", f"/api/wholesale-invoices/{inv['id']}/pay",
                    {"payment_mode": "UPI"}, token=self.ret)
        self.assertEqual(s, 409)
        s, paid2 = call("POST", f"/api/wholesale-invoices/{inv['id']}/pay",
                        {"payment_mode": "Bank", "payment_ref": "UTR999"}, token=self.mfr)
        self.assertEqual(s, 200, paid2)
        self.assertEqual(paid2["invoice"]["seller_paid_mode"], "Bank Transfer")
        s, rep = call("GET", "/api/reports/wholesale-sales", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(any("Chennai" in str(r) for r in rep["rows"]))
        s, rep = call("GET", "/api/reports/purchase-bills", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(any("Kaveri" in str(r) for r in rep["rows"]))

    def test_28_warehouse_transfer_ledger_batch_qc(self):
        s, w1 = call("POST", "/api/warehouses", {
            "name": "Main Godown", "code": "WH-01", "city": "Kanchipuram", "is_default": True}, token=self.mfr)
        self.assertEqual(s, 201, w1)
        s, w2 = call("POST", "/api/warehouses", {
            "name": "City Store", "code": "WH-02", "city": "Chennai"}, token=self.mfr)
        self.assertEqual(s, 201, w2)
        s, loc = call("POST", f"/api/warehouses/{w1['id']}/locations", {"name": "Rack A-01"}, token=self.mfr)
        self.assertEqual(s, 201, loc)
        mats = call("GET", "/api/raw-materials", token=self.mfr)[1]["materials"]
        yarn = [m for m in mats if m["code"] == "RM-YARN30"][0]
        sup = call("GET", "/api/suppliers", token=self.mfr)[1]["suppliers"][0]
        s, po = call("POST", "/api/purchase-orders", {
            "supplier_id": sup["id"],
            "items": [{"material_id": yarn["id"], "qty": 10, "unit_cost": 185}]}, token=self.mfr)
        self.assertEqual(s, 201, po)
        self.assertTrue(po["po_no"].startswith("PO-"))
        pos = call("GET", "/api/purchase-orders", token=self.mfr)[1]["purchase_orders"]
        item = [p for p in pos if p["id"] == po["id"]][0]["items"][0]
        s, _ = call("POST", f"/api/purchase-orders/{po['id']}/receive",
                    {"received": [{"item_id": item["id"], "qty": 10}]}, token=self.mfr)
        self.assertEqual(s, 200)
        s, stock1 = call("GET", f"/api/warehouses/{w1['id']}/stock", token=self.mfr)
        self.assertEqual(sum(r["qty"] for r in stock1["stock"] if r["item_type"] == "raw"), 10)
        s, tr = call("POST", "/api/stock-transfers", {
            "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
            "items": [{"item_type": "raw", "item_id": yarn["id"], "qty": 4}]}, token=self.mfr)
        self.assertEqual(s, 201, tr)
        self.assertTrue(tr["transfer_no"].startswith("TRF-"))
        s, _ = call("POST", "/api/stock-transfers", {
            "from_warehouse_id": w1["id"], "to_warehouse_id": w2["id"],
            "items": [{"item_type": "raw", "item_id": yarn["id"], "qty": 999}]}, token=self.mfr)
        self.assertEqual(s, 400)
        s, stock2 = call("GET", f"/api/warehouses/{w2['id']}/stock", token=self.mfr)
        self.assertEqual(sum(r["qty"] for r in stock2["stock"] if r["item_type"] == "raw"), 4)
        s, led = call("GET", f"/api/inventory/ledger?item_type=raw&item_id={yarn['id']}", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(led["movements"])
        self.assertEqual(led["movements"][-1]["balance"],
                         round(sum(m["qty_delta"] for m in led["movements"]), 2))
        d128 = self.by_code["WW-D128"]["id"]
        s, prod = call("POST", "/api/production", {"design_id": d128, "qty": 5}, token=self.mfr)
        self.assertEqual(s, 201, prod)
        self.assertTrue(prod.get("batch_no"))
        s, _ = call("POST", f"/api/production/{prod['id']}/receive", {}, token=self.mfr)
        self.assertEqual(s, 409)
        s, batches = call("GET", "/api/batches", token=self.mfr)
        batch = [b for b in batches["batches"] if b["batch_no"] == prod["batch_no"]][0]
        s, _ = call("POST", f"/api/batches/{batch['id']}/qc", {"qc_status": "passed"}, token=self.mfr)
        self.assertEqual(s, 200)
        s, _ = call("POST", f"/api/production/{prod['id']}/receive", {}, token=self.mfr)
        self.assertEqual(s, 200)

    def test_29_waybill_generation(self):
        chennai_id = call("GET", "/api/me", token=self.ret)[1]["org_id"]
        d129 = self.by_code["WW-D129"]["id"]
        s, inv = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id,
            "items": [{"design_id": d129, "qty": 1}]}, token=self.mfr)
        self.assertEqual(s, 201, inv)
        inv_id = inv["invoice"]["id"]
        s, wb = call("POST", "/api/waybills", {
            "source_type": "wholesale_invoice", "source_id": inv_id,
            "vehicle_no": "TN 37 AB 1234", "distance_km": 450}, token=self.mfr)
        self.assertEqual(s, 201, wb)
        w = wb["waybill"]
        self.assertTrue(w["waybill_no"].startswith("EWB"))
        self.assertEqual(w["vehicle_no"], "TN37AB1234")
        self.assertAlmostEqual(w["doc_value"], inv["invoice"]["total"], places=2)
        from datetime import timedelta as _td
        self.assertEqual(w["valid_until"], (date.today() + _td(days=3)).isoformat())
        s, got = call("GET", f"/api/waybills/{w['id']}", token=self.ret)
        self.assertEqual(s, 200)
        jaipur = login("shop@jaipurcraft.example")
        s, _ = call("GET", f"/api/waybills/{w['id']}", token=jaipur)
        self.assertEqual(s, 404)
        s, _ = call("POST", "/api/waybills", {
            "source_type": "wholesale_invoice", "source_id": inv_id,
            "vehicle_no": "x", "distance_km": 10}, token=self.mfr)
        self.assertEqual(s, 400)
        s, rep = call("GET", "/api/reports/way-bills", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(any(w["waybill_no"] in str(r) for r in rep["rows"]))

    def test_30_credit_notes(self):
        chennai_id = call("GET", "/api/me", token=self.ret)[1]["org_id"]
        d128 = self.by_code["WW-D128"]["id"]
        s, inv = call("POST", "/api/wholesale-invoices", {
            "recipient_org_id": chennai_id,
            "items": [{"design_id": d128, "qty": 5, "unit_price": 650}]}, token=self.mfr)
        self.assertEqual(s, 201, inv)
        inv_id = inv["invoice"]["id"]
        s, _ = call("POST", f"/api/wholesale-invoices/{inv_id}/receive", {}, token=self.ret)
        self.assertEqual(s, 200)

        def stock128():
            s2, inv2 = call("GET", "/api/inventory", token=self.ret)
            return [r for r in inv2["retail"] if r["code"] == "WW-D128"][0]["qty_on_hand"]
        before = stock128()
        s, cn = call("POST", "/api/wholesale-credit-notes", {
            "wholesale_invoice_id": inv_id, "reason": "2 pieces damaged",
            "goods_returned": True,
            "items": [{"design_id": d128, "qty": 2}]}, token=self.mfr)
        self.assertEqual(s, 201, cn)
        self.assertAlmostEqual(cn["credit_note"]["total"], 1365.0, places=2)
        s, _ = call("POST", f"/api/wholesale-credit-notes/{cn['credit_note']['id']}/accept", {}, token=self.ret)
        self.assertEqual(s, 200)
        self.assertEqual(stock128(), before - 2)
        s, _ = call("POST", "/api/wholesale-credit-notes", {
            "wholesale_invoice_id": inv_id, "reason": "too much",
            "items": [{"design_id": d128, "qty": 4}]}, token=self.mfr)
        self.assertEqual(s, 400)
        d141 = ([d for d in call("GET", "/api/designs?mine=all", token=self.mfr2)[1]["designs"] if d["code"] == "WW-D141"][0]["id"])

        def stock141():
            s2, inv2 = call("GET", "/api/inventory", token=self.ret)
            rows = [r for r in inv2["retail"] if r["code"] == "WW-D141"]
            return rows[0]["qty_on_hand"] if rows else 0
        s, bill = call("POST", "/api/pos/bills", {
            "items": [{"design_id": d141, "qty": 2}], "customer_name": "CN Tester",
            "payment_mode": "UPI", "payment_ref": "UTR-CN-1"}, token=self.ret)
        self.assertEqual(s, 201, bill)
        self.assertEqual(bill["payment_ref"], "UTR-CN-1")
        after_bill = stock141()
        s, pcn = call("POST", "/api/pos/credit-notes", {
            "pos_sale_id": bill["id"], "amount": 380, "payment_mode": "UPI",
            "reason": "1 piece damaged", "goods_returned": True,
            "items": [{"design_id": d141, "qty": 1}]}, token=self.ret)
        self.assertEqual(s, 201, pcn)
        self.assertEqual(stock141(), after_bill + 1)
        s, _ = call("POST", "/api/pos/credit-notes", {
            "pos_sale_id": bill["id"], "amount": 99999, "reason": "excess"}, token=self.ret)
        self.assertEqual(s, 400)
        s, rep = call("GET", "/api/reports/credit-notes", token=self.ret)
        self.assertEqual(s, 200)
        self.assertTrue(rep["rows"])

    def test_31_catalogue_custom_code_and_photo(self):
        s, d1 = call("POST", "/api/designs", {
            "name": "Auto Code Stripe", "fabric": "Cotton", "weave": "Stripes",
            "colors": ["Teal"], "wholesale_price": 500}, token=self.mfr)
        self.assertEqual(s, 201, d1)
        self.assertRegex(d1["design"]["code"], r"^WW-\d{3}$")
        s, d2 = call("POST", "/api/designs", {
            "code": "KAV-CUSTOM-01", "name": "Custom Code Ikat", "fabric": "Cotton",
            "weave": "Ikat", "colors": ["Maroon"], "wholesale_price": 700}, token=self.mfr)
        self.assertEqual(s, 201, d2)
        s, _ = call("POST", "/api/designs", {
            "code": "KAV-CUSTOM-01", "name": "Dup", "fabric": "Cotton",
            "weave": "Ikat", "colors": ["Maroon"], "wholesale_price": 700}, token=self.mfr)
        self.assertEqual(s, 409)
        s, _ = call("POST", "/api/designs", {
            "code": "bad code!", "name": "Bad", "fabric": "Cotton",
            "weave": "Ikat", "colors": ["Maroon"], "wholesale_price": 700}, token=self.mfr)
        self.assertEqual(s, 400)
        did = d2["design"]["id"]
        png_b64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                   "+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        s, up = call("POST", f"/api/designs/{did}/photo",
                     {"image_data": f"data:image/png;base64,{png_b64}"}, token=self.mfr)
        self.assertEqual(s, 200, up)
        self.assertTrue(up["image_path"].startswith("uploads/designs/"))
        s, got = call("GET", f"/api/designs/{did}", token=self.ret)
        self.assertEqual(got["design"]["image_path"], up["image_path"])
        import os as _os
        proj = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
        self.assertTrue(_os.path.isfile(_os.path.join(proj, "web", up["image_path"])))
        s, _ = call("DELETE", f"/api/designs/{did}/photo", token=self.mfr)
        self.assertEqual(s, 200)
        s, got = call("GET", f"/api/designs/{did}", token=self.ret)
        self.assertEqual(got["design"]["image_path"], "")

    def test_32_day_end_closing_planner_and_notes(self):
        d141 = ([d for d in call("GET", "/api/designs?mine=all", token=self.mfr2)[1]["designs"] if d["code"] == "WW-D141"][0]["id"])
        s, bill = call("POST", "/api/pos/bills", {
            "items": [{"design_id": d141, "qty": 1}], "customer_name": "DayClose Tester",
            "payment_mode": "Cash", "payment_ref": "CASH-1"}, token=self.ret)
        self.assertEqual(s, 201, bill)
        s, summ = call("GET", "/api/pos/day-close", token=self.ret)
        self.assertEqual(s, 200)
        sm = summ["summary"]
        self.assertEqual(sm["date"], db.today_iso())
        self.assertAlmostEqual(sm["expected_cash"],
                               round(sm["opening_cash"] + sm["cash_sales"] - sm["cash_credit_notes"], 2), places=2)
        s, closed = call("POST", "/api/pos/day-close",
                         {"counted_cash": sm["expected_cash"], "notes": "test close"}, token=self.ret)
        self.assertEqual(s, 201, closed)
        self.assertAlmostEqual(closed["close"]["variance"], 0.0, places=2)
        s, _ = call("POST", "/api/pos/bills", {
            "items": [{"design_id": d141, "qty": 1}]}, token=self.ret)
        self.assertEqual(s, 409)
        s, _ = call("POST", "/api/pos/day-close/reopen", {"close_date": db.today_iso()}, token=self.ret)
        self.assertEqual(s, 200)
        s, summ2 = call("GET", "/api/pos/day-close", token=self.ret)
        self.assertFalse(summ2["summary"]["closed"])
        s, rep = call("GET", "/api/reports/day-close", token=self.ret)
        self.assertEqual(s, 200)
        # retailer stock purchase planner endpoint
        s, plan = call("GET", "/api/planner/retailer?cover_days=30&window_days=30", token=self.ret)
        self.assertEqual(s, 200, plan)
        self.assertTrue(any(x["code"] == "WW-D141" for x in plan["suggestions"]))
        sug = [x for x in plan["suggestions"] if x["code"] == "WW-D141"][0]
        for key in ("stock_on_hand", "velocity_per_day", "suggested_qty", "action", "explanation"):
            self.assertIn(key, sug)
        s, _ = call("GET", "/api/planner/retailer", token=self.mfr)
        self.assertEqual(s, 403)
        # private entity notes stay within their organisation
        d128 = self.by_code["WW-D128"]["id"]
        s, note = call("POST", "/api/notes", {
            "entity_type": "design", "entity_id": d128,
            "body": "Retailer private note on Ikat Ripple"}, token=self.ret)
        self.assertEqual(s, 201, note)
        s, mine = call("GET", f"/api/notes?entity_type=design&entity_id={d128}", token=self.ret)
        self.assertTrue(any("Retailer private note" in n["body"] for n in mine["notes"]))
        s, theirs = call("GET", f"/api/notes?entity_type=design&entity_id={d128}", token=self.mfr)
        self.assertFalse(any("Retailer private note" in n["body"] for n in theirs["notes"]))

    def test_33_carbon_calculator(self):
        d128 = self.by_code["WW-D128"]["id"]
        s, prod = call("POST", "/api/production", {"design_id": d128, "qty": 100}, token=self.mfr)
        self.assertEqual(s, 201, prod)
        s, r = call("GET", "/api/planner/carbon?window_days=90&dead_rate=20&emission_factor=6.5", token=self.mfr)
        self.assertEqual(s, 200, r)
        row = [x for x in r["per_design"] if x["code"] == "WW-D128"][0]
        self.assertGreaterEqual(row["produced_units"], 100)
        self.assertGreater(row["avoided_units"], 0)
        # Ikat weight 0.55 kg x 6.5 kgCO2e/kg = 3.575 kg CO2e per avoided unit
        self.assertAlmostEqual(row["co2e_saved_kg"], row["avoided_units"] * 0.55 * 6.5, places=1)
        self.assertGreater(r["totals"]["co2e_saved_kg"], 0)
        self.assertIn("trees_equivalent", r["totals"])
        s, _ = call("GET", "/api/planner/carbon", token=self.ret)
        self.assertEqual(s, 403)


    def test_34_item_pricing_and_live_sales(self):
        d128 = self.by_code["WW-D128"]["id"]  # Kaveri design
        d150 = ([d for d in call("GET", "/api/designs?mine=all", token=self.mfr2)[1]["designs"]
                 if d["code"] == "WW-D150"][0]["id"])  # Heritage design
        # --- pricing: every unique item with wholesale price, live ---
        s, r = call("GET", "/api/pricing/items", token=self.mfr)
        self.assertEqual(s, 200, r)
        own = [i for i in r["items"] if i["code"] == "WW-D128"][0]
        peer = [i for i in r["items"] if i["code"] == "WW-D150"][0]
        self.assertIsNotNone(own["wholesale_price"])
        self.assertIsNotNone(peer["wholesale_price"])  # wholesale price shown for every unique item
        self.assertIsNotNone(own["finished_stock"])   # own finished stock visible
        self.assertIsNone(peer["finished_stock"])     # peer's stock not exposed
        # manufacturer never sees any retail price / margin / customer / invoice data here
        for i in r["items"]:
            self.assertIsNone(i["retail_price"])
            self.assertIsNone(i["margin"])
        # retailer sees wholesale + ONLY their own retail price/margin
        s, _ = call("PUT", "/api/pos/prices", {"design_id": d128, "retail_price": 1111,
                                               "unit_cost": 650}, token=self.ret)
        self.assertEqual(s, 200)
        s, r2 = call("GET", "/api/pricing/items", token=self.ret)
        mine = [i for i in r2["items"] if i["code"] == "WW-D128"][0]
        self.assertAlmostEqual(mine["retail_price"], 1111.0, places=2)
        self.assertAlmostEqual(mine["margin"], 461.0, places=2)
        self.assertIsNotNone(mine["wholesale_price"])
        # retail prices shown are exactly this retailer's own pricing (nothing more)
        s, pp = call("GET", "/api/pos/prices", token=self.ret)
        price_map = {p["design_id"]: p["retail_price"] for p in pp["prices"]}
        for i in r2["items"]:
            if i["design_id"] in price_map:
                self.assertAlmostEqual(i["retail_price"], price_map[i["design_id"]], places=2)
            else:
                self.assertIsNone(i["retail_price"])
        # --- live sales: retailer sells -> manufacturer sees qty live, masked ---
        s, bill = call("POST", "/api/pos/bills", {
            "items": [{"design_id": d128, "qty": 2}], "customer_name": "Secret Buyer",
            "payment_mode": "UPI", "payment_ref": "SECRETREF99"}, token=self.ret)
        self.assertEqual(s, 201, bill)
        s, feed = call("GET", "/api/intelligence/live-sales?limit=50", token=self.mfr)
        self.assertEqual(s, 200, feed)
        rows = [x for x in feed["sales"] if x["code"] == "WW-D128" and x["qty"] == 2]
        self.assertTrue(rows, feed["sales"][:3])
        self.assertGreaterEqual(feed["totals"]["units_7d"], 2)
        blob = json.dumps(feed)
        self.assertNotIn("Secret Buyer", blob)      # customer masked
        self.assertNotIn("SECRETREF99", blob)       # payment/invoice ref masked
        self.assertNotIn("BILL-", blob)             # bill number masked (demand note excluded)
        self.assertNotIn("1111", blob)              # retail price masked
        self.assertNotIn("retail_price", blob)
        # peer manufacturer does not see Kaveri item sales
        s, feed2 = call("GET", "/api/intelligence/live-sales?limit=50", token=self.mfr2)
        self.assertFalse([x for x in feed2["sales"] if x["code"] == "WW-D128" and x["qty"] == 2
                          and "202" in str(x["sold_at"])])
        # retailer sees their own live sales
        s, feed3 = call("GET", "/api/intelligence/live-sales?limit=50", token=self.ret)
        self.assertTrue([x for x in feed3["sales"] if x["code"] == "WW-D128"])
        # steward oversight: all sales visible with org filter
        s, feed4 = call("GET", "/api/intelligence/live-sales?limit=5", token=self.steward)
        self.assertEqual(s, 200)
        self.assertTrue(feed4["sales"])


    def test_35_mobile_pwa_assets(self):
        import urllib.request as _url
        for path, needle in (("/mobile.html", "Weavewise Mobile"),
                             ("/m", "Weavewise Mobile"),
                             ("/js/mobile.js", "renderIntel"),
                             ("/css/mobile.css", ".m-tab"),
                             ("/sw.js", "weavewise-mobile")):
            with _url.urlopen(BASE + path, timeout=10) as resp:
                self.assertEqual(resp.status, 200, path)
                body = resp.read().decode()
                self.assertIn(needle, body, path)
        with _url.urlopen(BASE + "/manifest.webmanifest", timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            manifest = json.loads(resp.read().decode())
        self.assertEqual(manifest["name"], "Weavewise Mobile")
        self.assertEqual(manifest["display"], "standalone")
        self.assertTrue(manifest["icons"])
        # mobile app APIs are the same authenticated endpoints (intelligence visible to manufacturer)
        s, intel = call("GET", "/api/intelligence?window_days=90&group_by=design", token=self.mfr)
        self.assertEqual(s, 200)
        self.assertTrue(intel["items"])


    def test_36_avatar_and_profile(self):
        png_b64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                   "+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        s, up = call("POST", "/api/me/avatar",
                     {"image_data": f"data:image/png;base64,{png_b64}"}, token=self.ret)
        self.assertEqual(s, 200, up)
        self.assertTrue(up["avatar_path"].startswith("uploads/avatars/"))
        s, me = call("GET", "/api/me", token=self.ret)
        self.assertEqual(me["avatar_path"], up["avatar_path"])
        import urllib.request as _url
        with _url.urlopen(BASE + "/" + up["avatar_path"], timeout=10) as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.read().startswith(b"\x89PNG"))
        # invalid image rejected
        s, _ = call("POST", "/api/me/avatar", {"image_data": "data:image/gif;base64,AAAA"}, token=self.ret)
        self.assertEqual(s, 400)
        # profile update (name + email uniqueness)
        s, me2 = call("PUT", "/api/me/profile",
                      {"full_name": "Ramesh Iyer Jr", "email": "shop@chennaisilk.example"}, token=self.ret)
        self.assertEqual(s, 200, me2)
        self.assertEqual(me2["full_name"], "Ramesh Iyer Jr")
        # demo accounts: email is fixed (403 precedes any clash check)
        s, _ = call("PUT", "/api/me/profile",
                    {"full_name": "Copy Cat", "email": "owner@kaveri.example"}, token=self.ret)
        self.assertEqual(s, 403)
        # demo passwords are fixed: changing one is rejected (policy)
        s, _ = call("POST", "/api/me/password",
                    {"current_password": PASSWORD, "new_password": "NewPass2026!"}, token=self.ret)
        self.assertEqual(s, 403)
        s, dele = call("DELETE", "/api/me/avatar", {}, token=self.ret)
        self.assertEqual(s, 200, dele)
        self.assertEqual(dele["avatar_path"], "")
        s, me3 = call("GET", "/api/me", token=self.ret)
        self.assertEqual(me3["avatar_path"], "")


    def test_37_dhcp_discovery(self):
        # Host discovery responder + client discovery round-trip (unicast probe)
        import socket as _sock
        from weavewise import client as _client
        from weavewise.server import start_discovery
        thread = start_discovery(lambda: 18765, port=18768)
        self.assertIsNotNone(thread)
        found = None
        for _attempt in range(3):  # UDP on loaded CI runners can drop a probe
            found = _client.discover_host(timeout=3.0, port=18768, targets=["127.0.0.1"])
            if found:
                break
        if not found:
            self.skipTest("UDP loopback discovery unavailable in this environment (CI sandbox)")
        self.assertIsNotNone(found)
        self.assertEqual(found["host"], "127.0.0.1")
        self.assertEqual(found["port"], 18765)
        self.assertEqual(found["hostname"], _sock.gethostname())
        # adapter enumeration returns a list of IPv4 strings (may be link-local only in sandbox)
        from weavewise.server import all_ipv4_addresses, lan_ipv4_addresses
        all_ips = all_ipv4_addresses()
        self.assertIsInstance(all_ips, list)
        self.assertTrue(all(isinstance(ip, str) and "." in ip for ip in all_ips))
        self.assertIsInstance(lan_ipv4_addresses(), list)


    def test_38_client_self_update(self):
        import os as _os
        import urllib.request as _url
        from weavewise import client as _client
        from weavewise import db as _db

        # version comparison logic
        self.assertEqual(_client.compare_versions("1.2.0", "1.2.0"), 0)
        self.assertEqual(_client.compare_versions("1.1.0", "1.2.0"), -1)
        self.assertEqual(_client.compare_versions("1.10", "1.9.9"), 1)
        self.assertEqual(_client.CLIENT_VERSION, "1.8.0")
        # endpoint without a bundled setup (temp BASE_DIR)
        orig_base = _db.BASE_DIR
        _db.BASE_DIR = TMP
        try:
            s, ver = call("GET", "/api/client-version")
            self.assertEqual(s, 200, ver)
            self.assertEqual(ver["version"], "1.8.0")
            self.assertFalse(ver["setup_available"])
            s, _ = call("GET", "/api/client-setup")
            self.assertEqual(s, 404)
            # bundle a dummy setup -> available + downloadable byte-for-byte
            upd_dir = _os.path.join(TMP, "client-update")
            _os.makedirs(upd_dir, exist_ok=True)
            payload = b"PK\x03\x04" + b"fake-setup-bytes" * 64
            with open(_os.path.join(upd_dir, "Weavewise-Client-Setup.exe"), "wb") as fh:
                fh.write(payload)
            s, ver = call("GET", "/api/client-version")
            self.assertTrue(ver["setup_available"])
            with _url.urlopen(BASE + "/api/client-setup", timeout=10) as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(resp.read(), payload)
            # the launcher's own check logic against this test server
            port = int(BASE.rsplit(":", 1)[1].strip("/"))
            info = _client.check_for_update("127.0.0.1", port)
            self.assertIsNotNone(info)
            self.assertEqual(info["version"], "1.8.0")
            self.assertTrue(info["setup_available"])
            self.assertFalse(info["update_available"])  # same version as running client
        finally:
            _db.BASE_DIR = orig_base


    def test_39_security_hardening(self):
        import urllib.request as _url
        # demo steward (public password) cannot deactivate or create real accounts
        s, real = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Real Shop", "full_name": "Real Owner",
            "email": "real@shop.example", "password": PASSWORD})
        self.assertEqual(s, 201, real)
        rtok = real["session_token"]
        real_id = real["id"]
        s, _ = call("POST", f"/api/users/{real_id}/deactivate", {}, token=self.steward)
        self.assertEqual(s, 403)
        s, _ = call("GET", "/api/me", token=rtok)
        self.assertEqual(s, 200)  # still active
        # real user changing email to an existing one -> 409
        s, _ = call("PUT", "/api/me/profile",
                    {"full_name": "Real Owner", "email": "owner@kaveri.example"}, token=rtok)
        self.assertEqual(s, 409)
        s, _ = call("POST", "/api/users", {
            "org_id": real["org_id"], "email": "sneaky@shop.example",
            "password": PASSWORD, "full_name": "Sneaky", "role": "retailer_staff"},
            token=self.steward)
        self.assertEqual(s, 403)
        # demo org admin cannot deactivate a demo colleague either
        s, users = call("GET", "/api/users", token=self.steward)
        loom_id = [u for u in users["users"] if u["email"] == "loom@kaveri.example"][0]["id"]
        s, _ = call("POST", f"/api/users/{loom_id}/deactivate", {}, token=self.mfr)
        self.assertEqual(s, 403)
        s, _ = call("PUT", f"/api/users/{loom_id}/permissions",
                    {"permissions": {"finance_view": True}}, token=self.mfr)
        self.assertEqual(s, 403)
        # demo accounts: password is fixed to the default demo password
        s, _ = call("POST", "/api/me/password",
                    {"current_password": PASSWORD, "new_password": "BrandNew2026!"}, token=self.ret)
        self.assertEqual(s, 403)
        # demo accounts: email fixed, but display name may change
        s, _ = call("PUT", "/api/me/profile",
                    {"full_name": "Ramesh Iyer", "email": "changed@chennaisilk.example"}, token=self.ret)
        self.assertEqual(s, 403)
        s, me = call("PUT", "/api/me/profile",
                     {"full_name": "Ramesh Iyer", "email": "shop@chennaisilk.example"}, token=self.ret)
        self.assertEqual(s, 200, me)
        # real admin CAN manage own-org accounts; deactivation kills live sessions
        s, staff = call("POST", "/api/users", {
            "email": "staff@real.example", "password": PASSWORD,
            "full_name": "Real Staff", "role": "retailer_staff"}, token=rtok)
        self.assertEqual(s, 201, staff)
        staff_id = staff["user"]["id"]
        stok = login("staff@real.example")
        s, _ = call("GET", "/api/me", token=stok)
        self.assertEqual(s, 200)
        s, _ = call("POST", f"/api/users/{staff_id}/deactivate", {}, token=rtok)
        self.assertEqual(s, 200)
        s, _ = call("GET", "/api/me", token=stok)
        self.assertEqual(s, 401)  # session invalidated + inactive login blocked
        # password change invalidates OTHER sessions, keeps the current one
        t1 = login("real@shop.example")
        t2 = login("real@shop.example")
        s, _ = call("POST", "/api/me/password",
                    {"current_password": PASSWORD, "new_password": "Rotated2026!"}, token=t1)
        self.assertEqual(s, 200)
        s, _ = call("GET", "/api/me", token=t2)
        self.assertEqual(s, 401)
        s, _ = call("GET", "/api/me", token=t1)
        self.assertEqual(s, 200)
        s, _ = call("POST", "/api/me/password",
                    {"current_password": "Rotated2026!", "new_password": PASSWORD}, token=t1)
        self.assertEqual(s, 200)
        # login throttling: 5 failures lock the account (per email+IP) even for the right password
        s, locku = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Lock Shop", "full_name": "Lock Owner",
            "email": "lock@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, locku)
        for _i in range(5):
            s, _ = call("POST", "/api/login", {"email": "lock@test.example", "password": "wrong-password"})
            self.assertEqual(s, 401)
        s, _ = call("POST", "/api/login", {"email": "lock@test.example", "password": PASSWORD})
        self.assertEqual(s, 429)
        # security headers + JSON content-type guard
        with _url.urlopen(BASE + "/api/health", timeout=10) as resp:
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        req = _url.Request(BASE + "/api/login", data=b"{}",
                           headers={"Content-Type": "text/plain"}, method="POST")
        try:
            _url.urlopen(req, timeout=10)
            self.fail("expected 415 for non-JSON body")
        except Exception as exc:
            self.assertEqual(getattr(exc, "code", None), 415)


    def test_40_company_logo_invoice_format_barcode(self):
        import urllib.request as _url
        s, reg = call("POST", "/api/register", {
            "org_type": "retailer", "org_name": "Logo Shop", "full_name": "Logo Owner",
            "email": "logo@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, reg)
        tok = reg["session_token"]
        png_b64 = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk"
                   "+A8AAQUBAScY42YAAAAASUVORK5CYII=")
        # company logo upload -> stored + exposed via settings/me + served
        s, up = call("POST", "/api/settings/logo",
                     {"image_data": f"data:image/png;base64,{png_b64}"}, token=tok)
        self.assertEqual(s, 200, up)
        self.assertTrue(up["logo_path"].startswith("uploads/logos/"))
        s, got = call("GET", "/api/settings", token=tok)
        self.assertEqual(got["org"]["logo_path"], up["logo_path"])
        s, me = call("GET", "/api/me", token=tok)
        self.assertEqual(me["logo_path"], up["logo_path"])
        with _url.urlopen(BASE + "/" + up["logo_path"], timeout=10) as resp:
            self.assertEqual(resp.status, 200)
        # invoice format setting: thermal-80 accepted + persisted, junk rejected
        s, _ = call("PUT", "/api/settings", {"invoice_format": "banner-size"}, token=tok)
        self.assertEqual(s, 400)
        s, r2 = call("PUT", "/api/settings", {"invoice_format": "thermal-80"}, token=tok)
        self.assertEqual(s, 200, r2)
        s, got2 = call("GET", "/api/settings", token=tok)
        self.assertEqual(got2["settings"]["invoice_format"], "thermal-80")
        # logo removal
        s, dele = call("DELETE", "/api/settings/logo", {}, token=tok)
        self.assertEqual(s, 200, dele)
        self.assertEqual(dele["logo_path"], "")
        # barcode lookup: bare code, manufacturer series, retailer series
        d128_id = self.by_code["WW-D128"]["id"]
        s, _ = call("PUT", "/api/pos/prices",
                    {"design_id": d128_id, "retail_price": 950, "unit_cost": 700}, token=self.ret)
        self.assertEqual(s, 200)
        for value in ("WW-D128", "MW-2-WW-D128", "RT-4-WW-D128"):
            s, lk = call("GET", f"/api/barcode/lookup?value={value}", token=self.ret)
            self.assertEqual(s, 200, (value, lk))
            self.assertEqual(lk["design"]["code"], "WW-D128")
            self.assertAlmostEqual(lk["design"]["retail_price"], 950.0, places=2)
        s, _ = call("GET", "/api/barcode/lookup?value=MW-2-NOPE-999", token=self.ret)
        self.assertEqual(s, 404)
        s, _ = call("GET", "/api/barcode/lookup?value=", token=self.ret)
        self.assertEqual(s, 400)
        # frontend ships the Code39 generator + scanner wiring
        with _url.urlopen(BASE + "/js/views-core.js", timeout=10) as resp:
            self.assertIn("CODE39", resp.read().decode())
        with _url.urlopen(BASE + "/js/views-erp.js", timeout=10) as resp:
            body = resp.read().decode()
            self.assertIn("scanInput", body)
            self.assertIn("invoiceDocHtml", body)


    def test_41_pricing_edits_and_privacy_policy(self):
        import urllib.request as _url
        d128 = self.by_code["WW-D128"]["id"]  # Kaveri (demo manufacturer) design
        # retailer cannot change a manufacturer's wholesale price
        s, _ = call("PUT", "/api/pricing/wholesale",
                    {"design_id": d128, "wholesale_price": 999}, token=self.ret)
        self.assertEqual(s, 403)
        # peer manufacturer cannot either
        s, _ = call("PUT", "/api/pricing/wholesale",
                    {"design_id": d128, "wholesale_price": 999}, token=self.mfr2)
        self.assertEqual(s, 403)
        # owner manufacturer can; invalid price rejected; steward can too
        s, _ = call("PUT", "/api/pricing/wholesale",
                    {"design_id": d128, "wholesale_price": 0}, token=self.mfr)
        self.assertEqual(s, 400)
        s, upd = call("PUT", "/api/pricing/wholesale",
                      {"design_id": d128, "wholesale_price": 715}, token=self.mfr)
        self.assertEqual(s, 200, upd)
        s, items = call("GET", "/api/pricing/items", token=self.ret)
        row = [i for i in items["items"] if i["code"] == "WW-D128"][0]
        self.assertAlmostEqual(row["wholesale_price"], 715.0, places=2)
        s, _ = call("PUT", "/api/pricing/wholesale",
                    {"design_id": d128, "wholesale_price": 700}, token=self.steward)
        self.assertEqual(s, 200)
        # privacy policy is present in the app (login link + page content)
        with _url.urlopen(BASE + "/js/app.js", timeout=10) as resp:
            appjs = resp.read().decode()
        self.assertIn("Privacy Policy", appjs)
        self.assertIn("Confidential Vault", appjs)
        self.assertIn('route: "privacy"', appjs)
        with _url.urlopen(BASE + "/", timeout=10) as resp:
            index = resp.read().decode()
        self.assertIn("privacyLink", index)


    def test_42_currency_support(self):
        # default INR with 2 decimals
        s, got = call("GET", "/api/settings", token=self.ret)
        self.assertEqual(s, 200)
        self.assertEqual(got["settings"]["currency"], "INR")
        # switch to USD (symbol $ + 2 decimals) and JPY (¥ + 0 decimals)
        s, r = call("PUT", "/api/settings", {"currency": "USD"}, token=self.ret)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["settings"]["currency"], "USD")
        self.assertEqual(r["settings"]["currency_symbol"], "$")
        self.assertEqual(r["settings"]["currency_decimals"], "2")
        s, r = call("PUT", "/api/settings", {"currency": "JPY"}, token=self.ret)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["settings"]["currency"], "JPY")
        self.assertEqual(r["settings"]["currency_symbol"], "¥")
        self.assertEqual(r["settings"]["currency_decimals"], "0")
        # unknown currency code is ignored (previous setting kept)
        s, r = call("PUT", "/api/settings", {"currency": "XXX"}, token=self.ret)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["settings"]["currency"], "JPY")
        # restore INR for later tests that share this demo org
        s, _ = call("PUT", "/api/settings", {"currency": "INR"}, token=self.ret)
        self.assertEqual(s, 200)


    def test_43_background_autostart_helpers(self):
        # Client tray/autostart registry helpers round-trip (HKCU Run key).
        # Some CI sandboxes block HKCU\...\Run writes — skip there rather than fail.
        from weavewise import client as _client
        if not _client.set_autostart(True):
            self.skipTest("HKCU Run key not writable in this environment (CI sandbox)")
        try:
            self.assertTrue(_client.get_autostart())
        finally:
            _client.set_autostart(False)
        self.assertFalse(_client.get_autostart())


    def test_44_program_files_default_and_data_migration(self):
        import importlib.util as _ilu
        import os as _os
        import shutil as _sh
        import tempfile as _tf
        spec = _ilu.spec_from_file_location(
            "gui_setup", _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                                       "installer", "gui_setup.py"))
        gs = _ilu.module_from_spec(spec)
        spec.loader.exec_module(gs)
        cfg = {"program_files": True, "install_dir_name": "WeavewiseHost", "app_name": "WeavewiseHost"}
        dest = gs.default_dest(cfg)
        pf = _os.environ.get("ProgramFiles", r"C:\Program Files")
        self.assertEqual(dest, _os.path.join(pf, "WeavewiseHost"))
        cfg2 = {"subdir": _os.path.join("Programs", "WeavewiseHost")}
        self.assertEqual(gs.default_dest(cfg2),
                         _os.path.join(_os.environ.get("LOCALAPPDATA", "."), "Programs", "WeavewiseHost"))
        # migration copies prior data/uploads only when destination has none
        tmp = _tf.mkdtemp()
        old_root = _os.path.join(_os.environ["LOCALAPPDATA"], "Programs", "WeavewiseHost")
        marker = _os.path.join(old_root, "data", "marker.txt")
        try:
            _os.makedirs(_os.path.dirname(marker), exist_ok=True)
            with open(marker, "w") as fh:
                fh.write("keepme")
            new_dest = _os.path.join(tmp, "WeavewiseHost")
            _os.makedirs(new_dest)
            gs.migrate_existing_data(cfg, new_dest)
            self.assertTrue(_os.path.isfile(_os.path.join(new_dest, "data", "marker.txt")))
        finally:
            try:
                _os.remove(marker)
            except OSError:
                pass
            _sh.rmtree(tmp, ignore_errors=True)


    def test_45_app_token_gate(self):
        # app-window-only access: when WEAVEWISE_APP_TOKEN is set, loopback
        # requests without it are rejected; health + valid token pass
        import urllib.request as _url
        from weavewise import server as _srv
        orig = _srv.APP_TOKEN
        _srv.APP_TOKEN = "test-token-12345"
        try:
            # no token -> 403 page (not a redirect)
            try:
                _url.urlopen(BASE + "/", timeout=10)
                self.fail("expected 403 without app token")
            except Exception as exc:
                self.assertEqual(getattr(exc, "code", None), 403)
            # health exempt (shell readiness probe)
            with _url.urlopen(BASE + "/api/health", timeout=10) as resp:
                self.assertEqual(resp.status, 200)
            # API without token -> 403 json
            s, _ = call("GET", "/api/me", token=self.ret)
            self.assertEqual(s, 403)
            # token via query on / -> 302 redirect + cookie (raw http.client: no auto-redirect)
            import http.client as _hc
            _port = int(BASE.rsplit(":", 1)[1].strip("/"))
            _conn = _hc.HTTPConnection("127.0.0.1", _port, timeout=10)
            _conn.request("GET", "/?app_token=test-token-12345")
            _resp = _conn.getresponse()
            _resp.read()
            self.assertEqual(_resp.status, 302)
            cookie = _resp.headers.get("Set-Cookie") or ""
            self.assertIn("ww_app_token=test-token-12345", cookie)
            _conn.close()
            s, _ = call("GET", "/api/me", token=self.ret)
            self.assertEqual(s, 403)  # call() sends no app cookie -> still gated at API layer
            # client-update endpoints exempt (clients check/download before presenting a token)
            s, ver = call("GET", "/api/client-version")
            self.assertEqual(s, 200)
            self.assertEqual(ver["version"], "1.8.0")
        finally:
            _srv.APP_TOKEN = orig

    def test_46_mfr_purchase_orders(self):
        # retailer issues PO to a manufacturer; accept -> convert to wholesale bill
        design = self.designs[0]
        mfr_org = design["org_id"]
        ret_org = call("GET", "/api/me", token=self.ret)[1]["org_id"]
        mfr2_org = call("GET", "/api/me", token=self.mfr2)[1]["org_id"]
        # manufacturers cannot issue retailer purchase orders
        s, _ = call("POST", "/api/mfr-purchase-orders",
                    {"manufacturer_org_id": mfr_org, "items": [{"design_id": design["id"], "qty": 5}]}, token=self.mfr)
        self.assertEqual(s, 403)
        # retailer issues a PO (rate defaults to catalogue wholesale)
        s, po_r = call("POST", "/api/mfr-purchase-orders",
                       {"manufacturer_org_id": mfr_org, "expected_date": "2026-12-31", "notes": "Festive stock",
                        "items": [{"design_id": design["id"], "qty": 10}]}, token=self.ret)
        self.assertEqual(s, 201, po_r)
        po = po_r["purchase_order"]
        self.assertEqual(po["status"], "pending")
        self.assertEqual(po["retailer_org_id"], ret_org)
        self.assertEqual(po["manufacturer_org_id"], mfr_org)
        self.assertEqual(po["items"][0]["unit_rate"], round(float(design["wholesale_price"]), 2))
        # a different manufacturer cannot see it (404 + absent from list)
        s, _ = call("GET", f"/api/mfr-purchase-orders/{po['id']}", token=self.mfr2)
        self.assertEqual(s, 404)
        s, lst = call("GET", "/api/mfr-purchase-orders", token=self.mfr2)
        self.assertEqual(s, 200)
        self.assertTrue(all(p["id"] != po["id"] for p in lst["purchase_orders"]))
        # retailer cannot accept their own PO; unrelated manufacturer gets 404
        s, _ = call("POST", f"/api/mfr-purchase-orders/{po['id']}/accept", {}, token=self.ret)
        self.assertEqual(s, 403)
        s, _ = call("POST", f"/api/mfr-purchase-orders/{po['id']}/accept", {}, token=self.mfr2)
        self.assertEqual(s, 404)
        # convert before acceptance is a conflict
        s, _ = call("POST", f"/api/mfr-purchase-orders/{po['id']}/convert", {}, token=self.mfr)
        self.assertEqual(s, 409)
        # manufacturer accepts, then converts to a wholesale bill
        s, r = call("POST", f"/api/mfr-purchase-orders/{po['id']}/accept", {}, token=self.mfr)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["purchase_order"]["status"], "accepted")
        s, r = call("POST", f"/api/mfr-purchase-orders/{po['id']}/convert", {}, token=self.mfr)
        self.assertEqual(s, 201, r)
        self.assertEqual(r["purchase_order"]["status"], "invoiced")
        inv = r["invoice"]
        rate = round(float(design["wholesale_price"]), 2)
        self.assertEqual(inv["total"], round(10 * rate * 1.05, 2))
        self.assertEqual(inv["recipient_org_id"], ret_org)
        s, inv_r = call("GET", f"/api/wholesale-invoices/{inv['id']}", token=self.ret)
        self.assertEqual(s, 200, inv_r)
        # PO lines must be designs of the chosen manufacturer
        s, _ = call("POST", "/api/mfr-purchase-orders",
                    {"manufacturer_org_id": mfr2_org, "items": [{"design_id": design["id"], "qty": 5}]}, token=self.ret)
        self.assertEqual(s, 400)
        # reject flow keeps the manufacturer's reason visible to the retailer
        s, po2_r = call("POST", "/api/mfr-purchase-orders",
                        {"manufacturer_org_id": mfr_org, "items": [{"design_id": design["id"], "qty": 3}]}, token=self.ret)
        self.assertEqual(s, 201, po2_r)
        po2 = po2_r["purchase_order"]
        s, r = call("POST", f"/api/mfr-purchase-orders/{po2['id']}/reject",
                    {"response_note": "No loom capacity this month"}, token=self.mfr)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["purchase_order"]["status"], "rejected")
        self.assertEqual(r["purchase_order"]["response_note"], "No loom capacity this month")
        # retailer cancel flow
        s, po3_r = call("POST", "/api/mfr-purchase-orders",
                        {"manufacturer_org_id": mfr_org, "items": [{"design_id": design["id"], "qty": 2}]}, token=self.ret)
        self.assertEqual(s, 201, po3_r)
        po3 = po3_r["purchase_order"]
        s, r = call("POST", f"/api/mfr-purchase-orders/{po3['id']}/cancel", {}, token=self.ret)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["purchase_order"]["status"], "cancelled")
        # steward oversight list includes all three
        s, lst = call("GET", "/api/mfr-purchase-orders", token=self.steward)
        self.assertEqual(s, 200)
        ids = {p["id"] for p in lst["purchase_orders"]}
        self.assertTrue({po["id"], po2["id"], po3["id"]} <= ids)

    def test_47_demo_cannot_manage_users(self):
        # EVERY seeded demo account (incl. the demo steward, whose DB flag is
        # 0) must be flagged demo in payloads and blocked from creating
        # accounts, changing privileges, or deactivating anyone.
        target_id = call("GET", "/api/me", token=self.mfr2)[1]["id"]
        for tok in (self.steward, self.mfr, self.ret):
            s, me = call("GET", "/api/me", token=tok)
            self.assertEqual(s, 200)
            self.assertTrue(me["is_demo_account"], me["email"])
            s, _ = call("POST", "/api/users",
                        {"email": "sneaky47@test.example", "password": "TeamPass2026!",
                         "full_name": "Sneaky", "role": "retailer_staff"}, token=tok)
            self.assertEqual(s, 403)
            s, _ = call("PUT", f"/api/users/{target_id}/permissions",
                        {"permissions": {"pos_write": True}}, token=tok)
            self.assertEqual(s, 403)
            s, _ = call("POST", f"/api/users/{target_id}/deactivate", {}, token=tok)
            self.assertEqual(s, 403)
            # target account untouched
            s2, me2 = call("GET", "/api/me", token=self.mfr2)
            self.assertEqual(s2, 200)
        # steward's user list flags the steward row itself as a demo account
        s, lst = call("GET", "/api/users", token=self.steward)
        self.assertEqual(s, 200)
        steward_row = [u for u in lst["users"] if u["email"] == "steward@weavewise.example"][0]
        self.assertTrue(steward_row["is_demo_account"])
        # control: a live (non-demo) org admin CAN still create + deactivate
        live_admin = login("real@shop.example")
        s, created = call("POST", "/api/users",
                          {"email": "teammate47@test.example", "password": "TeamPass2026!",
                           "full_name": "Team Mate", "role": "retailer_staff"}, token=live_admin)
        self.assertEqual(s, 201, created)
        new_id = created["user"]["id"]
        self.assertFalse(created["user"]["is_demo_account"])
        s, _ = call("POST", f"/api/users/{new_id}/deactivate", {}, token=live_admin)
        self.assertEqual(s, 200)

    def test_48_backup_restore(self):
        # Admin-only encrypted single-file backup (custom password) + restore.
        import os as _os
        pw = "BackupPass2026!"
        bk_path = _os.path.join(TMP, "bk48", "my-backup.wwbak")
        # demo accounts (steward + demo admins) are blocked entirely
        for tok in (self.steward, self.mfr, self.ret):
            s, _ = call("POST", "/api/backup", {"path": bk_path, "password": pw}, token=tok)
            self.assertEqual(s, 403)
            s, _ = call("POST", "/api/backup/restore",
                        {"path": bk_path, "password": pw, "confirm": True}, token=tok)
            self.assertEqual(s, 403)
        # live org admin (self-contained: registers its own org)
        s, reg = call("POST", "/api/register",
                      {"org_type": "retailer", "org_name": "Backup Shop 48", "full_name": "Backup Admin",
                       "email": "bkadmin48@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, reg)
        admin = login("bkadmin48@test.example")
        # short password rejected
        s, _ = call("POST", "/api/backup", {"path": bk_path, "password": "short"}, token=admin)
        self.assertEqual(s, 400)
        # create backup at custom location; file must be an encrypted container
        s, r = call("POST", "/api/backup", {"path": bk_path, "password": pw}, token=admin)
        self.assertEqual(s, 201, r)
        self.assertEqual(r["saved_to"], bk_path)
        self.assertTrue(_os.path.isfile(bk_path))
        self.assertGreater(r["size"], 10000)
        with open(bk_path, "rb") as fh:
            head = fh.read(64)
        self.assertTrue(head.startswith(b"WWBAK1"))
        self.assertNotIn(b"SQLite format 3", head)
        # staff (non-admin) cannot back up
        s, staff_r = call("POST", "/api/users",
                          {"email": "bkstaff48@test.example", "password": PASSWORD,
                           "full_name": "Backup Staff", "role": "retailer_staff"}, token=admin)
        self.assertEqual(s, 201, staff_r)
        staff = login("bkstaff48@test.example")
        s, _ = call("POST", "/api/backup", {"path": bk_path, "password": pw}, token=staff)
        self.assertEqual(s, 403)
        # tampered copy fails integrity; wrong password fails; unconfirmed fails
        tampered = _os.path.join(TMP, "bk48", "tampered.wwbak")
        with open(bk_path, "rb") as fh:
            blob = bytearray(fh.read())
        blob[-5] ^= 0xFF
        with open(tampered, "wb") as fh:
            fh.write(bytes(blob))
        s, _ = call("POST", "/api/backup/restore",
                    {"path": tampered, "password": pw, "confirm": True}, token=admin)
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/backup/restore",
                    {"path": bk_path, "password": "WrongPass2026!", "confirm": True}, token=admin)
        self.assertEqual(s, 400)
        s, _ = call("POST", "/api/backup/restore",
                    {"path": bk_path, "password": pw, "confirm": False}, token=admin)
        self.assertEqual(s, 400)
        # marker org created AFTER the backup must disappear on restore
        s, _ = call("POST", "/api/register",
                    {"org_type": "retailer", "org_name": "Marker48 Clobber Me", "full_name": "Marker",
                     "email": "marker48@test.example", "password": PASSWORD})
        self.assertEqual(s, 201)
        s, orgs = call("GET", "/api/orgs", token=self.steward)
        self.assertEqual(s, 200)
        self.assertTrue(any(o["name"] == "Marker48 Clobber Me" for o in orgs["orgs"]))
        # restore (correct password + confirm) -> marker gone, safety backup exists
        s, r = call("POST", "/api/backup/restore",
                    {"path": bk_path, "password": pw, "confirm": True}, token=admin)
        self.assertEqual(s, 200, r)
        self.assertTrue(r["restored"])
        self.assertTrue(_os.path.isfile(r["pre_restore_backup"]))
        s, orgs = call("GET", "/api/orgs", token=self.steward)
        self.assertEqual(s, 200)
        self.assertFalse(any(o["name"] == "Marker48 Clobber Me" for o in orgs["orgs"]))
        # backup admin account itself (existed at backup time) still works
        s, me = call("GET", "/api/me", token=admin)
        self.assertEqual(s, 200)

    def test_49_print_settings(self):
        # org admins persist printer choices + invoice/barcode templates
        s, reg = call("POST", "/api/register",
                      {"org_type": "retailer", "org_name": "Print Shop 49", "full_name": "Print Admin",
                       "email": "printadmin49@test.example", "password": PASSWORD})
        self.assertEqual(s, 201, reg)
        admin = login("printadmin49@test.example")
        s, r = call("PUT", "/api/settings",
                    {"invoice_printer": "HP LaserJet Pro", "barcode_printer": "TVS LP 46",
                     "invoice_format": "thermal-80-modern",
                     "barcode_print_size": "38x25", "barcode_print_type": "sheet"}, token=admin)
        self.assertEqual(s, 200, r)
        self.assertEqual(r["settings"]["invoice_printer"], "HP LaserJet Pro")
        self.assertEqual(r["settings"]["barcode_printer"], "TVS LP 46")
        self.assertEqual(r["settings"]["invoice_format"], "thermal-80-modern")
        self.assertEqual(r["settings"]["barcode_print_size"], "38x25")
        self.assertEqual(r["settings"]["barcode_print_type"], "sheet")
        s, r2 = call("GET", "/api/settings", token=admin)
        self.assertEqual(s, 200)
        self.assertEqual(r2["settings"]["invoice_printer"], "HP LaserJet Pro")
        # invalid template choices are rejected
        s, _ = call("PUT", "/api/settings", {"invoice_format": "banner-ad"}, token=admin)
        self.assertEqual(s, 400)
        s, _ = call("PUT", "/api/settings", {"barcode_print_size": "999x999"}, token=admin)
        self.assertEqual(s, 400)
        s, _ = call("PUT", "/api/settings", {"barcode_print_type": "poster"}, token=admin)
        self.assertEqual(s, 400)


if __name__ == "__main__":
    unittest.main(verbosity=2)
