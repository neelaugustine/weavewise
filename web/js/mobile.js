/* Weavewise Mobile — touch-first viewer for Textile Intelligence, MIS
   reports, ERP and Accounts. Read-oriented: it uses the same Host APIs and
   permissions as the desktop web app; the server enforces every mask
   (retail prices/customers/invoices never leave the retailer's Vault). */
(function () {
  "use strict";
  const $ = (s) => document.querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (n) => new Intl.NumberFormat("en-IN").format(Math.round(Number(n) || 0));
  const state = {
    base: "", user: null, tab: "intel", days: 90, auto: true,
    timer: null, reportType: null, currency: "₹", installPrompt: null,
  };

  function money(n) {
    const v = Number(n) || 0;
    return state.currency + new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 }).format(v);
  }
  function normalizeServer(raw) {
    let s = (raw || "").trim().replace(/\/+$/, "");
    if (!s) return "";
    if (!/^https?:\/\//i.test(s)) s = "http://" + s;
    return s;
  }
  function defaultServer() {
    if (/^https?:$/.test(location.protocol)) return location.origin;
    return "http://127.0.0.1:8765";
  }
  function savedServer() {
    try { return localStorage.getItem("ww_m_server") || ""; } catch (e) { return ""; }
  }
  function saveServer(v) {
    try { localStorage.setItem("ww_m_server", v); } catch (e) {}
    state.base = v;
  }

  async function api(path, opts) {
    opts = opts || {};
    const res = await fetch(state.base + "/api" + path, {
      method: opts.method || "GET",
      credentials: "include",
      headers: { "Content-Type": "application/json" },
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    let data = {};
    try { data = await res.json(); } catch (e) { /* empty body */ }
    if (!res.ok) {
      const err = new Error(data.error || ("Request failed (" + res.status + ")"));
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function view(html) { $("#view").innerHTML = html; window.scrollTo(0, 0); }
  function errCard(msg) {
    return `<div class="notice red">${esc(msg)}</div>`;
  }

  /* ---------------- Intelligence ---------------- */
  function donut(segments) {
    const total = segments.reduce((a, s) => a + (Number(s.value) || 0), 0) || 1;
    const R = 54, C = 2 * Math.PI * R;
    let off = 0;
    const arcs = segments.map((s) => {
      const frac = (Number(s.value) || 0) / total;
      const dash = Math.max(frac * C - 2, 0);
      const el = `<circle cx="70" cy="70" r="${R}" fill="none" stroke="${s.color}" stroke-width="20"
        stroke-dasharray="${dash} ${C - dash}" stroke-dashoffset="${-off}" transform="rotate(-90 70 70)"
        stroke-linecap="round"><title>${esc(s.label)}: ${num(s.value)}</title></circle>`;
      off += frac * C;
      return el;
    }).join("");
    return `<svg width="130" height="130" viewBox="0 0 140 140" role="img" aria-label="Demand mix">
      <circle cx="70" cy="70" r="${R}" fill="none" stroke="#ECEEF6" stroke-width="20"></circle>
      ${arcs}
      <text x="70" y="68" text-anchor="middle" font-size="20" font-weight="800" fill="currentColor" font-family="inherit">${num(total)}</text>
      <text x="70" y="88" text-anchor="middle" font-size="11" fill="#8a919c">total units</text></svg>`;
  }

  async function renderIntel() {
    view(`<div class="card"><p class="muted">Loading intelligence…</p></div>`);
    let r;
    try {
      r = await api(`/intelligence?window_days=${state.days}&group_by=design`);
    } catch (e) {
      view(errCard(e.message));
      return;
    }
    const items = r.items || [];
    const live = items.filter((i) => !i.suppressed);
    const sum = (k) => live.reduce((a, i) => a + (Number(i[k]) || 0), 0);
    const tSales = sum("sales"), tPre = sum("preorders"), tEnq = sum("enquiries");
    const tConf = sum("confirmed_demand"), tStock = sum("retail_stock_on_hand");
    const tRet = items.reduce((a, i) => Math.max(a, i.contributing_retailers || 0), 0);
    const top = live.slice().sort((a, b) => b.confirmed_demand - a.confirmed_demand).slice(0, 5);
    const maxTop = Math.max(...top.map((i) => i.confirmed_demand), 1);
    view(`
      <div class="chips" role="tablist" aria-label="Period">
        ${[30, 90, 180].map((d) => `<button type="button" class="chip ${state.days === d ? "active" : ""}" data-days="${d}">${d === 90 ? "90 days" : d + " days"}</button>`).join("")}
        <button type="button" class="chip" id="autoToggle">${state.auto ? "Auto-refresh: ON" : "Auto-refresh: OFF"}</button>
      </div>
      <div class="kpis">
        <div class="kpi"><div class="k-label">Confirmed demand</div><div class="k-value">${num(tConf)}</div><div class="k-sub">sales + pre-orders (${state.days}d)</div></div>
        <div class="kpi"><div class="k-label">Indicative</div><div class="k-value">${num(tEnq)}</div><div class="k-sub">enquiries (${state.days}d)</div></div>
        <div class="kpi"><div class="k-label">Retail stock now</div><div class="k-value">${num(tStock)}</div><div class="k-sub">at contributing retailers</div></div>
        <div class="kpi"><div class="k-label">Retailers in data</div><div class="k-value">${num(tRet)}</div><div class="k-sub">consenting, active</div></div>
      </div>
      <div class="card"><h3>Demand mix</h3>
        <div class="donut-wrap">${donut([
          { label: "Sales", value: tSales, color: "#1529BC" },
          { label: "Pre-orders", value: tPre, color: "#FF8F6F" },
          { label: "Enquiries", value: tEnq, color: "#F5C600" },
        ])}<div class="legend">
          <div><span class="dot" style="background:#1529BC"></span>Sales · <b>${num(tSales)}</b></div>
          <div><span class="dot" style="background:#FF8F6F"></span>Pre-orders · <b>${num(tPre)}</b></div>
          <div><span class="dot" style="background:#F5C600"></span>Enquiries · <b>${num(tEnq)}</b></div>
        </div></div>
      </div>
      <div class="card"><h3>Top designs by confirmed demand</h3>
        ${top.length ? top.map((i) => `
          <div class="row-item"><div class="rm"><b>${esc(i.code)}</b> ${esc(i.label)}
            <div class="muted small">${num(i.contributing_retailers)} retailer(s) · stock ${num(i.retail_stock_on_hand)}</div>
            <div class="bar-track"><div class="bar-fill" style="width:${Math.max(i.confirmed_demand / maxTop * 100, 2)}%"></div></div></div>
          <div class="rv">${num(i.confirmed_demand)}</div></div>`).join("")
        : `<p class="muted">No demand data in this window yet.</p>`}
      </div>
      <div class="card"><h3>All designs (${state.days} days)</h3>
        ${items.length ? items.map((i) => `
          <div class="row-item"><div class="rm"><b>${esc(i.code)}</b> ${esc(i.label)}
            <div class="muted small">${i.suppressed ? "No demand reported yet" :
              `Confirmed ${num(i.confirmed_demand)} · Indicative ${num(i.indicative_demand)} · Stock ${num(i.retail_stock_on_hand)}`}</div></div>
          ${i.suppressed ? `<span class="badge amber">No data</span>` : `<span class="badge green">${num(i.contributing_retailers)} retailers</span>`}
          </div>`).join("")
        : `<p class="muted">No designs yet.</p>`}
      </div>
      <p class="muted small">${esc(r.note || "")}</p>`);
    $$("[data-days]").forEach((b) => b.addEventListener("click", () => {
      state.days = +b.dataset.days;
      renderIntel();
    }));
    const at = $("#autoToggle");
    if (at) at.addEventListener("click", () => {
      state.auto = !state.auto;
      at.textContent = state.auto ? "Auto-refresh: ON" : "Auto-refresh: OFF";
      armAuto();
    });
  }

  /* ---------------- Reports ---------------- */
  const REPORT_GROUPS = [
    ["Intelligence & MIS", [
      ["demand-summary", "Demand Summary"], ["intelligence-trend", "Demand Trend"],
      ["sell-through", "Sell-Through"], ["stock-cover", "Stock Cover & Dead-Stock Days"],
      ["enquiry-conversion", "Enquiry Conversion"], ["forecast-history", "Forecast History"],
      ["production-vs-demand", "Production vs Demand"],
    ]],
    ["ERP & Operations", [
      ["dead-stock", "Dead-Stock Watch"], ["inventory", "Inventory Detail"],
      ["stock-summary", "Stock Summary"], ["low-stock-summary", "Low-Stock Summary"],
      ["production", "Production Report"], ["order-report", "Order Report"],
      ["warehouse-stock", "Warehouse Stock"], ["stock-ledger", "Stock Ledger"],
      ["stock-transfer", "Stock Transfers"], ["manufacturing-consumption", "Manufacturing Consumption"],
    ]],
    ["Accounts & Finance", [
      ["day-book", "Day Book"], ["trial-balance", "Trial Balance"],
      ["profit-loss", "Profit & Loss"], ["balance-sheet", "Balance Sheet"],
      ["cash-flow", "Cash Flow"], ["party-statement", "Party Statement"],
      ["sale-purchase-by-party", "Sale/Purchase by Party"], ["gst-summary", "GST / HSN Summary"],
      ["expense-report", "Expenses"], ["income-report", "Income"],
    ]],
    ["Sales, POS & Billing", [
      ["pos-summary", "POS Summary"], ["sales-by-design", "Sales by Design"],
      ["purchases", "Purchases"], ["wholesale-sales", "Wholesale Sales by Retailer"],
      ["purchase-bills", "Purchase Bills by Manufacturer"], ["day-close", "Day-End Closing Register"],
      ["credit-notes", "Credit Notes"], ["way-bills", "E-Way Bills"],
      ["sale-ageing", "Sale Ageing"], ["discount-report", "Discount Report"],
      ["item-profit", "Item Profit"], ["category-profit", "Category Profit"],
    ]],
    ["People & More", [
      ["payroll-summary", "Payroll Summary"], ["loyalty-report", "Loyalty Report"],
      ["supplier-performance", "Supplier Performance"], ["retailer-coverage", "Retailer Coverage"],
      ["demand-heatmap", "Category × Colour Heatmap"], ["bank-statement", "Bank Statement"],
      ["tax-rate-report", "Tax Rate Report"], ["audit-trail", "Audit Trail"],
    ]],
  ];

  function renderReports() {
    state.reportType = null;
    view(`<div class="card"><h3>MIS Reports</h3>
      <p class="muted small" style="margin-top:0">Tap a report to view it live from the Host. Your role controls which reports open — finance reports need an organisation admin.</p></div>` +
      REPORT_GROUPS.map(([g, list]) => `
        <div class="sect-title">${esc(g)}</div>
        ${list.map(([type, title]) => `
          <button type="button" class="list-btn" data-report="${esc(type)}">
            <span><span class="rt">${esc(title)}</span></span><span class="chev">›</span>
          </button>`).join("")}`).join(""));
    $$("[data-report]").forEach((b) => b.addEventListener("click", () => openReport(b.dataset.report)));
  }

  async function openReport(type) {
    state.reportType = type;
    const meta = REPORT_GROUPS.flatMap((g) => g[1]).find(([t]) => t === type);
    view(`<button type="button" class="back-btn" id="repBack">‹ All reports</button>
      <div class="card"><h3>${esc(meta ? meta[1] : type)}</h3><p class="muted">Loading from Host…</p></div>`);
    $("#repBack").addEventListener("click", renderReports);
    let r;
    try {
      r = await api("/reports/" + type);
    } catch (e) {
      view(`<button type="button" class="back-btn" id="repBack2">‹ All reports</button>` +
        errCard(e.status === 403
          ? "This report needs an organisation admin account (finance/payroll are confidential to your own org's admins)."
          : e.message));
      const b2 = $("#repBack2"); if (b2) b2.addEventListener("click", renderReports);
      return;
    }
    const cols = r.columns || [];
    const rows = r.rows || [];
    const cell = (c) => (typeof c === "number" && Math.abs(c) >= 1000 ? money(c) : esc(c));
    view(`
      <button type="button" class="back-btn" id="repBack">‹ All reports</button>
      <div class="card"><h3>${esc(meta ? meta[1] : type)}</h3>
        <p class="muted small">Generated ${esc((r.generated_at || "").slice(0, 19).replace("T", " "))}${r.note ? " · " + esc(r.note) : ""} · ${num(rows.length)} row(s)</p>
        ${rows.length ? `<div class="tblwrap"><table><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>
          ${rows.slice(0, 300).map((row) => `<tr>${row.map((c) => `<td>${cell(c)}</td>`).join("")}</tr>`).join("")}</table></div>
          ${rows.length > 300 ? `<p class="muted small">Showing first 300 rows — download CSV for the rest.</p>` : ""}`
        : `<p class="muted">No rows in this report yet.</p>`}
        <div style="margin-top:14px"><button type="button" class="btn primary block" id="repCsv">⬇ Download CSV</button></div>
      </div>`);
    const rb = $("#repBack"); if (rb) rb.addEventListener("click", renderReports);
    const cb = $("#repCsv");
    if (cb) cb.addEventListener("click", async () => {
      try {
        const res = await fetch(state.base + "/api/reports/" + type + "?format=csv", { credentials: "include" });
        if (!res.ok) throw new Error("CSV failed (" + res.status + ")");
        const blob = await res.blob();
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "weavewise-" + type + ".csv";
        a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (e) { cb.textContent = "CSV failed — " + e.message; }
    });
  }

  /* ---------------- ERP ---------------- */
  async function renderERP() {
    view(`<div class="card"><p class="muted">Loading ERP…</p></div>`);
    const isMfr = state.user && state.user.org_type === "manufacturer";
    const isRet = state.user && state.user.org_type === "retailer";
    let html = "";
    try {
      const inv = await api("/inventory");
      if (isMfr) {
        html += `<div class="sect-title">Finished goods (your looms)</div><div class="card">` +
          (inv.finished.length ? inv.finished.map((f) => `
            <div class="row-item"><div class="rm"><b>${esc(f.code)}</b> ${esc(f.name)}</div>
            <div class="rv">${num(f.qty)}</div>
            ${inv.dead_stock.some((d) => d.code === f.code) ? '<span class="badge red">Dead-stock risk</span>' : ""}</div>`).join("")
            : `<p class="muted">No finished stock recorded yet.</p>`) + `</div>`;
        html += `<div class="sect-title">Raw materials</div><div class="card">` +
          (inv.raw.length ? inv.raw.map((m) => `
            <div class="row-item"><div class="rm"><b>${esc(m.code)}</b> ${esc(m.name)}
            <div class="muted small">Reorder at ${num(m.reorder_level)} ${esc(m.uom || "")}</div></div>
            <div class="rv">${num(m.stock_qty)} ${esc(m.uom || "")}</div>
            ${Number(m.stock_qty) <= Number(m.reorder_level) ? '<span class="badge amber">Low</span>' : ""}</div>`).join("")
            : `<p class="muted">No raw materials yet.</p>`) + `</div>`;
      }
      if (isRet) {
        html += `<div class="sect-title">Retail stock at your store</div><div class="card">` +
          (inv.retail.length ? inv.retail.map((s) => `
            <div class="row-item"><div class="rm"><b>${esc(s.code)}</b> ${esc(s.name)}
            <div class="muted small">Reorder at ${num(s.reorder_level)}</div></div>
            <div class="rv">${num(s.qty_on_hand)}</div>
            ${Number(s.qty_on_hand) <= Number(s.reorder_level) ? '<span class="badge amber">Reorder</span>' : ""}</div>`).join("")
            : `<p class="muted">No retail stock yet.</p>`) + `</div>`;
      }
      if (inv.dead_stock && inv.dead_stock.length) {
        html += `<div class="sect-title">Dead-stock watch</div><div class="card">` +
          inv.dead_stock.map((d) => `
            <div class="row-item"><div class="rm"><b>${esc(d.code)}</b> ${esc(d.name)}
            <div class="muted small">${esc(d.manufacturer || "")} · confirmed ${num(d.confirmed_demand)} (90d)</div></div>
            <span class="badge ${String(d.risk).includes("Dead") ? "red" : "amber"}">${esc(d.risk)}</span></div>`).join("") + `</div>`;
      }
    } catch (e) {
      html += errCard(e.message);
    }
    if (isMfr) {
      try {
        const prods = (await api("/production").catch(() => ({ production_orders: [] }))).production_orders || [];
        html += `<div class="sect-title">Production orders (recent)</div><div class="card">` +
          (prods.length ? prods.slice(0, 10).map((p) => `
            <div class="row-item"><div class="rm"><b>${esc(p.po_no || ("#" + p.id))}</b> ${esc(p.design_name || p.code || "")}
            <div class="muted small">${esc(p.start_date || "")} · qty ${num(p.qty)}${p.batch_no ? " · " + esc(p.batch_no) : ""}</div></div>
            <span class="badge">${esc(p.status || "")}</span></div>`).join("")
            : `<p class="muted">No production orders yet.</p>`) + `</div>`;
      } catch (e) { /* section optional */ }
    }
    try {
      const pos = (await api("/purchase-orders").catch(() => ({ purchase_orders: [] }))).purchase_orders || [];
      if (pos.length) {
        html += `<div class="sect-title">Purchase orders (recent)</div><div class="card">` +
          pos.slice(0, 10).map((p) => `
            <div class="row-item"><div class="rm"><b>${esc(p.po_no || ("#" + p.id))}</b> ${esc(p.supplier_name || "")}
            <div class="muted small">${esc(p.order_date || "")}</div></div>
            <span class="badge">${esc(p.status || "")}</span></div>`).join("") + `</div>`;
      }
    } catch (e) { /* optional */ }
    view(html || `<div class="card"><p class="muted">Nothing to show yet.</p></div>`);
  }

  /* ---------------- Accounts ---------------- */
  async function renderAccounts() {
    view(`<div class="card"><p class="muted">Loading accounts…</p></div>`);
    const cards = [];
    let forbidden = false;
    for (const [type, title] of [["day-book", "Day Book"], ["trial-balance", "Trial Balance"],
                                 ["profit-loss", "Profit & Loss"], ["balance-sheet", "Balance Sheet"]]) {
      try {
        const r = await api("/reports/" + type);
        const rows = r.rows || [];
        cards.push(`<div class="card"><h3>${esc(title)}</h3>
          ${rows.length ? `<div class="tblwrap"><table><tr>${(r.columns || []).map((c) => `<th>${esc(c)}</th>`).join("")}</tr>
            ${rows.slice(0, 8).map((row) => `<tr>${row.map((c) => `<td>${typeof c === "number" && Math.abs(c) >= 1000 ? money(c) : esc(c)}</td>`).join("")}</tr>`).join("")}</table></div>`
            : `<p class="muted">No rows yet.</p>`}
          <button type="button" class="btn block" style="margin-top:12px" data-open-report="${type}">Full report ›</button></div>`);
      } catch (e) {
        if (e.status === 403) forbidden = true;
        else cards.push(`<div class="card"><h3>${esc(title)}</h3><p class="muted">${esc(e.message)}</p></div>`);
      }
    }
    let txns = "";
    try {
      const t = await api("/transactions");
      const list = (t.transactions || t.rows || []).slice(0, 10);
      if (list.length) {
        txns = `<div class="sect-title">Recent transactions</div><div class="card">` + list.map((x) =>
          `<div class="row-item"><div class="rm"><b>${esc(x.description || x.memo || x.type || "")}</b>
           <div class="muted small">${esc(x.date || x.entry_date || "")} ${esc(x.party_name || x.party || "")}</div></div>
           <div class="rv">${x.amount != null ? money(x.amount) : ""}</div></div>`).join("") + `</div>`;
      }
    } catch (e) { /* optional */ }
    view((forbidden && !cards.length
      ? `<div class="notice blue">Accounts are visible to organisation admins only. Sign in with an admin account on the Host to view books here — intelligence and operational reports remain available.</div>`
      : "") + cards.join("") + txns);
    $$("[data-open-report]").forEach((b) => b.addEventListener("click", () => {
      setTab("reports");
      openReport(b.dataset.openReport);
    }));
  }

  /* ---------------- Settings / Account ---------------- */
  function renderSettings() {
    const u = state.user || {};
    view(`
      <div class="card"><h3>Signed in</h3>
        <div class="row-item"><div class="rm"><b>${esc(u.full_name || "")}</b>
        <div class="muted small">${esc(u.org_name || "")} · ${esc((u.permissions || {}).role_label || u.role || "")}</div></div></div>
        <div class="row-item"><div class="rm">Host server</div><div class="rv small" style="font-weight:600">${esc(state.base)}</div></div>
      </div>
      <div class="card"><h3>Host connection</h3>
        <label class="flabel" for="setServer">Host address (IP or PC name + port)</label>
        <input type="text" id="setServer" inputmode="url" autocapitalize="none" value="${esc(state.base.replace(/^https?:\/\//, ""))}">
        <p class="muted small">Shown on the Host PC window under “Other PCs on your network open”.</p>
        <p class="err" id="setError"></p>
        <button type="button" class="btn primary block" id="setSave">Save &amp; test connection</button>
        <div id="setStatus" style="margin-top:10px"></div>
      </div>
      <div class="card"><h3>Preferences</h3>
        <div class="row-item"><div class="rm">Intelligence auto-refresh (15s)</div>
          <button type="button" class="btn" id="prefAuto">${state.auto ? "ON" : "OFF"}</button></div>
        <div class="row-item"><div class="rm">Dark mode</div>
          <button type="button" class="btn" id="prefDark">${document.body.classList.contains("dark") ? "ON" : "OFF"}</button></div>
        ${state.installPrompt ? `<div class="row-item"><div class="rm">Install this app</div>
          <button type="button" class="btn primary" id="prefInstall">Install</button></div>` : ""}
      </div>
      <div class="card">
        <button type="button" class="btn block" id="openFull">Open full Weavewise web app</button>
        <button type="button" class="btn block" id="logoutBtn" style="margin-top:10px;color:#b42318">Sign out</button>
      </div>
      <p class="muted small" style="text-align:center">Weavewise Mobile · live from your Host · figures respect your role's permissions</p>`);
    $("#setSave").addEventListener("click", async () => {
      const v = normalizeServer($("#setServer").value);
      const st = $("#setStatus");
      $("#setError").textContent = "";
      if (!v) { $("#setError").textContent = "Enter the Host address."; return; }
      st.innerHTML = `<p class="muted">Testing ${esc(v)}…</p>`;
      try {
        const res = await fetch(v + "/api/health", { credentials: "include" });
        if (!res.ok) throw new Error("Host answered HTTP " + res.status);
        saveServer(v);
        st.innerHTML = `<div class="notice green" style="margin:0">Connected to Weavewise Host at ${esc(v)}. Reloading…</div>`;
        setTimeout(() => location.reload(), 700);
      } catch (e) {
        st.innerHTML = errCard(`Cannot reach ${v}. Check: Host PC is on with Weavewise Host running, both devices on the same Wi-Fi/LAN, and the address (including port 8765) matches the Host window.`);
      }
    });
    $("#prefAuto").addEventListener("click", (e) => {
      state.auto = !state.auto;
      e.target.textContent = state.auto ? "ON" : "OFF";
      armAuto();
    });
    $("#prefDark").addEventListener("click", (e) => {
      const on = document.body.classList.toggle("dark");
      e.target.textContent = on ? "ON" : "OFF";
      try { localStorage.setItem("ww_m_dark", on ? "1" : "0"); } catch (err) {}
    });
    const inst = $("#prefInstall");
    if (inst) inst.addEventListener("click", doInstall);
    $("#openFull").addEventListener("click", () => window.open(state.base + "/", "_blank"));
    $("#logoutBtn").addEventListener("click", async () => {
      try { await api("/logout", { method: "POST", body: {} }); } catch (e) {}
      location.reload();
    });
  }

  /* ---------------- Tabs / lifecycle ---------------- */
  const RENDERERS = { intel: renderIntel, reports: renderReports, erp: renderERP, accounts: renderAccounts, settings: renderSettings };
  function armAuto() {
    if (state.timer) { clearInterval(state.timer); state.timer = null; }
    if (state.auto && state.tab === "intel" && state.user) {
      state.timer = setInterval(() => {
        if (document.visibilityState === "visible" && state.tab === "intel") renderIntel();
      }, 15000);
    }
  }
  function setTab(tab) {
    state.tab = tab;
    $$(".m-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    armAuto();
    (RENDERERS[tab] || renderIntel)();
  }
  $$(".m-tab").forEach((b) => b.addEventListener("click", () => setTab(b.dataset.tab)));
  $("#headRefresh").addEventListener("click", () => (RENDERERS[state.tab] || renderIntel)());

  async function doInstall() {
    if (!state.installPrompt) return;
    state.installPrompt.prompt();
    try { await state.installPrompt.userChoice; } catch (e) {}
    state.installPrompt = null;
    $("#installBtn").hidden = true;
  }

  async function boot() {
    // dark preference
    try {
      if (localStorage.getItem("ww_m_dark") === "1" ||
          (localStorage.getItem("ww_m_dark") === null && matchMedia("(prefers-color-scheme: dark)").matches)) {
        document.body.classList.add("dark");
      }
    } catch (e) {}
    state.base = normalizeServer(savedServer() || defaultServer());
    const loginScreen = $("#loginScreen");
    try {
      const me = await api("/me");
      state.user = me;
      try {
        const s = await api("/settings");
        if (s.settings && s.settings.currency_symbol) state.currency = s.settings.currency_symbol;
      } catch (e) {}
      $("#headSub").textContent = me.org_name || "Weavewise";
      setTab("intel");
    } catch (e) {
      loginScreen.hidden = false;
      const srv = $("#srvUrl");
      srv.value = state.base.replace(/^https?:\/\//, "");
      $("#view").innerHTML = `<div class="card"><p class="muted">Sign in to view Textile Intelligence, MIS reports, ERP and Accounts from your Host.</p></div>`;
    }
  }

  $("#loginForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const errEl = $("#loginError");
    errEl.textContent = "";
    const btn = $("#loginBtn");
    btn.disabled = true;
    btn.textContent = "Connecting…";
    const serverInput = normalizeServer($("#srvUrl").value || defaultServer());
    try {
      const res = await fetch(serverInput + "/api/health", { credentials: "include" });
      if (!res.ok) throw new Error("Host answered HTTP " + res.status);
    } catch (err) {
      errEl.textContent = `Cannot reach ${serverInput}. Check the Host PC is on, Weavewise Host is running there, both devices share the same Wi-Fi/LAN, and the port (8765) matches the Host window.`;
      btn.disabled = false; btn.textContent = "Connect & sign in";
      return;
    }
    saveServer(serverInput);
    try {
      const me = await api("/login", {
        method: "POST",
        body: { email: $("#loginEmail").value.trim(), password: $("#loginPassword").value },
      });
      state.user = me;
      try {
        const s = await api("/settings");
        if (s.settings && s.settings.currency_symbol) state.currency = s.settings.currency_symbol;
      } catch (err) {}
      $("#loginScreen").hidden = true;
      $("#headSub").textContent = me.org_name || "Weavewise";
      setTab("intel");
    } catch (err) {
      errEl.textContent = err.message;
    } finally {
      btn.disabled = false;
      btn.textContent = "Connect & sign in";
    }
  });

  window.addEventListener("beforeinstallprompt", (e) => {
    e.preventDefault();
    state.installPrompt = e;
    const b = $("#installBtn");
    if (b) b.hidden = false;
  });
  const installBtn = $("#installBtn");
  if (installBtn) installBtn.addEventListener("click", doInstall);

  if ("serviceWorker" in navigator && (location.protocol === "https:" || location.hostname === "127.0.0.1" || location.hostname === "localhost")) {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }

  boot();
})();
