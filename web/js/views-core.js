/* Weavewise core views: Dashboard, Catalogue (1), Demand Board (2),
   Shared Intelligence (3), Production Planner (4), Governance (5). */
(function () {
  "use strict";
  const WW = window.WW;
  const $ = WW.$, $$ = WW.$$;
  const esc = WW.esc;

  const FLOW = `<div class="flow">
    <div class="flow-step">▣<b>Retailer inputs</b><span>sales, stock, enquiries, pre-orders, feedback</span></div><div class="flow-arrow">→</div>
    <div class="flow-step">⬢<b>Validation</b><span>checks, cleans and organises shared data</span></div><div class="flow-arrow">→</div>
    <div class="flow-step">⬣<b>Aggregation</b><span>combines data across participating retailers</span></div><div class="flow-arrow">→</div>
    <div class="flow-step">◈<b>Transparent analysis</b><span>shared demand by design, category, colour, period</span></div><div class="flow-arrow">→</div>
    <div class="flow-step">▲<b>Producer planning</b><span>advisory quantity range with explanation</span></div><div class="flow-arrow">→</div>
    <div class="flow-step">●<b>Human feedback</b><span>accept, edit, reject &amp; community governance</span></div>
  </div>`;

  /* ---------------- Dashboard ---------------- */
  WW.Views.dashboard = async () => {
    const d = await WW.api("GET", "/dashboard");
    let kpis = "", extra = "";
    if (d.workspace === "manufacturer") {
      kpis = `
        <div class="card kpi"><div class="k-label">Active designs</div><div class="k-value">${d.designs}</div><div class="k-sub">in your catalogue</div></div>
        <div class="card kpi"><div class="k-label">Confirmed demand (30d)</div><div class="k-value">${WW.num(d.confirmed_demand_30d)}</div><div class="k-sub">sales + pre-orders, all retailers</div></div>
        <div class="card kpi"><div class="k-label">Indicative interest (30d)</div><div class="k-value">${WW.num(d.indicative_demand_30d)}</div><div class="k-sub">enquiries (not orders)</div></div>
        <div class="card kpi ${d.dead_stock_designs ? "bad" : ""}"><div class="k-label">Dead-stock risk designs</div><div class="k-value">${d.dead_stock_designs}</div><div class="k-sub"><a href="#inventory">review inventory →</a></div></div>
        <div class="card kpi ${d.proposed_recommendations ? "warn" : ""}"><div class="k-label">Awaiting your decision</div><div class="k-value">${d.proposed_recommendations}</div><div class="k-sub"><a href="#planner">production planner →</a></div></div>
        <div class="card kpi ${d.low_raw_materials ? "warn" : ""}"><div class="k-label">Raw materials low</div><div class="k-value">${d.low_raw_materials}</div><div class="k-sub"><a href="#raw">purchase yarn &amp; dyes →</a></div></div>`;
      extra = `<div class="card" style="margin-top:16px;${d.dead_stock_designs ? "border-color:#fca5a5;background:rgba(220,38,38,.06)" : ""}">
        <h3>☠ Dead-Stock Elimination — do not produce these next</h3>
        <p class="muted small" style="margin-top:0">Weavewise’s core job: tell you <b>which of your products is not selling</b> so you stop producing it and dead stock never accumulates. These designs have stock but little/no confirmed demand in 90 days:</p>
        ${d.dead_stock_items && d.dead_stock_items.length ? `<table><tr><th>Design</th><th class="num">Stock tied up</th><th class="num">Confirmed (90d)</th><th>Risk</th><th>Action</th></tr>
          ${d.dead_stock_items.map((x) => `<tr><td><b>${esc(x.code)}</b> ${esc(x.name)}</td><td class="num">${x.total_stock}</td><td class="num">${WW.num(x.confirmed_demand)}</td>
            <td>${WW.badge(x.risk, x.risk.includes("Dead") ? "red" : "amber")}</td><td class="small">${esc(x.suggestion)}</td></tr>`).join("")}</table>
          <p class="small"><b>${WW.num(d.dead_stock_units)} units</b> currently at dead-stock risk. Run the <a href="#planner">Production Planner</a> — it will recommend STOP/REDUCE for these.</p>`
          : `<div class="empty">No dead-stock risk in your catalogue right now ✅ — keep checking after each demand cycle.</div>`}
      </div>
      <div class="grid two" style="margin-top:16px">
        <div class="card"><h3>Recent production suggestions</h3>
          ${d.recent_recommendations.length ? `<table><tr><th>Design</th><th>Action</th><th>Suggested</th><th>Confidence</th><th>Status</th></tr>
            ${d.recent_recommendations.map((r) => `<tr><td><b>${esc(r.code)}</b> ${esc(r.design_name)}</td><td>${esc(r.action)}</td>
              <td>${r.suggested_min}–${r.suggested_max}</td><td>${esc(r.confidence)}</td><td>${WW.statusBadge(r.status)}</td></tr>`).join("")}</table>`
            : `<div class="empty">No suggestions yet — open the <a href="#planner">Production Planner</a> to run one.</div>`}
        </div>
        <div class="card"><h3>⚠ Raw material reorder alerts</h3>
          ${d.low_stock && d.low_stock.length ? `<table><tr><th>Material</th><th>Stock</th><th>Reorder at</th></tr>
            ${d.low_stock.map((m) => `<tr><td><b>${esc(m.code)}</b> ${esc(m.name)}</td><td>${WW.num(m.stock_qty)} ${esc(m.uom)}</td><td>${WW.num(m.reorder_level)}</td></tr>`).join("")}</table>`
            : `<div class="empty">All raw materials are above reorder level. ✅</div>`}
        </div></div>`;
    } else if (d.workspace === "retailer") {
      kpis = `
        <div class="card kpi"><div class="k-label">Designs stocked</div><div class="k-value">${d.designs_stocked}</div><div class="k-sub">at your store</div></div>
        <div class="card kpi"><div class="k-label">Units on hand</div><div class="k-value">${WW.num(d.stock_units)}</div><div class="k-sub">retail stock</div></div>
        <div class="card kpi ${d.low_stock.length ? "warn" : ""}"><div class="k-label">At / below reorder level</div><div class="k-value">${d.low_stock.length}</div><div class="k-sub">${d.low_stock.map((x) => esc(x.code)).slice(0, 4).join(", ") || "none"}</div></div>
        <div class="card kpi"><div class="k-label">Demand entries (30d)</div><div class="k-value">${d.demand_entries_30d}</div><div class="k-sub">sales, enquiries, pre-orders…</div></div>
        <div class="card kpi"><div class="k-label">Open pre-orders (30d)</div><div class="k-value">${WW.num(d.open_preorders)}</div><div class="k-sub">confirmed customer orders</div></div>
        <div class="card kpi"><div class="k-label">POS today</div><div class="k-value">${WW.inr(d.pos_today_revenue)}</div><div class="k-sub">${d.pos_today_bills} bill(s) · confidential to you</div></div>`;
      extra = `<div class="card" style="margin-top:16px;${d.slow_moving_stock && d.slow_moving_stock.length ? "border-color:#fca5a5;background:rgba(220,38,38,.06)" : ""}">
        <h3>☠ Unsold-stock watch (your shelves)</h3>
        <p class="muted small" style="margin-top:0">Dead-Stock Elimination starts at retail: designs you stocked but have not sold in 90 days. Don’t reorder these — report them on the Demand Board so weavers stop making them.</p>
        ${d.slow_moving_stock && d.slow_moving_stock.length ? `<table><tr><th>Design</th><th class="num">Units unsold</th><th>Suggested action</th></tr>
          ${d.slow_moving_stock.map((x) => `<tr><td><b>${esc(x.code)}</b> ${esc(x.name)}</td><td class="num">${x.qty_on_hand}</td><td class="small">No reorder; consider promotion / return discussion with weaver</td></tr>`).join("")}</table>
          <p class="small"><b>${WW.num(d.slow_moving_units)} units</b> are slow-moving at your store.</p>`
          : `<div class="empty">Everything you stock has sold in the last 90 days ✅</div>`}
      </div>
      <div class="card" style="margin-top:16px"><h3>How your data is shared</h3>
        <p class="muted" style="line-height:1.65">Quantities you submit (sales, enquiries, pre-orders, stock) feed <b>aggregated</b> demand intelligence — combined across consenting retailers, never shown per-retailer to manufacturers. Your <b>identity</b> is visible only with your consent. Retail prices, profit margins, discounts and revenue in POS <b>never</b> leave your Confidential Vault. Manage this anytime in <a href="#governance">Community &amp; Governance</a>.</p>
        <div class="actions"><a class="btn primary" href="#demand">＋ Submit today’s demand update</a><a class="btn" href="#pos">Open POS billing</a></div></div>`;
    } else {
      kpis = `
        <div class="card kpi"><div class="k-label">Organisations</div><div class="k-value">${d.organisations}</div><div class="k-sub">${d.manufacturers} manufacturers · ${d.retailers} retailers</div></div>
        <div class="card kpi"><div class="k-label">Catalogue designs</div><div class="k-value">${d.designs}</div><div class="k-sub">participating producer groups</div></div>
        <div class="card kpi ${d.pending_validations ? "warn" : ""}"><div class="k-label">Demand awaiting validation</div><div class="k-value">${d.pending_validations}</div><div class="k-sub"><a href="#governance">review queue →</a></div></div>
        <div class="card kpi ${d.open_corrections ? "warn" : ""}"><div class="k-label">Open corrections</div><div class="k-value">${d.open_corrections}</div><div class="k-sub">community data quality</div></div>
        <div class="card kpi ${d.open_feedback ? "warn" : ""}"><div class="k-label">Open feedback</div><div class="k-value">${d.open_feedback}</div><div class="k-sub">governance inbox</div></div>`;
      extra = `<div class="notice blue" style="margin-top:16px"><b>Steward role.</b> You oversee validation, corrections and feedback for the commons. You never use retailer confidential pricing/revenue to advantage any manufacturer — intelligence stays aggregated across consenting retailers.</div>`;
    }
    const mission = `<div class="notice green" style="margin-bottom:16px"><b>🎯 Weavewise core mission: Textile Intelligence &amp; Dead-Stock Elimination.</b>
      Retailer sales, enquiries, pre-orders and stock are validated and aggregated into shared demand intelligence, so weavers produce <b>what sells</b> — and stop making what doesn’t, before dead stock accumulates. POS, accounting, payroll and purchasing exist to support that intelligence loop.
      <span style="white-space:nowrap">&nbsp; <a href="#intelligence"><b>View demand intelligence →</b></a></span></div>`;
    /* Business-style Home: business overview tiles, quick actions, recent transactions */
    const tileIcons = { sale: "↗", purchase: "↙", receive: "₹", pay: "◷" };
    const bizTiles = (d.business_tiles || []).length ? `<div class="grid kpis" style="margin-bottom:16px">
      ${d.business_tiles.map((t) => `<div class="card kpi biz-tile">
        <div class="biz-top"><span class="biz-ico ${esc(t.kind)}">${tileIcons[t.kind] || "₹"}</span><span class="k-label">${esc(t.label)}</span></div>
        <div class="k-value" style="font-size:24px">${WW.inr2(t.value)}</div></div>`).join("")}</div>` : "";
    const qaItems = [
      ...(WW.isRetailer() ? [["▤", "Sale Bill (POS)", "pos"], ["▣", "Demand Update", "demand"]] : []),
      ...(WW.isManufacturer() ? [["⬢", "Purchase Order", "raw"], ["▲", "Production Plan", "planner"]] : []),
      ["●●", "Parties", "parties"], ["⬣", "Items", "catalogue"],
      ["▦", "Day Book", "transactions"], ["↗", "Reports", "reports"],
      ...(WW.isSteward() ? [["⬢", "Validation Queue", "governance"]] : []),
    ];
    const quickActions = `<div class="card" style="margin:16px 0"><h3>Quick actions</h3>
      <div class="qa-grid">${qaItems.map(([ico, label, route]) =>
        `<a class="qa-tile" href="#${route}"><span class="qa-ico">${ico}</span><span>${label}</span></a>`).join("")}</div></div>`;
    const recentTxns = (d.recent_transactions || []).length ? `<div class="card" style="margin-bottom:16px">
      <h3>Recent transactions <a class="small" href="#transactions" style="float:right">View Day Book →</a></h3>
      <table><tr><th>Date</th><th>Type</th><th>Description</th><th>Party</th><th class="num">Amount</th></tr>
      ${d.recent_transactions.map((t) => `<tr><td>${esc(t.date)}</td><td><span class="badge tx-${esc(t.type)}">${esc(t.type)}</span></td>
        <td>${esc(t.description)}</td><td>${esc(t.party)}</td>
        <td class="num">${t.amount == null ? (t.qty == null ? "—" : WW.num(t.qty) + " units") : WW.inr2(t.amount)}</td></tr>`).join("")}</table></div>` : "";
    /* UI-Kit dashboard: masthead + floating cards (donut | top items | totals) */
    const totals = d.intel_totals || { confirmed: 0, indicative: 0, retail_stock: 0, retailers: 0 };
    const kitTitle = WW.isSteward() ? "Commons Overview"
      : WW.isRetailer() ? "Sales Overview" : "Demand & Production Overview";
    const kitPeriod = localStorage.getItem("ww_intel_window") || "90";
    const topRows = (d.top_designs || []).length ? d.top_designs.map((t) => `
      <a class="kit-item-row" href="#intelligence">
        <span class="kit-thumb">${WW.swatch(t.colors, 46)}</span>
        <span class="kit-item-main"><b>${esc(t.label)}</b>
        <small><span class="kit-catdot"></span>${esc(t.weave || "")} · ${esc((t.colors || []).join(" / "))}</small></span>
        <span class="kit-item-val"><b>${WW.num(t.confirmed)}</b><small>confirmed · ${t.stock} in stock</small></span>
      </a>`).join("") : WW.empty("No aggregated demand yet — retailers submit updates on the Demand Board.");
    const statRows = [
      ["k1", "▲", "Confirmed demand (90d)", WW.num(totals.confirmed) + " units", "sales + pre-orders"],
      ["k2", "●", "Indicative demand (90d)", WW.num(totals.indicative) + " units", "enquiries only"],
      ["k3", "■", "In retail stock now", WW.num(totals.retail_stock) + " units", "across top designs"],
      ["k4", "◆", "Retailers contributing", String(totals.retailers), "consenting, active"],
    ].map(([cls, ico, label, val, sub]) => `<div class="kit-stat-row">
      <span class="kit-stat-ico ${cls}">${ico}</span>
      <span class="kit-stat-main"><small>${label}</small><b>${val}</b></span>
      <span class="muted small">${sub}</span></div>`).join("");
    const kitDash = `<section class="kit-masthead">
      <div class="kit-mast-top">
        <div>
          <div class="kit-brandrow"><img src="/icon.png" alt="Weavewise"><span class="kit-brandname">Weavewise</span></div>
          <div class="kit-title">${kitTitle}</div>
          <p class="kit-sub">Textile Intelligence &amp; Dead-Stock Elimination — aggregated, consent-based demand from participating retailers. Weave what sells; stop what doesn’t.</p>
        </div>
        <label class="kit-period"><span class="kit-period-text">Period</span><select id="kitPeriod" aria-label="Intelligence period">
          <option value="30" ${kitPeriod === "30" ? "selected" : ""}>Last 30 days</option>
          <option value="90" ${kitPeriod === "90" ? "selected" : ""}>Last 3 months</option>
          <option value="180" ${kitPeriod === "180" ? "selected" : ""}>Last 6 months</option>
        </select></label>
      </div>
      <nav class="kit-tabs" aria-label="Dashboard views">
        <a class="kit-tab active" href="#dashboard">Overview</a>
        <a class="kit-tab" href="#intelligence">Textile Intelligence</a>
        <a class="kit-tab" href="#transactions">Day Book</a>
      </nav>
    </section>
    <div class="kit-cards">
      <div class="kit-card"><div class="kit-card-label">Demand mix · sales / pre-orders / enquiries (90d)</div>${WW.donutChart([
        { label: "Sales", value: totals.sales || 0, color: "#1529BC" },
        { label: "Pre-orders", value: totals.preorders || 0, color: "#FF8F6F" },
        { label: "Enquiries", value: totals.enquiries || 0, color: "#F5C600" },
      ])}</div>
      <div class="kit-card"><div class="kit-card-label">Top designs by confirmed demand</div>${topRows}</div>
      <div class="kit-card"><div class="kit-card-label">Intelligence summary</div>${statRows}</div>
    </div>`;
    return `${WW.user.is_demo_account ? `<div class="notice amber">🧪 <b>Demo account.</b> You are signed in with the fixed default demo password. Demo accounts cannot manage user accounts or change their password/email — register a real organisation for full control.</div>` : ""}${kitDash}${bizTiles}${FLOW}<div class="grid kpis">${kpis}</div>${quickActions}${recentTxns}${extra}`;
  };
  WW.binders.dashboard = async () => {
    const sel = $("#kitPeriod");
    if (sel) sel.addEventListener("change", () => {
      try { localStorage.setItem("ww_intel_window", sel.value); } catch (e) {}
      location.hash = "intelligence";
    });
  };

  /* ---------------- 1 · Catalogue ---------------- */
  let catalogueData = { designs: [], categories: [] };
  let selectedDesignId = null;
  WW.Views.catalogue = async () => {
    catalogueData = await WW.loadDesigns();
    const canWrite = WW.perm("catalogue_write");
    return `
    <div class="toolbar">
      <div class="grow"><label>Search designs<input id="catSearch" type="search" placeholder="Search by design, fabric or category…"></label></div>
      <label>Category<select id="catCategory"><option value="">All categories</option>${catalogueData.categories.map((c) => `<option>${esc(c)}</option>`).join("")}</select></label>
      ${canWrite ? `<button class="btn primary" id="catNewBtn">＋ Register design</button>` : ""}
    </div>
    <div class="grid" style="grid-template-columns:1.6fr 1fr;align-items:start">
      <div><div class="design-grid" id="catGrid"></div></div>
      <div id="catDetail"></div>
    </div>
    <div id="catFormWrap" class="hidden" style="margin-top:16px"></div>
    ${canWrite ? `<div class="card" style="margin-top:16px"><h3>⬆ Bulk import items (CSV)</h3>
      <p class="muted small">Business-style bulk import. One design per line, comma-separated:<br>
      <code>code,name,fabric,weave,wholesale_price,moq,lead_time_days,hsn,colours(| separated)</code><br>
      e.g. <code>WW-D200,Indigo Stripe,Cotton,Ikat,650,25,21,5208,Indigo|White</code></p>
      <label>Paste CSV<textarea id="bulkCsv" rows="5" placeholder="WW-D200,Indigo Stripe,Cotton (Handloom),Ikat,650,25,21,5208,Indigo|White&#10;WW-D201,Temple Gold,Cotton-Silk,Temple Border,820,20,14,5209,Mustard|Maroon"></textarea></label>
      <div class="actions"><button class="btn primary" type="button" id="bulkImportBtn">Import designs</button>
      <span class="muted small" id="bulkMsg"></span></div></div>` : ""}`;
  };
  WW.binders.catalogue = async () => {
    const drawGrid = () => {
      const s = ($("#catSearch").value || "").toLowerCase();
      const cat = $("#catCategory").value;
      const rows = catalogueData.designs.filter((d) =>
        (!cat || d.weave === cat) && (!s || (d.code + " " + d.name + " " + d.fabric + " " + d.weave).toLowerCase().includes(s)));
      $("#catGrid").innerHTML = rows.length ? rows.map((d) => `
        <button type="button" class="design-card ${d.id === selectedDesignId ? "selected" : ""}" data-id="${d.id}">
          ${d.image_path ? `<img class="design-img" src="/${esc(d.image_path)}" alt="${esc(d.name)}">` : WW.swatch(d.colors)}
          <div class="dc-body"><span class="dc-code">${esc(d.code)}</span>
            <div class="dc-name">${esc(d.name)}</div>
            ${d.status === "active" ? WW.badge("Active", "green") : WW.badge(d.status, "grey")}
            <div class="muted small" style="margin-top:6px">${esc(d.fabric)} · ${esc(d.weave)} · ${esc((d.colors || []).join(" / "))}</div>
            <div class="small" style="margin-top:4px">Wholesale ${d.wholesale_price == null ? "Private" : WW.inr(d.wholesale_price) + "/pc"} · MOQ ${d.moq} · ${d.lead_time_days} days</div>
          </div></button>`).join("")
        : `<div class="empty">No designs match. Try another search.</div>`;
      $$("#catGrid .design-card").forEach((c) => c.addEventListener("click", () => { selectedDesignId = +c.dataset.id; drawGrid(); drawDetail(); }));
    };
    const drawDetail = () => {
      const d = catalogueData.designs.find((x) => x.id === selectedDesignId) || catalogueData.designs[0];
      if (!d) { $("#catDetail").innerHTML = `<div class="card">${WW.empty("No designs yet. Manufacturers can register the first design.")}</div>`; return; }
      selectedDesignId = d.id;
      const mine = WW.isManufacturer() && d.org_id === WW.user.org_id;
      $("#catDetail").innerHTML = `<div class="card">
        ${d.image_path ? `<img class="design-img tall" src="/${esc(d.image_path)}" alt="${esc(d.name)}">` : WW.swatch(d.colors, 150)}
        <h2 style="margin-top:14px">${esc(d.code)}<br>${esc(d.name)}</h2>
        ${d.status === "active" ? WW.badge("● Active", "green") : WW.badge(esc(d.status), "grey")}
        <dl class="kv">
          <dt>Design ID</dt><dd>${esc(d.code)}</dd>
          <dt>Design name</dt><dd>${esc(d.name)}</dd>
          <dt>Fabric</dt><dd>${esc(d.fabric)}</dd>
          <dt>Category / weave</dt><dd>${esc(d.weave)}</dd>
          <dt>Finish</dt><dd>${esc(d.finish || "—")}</dd>
          <dt>Colour</dt><dd>${esc((d.colors || []).join(" / "))}</dd>
          <dt>Producer</dt><dd>${esc(d.manufacturer || "")}</dd>
          <dt>MOQ (pieces)</dt><dd>${d.moq}</dd>
          <dt>Lead time</dt><dd>${d.lead_time_days} days</dd>
          <dt>Indicative wholesale</dt><dd>${d.wholesale_price == null ? "Private (other manufacturers’ pricing stays confidential)" : WW.inr(d.wholesale_price) + " per piece"}</dd>
          <dt>Availability</dt><dd><span class="dot"></span>${esc(d.availability)}</dd>
        </dl>
        ${d.description ? `<p class="muted" style="line-height:1.6">${esc(d.description)}</p>` : ""}
        <div class="actions">
          <button class="btn" type="button" data-barcode="${d.id}">▦ Barcodes</button>
          ${mine ? `<button class="btn" id="catEditBtn">✎ Edit design</button>` : ""}
          ${WW.isRetailer() ? `<a class="btn primary" href="#demand">Report demand for this design</a>` : ""}
          ${WW.isManufacturer() ? `<a class="btn" href="#planner">Plan production</a>` : ""}
        </div>
        <div id="catNotes">${WW.notesHtml ? WW.notesHtml("design", d.id) : ""}</div></div>`;
      const eb = $("#catEditBtn");
      if (eb) eb.addEventListener("click", () => showForm(d));
      const bb = $("#catDetail [data-barcode]");
      if (bb) bb.addEventListener("click", () => WW.openBarcodeModal(d));
      if (WW.bindNotes) WW.bindNotes($("#catDetail"));
    };
    const showForm = (d) => {
      d = d || {};
      const w = $("#catFormWrap");
      w.classList.remove("hidden");
      w.innerHTML = `<div class="card"><h3>${d.id ? "Edit" : "Register"} textile design</h3>
        <form id="catForm"><div class="form-grid">
          <label>Custom product code<input name="code" value="${esc(d.code || "")}" placeholder="WW-D131">
          <small class="muted" style="display:block;margin-top:4px;font-weight:400">Your own code (2–30 letters/numbers/-/_). Leave blank on a new design to auto-generate the next WW-###.</small></label>
          ${d.id ? "" : `<button class="btn small" type="button" id="codeGenBtn" style="margin:-4px 0 10px">✦ Generate code</button>`}
          <label>Design name<input name="name" required value="${esc(d.name || "")}" placeholder="Ikat Ripple"></label>
          <label>Fabric<input name="fabric" value="${esc(d.fabric || "Cotton (Handloom)")}" placeholder="Cotton (Handloom)"></label>
          <label>Category (weave)<input name="weave" value="${esc(d.weave || "")}" placeholder="Ikat"></label>
          <label>HSN code<input name="hsn" value="${esc(d.hsn || "")}" placeholder="5208"></label>
          <label>Colours (comma separated)<input name="colors" value="${esc((d.colors || []).join(", "))}" placeholder="Maroon, Ivory"></label>
          <label>Finish<input name="finish" value="${esc(d.finish || "")}"></label>
          <label>Wholesale price ₹/piece<input name="wholesale_price" type="number" min="0" value="${d.wholesale_price || ""}"></label>
          <label>MOQ (pieces)<input name="moq" type="number" min="1" value="${d.moq || 25}"></label>
          <label>Lead time (days)<input name="lead_time_days" type="number" min="1" value="${d.lead_time_days || 21}"></label>
          <label>Availability<select name="availability">
            ${["Available", "Made to order", "Limited"].map((a) => `<option ${d.availability === a ? "selected" : ""}>${a}</option>`).join("")}</select></label>
          <label>Status<select name="status">
            ${["active", "archived"].map((a) => `<option ${d.status === a ? "selected" : ""}>${a}</option>`).join("")}</select></label>
        </div>
        <label>Product photo (PNG/JPG/WebP, max 2 MB)<input type="file" id="catPhoto" accept="image/png,image/jpeg,image/webp">
          <small class="muted" style="display:block;margin-top:4px;font-weight:400">Shown on the catalogue card and detail page instead of the woven pattern.</small></label>
        <div style="display:flex;gap:12px;align-items:center;margin-bottom:12px">
          <img id="catPhotoPreview" class="photo-preview ${d.image_path ? "" : "hidden"}" src="${d.image_path ? "/" + esc(d.image_path) : ""}" alt="Product photo preview">
          ${d.image_path ? `<button class="btn small danger" type="button" id="catPhotoRemove">Remove photo</button>` : ""}
        </div>
        <label>Description<textarea name="description" placeholder="Weave, yarn, story of the design…">${esc(d.description || "")}</textarea></label>
        <div class="actions"><button class="btn primary" type="submit">Save design</button>
        <button class="btn" type="button" id="catCancel">Cancel</button></div></form></div>`;
      $("#catCancel").addEventListener("click", () => w.classList.add("hidden"));
      const genBtn = $("#codeGenBtn");
      if (genBtn) genBtn.addEventListener("click", () => {
        const nums = WW.designsCache.filter((x) => x.org_id === WW.user.org_id)
          .map((x) => parseInt((String(x.code).match(/(\d+)$/) || [])[1]) || 0);
        const next = "WW-" + String((nums.length ? Math.max(...nums) : 0) + 1).padStart(3, "0");
        const codeInput = document.querySelector('#catForm input[name="code"]');
        if (codeInput) codeInput.value = next;
      });
      const photoInput = $("#catPhoto");
      if (photoInput) photoInput.addEventListener("change", () => {
        const file = photoInput.files[0];
        const prev = $("#catPhotoPreview");
        if (file && prev) { prev.src = URL.createObjectURL(file); prev.classList.remove("hidden"); }
      });
      const rmPhoto = $("#catPhotoRemove");
      if (rmPhoto) rmPhoto.addEventListener("click", async () => {
        try {
          await WW.api("DELETE", "/designs/" + d.id + "/photo");
          WW.toast("Product photo removed.");
          WW.render("catalogue");
        } catch (err) { WW.toast(esc(err.message), true); }
      });
      $("#catForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const f = new FormData(e.target);
        const payload = Object.fromEntries(f.entries());
        payload.colors = payload.colors.split(",").map((x) => x.trim()).filter(Boolean);
        try {
          let savedId = d.id;
          if (d.id) await WW.api("PUT", "/designs/" + d.id, payload);
          else { const created = await WW.api("POST", "/designs", payload); savedId = created.design.id; }
          const photoFile = $("#catPhoto") && $("#catPhoto").files[0];
          if (photoFile) {
            const dataUrl = await new Promise((resolve, reject) => {
              const reader = new FileReader();
              reader.onload = () => resolve(reader.result);
              reader.onerror = reject;
              reader.readAsDataURL(photoFile);
            });
            await WW.api("POST", "/designs/" + savedId + "/photo", { image_data: dataUrl });
          }
          WW.toast("Design saved to the catalogue.");
          WW.render("catalogue");
        } catch (err) { WW.toast(esc(err.message), true); }
      });
      w.scrollIntoView({ behavior: "smooth" });
    };
    const nb = $("#catNewBtn");
    if (nb) nb.addEventListener("click", () => showForm(null));
    const bulkBtn = $("#bulkImportBtn");
    if (bulkBtn) bulkBtn.addEventListener("click", async () => {
      const text = ($("#bulkCsv").value || "").trim();
      const msg = $("#bulkMsg");
      if (!text) { msg.textContent = "Paste CSV rows first."; return; }
      const lines = text.split(/\r?\n/).filter((l) => l.trim() && !/^\s*code\s*,/i.test(l));
      let ok = 0, fail = 0;
      bulkBtn.disabled = true;
      for (const line of lines) {
        const c = line.split(",").map((x) => x.trim());
        if (c.length < 5) { fail++; continue; }
        try {
          await WW.api("POST", "/designs", {
            code: c[0], name: c[1], fabric: c[2] || "", weave: c[3] || "",
            wholesale_price: parseFloat(c[4]) || 0, moq: parseInt(c[5]) || 25,
            lead_time_days: parseInt(c[6]) || 21, hsn: c[7] || "",
            colors: (c[8] || "").split("|").map((x) => x.trim()).filter(Boolean),
            availability: "Available", status: "active",
          });
          ok++;
        } catch (e) { fail++; }
      }
      bulkBtn.disabled = false;
      msg.textContent = `Imported ${ok} design(s)${fail ? `, ${fail} row(s) failed (check codes/duplicates)` : ""}.`;
      if (ok) { WW.toast(`Bulk import complete: ${ok} design(s) added.`); setTimeout(() => WW.render("catalogue"), 700); }
    });
    $("#catSearch").addEventListener("input", drawGrid);
    $("#catCategory").addEventListener("change", drawGrid);
    drawGrid(); drawDetail();
  };

  /* ---------------- 2 · Demand board ---------------- */
  WW.Views.demand = async () => {
    const designs = await WW.loadDesigns();
    let body = "";
    if (WW.isRetailer()) {
      const entries = (await WW.api("GET", "/demand")).entries;
      body = `
      <div class="grid two" style="align-items:start">
        <div class="card"><h3>Submit demand update</h3>
          <p class="muted small" style="margin-top:0">Confirmed sales and pre-orders are distinguished from enquiries throughout Weavewise. Your retail prices and margins are <b>never</b> part of this form.</p>
          <form id="demandForm">
            <div class="row2">
              <label>Design<select id="dmDesign" required>${WW.designOptions()}</select></label>
              <label>Entry date<input id="dmDate" type="date" value="${WW.today()}"></label>
            </div>
            <label>What are you reporting?
              <select id="dmType">
                <option value="sale">Units sold (completed sales) — confirmed</option>
                <option value="enquiry">Customer enquiries — indicative interest</option>
                <option value="preorder">Pre-orders (confirmed)</option>
                <option value="stock">Current stock on hand (snapshot)</option>
                <option value="reorder">Reorder requirement</option>
              </select></label>
            <div class="row2">
              <label>Quantity (units)<input id="dmQty" type="number" min="0" step="any" required placeholder="42"></label>
              <label>Channel<select id="dmChannel"><option>Store</option><option>Online</option><option>Exhibition</option></select></label>
            </div>
            <label>Retailer feedback (optional)<textarea id="dmNote" placeholder="Good response in maroon. Customers also asked for a navy colour option."></textarea></label>
            <div class="actions"><button class="btn" type="button" id="dmDraft">Save draft note</button>
            <button class="btn primary" type="submit">Submit update</button></div>
            <p class="muted small" id="dmMsg"></p>
          </form>
        </div>
        <div class="card"><h3>Your submitted entries</h3><div id="dmList">
          ${entries.length ? `<div style="max-height:560px;overflow:auto"><table><tr><th>Date</th><th>Design</th><th>Type</th><th class="num">Qty</th><th>Status</th><th></th></tr>
            ${entries.map((e) => `<tr><td>${esc(e.entry_date)}</td><td><b>${esc(e.design_code)}</b><br><span class="muted small">${esc(e.design_name)}</span></td>
              <td>${esc(e.entry_type)}</td><td class="num">${WW.num(e.qty)}</td><td>${WW.statusBadge(e.status)}</td>
              <td><button class="btn small" data-edit="${e.id}">Edit</button></td></tr>`).join("")}</table></div>`
            : WW.empty("No entries yet. Submit your first sales / enquiry update.")}
        </div></div>
      </div>`;
    } else if (WW.isSteward()) {
      const entries = (await WW.api("GET", "/demand?status=submitted")).entries;
      const all = (await WW.api("GET", "/demand")).entries;
      body = `<div class="notice amber"><b>Validation queue.</b> Submitted entries are counted in aggregates but clearly labelled until you validate them. Reject entries with your note if they look incorrect.</div>
      <div class="card"><h3>Entries awaiting validation (${entries.length})</h3>
        ${entries.length ? `<table><tr><th>Retailer</th><th>Design</th><th>Type</th><th class="num">Qty</th><th>Date</th><th>Note</th><th>Action</th></tr>
          ${entries.map((e) => `<tr><td>${esc(e.retailer_name)}</td><td><b>${esc(e.design_code)}</b></td><td>${esc(e.entry_type)}</td>
            <td class="num">${WW.num(e.qty)}</td><td>${esc(e.entry_date)}</td><td class="muted">${esc(e.note)}</td>
            <td style="white-space:nowrap"><button class="btn small good" data-val="${e.id}">Validate</button>
            <button class="btn small danger" data-rej="${e.id}">Reject</button></td></tr>`).join("")}</table>`
          : WW.empty("Queue is clear. ✅")}
      </div>
      <div class="card" style="margin-top:16px"><h3>All demand entries (${all.length})</h3>
        ${all.length ? `<table><tr><th>Retailer</th><th>Design</th><th>Type</th><th class="num">Qty</th><th>Status</th></tr>
          ${all.slice(0, 60).map((e) => `<tr><td>${esc(e.retailer_name)}</td><td><b>${esc(e.design_code)}</b></td><td>${esc(e.entry_type)}</td><td class="num">${WW.num(e.qty)}</td><td>${WW.statusBadge(e.status)}</td></tr>`).join("")}</table>` : WW.empty("No entries yet.")}</div>`;
    } else {
      body = `<div class="notice blue"><b>Manufacturers see demand in aggregated form.</b> Individual retailer entries are intentionally not shown here — see <a href="#intelligence">Shared Demand Intelligence</a> for consent-based aggregates across retailers (shown from the first contributing retailer), and the <a href="#planner">Production Planner</a> for suggested quantities with explanations.</div>
      <div class="card"><h3>Your designs’ aggregated demand (last 90 days)</h3><div id="dmAgg">${WW.empty("Loading…")}</div></div>`;
    }
    return body;
  };
  WW.binders.demand = async () => {
    const form = $("#demandForm");
    if (form) {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const r = await WW.api("POST", "/demand", {
            design_id: +$("#dmDesign").value, entry_type: $("#dmType").value,
            qty: +$("#dmQty").value, entry_date: $("#dmDate").value,
            channel: $("#dmChannel").value, note: $("#dmNote").value.trim(),
          });
          WW.toast(esc(r.message || "Demand update submitted."));
          WW.render("demand");
        } catch (err) { WW.toast(esc(err.message), true); }
      });
      $("#dmDraft").addEventListener("click", () => { $("#dmMsg").textContent = "Draft kept in this form — press Submit update when ready."; });
      $$("[data-edit]").forEach((b) => b.addEventListener("click", () => {
        WW.modal(`<h3>Edit demand entry</h3><form id="editForm">
          <label>Quantity<input id="edQty" type="number" min="0" step="any" required></label>
          <label>Note<textarea id="edNote" placeholder="Why the correction?"></textarea></label>
          <div class="actions"><button class="btn primary" type="submit">Save</button><button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div></form>`);
        $("#editForm").addEventListener("submit", async (ev) => {
          ev.preventDefault();
          try { await WW.api("PUT", "/demand/" + b.dataset.edit, { qty: +$("#edQty").value, note: $("#edNote").value }); WW.closeModal(); WW.toast("Entry updated and resubmitted for validation."); WW.render("demand"); }
          catch (err) { WW.toast(esc(err.message), true); }
        });
      }));
    }
    $$("[data-val],[data-rej]").forEach((b) => b.addEventListener("click", async () => {
      const id = b.dataset.val || b.dataset.rej;
      const status = b.dataset.val ? "validated" : "rejected";
      try { await WW.api("PUT", "/demand/" + id, { status, validation_note: status === "validated" ? "Checked by steward" : "Rejected - please resubmit with corrected figures" }); WW.toast("Entry " + status + "."); WW.render("demand"); }
      catch (err) { WW.toast(esc(err.message), true); }
    }));
    const aggBox = $("#dmAgg");
    if (aggBox) {
      const r = await WW.api("GET", "/intelligence?window_days=90&group_by=design").catch(() => null);
      aggBox.innerHTML = r && r.items.length ? `<table><tr><th>Design</th><th class="num">Confirmed</th><th class="num">Indicative</th><th class="num">In retail stock</th><th>Retailers contributing</th></tr>
        ${r.items.map((i) => `<tr><td><b>${esc(i.label)}</b></td><td class="num">${WW.num(i.confirmed_demand)}</td><td class="num">${WW.num(i.indicative_demand)}</td><td class="num">${i.retail_stock_on_hand}</td><td>${i.suppressed ? "Suppressed (&lt;2 retailers)" : i.contributing_retailers + (i.contributing_retailer_names.length ? " — " + esc(i.contributing_retailer_names.join(", ")) : "")}</td></tr>`).join("")}</table>`
        : WW.empty("No aggregated demand for your designs yet.");
    }
  };

  /* ---------------- 3 · Shared intelligence ---------------- */
  let intelState = { group: "design", window: +(localStorage.getItem("ww_intel_window") || 90), selected: null };
  WW.Views.intelligence = async () => {
    return `
    <section class="kit-masthead kit-masthead--small">
      <div class="kit-mast-top">
        <div>
          <div class="kit-brandrow"><img src="/icon.png" alt="Weavewise"><span class="kit-brandname">Weavewise</span></div>
          <div class="kit-title">Shared Demand Intelligence</div>
          <p class="kit-sub">Aggregated, consent-based demand signals from participating retailers — confirmed sales clearly separated from indicative enquiries.</p>
        </div>
      </div>
      <nav class="kit-tabs" aria-label="Dashboard views">
        <a class="kit-tab" href="#dashboard">Overview</a>
        <a class="kit-tab active" href="#intelligence">Textile Intelligence</a>
        <a class="kit-tab" href="#transactions">Day Book</a>
      </nav>
    </section>
    <div class="notice green">Aggregated, consent-based demand signals from participating retailers. <b>Confirmed demand</b> (sales + pre-orders) is shown separately from <b>indicative demand</b> (enquiries). Retail prices, margins and revenue are never included. Figures are shown from the first contributing retailer.</div>
    <div class="toolbar intel-toolbar">
      <div class="segmented" id="intelSeg">
        <button data-g="design" class="active">By Design</button><button data-g="category">By Category</button><button data-g="colour">By Colour</button>
      </div>
      <label class="intel-period">Period<select id="intelWindow" style="width:210px">
        <option value="30">Last 30 days</option><option value="90" selected>Last 3 months (90 days)</option><option value="180">Last 6 months (180 days)</option></select></label>
    </div>
    <div id="intelBody">${WW.empty("Loading aggregated intelligence…")}</div>`;
  };
  WW.binders.intelligence = async () => {
    intelState.window = +(localStorage.getItem("ww_intel_window") || intelState.window || 90);
    const winSel = $("#intelWindow");
    if (winSel) winSel.value = String(intelState.window);
    const segBtns = $$("#intelSeg button");
    let lastData = null;
    // View chart presents the design's data as a wide tile in front of the
    // page (modal) — no scrolling up to find the in-page chart.
    const designTile = (sel) => {
      if (!sel || sel.suppressed) return;
      $("#modalCard").classList.add("chart-tile");
      WW.modal(`<div class="card-head"><h3 style="margin:0">Demand for ${esc(sel.label)}</h3>
        <button class="btn small" type="button" onclick="WW.closeModal()">✕ Close</button></div>
        <div class="grid kpis" style="margin-bottom:16px">
          <div class="card kpi"><div class="k-label">Confirmed demand (sales + pre-orders)</div><div class="k-value">${WW.num(sel.confirmed_demand)} <span style="font-size:16px">units</span></div></div>
          <div class="card kpi"><div class="k-label">Indicative demand (enquiries)</div><div class="k-value">${WW.num(sel.indicative_demand)} <span style="font-size:16px">units</span></div></div>
          <div class="card kpi"><div class="k-label">Contributing retailers</div><div class="k-value">${sel.contributing_retailers}</div><div class="k-sub">${esc(sel.contributing_retailer_names.join(", ") || "Identities withheld by consent")}</div></div>
          <div class="card kpi"><div class="k-label">In retail stock now</div><div class="k-value">${sel.retail_stock_on_hand}</div><div class="k-sub">across contributing retailers</div></div>
        </div>
        <div class="grid two" style="align-items:start">
          <div><h4 style="margin:0 0 8px">Monthly demand (all retailers)</h4>${WW.barChart(sel.monthly_series)}</div>
          <div><h4 style="margin:0 0 8px">Trend — confirmed vs indicative</h4>${WW.lineChart(sel.monthly_series)}</div>
        </div>
        <div class="actions"><button class="btn primary" type="button" onclick="WW.closeModal()">Close</button></div>`);
    };
    const load = async () => {
      const r = await WW.api("GET", `/intelligence?window_days=${intelState.window}&group_by=${intelState.group}`);
      lastData = r;
      const sup = r.items.filter((i) => i.suppressed).length;
      const totC = r.items.reduce((a, i) => a + (i.confirmed_demand || 0), 0);
      const totI = r.items.filter((i) => !i.suppressed).reduce((a, i) => a + (i.indicative_demand || 0), 0);
      const totSeg = (k) => r.items.filter((i) => !i.suppressed).reduce((a, i) => a + (i[k] || 0), 0);
      const retailers = Math.max(0, ...r.items.map((i) => i.contributing_retailers || 0));
      let chartHtml = "";
      if (intelState.group === "design") {
        const sel = r.items.find((i) => i.design_id === intelState.selected) || r.items.find((i) => !i.suppressed) || r.items[0];
        if (sel) {
          intelState.selected = sel.design_id;
          chartHtml = `<div class="card" style="margin-bottom:16px">
            <h3>Demand for ${esc(sel.label)} ${sel.suppressed ? WW.badge("No demand reported yet", "amber") : ""}</h3>
            ${sel.suppressed ? `<p class="muted">No retailer has reported this design in the selected window yet.</p>` : `
            <div class="grid kpis" style="margin-bottom:8px">
              <div class="kpi"><div class="k-label">Confirmed demand (sales + pre-orders)</div><div class="k-value">${WW.num(sel.confirmed_demand)} <span style="font-size:16px">units</span></div></div>
              <div class="kpi"><div class="k-label">Indicative demand (enquiries)</div><div class="k-value">${WW.num(sel.indicative_demand)} <span style="font-size:16px">units</span></div></div>
              <div class="kpi"><div class="k-label">Contributing retailers</div><div class="k-value">${sel.contributing_retailers}</div><div class="k-sub">${esc(sel.contributing_retailer_names.join(", ") || "Identities withheld by consent")}</div></div>
              <div class="kpi"><div class="k-label">In retail stock now</div><div class="k-value">${sel.retail_stock_on_hand}</div><div class="k-sub">across contributing retailers</div></div>
            </div>
            <h3 style="margin-top:14px">Monthly demand (all retailers)</h3>${WW.barChart(sel.monthly_series)}
            <h3 style="margin-top:18px">Trend — confirmed vs indicative</h3>${WW.lineChart(sel.monthly_series)}`}
          </div>`;
        }
      }
      let graphicsHtml = "";
      if (intelState.group === "design") {
        const top = r.items.filter((i) => !i.suppressed).slice().sort((a, b) => b.confirmed_demand - a.confirmed_demand).slice(0, 5);
        graphicsHtml = `<div class="grid two" style="margin-bottom:16px">
          <div class="card"><h3>Demand mix - sales / pre-orders / enquiries</h3>${WW.donutChart([
            { label: "Sales", value: totSeg("sales"), color: "#1529BC" },
            { label: "Pre-orders", value: totSeg("preorders"), color: "#FF8F6F" },
            { label: "Enquiries", value: totSeg("enquiries"), color: "#F5C600" },
          ])}</div>
          <div class="card"><h3>Top 5 designs by confirmed demand</h3>
            ${WW.hBars(top, (i) => i.label, (i) => i.confirmed_demand)}
            <p class="muted small" style="margin-top:8px">Units in window across consenting retailers. Indicative enquiries are ranked separately in the table below.</p></div>
        </div>`;
      }
      const table = r.items.length ? `<div class="card"><h3>${intelState.group === "design" ? "All designs" : "Aggregated by " + intelState.group} — last ${intelState.window} days</h3>
        <div style="overflow:auto"><table><tr><th>${intelState.group === "design" ? "Design" : esc(intelState.group)}</th>
          <th class="num">Confirmed</th><th class="num">Indicative</th><th class="num">Sales</th><th class="num">Pre-orders</th><th class="num">Enquiries</th><th class="num">Retail stock</th><th>Retailers</th><th></th></tr>
        ${r.items.map((i) => `<tr>
          <td><b>${esc(i.label)}</b>${i.designs ? `<br><span class="muted small">${esc(i.designs.join(", "))}</span>` : ""}</td>
          ${i.suppressed ? `<td colspan="6"><span class="badge amber">No contributing retailers yet</span></td><td>—</td><td></td>` : `
          <td class="num"><b>${WW.num(i.confirmed_demand)}</b></td><td class="num">${WW.num(i.indicative_demand)}</td>
          <td class="num">${WW.num(i.sales)}</td><td class="num">${WW.num(i.preorders)}</td><td class="num">${WW.num(i.enquiries)}</td>
          <td class="num">${i.retail_stock_on_hand}</td><td>${i.contributing_retailers}${i.contributing_retailer_names && i.contributing_retailer_names.length ? `<br><span class="muted small">${esc(i.contributing_retailer_names.join(", "))}</span>` : ""}</td>
          <td>${intelState.group === "design" ? `<button class="btn small" data-chart="${i.design_id}">View chart</button>` : ""}</td>`}
        </tr>`).join("")}</table></div></div>`
        : `<div class="card">${WW.empty("No demand data in this window yet.")}</div>`;
      $("#intelBody").innerHTML = `
        <div class="grid kpis" style="margin-bottom:16px">
          <div class="card kpi"><div class="k-label">Total confirmed demand</div><div class="k-value">${WW.num(totC)}</div><div class="k-sub">units in window</div></div>
          <div class="card kpi"><div class="k-label">Total indicative demand</div><div class="k-value">${WW.num(totI)}</div><div class="k-sub">enquiries in window</div></div>
          <div class="card kpi"><div class="k-label">Contributing retailers</div><div class="k-value">${retailers}</div><div class="k-sub">consenting, active in window</div></div>
          <div class="card kpi"><div class="k-label">Items with no data</div><div class="k-value">${sup}</div><div class="k-sub">no retailer reports yet</div></div>
        </div>${chartHtml}${graphicsHtml}${table}
        <div class="notice blue" style="margin-top:16px"><b>Data coverage &amp; limitations</b>
          <ul style="margin:6px 0 0;padding-left:20px;line-height:1.65">
            <li>Based on consenting, active retailers in the selected window.</li>
            <li>Indicative demand is expressed interest, not confirmed orders — incentives differ.</li>
            <li>Insights are directional and should be used with on-ground knowledge and producer judgement.</li>
            <li>Retail identity is shown only where the retailer consented; quantities are always aggregated.</li>
          </ul></div>`;
      $$("[data-chart]").forEach((b) => b.addEventListener("click", () => {
        intelState.selected = +b.dataset.chart;
        const item = (lastData && lastData.items.find((i) => i.design_id === intelState.selected)) || null;
        designTile(item);
      }));
    };
    segBtns.forEach((b) => b.addEventListener("click", () => {
      segBtns.forEach((x) => x.classList.remove("active")); b.classList.add("active");
      intelState.group = b.dataset.g; load();
    }));
    $("#intelWindow").addEventListener("change", (e) => {
      intelState.window = +e.target.value;
      try { localStorage.setItem("ww_intel_window", String(intelState.window)); } catch (err) {}
      load();
    });
    await load();
  };

  /* ---------------- 4 · Production planner ---------------- */
  WW.Views.planner = async () => {
    if (!WW.isManufacturer()) return WW.guard("The Production Planner is a weaver/manufacturer workspace. Retailers contribute demand on the Demand Board; the steward oversees validation and governance.");
    const designs = await WW.loadDesigns();
    const mine = designs.designs.filter((d) => d.org_id === WW.user.org_id);
    const recs = (await WW.api("GET", "/recommendations")).recommendations;
    const prod = (await WW.api("GET", "/production")).production_orders;
    return `
    <div class="notice amber">⚠ <b>Advisory only:</b> this is a data-informed production suggestion based on shared market signals. <b>You decide what and how much to produce.</b> Weavewise uses transparent rules (shown below), not a black-box forecast.</div>
    <div class="card"><h3>Run a production suggestion</h3>
      <form id="planForm"><div class="form-grid">
        <label>Design<select id="plDesign">${mine.map((d) => `<option value="${d.id}">${esc(d.code)} — ${esc(d.name)} (MOQ ${d.moq}, lead ${d.lead_time_days}d)</option>`).join("")}</select></label>
        <label>Demand window<select id="plWindow"><option value="30">Last 30 days (next cycle)</option><option value="60">Last 60 days</option><option value="90">Last 90 days</option></select></label>
        <label>Your monthly capacity (units)<input id="plCapacity" type="number" min="0" value="80"></label>
      </div>
      <div class="actions"><button class="btn primary" type="submit">✦ Generate suggestion</button>
      <button class="btn" type="button" id="plBatchBtn">Run for all my designs</button>
      <a class="btn" href="#smartdesigner">✦ Open AI Smart Designer</a></div></form>
      <div id="planResult" style="margin-top:16px"></div>
      <div id="batchResult" style="margin-top:16px"></div>
      <div id="plannerCarbonStrip" style="margin-top:16px"></div>
    </div>
    <div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h3>Past suggestions &amp; your decisions</h3><div id="recList">
        ${recs.length ? `<table><tr><th>Design</th><th>Action</th><th>Range</th><th>Conf.</th><th>Your decision</th></tr>
          ${recs.map((r) => `<tr><td><b>${esc(r.code)}</b> ${esc(r.design_name)}</td><td>${esc(r.action)}</td><td>${r.suggested_min}–${r.suggested_max}</td><td>${esc(r.confidence)} (${r.score})</td><td>${WW.statusBadge(r.status)}${r.decision_qty ? `<br><span class="small muted">${r.decision_qty} units</span>` : ""}</td></tr>`).join("")}</table>`
          : WW.empty("No suggestions yet — run your first above.")}
      </div></div>
      <div class="card"><h3>Production orders &amp; QC batches</h3><div id="prodList">
        ${prod.length ? `<table><tr><th>PO</th><th>Design</th><th class="num">Qty</th><th>Due</th><th>Batch · QC</th><th>Status</th><th></th></tr>
          ${prod.map((p) => `<tr><td><b>${esc(p.po_no)}</b></td><td>${esc(p.design_code)} ${esc(p.design_name)}</td><td class="num">${p.qty}</td><td>${esc(p.due_date)}</td>
            <td>${p.batch_no ? `<b>${esc(p.batch_no)}</b> ${WW.badge(p.qc_status || "pending", p.qc_status === "passed" ? "green" : p.qc_status === "failed" ? "red" : p.qc_status === "hold" ? "amber" : "grey")}
              ${p.qc_status !== "passed" ? `<br><button class="btn small good" data-qc-pass="${p.batch_id}">QC pass</button> <button class="btn small danger" data-qc-fail="${p.batch_id}">Fail</button> <button class="btn small" data-qc-hold="${p.batch_id}">Hold</button>` : ""}` : "—"}</td>
            <td>${WW.statusBadge(p.status)}</td>
            <td style="white-space:nowrap">${p.status === "planned" ? `<button class="btn small" data-prod-start="${p.id}">Start</button>` : ""}
            ${p.status !== "completed" ? `<button class="btn small good" data-prod-done="${p.id}">Receive stock</button>` : ""}</td></tr>`).join("")}</table>`
          : WW.empty("No production orders yet. Accepting a suggestion creates one automatically.")}
      </div></div>
    </div>`;
  };
  WW.binders.planner = async () => {
    const form = $("#planForm");
    if (!form) return;
    WW.api("GET", "/planner/carbon?window_days=90").then((r) => {
      const strip = $("#plannerCarbonStrip");
      if (!strip) return;
      const t = r.totals;
      strip.innerHTML = `<div class="notice green" style="margin:0">🌿 <b>Carbon saved by not weaving dead stock:</b>
        <b>${t.co2e_saved_tonnes} tonnes CO₂e</b> avoided (${WW.num(t.avoided_units)} units · ${WW.num(t.water_saved_litres)} L water) in the last ${r.inputs.window_days} days.
        <span style="white-space:nowrap">&nbsp;<a href="#carboncalc"><b>Open Smart Carbon Calculator →</b></a></span></div>`;
    }).catch(() => {});
    const drawResult = (rec) => {
      const a = rec.aggregate || {};
      const confDots = rec.confidence === "High" ? "●●●○○" : rec.confidence === "Medium" ? "●●○○○" : "●○○○○";
      const actionBadge = rec.action === "STOP" ? WW.badge("STOP — do not produce", "red")
        : rec.action === "REDUCE" ? WW.badge("REDUCE — sell down stock first", "amber")
        : rec.action === "EXPLORE" ? WW.badge("EXPLORE — enquiries only", "blue")
        : rec.action === "INSUFFICIENT_DATA" ? WW.badge("INSUFFICIENT DATA", "grey")
        : WW.badge("PRODUCE", "green");
      $("#planResult").innerHTML = `<div class="card" style="background:rgba(13,148,136,.08);border-color:#86c9b8">
        <div style="display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center">
          <div><b style="font-size:17px">${esc(rec.code)} — ${esc(rec.name)}</b> &nbsp;${actionBadge}</div>
          <span class="muted">Confidence: <b>${esc(rec.confidence)}</b> <span style="color:var(--teal)">${confDots}</span> · score ${rec.score}/100 · lead time ~${rec.lead_time_days} days</span>
        </div>
        <div style="font-size:30px;font-weight:900;color:var(--teal-dark);margin:10px 0 2px">Suggested quantity range (next cycle): ${rec.suggested_min} – ${rec.suggested_max} units</div>
        <p style="line-height:1.65;margin:6px 0"><b>Explanation.</b> ${esc(rec.summary)}</p>
        <div class="grid kpis" style="margin:12px 0">
          <div class="kpi"><div class="k-label">Confirmed (sales + pre-orders)</div><div class="k-value" style="font-size:22px">${WW.num(a.confirmed_demand)}</div></div>
          <div class="kpi"><div class="k-label">Indicative (enquiries)</div><div class="k-value" style="font-size:22px">${WW.num(a.indicative_demand)}</div></div>
          <div class="kpi"><div class="k-label">In retail stock</div><div class="k-value" style="font-size:22px">${a.retail_stock_on_hand || 0}</div></div>
          <div class="kpi"><div class="k-label">Contributing retailers</div><div class="k-value" style="font-size:22px">${a.contributing_retailers || 0}</div><div class="k-sub">${esc((a.contributing_retailer_names || []).join(", "))}</div></div>
        </div>
        <details><summary class="muted small" style="cursor:pointer;font-weight:700">How this suggestion was calculated (transparent rules)</summary>
          <table style="margin-top:8px"><tr><th>Input</th><th>Value</th></tr>
          ${Object.entries(rec.rules || {}).map(([k, v]) => `<tr><td>${esc(k)}</td><td>${esc(String(v))}</td></tr>`).join("")}
          <tr><td>gross_need = monthly confirmed + 0.35 × monthly indicative; net = gross − 0.5 × stock; range = net ×0.85–1.15 rounded to MOQ, capped at capacity</td><td>—</td></tr></table></details>
        ${rec.status === "proposed" || !rec.status ? `
        <div class="actions" style="align-items:end">
          <button class="btn good" id="decAccept">✓ Accept (${rec.suggested_min}–${rec.suggested_max})</button>
          <label style="margin:0">Edit — set quantity<input id="decQty" type="number" min="0" value="${rec.suggested_max}" style="width:130px"></label>
          <button class="btn" id="decEdit">✎ Use my quantity</button>
          <button class="btn danger" id="decReject">✕ Reject (not for now)</button>
        </div>
        <label style="margin-top:10px">Decision note (optional)<input id="decNote" placeholder="e.g. yarn availability, artisan capacity, local commitments"></label>` : ""}
      </div>`;
      const decide = async (decision, qty) => {
        try {
          const r = await WW.api("POST", "/recommendations/" + rec.id + "/decide",
            { decision, qty: qty != null ? qty : undefined, note: ($("#decNote") || {}).value || "" });
          WW.toast(decision === "reject" ? "Suggestion rejected — no production created. Your judgement stands."
            : `Decision saved. Production order created for ${qty} units.`);
          WW.render("planner");
        } catch (e) { WW.toast(esc(e.message), true); }
      };
      const acc = $("#decAccept"); if (acc) acc.addEventListener("click", () => decide("accept", rec.suggested_max));
      const ed = $("#decEdit"); if (ed) ed.addEventListener("click", () => decide("edit", +$("#decQty").value));
      const rj = $("#decReject"); if (rj) rj.addEventListener("click", () => decide("reject", 0));
    };
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await WW.api("POST", "/recommendations/run", {
          design_id: +$("#plDesign").value, window_days: +$("#plWindow").value, capacity: +$("#plCapacity").value,
        });
        drawResult(r.recommendation);
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    const qcHandler = async (bid, status) => {
      try {
        await WW.api("POST", "/batches/" + bid + "/qc", { qc_status: status, qc_notes: "Marked from Production Planner" });
        WW.toast("Batch QC marked " + status + ".");
        WW.render("planner");
      } catch (err) { WW.toast(esc(err.message), true); }
    };
    $$("[data-qc-pass]").forEach((b) => b.addEventListener("click", () => qcHandler(b.dataset.qcPass, "passed")));
    $$("[data-qc-fail]").forEach((b) => b.addEventListener("click", () => qcHandler(b.dataset.qcFail, "failed")));
    $$("[data-qc-hold]").forEach((b) => b.addEventListener("click", () => qcHandler(b.dataset.qcHold, "hold")));
    const batchBtn = $("#plBatchBtn");
    if (batchBtn) batchBtn.addEventListener("click", async () => {
      const box = $("#batchResult");
      if (box) box.innerHTML = `<div class="empty">Running suggestions for all your designs…</div>`;
      const mine = (WW.designsCache || []).filter((d) => d.org_id === WW.user.org_id);
      const results = [];
      for (const d of mine) {
        try {
          const r = await WW.api("POST", "/recommendations/run", {
            design_id: d.id, window_days: +$("#plWindow").value, capacity: +$("#plCapacity").value,
          });
          results.push(r.recommendation);
        } catch (e) { /* skip design */ }
      }
      results.sort((a, b) => b.score - a.score);
      const totalMax = results.reduce((a, r) => a + (r.suggested_max || 0), 0);
      if (box) box.innerHTML = `<h3>Batch plan — all designs ranked</h3>
        <p class="muted small">${results.length} design(s) assessed · combined suggested maximum <b>${totalMax} units</b> this cycle. Accepting creates a production order + QC batch per design.</p>
        ${results.length ? `<table><tr><th>Design</th><th>Action</th><th>Range</th><th>Score</th><th>Confidence</th><th></th></tr>
          ${results.map((r) => `<tr><td><b>${esc(r.code)}</b> ${esc(r.name)}</td><td>${esc(r.action)}</td><td>${r.suggested_min}–${r.suggested_max}</td><td>${r.score}</td><td>${esc(r.confidence)}</td>
            <td style="white-space:nowrap"><button class="btn small good" data-batch-accept="${r.id}" data-batch-qty="${r.suggested_max}">Accept</button>
            <button class="btn small danger" data-batch-reject="${r.id}">Reject</button></td></tr>`).join("")}</table>`
          : WW.empty("No designs to assess.")}
        <div class="actions"><button class="btn" type="button" id="batchAcceptTop">Accept top-scoring design</button></div>`;
      const decideBatch = async (rid, decision, qty) => {
        try {
          await WW.api("POST", "/recommendations/" + rid + "/decide", { decision, qty });
          WW.toast(decision === "reject" ? "Suggestion rejected." : "Production order + QC batch created.");
          WW.render("planner");
        } catch (err) { WW.toast(esc(err.message), true); }
      };
      $$("[data-batch-accept]", box).forEach((b) => b.addEventListener("click", () => decideBatch(+b.dataset.batchAccept, "accept", +b.dataset.batchQty)));
      $$("[data-batch-reject]", box).forEach((b) => b.addEventListener("click", () => decideBatch(+b.dataset.batchReject, "reject", 0)));
      const topBtn = $("#batchAcceptTop");
      if (topBtn) topBtn.addEventListener("click", () => {
        const top = results.find((r) => r.action === "PRODUCE") || results[0];
        if (top) decideBatch(top.id, "accept", top.suggested_max);
      });
    });
    $$("[data-prod-start]").forEach((b) => b.addEventListener("click", async () => {
      await WW.api("POST", "/production/" + b.dataset.prodStart + "/status", { status: "in_progress" }); WW.render("planner");
    }));
    $$("[data-prod-done]").forEach((b) => b.addEventListener("click", async () => {
      try {
        await WW.api("POST", "/production/" + b.dataset.prodDone + "/receive", {});
        WW.toast("Finished stock received into inventory.");
        WW.render("planner");
      } catch (err) { WW.toast(esc(err.message), true); }
    }));
  };

  /* ---------------- AI Smart Designer (manufacturer concept studio) ---------------- */
  function sdHash(str) {
    let h = 2166136261;
    for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); }
    return h >>> 0;
  }
  function sdRand(seed) {
    let a = seed;
    return () => { a |= 0; a = (a + 0x6D2B79F5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  }
  function sdPattern(c, idx) {
    const hex = WW.colourHex || (() => "#888888");
    const b = hex(c.colors[0]), a = hex(c.colors[1] || "#FFFFFF"), s = hex(c.colors[2] || c.colors[0]);
    if (c.motif === "checks") {
      return `<div class="sd-pattern" style="background:repeating-linear-gradient(0deg, ${b}99 0 12px, transparent 12px 26px),repeating-linear-gradient(90deg, ${a}99 0 12px, transparent 12px 26px),${s}"></div>`;
    }
    if (c.motif === "stripes") {
      return `<div class="sd-pattern" style="background:repeating-linear-gradient(90deg, ${b} 0 16px, ${a} 16px 24px, ${s} 24px 32px)"></div>`;
    }
    if (c.motif === "temple") {
      return `<div class="sd-pattern" style="background:linear-gradient(180deg, ${b} 0 68%, ${a} 68% 76%, ${s} 76%)"><div style="height:100%;background:repeating-linear-gradient(45deg, transparent 0 14px, ${a}55 14px 20px)"></div></div>`;
    }
    if (c.motif === "jamdani") {
      return `<div class="sd-pattern" style="background-color:${a};background-image:radial-gradient(circle, ${b} 2.5px, transparent 3.5px),radial-gradient(circle, ${s} 1.8px, transparent 2.8px);background-size:26px 26px,26px 26px;background-position:0 0,13px 13px"></div>`;
    }
    if (c.motif === "plain") {
      return `<div class="sd-pattern" style="background:repeating-linear-gradient(0deg, ${b} 0 3px, ${a} 3px 5px),${b}"></div>`;
    }
    return `<div class="sd-pattern" style="background:repeating-linear-gradient(45deg, ${b} 0 15px, ${a} 15px 23px, ${b} 23px 38px),linear-gradient(${b},${s})"></div>`;
  }
  WW.Views.smartdesigner = async () => {
    if (!WW.isManufacturer()) return WW.guard("AI Smart Designer is a manufacturer workspace. Retailers plan purchases in the Stock Purchase Planner.");
    const designs = await WW.loadDesigns();
    const weaves = [...new Set(["Ikat", "Temple Border", "Jamdani", "Checks", "Stripes",
      ...designs.designs.map((d) => d.weave).filter(Boolean)])];
    return `
    <div class="notice blue">✦ <b>AI Smart Designer</b> — a design-concept studio for weaver/manufacturer teams. It generates named, priced, code-ready concepts from your brief, **scored against live aggregated demand intelligence** (category &amp; colour demand from consenting retailers, 90 days).
    This is a transparent rules-based concept engine — no black-box claims, and no retailer-confidential data is used. Save any concept straight into your catalogue, then photograph/upload the woven sample as its product photo.</div>
    <div class="card"><h3>Design brief</h3>
      <form id="sdForm"><div class="form-grid">
        <label>Category / weave<select id="sdWeave">${weaves.map((w) => `<option ${w === "Ikat" ? "selected" : ""}>${esc(w)}</option>`).join("")}</select></label>
        <label>Fabric<select id="sdFabric"><option>Cotton (Handloom)</option><option>Cotton-Silk</option><option>Mulmul Cotton</option><option>Khadi Cotton</option><option>Silk</option></select></label>
        <label>Motif<select id="sdMotif">
          <option value="ikat">Ikat diamonds</option><option value="temple">Temple border</option>
          <option value="jamdani">Jamdani florals</option><option value="checks">Checks</option>
          <option value="stripes">Stripes</option><option value="plain">Plain weave</option></select></label>
        <label>Base colour<select id="sdBase">${["Maroon", "Indigo", "Mustard", "Teal", "Rose", "Sage", "Sand", "Ivory"].map((c) => `<option ${c === "Maroon" ? "selected" : ""}>${c}</option>`).join("")}</select></label>
        <label>Accent colour<select id="sdAccent">${["Ivory", "White", "Cream", "Gold", "Sand", "Indigo", "Maroon"].map((c) => `<option ${c === "Ivory" ? "selected" : ""}>${c}</option>`).join("")}</select></label>
        <label>Target use<select id="sdUse"><option>Saree fabric</option><option>Kurta fabric</option><option>Home linen</option><option>Apparel</option></select></label>
        <label>Price band<select id="sdBand"><option>Budget</option><option selected>Mid</option><option>Premium</option></select></label>
      </div>
      <label style="margin-top:4px">✦ Describe your design (AI prompt)<textarea id="sdPrompt" rows="3" placeholder="e.g. Maroon temple-border silk saree fabric for festivals, premium look, around ₹900…"></textarea></label>
      <div class="actions" style="margin:2px 0 4px">
        <span class="muted small">Try:</span>
        <button class="btn small" type="button" data-sd-example="Maroon temple border silk saree fabric for festivals, premium">Festive silk saree</button>
        <button class="btn small" type="button" data-sd-example="Indigo checks cotton kurta fabric, budget friendly everyday wear">Indigo kurta checks</button>
        <button class="btn small" type="button" data-sd-example="Soft sage jamdani home linen, calm premium look">Sage jamdani linen</button>
        <button class="btn small" type="button" data-sd-example="Mustard ikat stripes cotton-silk, festive mid range">Mustard ikat</button>
      </div>
      <div id="sdMediaDrop" class="sd-dropzone">
        <div style="font-weight:700;font-size:13.5px;margin-bottom:2px">Reference images &amp; videos (optional)</div>
        <div class="muted small">Drag &amp; drop images or videos here — their colours and mood steer the concepts.</div>
        <div id="sdMediaPreview" class="sd-media-row"></div>
        <div id="sdMediaNote" class="muted small"></div>
      </div>
      <div class="actions"><button class="btn primary" type="submit">✦ Generate concepts</button>
      <span class="muted small">Same brief + prompt always yields the same concepts (seeded generation) — tweak a colour to explore variations.</span></div></form>
      <div id="sdResults" style="margin-top:18px">${WW.empty("Set a brief and generate concepts to see scored design options here.")}</div>
      <p class="muted small" style="margin-top:14px"><b>How scoring works:</b> category demand (up to 30 pts, normalised) + colour demand incl. your reference palette (up to 20 pts) + prompt fit — how well the concept matches your words and media filenames (up to 25 pts) + novelty vs your current catalogue (up to 15 pts) + price-band fit (10 pts). The prompt overrides the form selects when it names a weave, colour, fabric, use or price. Prices are estimates: weave base + fabric premium + motif complexity + dye colours, band-adjusted. Always weave a sample before committing production.</p>
    </div>`;
  };
  WW.binders.smartdesigner = async () => {
    const form = $("#sdForm");
    if (!form) return;
    /* example prompt chips */
    $$("[data-sd-example]").forEach((b) => b.addEventListener("click", () => {
      const ta = $("#sdPrompt");
      if (ta) { ta.value = b.dataset.sdExample; ta.focus(); }
    }));
    /* reference media: images + videos → palette steering + concept photos */
    let sdFiles = [];
    let sdPalette = [];
    const SD_NAMED = [["Maroon",122,29,45],["Indigo",30,58,138],["Mustard",217,119,6],["Teal",13,148,136],["Rose",190,24,93],["Sage",135,155,140],["Sand",216,196,166],["Ivory",241,230,207],["Cream",245,236,215],["Gold",201,152,43],["White",255,255,255],["Black",45,45,45],["Red",180,30,30],["Blue",37,99,235],["Pink",219,39,119],["Green",21,100,50]];
    const sdNearest = (r, g, b) => {
      let best = SD_NAMED[0], bd = Infinity;
      for (const n of SD_NAMED) { const d = (n[1]-r)**2 + (n[2]-g)**2 + (n[3]-b)**2; if (d < bd) { bd = d; best = n; } }
      return best[0];
    };
    const sdPaletteFromCanvas = (cv) => {
      try {
        const ctx = cv.getContext("2d");
        const { data } = ctx.getImageData(0, 0, cv.width, cv.height);
        const buckets = new Map();
        for (let i = 0; i < data.length; i += 16) {
          const r = data[i], g = data[i+1], b = data[i+2];
          if (data[i+3] < 200) continue;
          const key = `${r >> 5},${g >> 5},${b >> 5}`;
          const cur = buckets.get(key) || { n: 0, r: 0, g: 0, b: 0 };
          cur.n++; cur.r += r; cur.g += g; cur.b += b;
          buckets.set(key, cur);
        }
        return [...buckets.values()].sort((a, b2) => b2.n - a.n).slice(0, 4)
          .map((v2) => sdNearest(Math.round(v2.r / v2.n), Math.round(v2.g / v2.n), Math.round(v2.b / v2.n)));
      } catch (e) { return []; }
    };
    const sdCanvasFromDataUrl = (url) => new Promise((res) => {
      const img = new Image();
      img.onload = () => {
        const cv = document.createElement("canvas");
        cv.width = 48; cv.height = 48;
        cv.getContext("2d").drawImage(img, 0, 0, 48, 48);
        res(cv);
      };
      img.onerror = () => res(null);
      img.src = url;
    });
    const sdVideoPoster = (file) => new Promise((res) => {
      const url = URL.createObjectURL(file);
      const v = document.createElement("video");
      v.muted = true; v.playsInline = true; v.preload = "metadata"; v.src = url;
      v.onloadedmetadata = () => { try { v.currentTime = Math.min(0.6, (v.duration || 1) / 2); } catch (e) { res(null); } };
      v.onseeked = () => {
        const cv = document.createElement("canvas");
        cv.width = 96; cv.height = Math.max(54, Math.round(96 * (v.videoHeight || 54) / Math.max(1, v.videoWidth || 96)));
        cv.getContext("2d").drawImage(v, 0, 0, cv.width, cv.height);
        URL.revokeObjectURL(url);
        res(cv.toDataURL("image/jpeg", 0.82));
      };
      v.onerror = () => { URL.revokeObjectURL(url); res(null); };
    });
    const sdReadDataUrl = (file) => new Promise((res) => {
      const r = new FileReader();
      r.onload = () => res(String(r.result));
      r.onerror = () => res(null);
      r.readAsDataURL(file);
    });
    const sdMediaInput = $("#sdMedia");
    const sdProcessFiles = async (fileList) => {
      const box = $("#sdMediaPreview"), note = $("#sdMediaNote");
      if (!box || !note) return;
      const files = [...(fileList || [])].slice(0, 6);
      sdFiles = [];
      sdPalette = [];
      box.innerHTML = ""; note.textContent = "";
      if (!files.length) return;
      note.textContent = `Reading ${files.length} reference file(s)…`;
      for (const file of files) {
        const isVideo = file.type.startsWith("video/");
        const objUrl = URL.createObjectURL(file);
        /* Preview appears IMMEDIATELY (object URL) — never waits on processing. */
        box.insertAdjacentHTML("beforeend",
          `<figure>${isVideo ? `<video src="${objUrl}" muted playsinline preload="metadata"></video>` : `<img src="${objUrl}" alt="">`}<figcaption>${esc(file.name)}</figcaption></figure>`);
        const entry = { name: file.name, isVideo, dataUrl: null };
        sdFiles.push(entry);
        try {
          entry.dataUrl = isVideo
            ? await Promise.race([sdVideoPoster(file), new Promise((r) => setTimeout(() => r(null), 3000))])
            : await sdReadDataUrl(file);
        } catch (e) { entry.dataUrl = null; }
        if (entry.dataUrl) {
          const cv = await sdCanvasFromDataUrl(entry.dataUrl);
          if (cv) sdPalette.push(...sdPaletteFromCanvas(cv));
        }
      }
      sdPalette = [...new Set(sdPalette)].filter((c) => c !== "White" && c !== "Black").slice(0, 3);
      if (sdPalette.length) note.textContent = `✦ Reference palette detected: ${sdPalette.join(", ")} — concepts will be biased toward these colours, and the first reference will be attached as the product photo when you save.`;
      else if (sdFiles.length) note.textContent = "Reference media attached — the first readable image/poster becomes the product photo when you save a concept (palette detection skipped for this file type).";
    };
    if (sdMediaInput) {
      sdMediaInput.addEventListener("change", () => sdProcessFiles(sdMediaInput.files));
    }
    const dz = $("#sdMediaDrop");
    if (dz) {
      dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("drag"); });
      dz.addEventListener("dragleave", () => dz.classList.remove("drag"));
      dz.addEventListener("drop", (e) => {
        e.preventDefault(); dz.classList.remove("drag");
        if (e.dataTransfer && e.dataTransfer.files.length) sdProcessFiles(e.dataTransfer.files);
      });
    }
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const box = $("#sdResults");
      box.innerHTML = `<div class="empty">✦ Designing concepts from live demand intelligence…</div>`;
      let weave = $("#sdWeave").value, fabric = $("#sdFabric").value, motif = $("#sdMotif").value;
      let base = $("#sdBase").value, accent = $("#sdAccent").value, use = $("#sdUse").value, band = $("#sdBand").value;
      /* Prompt understanding: words in the prompt override the form selects. */
      const promptRaw = ($("#sdPrompt") && $("#sdPrompt").value || "").trim();
      const p = promptRaw.toLowerCase();
      const pHas = (...ws) => ws.some((w) => p.includes(w));
      let pMoq = null;
      const promptNotes = [];
      if (promptRaw) {
        if (pHas("check")) { weave = "Checks"; motif = "checks"; }
        else if (pHas("ikat")) { weave = "Ikat"; motif = "ikat"; }
        else if (pHas("temple")) { weave = "Temple Border"; motif = "temple"; }
        else if (pHas("jamdani", "floral")) { weave = "Jamdani"; motif = "jamdani"; }
        else if (pHas("stripe")) { weave = "Stripes"; motif = "stripes"; }
        if (pHas("plain", "solid")) motif = "plain";
        if (pHas("cotton-silk", "cotton silk")) fabric = "Cotton-Silk";
        else if (pHas("khadi")) fabric = "Khadi Cotton";
        else if (pHas("mulmul")) fabric = "Mulmul Cotton";
        else if (pHas("silk")) fabric = "Silk";
        else if (pHas("cotton")) fabric = "Cotton (Handloom)";
        if (pHas("saree")) use = "Saree fabric";
        else if (pHas("kurta")) use = "Kurta fabric";
        else if (pHas("linen", "curtain", "cushion", "home")) use = "Home linen";
        else if (pHas("apparel", "shirt", "dress", "stole")) use = "Apparel";
        if (pHas("budget", "cheap", "affordable", "everyday")) band = "Budget";
        else if (pHas("premium", "luxury", "festival", "festive")) band = "Premium";
        else {
          const pm = p.match(/(?:₹|rs\.?|inr)\s*([\d,]+)/);
          if (pm) { const amt = parseInt(pm[1].replace(/,/g, ""), 10); if (amt) band = amt < 650 ? "Budget" : amt > 900 ? "Premium" : "Mid"; }
        }
        const COLOR_WORDS = [["maroon", "Maroon"], ["red", "Maroon"], ["navy", "Indigo"], ["indigo", "Indigo"], ["blue", "Indigo"], ["mustard", "Mustard"], ["yellow", "Mustard"], ["teal", "Teal"], ["rose", "Rose"], ["pink", "Rose"], ["sage", "Sage"], ["green", "Sage"], ["sand", "Sand"], ["ivory", "Ivory"], ["cream", "Cream"], ["gold", "Gold"], ["white", "Ivory"]];
        const colourHits = COLOR_WORDS.map(([w, c]) => ({ w, c, i: p.indexOf(w) })).filter((x) => x.i >= 0).sort((x, y) => x.i - y.i);
        if (colourHits.length >= 1) base = colourHits[0].c === "Gold" ? "Mustard" : colourHits[0].c;
        if (colourHits.length >= 2) accent = colourHits[1].c === "Gold" ? "Gold" : colourHits[1].c;
        const mq = p.match(/moq\s*(\d+)/) || p.match(/(\d+)\s*(?:pieces|pcs|units)/);
        if (mq) pMoq = parseInt(mq[1], 10) || null;
        promptNotes.push(`Prompt understood: ${weave} · ${fabric} · ${base}/${accent} · ${use} · ${band}${pMoq ? ` · MOQ ${pMoq}` : ""}`);
      }
      const promptTokens = new Set([
        ...p.split(/[^a-z]+/).filter((w) => w.length > 2),
        ...sdFiles.flatMap((f) => f.name.toLowerCase().split(/[^a-z]+/)).filter((w) => w.length > 2),
      ]);
      const SYN = { festival: ["temple", "jamdani", "silk", "premium"], festive: ["temple", "jamdani", "silk", "premium"], summer: ["mulmul", "plain", "cotton"], wedding: ["silk", "jamdani", "premium"], daily: ["checks", "plain", "budget"], saree: ["temple", "ikat"], kurta: ["checks", "cotton"] };
      let catDemand = {}, colourDemand = {};
      try {
        const [catR, desR] = await Promise.all([
          WW.api("GET", "/intelligence?group_by=category&window_days=90"),
          WW.api("GET", "/intelligence?group_by=design&window_days=90"),
        ]);
        (catR.items || []).forEach((i) => { catDemand[i.label] = i.confirmed_demand || 0; });
        (desR.items || []).forEach((i) => {
          if (i.suppressed) return;
          (i.colors || []).forEach((c) => { colourDemand[c] = (colourDemand[c] || 0) + (i.confirmed_demand || 0); });
        });
      } catch (err) {}
      const rand = sdRand(sdHash([weave, fabric, motif, base, accent, use, band, promptRaw, sdPalette.join(",")].join("|")));
      const own = (WW.designsCache || []).filter((d) => d.org_id === WW.user.org_id);
      const maxCat = Math.max(...Object.values(catDemand), 1);
      const maxCol = Math.max(...Object.values(colourDemand), 1);
      const sameWeave = own.filter((d) => d.weave === weave).length;
      const basePriceByWeave = { Ikat: 700, "Temple Border": 820, Jamdani: 760, Checks: 540, Stripes: 610 };
      const fabricPremium = { Silk: 180, "Cotton-Silk": 90, "Mulmul Cotton": 40, "Khadi Cotton": -20 }[fabric] || 0;
      const motifExtra = { ikat: 60, jamdani: 80, temple: 50, checks: 0, stripes: -30, plain: -60 }[motif] || 0;
      const leadByMotif = { ikat: 21, jamdani: 25, temple: 14, checks: 12, stripes: 20, plain: 10 }[motif] || 18;
      const moqByWeave = { Ikat: 25, "Temple Border": 20, Jamdani: 30, Checks: 50, Stripes: 25 }[weave] || 25;
      const bandFactor = { Budget: 0.85, Mid: 1.0, Premium: 1.3 }[band] || 1;
      const namePool = {
        ikat: ["Ripple", "Cascade", "Echo", "Flow", "Drift", "Current"],
        temple: ["Temple", "Threshold", "Steps", "Ascent", "Gateway", "Summit"],
        jamdani: ["Meadow", "Bloom", "Jaali", "Garden", "Petal", "Garland"],
        checks: ["Meadow", "Crossline", "Grid", "Harvest", "Field", "Tartan"],
        stripes: ["Stripe", "Band", "Line", "Rhythm", "Current", "Rail"],
        plain: ["Still", "Calm", "Plain", "Quiet", "Shore", "Field"],
      }[motif] || ["Ripple"];
      const colourPool = ["Maroon", "Indigo", "Mustard", "Teal", "Rose", "Sage", "Sand", "Ivory", "Cream", "Gold"];
      const nextNum = (own.map((d) => parseInt((String(d.code).match(/(\d+)$/) || [])[1]) || 0).reduce((a, b) => Math.max(a, b), 0));
      const concepts = [];
      const seenCombos = new Set();
      for (let i = 0; i < 40 && concepts.length < 6; i++) {
        const useIdx = concepts.length;
        const paletteThird = sdPalette.length && rand() > 0.35;
        const third = paletteThird
          ? sdPalette[Math.floor(rand() * sdPalette.length)]
          : colourPool[Math.floor(rand() * colourPool.length)];
        const flip = rand() > 0.5;
        const colors = [...new Set(flip ? [accent, base] : [base, accent])];
        if (rand() > 0.55 && !colors.includes(third)) colors.push(third);
        const comboKey = colors.join("/");
        if (seenCombos.has(comboKey) && concepts.length) continue;
        seenCombos.add(comboKey);
        const est = Math.round((((basePriceByWeave[weave] || 650) + fabricPremium + motifExtra +
          (colors.length - 2) * 30) * bandFactor) * (0.95 + rand() * 0.1));
        const catScore = Math.round(((catDemand[weave] || 0) / maxCat) * 30);
        const colScore = Math.round((((colourDemand[colors[0]] || 0) / maxCol) * 16) + (((colourDemand[colors[1]] || 0) / maxCol) * 4));
        const attrText = `${weave} ${fabric} ${motif} ${use} ${band} ${colors.join(" ")}`.toLowerCase();
        const matched = [...promptTokens].filter((w) => attrText.includes(w) || (SYN[w] || []).some((s) => attrText.includes(s)));
        const promptFit = Math.min(25, matched.length * 5);
        const novelty = Math.max(0, 15 - sameWeave * 3 - useIdx);
        const bandFit = band === "Premium" ? (est >= 750 ? 10 : 4) : band === "Budget" ? (est <= 620 ? 10 : 4) : (est >= 620 && est <= 900 ? 10 : 5);
        const score = Math.min(100, catScore + colScore + promptFit + novelty + bandFit);
        concepts.push({
          code: "WW-" + String(nextNum + concepts.length + 1).padStart(3, "0"),
          name: `${base} ${namePool[Math.floor(rand() * namePool.length)]}`,
          weave, fabric, motif, use, band, colors,
          wholesale_price: est,
          moq: pMoq || Math.max(10, Math.round(moqByWeave * (use === "Home linen" ? 0.8 : 1))),
          lead_time_days: leadByMotif + (colors.length > 2 ? 3 : 0),
          hsn: weave === "Jamdani" ? "5209" : "5208",
          score,
          confidence: score >= 70 ? "High" : score >= 45 ? "Medium" : "Low",
          explanation: `Category “${weave}” demand ${WW.num(catDemand[weave] || 0)} units (90d) · colours ${colors.join(" / ")} demand ${WW.num(colourDemand[colors[0]] || 0)} units · ${sameWeave} similar design(s) already in your catalogue · ${band} band fit. For ${use.toLowerCase()}.${promptRaw ? ` Prompt matched: ${matched.length ? matched.join(", ") : "general brief"}.` : ""}${sdPalette.length ? ` Reference palette: ${sdPalette.join(", ")}.` : ""}`,
        });
      }
      concepts.sort((a, b) => b.score - a.score);
      const sdSummary = promptNotes[0] || "";
      box.innerHTML = `${sdSummary || sdPalette.length ? `<p class="muted small" style="margin:0 0 12px">✦ ${esc(sdSummary)}${sdSummary && sdPalette.length ? " · " : ""}${sdPalette.length ? `Reference palette: <b>${esc(sdPalette.join(", "))}</b>` : ""}</p>` : ""}<div class="design-grid">${concepts.map((c, i) => `
        <div class="design-card" style="cursor:default">
          ${sdPattern(c, i)}
          <div class="dc-body">
            <span class="dc-code">${esc(c.code)}</span>
            <div class="dc-name">${esc(c.name)}</div>
            <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px">
              ${WW.badge("Score " + c.score, c.score >= 70 ? "green" : c.score >= 45 ? "blue" : "grey")}
              ${WW.badge(c.confidence + " confidence", "teal")}
              ${WW.badge(esc(c.weave), "grey")}
            </div>
            <div class="small muted">${esc(c.fabric)} · ${esc(c.colors.join(" / "))} · ${esc(c.motif)}</div>
            <div class="small" style="margin-top:4px">Est. wholesale <b>${WW.inr(c.wholesale_price)}/pc</b> · MOQ ${c.moq} · lead ~${c.lead_time_days}d · HSN ${c.hsn}</div>
            <p class="muted small" style="line-height:1.55;margin:8px 0">${esc(c.explanation)}</p>
            <button class="btn primary small" type="button" data-save-concept="${i}">Save to catalogue</button>
          </div>
        </div>`).join("")}</div>`;
      $$("[data-save-concept]", box).forEach((b) => b.addEventListener("click", async () => {
        const c = concepts[+b.dataset.saveConcept];
        try {
          const r = await WW.api("POST", "/designs", {
            code: c.code, name: c.name, fabric: c.fabric, weave: c.weave, colors: c.colors,
            wholesale_price: c.wholesale_price, moq: c.moq, lead_time_days: c.lead_time_days,
            hsn: c.hsn, availability: "Made to order", status: "active",
            description: `AI Smart Designer concept (${c.motif}). ${c.explanation}`,
          });
          let photoNote = "";
          const refMedia = sdFiles.find((f) => f.dataUrl);
          if (refMedia) {
            try {
              await WW.api("POST", "/designs/" + r.design.id + "/photo", { image_data: refMedia.dataUrl });
              photoNote = " Your reference media is attached as its product photo.";
            } catch (e) { photoNote = " (Reference photo could not be attached — add it from the catalogue.)"; }
          }
          WW.toast(`Saved <b>${esc(r.design.code)} — ${esc(r.design.name)}</b> to your catalogue.${photoNote}`);
          b.disabled = true;
          b.textContent = "✓ Saved as " + r.design.code;
        } catch (err) { WW.toast(esc(err.message), true); }
      }));
    });
  };

  /* ---------------- Barcodes (per product, manufacturer + retailer series) ---------------- */
  const CODE39 = {
    "0": "000110100", "1": "100100001", "2": "001100001", "3": "101100000", "4": "000110001",
    "5": "100110000", "6": "001110000", "7": "000100101", "8": "100100100", "9": "001100100",
    "A": "100001001", "B": "001001001", "C": "101001000", "D": "000011001", "E": "100011000",
    "F": "001011000", "G": "000001101", "H": "100001100", "I": "001001100", "J": "000011100",
    "K": "100000011", "L": "001000011", "M": "101000010", "N": "000010011", "O": "100010010",
    "P": "001010010", "Q": "000000111", "R": "100000110", "S": "001000110", "T": "000010110",
    "U": "110000001", "V": "011000001", "W": "111000000", "X": "010010001", "Y": "110010000",
    "Z": "011010000", "-": "010000101", ".": "110000100", " ": "011000100", "$": "010101000",
    "/": "010100010", "+": "010001010", "%": "000101010", "*": "010010100",
  };
  function barcodeSanitize(v) {
    return String(v || "").toUpperCase().replace(/[^A-Z0-9.\-$/+ ]/g, "-").replace(/^\-+|\-+$/g, "") || "ITEM";
  }
  function barcodeSvg(value, height) {
    const text = "*" + barcodeSanitize(value) + "*";
    const narrow = 2, wide = 5, gap = 2;
    let x = 0;
    let rects = "";
    const chars = text.split("");
    chars.forEach((ch, ci) => {
      const bits = CODE39[ch] || CODE39["-"];
      for (let i = 0; i < 9; i++) {
        const w = bits[i] === "1" ? wide : narrow;
        if (i % 2 === 0) rects += `<rect x="${x}" y="0" width="${w}" height="${height}" fill="#000"/>`;
        x += w;
      }
      if (ci < chars.length - 1) x += gap;
    });
    return `<svg viewBox="0 0 ${x} ${height}" width="${x}" height="${height}" role="img" aria-label="Barcode ${esc(text)}" style="max-width:100%;height:auto">${rects}</svg>`;
  }
  WW.barcodeSvg = barcodeSvg;
  function barcodeValuesFor(d) {
    const code = barcodeSanitize(d.code || d.id);
    return {
      mw: `MW-${d.org_id}-${code}`,
      rt: `RT-${d.org_id}-${code}`,
    };
  }
  WW.barcodeValuesFor = barcodeValuesFor;
  const BC_SIZES = { "58x40": [58, 40, 44], "50x30": [50, 30, 36], "38x25": [38, 25, 28] };
  function openBarcodeModal(d, retailPrice) {
    if (!d) return;
    const vals = barcodeValuesFor(d);
    const oneLabel = (series, value, priceLine, sizeKey) => {
      const [wMm, hMm, bh] = BC_SIZES[sizeKey] || BC_SIZES["58x40"];
      return `<div class="bc-label" style="width:${wMm}mm;height:${hMm}mm">
        <div class="bc-series">${series === "MW" ? "MANUFACTURER" : "RETAILER"} LABEL</div>
        ${barcodeSvg(value, bh)}
        <div class="bc-value">${esc(value)}</div>
        <div class="bc-name">${esc(d.code)} — ${esc(d.name)}</div>
        ${priceLine ? `<div class="bc-price">${esc(priceLine)}</div>` : ""}
      </div>`;
    };
    WW.modal(`<h3>▦ Product barcodes</h3>
      <p class="muted small" style="margin-top:0"><b>${esc(d.code)}</b> ${esc(d.name)}${d.manufacturer_name ? " · " + esc(d.manufacturer_name) : ""}.
      Every product has two barcode series — Manufacturer (MW) for production/packing and Retailer (RT) for POS scanning.
      Scanners read either series at POS billing.</p>
      <div style="display:grid;gap:14px">
        <div><div class="small" style="font-weight:700;margin-bottom:4px">Manufacturer series (MW)</div>${barcodeSvg(vals.mw, 46)}<div class="small muted">${esc(vals.mw)}</div></div>
        <div><div class="small" style="font-weight:700;margin-bottom:4px">Retailer series (RT)</div>${barcodeSvg(vals.rt, 46)}<div class="small muted">${esc(vals.rt)}</div></div>
      </div>
      <div class="row2" style="margin-top:14px;align-items:end">
        <label>Labels to print<input id="bcCopies" type="number" min="1" max="96" value="4"></label>
        <label>Label size<select id="bcSize">
          <option value="58x40" ${(WW.settings.barcode_print_size || "58x40") === "58x40" ? "selected" : ""}>58 × 40 mm — standard shelf label</option>
          <option value="50x30" ${WW.settings.barcode_print_size === "50x30" ? "selected" : ""}>50 × 30 mm — compact label</option>
          <option value="38x25" ${WW.settings.barcode_print_size === "38x25" ? "selected" : ""}>38 × 25 mm — jewellery / jewellery-tag size</option>
        </select></label>
      </div>
      <label>Print type<select id="bcType">
        <option value="single" ${(WW.settings.barcode_print_type || "single") === "single" ? "selected" : ""}>Single label — one label per page (thermal roll, auto-cut)</option>
        <option value="roll" ${WW.settings.barcode_print_type === "roll" ? "selected" : ""}>Roll / continuous — labels stacked on the label roll</option>
        <option value="sheet" ${WW.settings.barcode_print_type === "sheet" ? "selected" : ""}>A4 sheet — grid of labels for a desktop printer (cut along guides)</option>
      </select></label>
      <div class="actions" style="flex-wrap:wrap">
        <button class="btn primary" type="button" id="bcPrintMw">🖨 Print MW labels</button>
        <button class="btn primary" type="button" id="bcPrintRt">🖨 Print RT labels</button>
        <button class="btn" type="button" onclick="WW.closeModal()">Close</button>
      </div>`);
    const printLabels = (series) => {
      const sizeKey = $("#bcSize") ? $("#bcSize").value : "58x40";
      const [wMm, hMm] = BC_SIZES[sizeKey] || BC_SIZES["58x40"];
      const ptype = $("#bcType") ? $("#bcType").value : "single";
      let n = Math.max(1, Math.min(96, +($("#bcCopies").value || 1)));
      if (ptype === "single") n = 1;
      const value = series === "MW" ? vals.mw : vals.rt;
      const priceLine = series === "MW"
        ? (d.wholesale_price != null ? "Wholesale " + WW.inr2(d.wholesale_price) : "")
        : (retailPrice != null ? "Retail " + WW.inr2(retailPrice) : "");
      const labels = Array.from({ length: n }, () => oneLabel(series, value, priceLine, sizeKey)).join("");
      const prev = $("#modalCard").innerHTML;
      if (ptype === "sheet") {
        $("#modalCard").innerHTML = `<div id="printArea"><div class="bc-sheet">${labels}</div></div>`;
        WW.printWithPage("size:A4 portrait;margin:10mm");
      } else if (ptype === "roll") {
        $("#modalCard").innerHTML = `<div id="printArea">${labels}</div>`;
        WW.printWithPage(`size:${wMm}mm auto;margin:0`);
      } else {
        $("#modalCard").innerHTML = `<div id="printArea">${labels}</div>`;
        WW.printWithPage(`size:${wMm}mm ${hMm}mm;margin:0`);
      }
      $("#modalCard").innerHTML = prev;
      // re-bind modal buttons after restore (innerHTML swap drops listeners)
      const bm = $("#bcPrintMw"), br2 = $("#bcPrintRt");
      if (bm) bm.addEventListener("click", () => printLabels("MW"));
      if (br2) br2.addEventListener("click", () => printLabels("RT"));
    };
    $("#bcPrintMw").addEventListener("click", () => printLabels("MW"));
    $("#bcPrintRt").addEventListener("click", () => printLabels("RT"));
  }
  WW.openBarcodeModal = openBarcodeModal;
  WW.printWithPage = (pageCss) => {
    let st = document.getElementById("printPageStyle");
    if (!st) {
      st = document.createElement("style");
      st.id = "printPageStyle";
      document.head.appendChild(st);
    }
    st.textContent = "@page{" + pageCss + "}";
    window.print();
  };

  /* ---------------- Privacy Policy ---------------- */
  WW.Views.privacy = async () => `
    <div class="card privacy-doc">
      ${WW.privacyHtml ? WW.privacyHtml() : "<p>Privacy policy unavailable.</p>"}
      <div class="actions" style="margin-top:18px">
        <button class="btn primary" type="button" onclick="window.print()">🖨 Print policy</button>
        <a class="btn" href="#governance">Community &amp; Governance</a>
      </div>
    </div>`;

  /* ---------------- Item Pricing & Live Sales ---------------- */
  WW.Views.pricing = async () => {
    const isRetailer = WW.isRetailer();
    return `
    <div class="notice blue">🏷 <b>Item Pricing — every unique item, live.</b> Wholesale prices update on demand as catalogue prices change. Manufacturers also get a <b>live feed of items sold</b> (quantities per item, the moment they sell). Masked by design: <b>retail prices, customer details and invoice/bill references never leave the retailer</b> — only the owning retailer sees their own retail price &amp; margin below.</div>
    <div class="card"><h3>Pricing per unique item</h3>
      <div class="row2" style="align-items:end">
        <label>Search items<input id="pricingSearch" placeholder="Code, name, fabric, weaver…"></label>
        <div class="actions" style="margin:0"><button class="btn" type="button" id="pricingCsv">⤓ Export CSV</button>
        <button class="btn" type="button" id="pricingRefresh">↻ Refresh prices</button>
        <span class="muted small" id="pricingUpdated"></span></div>
      </div>
      <div id="pricingTableWrap" style="margin-top:12px">${WW.empty("Loading prices…")}</div>
    </div>
    ${WW.isManufacturer() || WW.isSteward() ? `
    <div class="card" style="margin-top:16px"><h3>Live sales feed ${WW.isManufacturer() ? "(your items, as retailers sell them)" : "(all items — steward oversight)"}</h3>
      <p class="muted small" style="margin-top:0">Every sale appears here in near-real time (quantities only). Retail prices, customers and invoice details are <b>never</b> shown.</p>
      <div class="row2" style="align-items:end">
        <label>Filter by item<select id="liveDesign"><option value="">All items</option></select></label>
        <div class="actions" style="margin:0">
          <label style="display:flex;gap:8px;align-items:center;margin:0"><input type="checkbox" id="liveAuto" checked style="width:auto"> Auto-refresh (10s)</label>
          <button class="btn" type="button" id="liveRefresh">↻ Refresh now</button>
          <span class="muted small">Updated <span id="liveUpdated">—</span></span>
        </div>
      </div>
      <div id="liveTotals" style="margin:12px 0"></div>
      <div id="liveFeedBox">${WW.empty("Loading live sales…")}</div>
    </div>` : `
    <div class="card" style="margin-top:16px"><h3>Your live sales</h3>
      <p class="muted small" style="margin-top:0">Your POS sales as they happen. Manufacturers see the same quantities for their items — never your retail prices, customers or bill details.</p>
      <div class="actions" style="margin:0 0 12px">
        <label style="display:flex;gap:8px;align-items:center;margin:0"><input type="checkbox" id="liveAuto" checked style="width:auto"> Auto-refresh (10s)</label>
        <button class="btn" type="button" id="liveRefresh">↻ Refresh now</button>
        <span class="muted small">Updated <span id="liveUpdated">—</span></span>
      </div>
      <div id="liveTotals" style="margin:0 0 12px"></div>
      <div id="liveFeedBox">${WW.empty("Loading live sales…")}</div>
    </div>`}`;
  };
  WW.binders.pricing = async () => {
    const isRetailer = WW.isRetailer();
    let itemsCache = [];
    const fmtTime = (s) => esc((s || "").slice(0, 16).replace("T", " "));
    const renderPricing = () => {
      const wrap = $("#pricingTableWrap");
      if (!wrap) return;
      const q = ($("#pricingSearch").value || "").toLowerCase();
      const rows = itemsCache.filter((i) =>
        !q || `${i.code} ${i.name} ${i.fabric} ${i.weave} ${i.manufacturer_name}`.toLowerCase().includes(q));
      wrap.innerHTML = rows.length ? `<div style="overflow:auto"><table><tr>
        <th>Item</th><th>Manufacturer</th><th class="num">Wholesale price</th>
        ${isRetailer ? '<th class="num">Your retail price</th><th class="num">Your margin</th><th class="num">Your stock</th>' : ""}
        ${WW.isManufacturer() ? '<th class="num">Finished stock</th>' : ""}
        <th class="num">MOQ</th><th class="num">Lead</th><th></th></tr>
        ${rows.map((i) => `<tr>
          <td><b>${esc(i.code)}</b> ${esc(i.name)}<br><span class="muted small">${esc(i.fabric)} · ${esc(i.weave)}</span></td>
          <td>${esc(i.manufacturer_name) || "—"}</td>
          <td class="num">${(WW.isManufacturer() && i.manufacturer_org_id === WW.user.org_id) || WW.isSteward()
            ? `<input type="number" min="0" step="any" class="price-input" data-wholesale="${i.design_id}" value="${i.wholesale_price ?? ""}" style="width:92px;text-align:right" aria-label="Wholesale price for ${esc(i.code)}"> <button class="btn small" type="button" data-save-wholesale="${i.design_id}">Save</button>`
            : (i.wholesale_price == null ? "—" : WW.inr2(i.wholesale_price))}</td>
          ${isRetailer ? `<td class="num"><input type="number" min="0" step="any" class="price-input" data-retail="${i.design_id}" value="${i.retail_price ?? ""}" placeholder="Retail ${esc(WW.settings.currency_symbol || "₹")}" style="width:84px;text-align:right" aria-label="Retail price for ${esc(i.code)}">
          <input type="number" min="0" step="any" class="price-input" data-cost="${i.design_id}" value="${i.retail_unit_cost ?? ""}" placeholder="Cost ${esc(WW.settings.currency_symbol || "₹")}" style="width:76px;text-align:right" aria-label="Unit cost for ${esc(i.code)}">
          <button class="btn small" type="button" data-save-retail="${i.design_id}">Save</button></td>
          <td class="num">${i.margin == null ? "—" : WW.inr2(i.margin)}</td>
          <td class="num">${i.retail_qty_on_hand == null ? "—" : WW.num(i.retail_qty_on_hand)}</td>` : ""}
          ${WW.isManufacturer() ? `<td class="num">${i.finished_stock == null ? "—" : WW.num(i.finished_stock)}</td>` : ""}
          <td class="num">${i.moq ?? "—"}</td><td class="num">${i.lead_time_days == null ? "—" : i.lead_time_days + "d"}</td>
          <td><button class="btn small" type="button" data-barcode-row="${i.design_id}">▦ Barcode</button></td></tr>`).join("")}
        </table></div>` : WW.empty("No items match.");
      const upd = $("#pricingUpdated");
      if (upd) upd.textContent = "· prices as of " + new Date().toLocaleTimeString();
    };
    const loadPricing = async () => {
      try {
        const r = await WW.api("GET", "/pricing/items");
        itemsCache = r.items;
        renderPricing();
        const sel = $("#liveDesign");
        if (sel) {
          const mine = WW.isManufacturer() ? itemsCache.filter((i) => i.manufacturer_org_id === WW.user.org_id) : itemsCache;
          const cur = sel.value;
          sel.innerHTML = `<option value="">All items</option>` +
            mine.map((i) => `<option value="${i.design_id}">${esc(i.code)} — ${esc(i.name)}</option>`).join("");
          sel.value = cur || "";
        }
      } catch (e) { const w = $("#pricingTableWrap"); if (w) w.innerHTML = WW.empty(esc(e.message)); }
    };
    const searchEl = $("#pricingSearch");
    if (searchEl) searchEl.addEventListener("input", renderPricing);
    const ptw = $("#pricingTableWrap");
    if (ptw) ptw.addEventListener("click", async (e) => {
      const saveR = e.target.closest("[data-save-retail]");
      if (saveR) {
        const id = +saveR.dataset.saveRetail;
        const rp = $(`[data-retail="${id}"]`), uc = $(`[data-cost="${id}"]`);
        try {
          await WW.api("PUT", "/pos/prices", {
            design_id: id, retail_price: +(rp.value || 0), unit_cost: +(uc.value || 0),
          });
          WW.toast("Retail price saved to your Confidential Vault.");
          loadPricing();
        } catch (err) { WW.toast(esc(err.message), true); }
        return;
      }
      const saveW = e.target.closest("[data-save-wholesale]");
      if (saveW) {
        const id = +saveW.dataset.saveWholesale;
        const inp = $(`[data-wholesale="${id}"]`);
        try {
          await WW.api("PUT", "/pricing/wholesale", {
            design_id: id, wholesale_price: +(inp.value || 0),
          });
          WW.toast("Wholesale price updated — visible everywhere immediately.");
          loadPricing();
        } catch (err) { WW.toast(esc(err.message), true); }
        return;
      }
      const b = e.target.closest("[data-barcode-row]");
      if (!b) return;
      const item = itemsCache.find((x) => x.design_id === +b.dataset.barcodeRow);
      if (item) WW.openBarcodeModal(item, item.retail_price);
    });
    const refBtn = $("#pricingRefresh");
    if (refBtn) refBtn.addEventListener("click", loadPricing);
    const csvBtn = $("#pricingCsv");
    if (csvBtn) csvBtn.addEventListener("click", () => {
      const head = ["code", "item", "manufacturer", "wholesale_price", "moq", "lead_time_days",
        ...(isRetailer ? ["retail_price", "margin", "retail_qty_on_hand"] : [])];
      const lines = [head.join(",")].concat(itemsCache.map((i) => [
        i.code, `"${String(i.name).replace(/"/g, '""')}"`, `"${String(i.manufacturer_name || "").replace(/"/g, '""')}"`,
        i.wholesale_price ?? "", i.moq ?? "", i.lead_time_days ?? "",
        ...(isRetailer ? [i.retail_price ?? "", i.margin ?? "", i.retail_qty_on_hand ?? ""] : []),
      ].join(",")));
      const blob = new Blob([lines.join("\n")], { type: "text/csv" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = "weavewise-item-pricing.csv";
      a.click();
      URL.revokeObjectURL(a.href);
    });
    const loadFeed = async () => {
      const box = $("#liveFeedBox");
      if (!box) return false;
      try {
        const sel = $("#liveDesign");
        const did = sel && sel.value ? `&design_id=${sel.value}` : "";
        const r = await WW.api("GET", `/intelligence/live-sales?limit=100${did}`);
        const tot = $("#liveTotals");
        if (tot) tot.innerHTML = `<span class="user-badges">${WW.badge(`Sold (24h): ${WW.num(r.totals.units_24h)} units`, "green")}
          ${WW.badge(`Sold (7d): ${WW.num(r.totals.units_7d)} units`, "teal")}
          ${WW.badge(`${WW.num(r.totals.events)} sale events`, "grey")}</span>`;
        box.innerHTML = r.sales.length ? `<div style="overflow:auto"><table><tr>
          <th>Sold at</th><th>Item</th><th class="num">Qty sold</th>
          ${WW.isManufacturer() || WW.isSteward() ? "<th>Retailer</th>" : ""}
          </tr>${r.sales.map((s) => `<tr>
          <td style="white-space:nowrap">${fmtTime(s.sold_at)}</td>
          <td><b>${esc(s.code)}</b> ${esc(s.name)}</td>
          <td class="num"><b>${WW.num(s.qty)}</b></td>
          ${WW.isManufacturer() || WW.isSteward() ? `<td>${s.retailer_name ? esc(s.retailer_name) : '<span class="muted small">Name withheld by retailer consent</span>'}</td>` : ""}
          </tr>`).join("")}</table></div>`
          : WW.empty("No sales yet — POS sales will appear here live, item by item.");
        const upd = $("#liveUpdated");
        if (upd) upd.textContent = new Date().toLocaleTimeString();
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
      return true;
    };
    const liveSel = $("#liveDesign");
    if (liveSel) liveSel.addEventListener("change", loadFeed);
    const liveBtn = $("#liveRefresh");
    if (liveBtn) liveBtn.addEventListener("click", loadFeed);
    if (window._pricingTimer) { clearInterval(window._pricingTimer); window._pricingTimer = null; }
    const armTimer = () => {
      if (window._pricingTimer) { clearInterval(window._pricingTimer); window._pricingTimer = null; }
      const auto = $("#liveAuto");
      if (auto && auto.checked) {
        window._pricingTimer = setInterval(async () => {
          if (!document.getElementById("liveFeedBox")) { clearInterval(window._pricingTimer); window._pricingTimer = null; return; }
          await loadFeed();
          await loadPricing();
        }, 10000);
      }
    };
    const autoEl = $("#liveAuto");
    if (autoEl) autoEl.addEventListener("change", armTimer);
    await loadPricing();
    await loadFeed();
    armTimer();
  };

  /* ---------------- AI Smart Carbon Calculator ---------------- */
  WW.Views.carboncalc = async () => {
    if (!WW.isManufacturer() && !WW.isSteward()) return WW.guard("Smart Carbon Calculator is a manufacturer planning tool. Retailers reduce footprint by ordering smarter in the Stock Purchase Planner.");
    let orgPicker = "";
    if (WW.isSteward()) {
      try {
        const orgs = (await WW.api("GET", "/orgs")).orgs.filter((o) => o.type === "manufacturer");
        orgPicker = `<label>Manufacturer organisation<select id="ccOrg">${orgs.map((o) => `<option value="${o.id}">${esc(o.name)}</option>`).join("")}</select></label>`;
      } catch (e) {}
    }
    return `
    <div class="notice green">🌿 <b>AI Smart Carbon Calculator</b> — estimates how much CO₂e, water and energy textile intelligence saves by <b>not producing dead stock</b>: every STOP/REDUCE decision and every avoided over-production unit counts. Adjust the factors to match your mill — the per-design breakdown uses your live production, demand and stock data.</div>
    <div class="card"><h3>Calculator inputs</h3>
      <form id="ccForm"><div class="form-grid">
        ${orgPicker}
        <label>Window<select id="ccWindow"><option value="90" selected>Last 90 days</option><option value="30">Last 30 days</option><option value="180">Last 6 months</option><option value="365">Last 12 months</option></select></label>
        <label>Dead-stock rate in baseline production (%)<input id="ccDeadRate" type="number" min="0" max="60" step="1" value="20"></label>
        <label>Emission factor (kg CO₂e per kg fabric)<input id="ccEmission" type="number" min="0.1" step="0.1" value="6.5"></label>
        <label>Water use (litres per kg fabric)<input id="ccWater" type="number" min="0" step="100" value="1800"></label>
        <label>Energy use (kWh per kg fabric)<input id="ccEnergy" type="number" min="0" step="1" value="10"></label>
        <label>Default fabric weight (kg per unit)<input id="ccWeight" type="number" min="0.05" step="0.05" value="0.55"></label>
      </div>
      <div class="actions"><button class="btn primary" type="submit">🌿 Calculate savings</button></div></form>
      <div id="ccResults" style="margin-top:16px">${WW.empty("Press Calculate to estimate your mill's avoided footprint.")}</div>
      <p class="muted small" style="margin-top:12px">Methodology is shown with every result. Figures are planning estimates (fabric weights by weave: Checks 0.40 kg, Jamdani 0.35 kg, Ikat 0.55 kg, Temple Border 0.70 kg) — not a certified LCA.</p>
    </div>`;
  };
  WW.binders.carboncalc = async () => {
    const form = $("#ccForm");
    if (!form) return;
    const load = async () => {
      const box = $("#ccResults");
      const params = new URLSearchParams({
        window_days: $("#ccWindow").value, dead_rate: $("#ccDeadRate").value,
        emission_factor: $("#ccEmission").value, water_per_kg: $("#ccWater").value,
        energy_kwh_per_kg: $("#ccEnergy").value, weight_per_unit: $("#ccWeight").value,
      });
      const orgSel = $("#ccOrg");
      if (orgSel && orgSel.value) params.set("org_id", orgSel.value);
      box.innerHTML = `<div class="empty">Calculating from live production & demand data…</div>`;
      try {
        const r = await WW.api("GET", "/planner/carbon?" + params.toString());
        const t = r.totals;
        const maxCo2 = Math.max(...r.per_design.map((x) => x.co2e_saved_kg), 1);
        box.innerHTML = `
          <div class="grid kpis" style="margin-bottom:16px">
            <div class="card kpi biz-tile"><div class="biz-top"><span class="biz-ico sale">🌿</span><span class="k-label">CO₂e avoided</span></div><div class="k-value" style="font-size:24px">${t.co2e_saved_tonnes} t</div><div class="k-sub">${WW.num(t.co2e_saved_kg)} kg CO₂e</div></div>
            <div class="card kpi biz-tile"><div class="biz-top"><span class="biz-ico purchase">■</span><span class="k-label">Dead stock avoided</span></div><div class="k-value" style="font-size:24px">${WW.num(t.avoided_units)} units</div><div class="k-sub">of ${WW.num(t.produced_units)} produced</div></div>
            <div class="card kpi biz-tile"><div class="biz-top"><span class="biz-ico receive">💧</span><span class="k-label">Water saved</span></div><div class="k-value" style="font-size:24px">${WW.num(t.water_saved_litres)} L</div><div class="k-sub">${WW.num(t.fabric_kg_avoided)} kg fabric not woven</div></div>
            <div class="card kpi biz-tile"><div class="biz-top"><span class="biz-ico pay">⚡</span><span class="k-label">Energy saved</span></div><div class="k-value" style="font-size:24px">${WW.num(t.energy_saved_kwh)} kWh</div><div class="k-sub">Confidence: ${esc(t.confidence)}</div></div>
          </div>
          <p class="small">🌳 Equivalent to planting <b>${WW.num(t.trees_equivalent)}</b> trees for a year · 🚗 avoiding <b>${WW.num(t.car_km_equivalent)}</b> car km</p>
          <h3 style="margin-top:16px">Per-design breakdown</h3>
          ${r.per_design.length ? `<div style="overflow:auto"><table><tr><th>Design</th><th class="num">Produced</th><th class="num">Confirmed demand</th><th class="num">Finished stock</th><th>Latest planner action</th><th class="num">Avoided units</th><th class="num">CO₂e saved</th></tr>
            ${r.per_design.map((x) => `<tr><td><b>${esc(x.code)}</b> ${esc(x.name)}</td><td class="num">${x.produced_units}</td><td class="num">${WW.num(x.confirmed_demand)}</td><td class="num">${x.finished_stock}</td>
              <td>${x.latest_action ? esc(x.latest_action) : "—"}</td><td class="num">${WW.num(x.avoided_units)}</td>
              <td class="num"><span class="data-bar"><i style="width:${Math.max(Math.min(x.co2e_saved_kg / maxCo2 * 100, 100), 2)}%"></i></span>${WW.num(x.co2e_saved_kg)} kg</td></tr>`).join("")}</table></div>`
            : WW.empty("No designs yet.")}
          <div class="notice blue" style="margin-top:14px"><b>Methodology.</b> ${esc(r.methodology)}<br>
          <span class="muted">Inputs used: window ${r.inputs.window_days}d · dead-stock rate ${r.inputs.dead_rate_percent}% · emission factor ${r.inputs.emission_factor_kg_co2e_per_kg} kg CO₂e/kg · water ${WW.num(r.inputs.water_litres_per_kg)} L/kg · energy ${r.inputs.energy_kwh_per_kg} kWh/kg.</span></div>`;
      } catch (err) { box.innerHTML = WW.empty(esc(err.message)); }
    };
    form.addEventListener("submit", (e) => { e.preventDefault(); load(); });
    const orgSel = $("#ccOrg");
    if (orgSel) orgSel.addEventListener("change", load);
    load();
  };

  /* ---------------- 5 · Governance ---------------- */
  const CONSENT_INFO = {
    aggregate_demand: ["⬢", "Consent status", "You are sharing selected business and demand data (sales, stock, enquiries, pre-orders) for community intelligence — always aggregated across retailers."],
    identity_visibility: ["🔑", "Identity visibility", "Who can see your organisation name in intelligence views (e.g. contributor lists). Quantities are still aggregated."],
    benchmarking: ["📏", "Benchmarking", "Allow your aggregated figures to be used in category-level benchmarks (by design, category, colour)."],
    product_feedback: ["💬", "Product feedback", "Allow free-text retailer feedback on designs to be shared with their producer (never prices or margins)."],
  };
  WW.Views.governance = async () => {
    let html = "";
    if (WW.isRetailer()) {
      const c = await WW.api("GET", "/governance/consents");
      const granted = {};
      c.consents.forEach((x) => (granted[x.scope] = !!x.granted));
      html += `<div class="card"><h3>Your consent &amp; data-sharing controls</h3>
        <p class="muted">Community ownership means you control this: withdraw any consent at any time and your data is excluded from future aggregates.</p>
        ${Object.entries(CONSENT_INFO).map(([scope, [ico, title, desc]]) => `
          <div class="gov-item" style="cursor:default"><span class="g-ico">${ico}</span>
            <div style="flex:1"><b>${title}</b> ${granted[scope] ? WW.badge("Consented", "green") : WW.badge("Not shared", "grey")}
              <p>${desc}</p></div>
            <label class="switch" title="Toggle ${esc(scope)}"><input type="checkbox" data-consent="${scope}" ${granted[scope] ? "checked" : ""}><span class="track"></span></label>
          </div>`).join("")}
        <div class="actions"><button class="btn danger" id="withdrawBtn">🚫 Withdraw participation</button>
        <span class="muted small">Stops sharing new data and requests removal of your contributed data per the community data charter.</span></div>
      </div>`;
      const acc = await WW.api("GET", "/governance/access").catch(() => null);
      if (acc) {
        const grantMap = {};
        acc.access_grants.forEach((g) => (grantMap[g.manufacturer_org_id] = g.status === "granted"));
        html += `<div class="card" style="margin-top:16px"><h3>Access permissions — identity visibility per manufacturer</h3>
          <p class="muted">Choose which manufacturers may see your name as a contributing retailer. Nobody — ever — sees your retail prices, margins or revenue.</p>
          <table><tr><th>Manufacturer</th><th>Location</th><th>Status</th><th></th></tr>
          ${acc.manufacturers.map((m) => `<tr><td><b>${esc(m.name)}</b></td><td>${esc(m.city)}, ${esc(m.state)}</td>
            <td>${grantMap[m.id] ? WW.badge("Identity visible", "green") : WW.badge("Hidden", "grey")}</td>
            <td><button class="btn small" data-access="${m.id}" data-grant="${grantMap[m.id] ? "0" : "1"}">${grantMap[m.id] ? "Hide identity" : "Show identity"}</button></td></tr>`).join("")}</table></div>`;
      }
    } else if (WW.isManufacturer()) {
      html += `<div class="notice blue">As a manufacturer you receive <b>aggregated</b> demand intelligence and, where retailers consented, their <b>names</b> as contributors. Retail prices, profit margins and revenue are confidential retailer data and are never available to manufacturer accounts — enforced server-side with a separate Confidential Vault database.</div>`;
    } else {
      html += `<div class="notice amber"><b>Steward workspace:</b> validate demand submissions, resolve data corrections and respond to community feedback below.</div>`;
      const q = await WW.api("GET", "/steward/queue").catch(() => null);
      if (q) html += `<div class="card"><h3>Validation queue (${q.pending_validations.length} awaiting)</h3>
        ${q.pending_validations.length ? `<table><tr><th>Retailer</th><th>Design</th><th>Type</th><th class="num">Qty</th><th>Action</th></tr>
          ${q.pending_validations.map((e) => `<tr><td>${esc(e.retailer_name)}</td><td><b>${esc(e.design_code)}</b></td><td>${esc(e.entry_type)}</td><td class="num">${WW.num(e.qty)}</td>
            <td><button class="btn small good" data-gval="${e.id}">Validate</button> <button class="btn small danger" data-grej="${e.id}">Reject</button></td></tr>`).join("")}</table>`
          : WW.empty("Queue clear ✅")}
      </div>`;
    }
    const corrections = (await WW.api("GET", "/governance/corrections")).corrections;
    const feedback = (await WW.api("GET", "/governance/feedback")).feedback;
    const dataUse = (await WW.api("GET", "/governance/data-use")).records;
    html += `<div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h3>📝 Request a correction</h3>
        <p class="muted small">Report inaccurate or incomplete data (e.g. sales, stock, enquiries). The steward reviews and resolves it.</p>
        <form id="corrForm">
          <label>Field to correct<select id="corrField"><option>qty</option><option>entry_date</option><option>entry_type</option><option>note</option><option>other</option></select></label>
          <label>Current value<input id="corrCurrent" placeholder="What it shows now"></label>
          <label>Proposed value<input id="corrProposed" placeholder="What it should be"></label>
          <label>Reason<textarea id="corrReason" required placeholder="Explain the correction…"></textarea></label>
          <button class="btn primary" type="submit">Submit correction request</button>
        </form>
        <h3 style="margin-top:20px">Correction requests</h3>
        ${corrections.length ? corrections.map((c) => `<div style="border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:9px">
          <b>${esc(c.field)}</b>: ${esc(c.current_value || "—")} → ${esc(c.proposed_value || "—")} ${WW.statusBadge(c.status)}
          <div class="muted small">${esc(c.reason)}${c.resolution ? `<br><b>Resolution:</b> ${esc(c.resolution)}` : ""}</div>
          ${WW.isSteward() && c.status === "open" ? `<div class="actions"><button class="btn small good" data-corr-resolve="${c.id}">Mark resolved</button></div>` : ""}
        </div>`).join("") : WW.empty("No correction requests yet.")}
      </div>
      <div>
        <div class="card"><h3>💬 Community feedback</h3>
          <form id="fbForm">
            <label>Category<select id="fbCat"><option>General</option><option>Data quality</option><option>Production advice</option><option>Privacy & consent</option><option>Feature request</option></select></label>
            <label>Message<textarea id="fbMsg" required placeholder="Tell the community stewards…"></textarea></label>
            <button class="btn primary" type="submit">Send feedback</button>
          </form>
          <h3 style="margin-top:20px">Feedback thread</h3>
          ${feedback.length ? feedback.map((f) => `<div style="border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:9px">
            <b>${esc(f.category)}</b> ${WW.statusBadge(f.status)} <span class="muted small">· ${esc(f.org_name)}</span>
            <div style="margin-top:5px">${esc(f.message)}</div>
            ${f.response ? `<div class="notice green" style="margin:9px 0 0"><b>Steward response:</b> ${esc(f.response)}</div>` : ""}
            ${WW.isSteward() && f.status === "open" ? `<div class="actions"><input id="fbResp-${f.id}" placeholder="Type response…" style="flex:1"><button class="btn small primary" data-fb-respond="${f.id}">Respond & close</button></div>` : ""}
          </div>`).join("") : WW.empty("No feedback yet — start the conversation above.")}
        </div>
        <div class="card" style="margin-top:16px"><h3>🗂️ View data-use record</h3>
          <p class="muted small">Transparent record of what data you have shared, what actions were taken in your organisation, and when (e.g. in aggregated dashboards or pilot reports).</p>
          <div style="max-height:340px;overflow:auto"><table><tr><th>When</th><th>Action</th><th>Detail</th></tr>
          ${(dataUse || []).slice(0, 40).map((r) => `<tr><td class="small">${esc((r.ts || "").slice(0, 16).replace("T", " "))}</td><td><code>${esc(r.action)}</code></td><td class="small">${esc(r.detail)}</td></tr>`).join("") || `<tr><td colspan="3">${WW.empty("No records yet.")}</td></tr>`}</table></div>
        </div>
      </div>
    </div>`;
    return html;
  };
  WW.binders.governance = async () => {
    $$("[data-consent]").forEach((sw) => sw.addEventListener("change", async () => {
      try {
        await WW.api("PUT", "/governance/consents", { scope: sw.dataset.consent, granted: sw.checked });
        WW.toast(sw.checked ? "Consent granted — thank you for contributing to the commons." : "Consent withdrawn — excluded from future aggregates.");
        WW.render("governance");
      } catch (e) { WW.toast(esc(e.message), true); sw.checked = !sw.checked; }
    }));
    $$("[data-access]").forEach((b) => b.addEventListener("click", async () => {
      try { await WW.api("PUT", "/governance/access", { manufacturer_org_id: +b.dataset.access, granted: b.dataset.grant === "1" }); WW.render("governance"); }
      catch (e) { WW.toast(esc(e.message), true); }
    }));
    const wd = $("#withdrawBtn");
    if (wd) wd.addEventListener("click", () => {
      WW.modal(`<h3>Withdraw participation?</h3><p style="line-height:1.65">All consents will be switched off, manufacturers will no longer see your identity in new intelligence views, and your data will be excluded from <b>future</b> aggregates. Past published aggregate reports cannot be recalled, per the community data charter.</p>
        <div class="actions"><button class="btn danger" id="wdYes">Yes, withdraw participation</button><button class="btn" onclick="WW.closeModal()">Keep participating</button></div>`);
      $("#wdYes").addEventListener("click", async () => {
        try { const r = await WW.api("POST", "/governance/withdraw", {}); WW.closeModal(); WW.toast(esc(r.message)); WW.render("governance"); }
        catch (e) { WW.toast(esc(e.message), true); }
      });
    });
    const cf = $("#corrForm");
    if (cf) cf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("POST", "/governance/corrections", { field: $("#corrField").value, current_value: $("#corrCurrent").value, proposed_value: $("#corrProposed").value, reason: $("#corrReason").value }); WW.toast("Correction request submitted to the steward."); WW.render("governance"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    $$("[data-corr-resolve]").forEach((b) => b.addEventListener("click", async () => {
      await WW.api("POST", "/governance/corrections/" + b.dataset.corrResolve + "/resolve", { status: "resolved", resolution: "Reviewed and corrected by steward." });
      WW.toast("Correction resolved."); WW.render("governance");
    }));
    const fb = $("#fbForm");
    if (fb) fb.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("POST", "/governance/feedback", { category: $("#fbCat").value, message: $("#fbMsg").value }); WW.toast("Feedback sent. Thank you!"); WW.render("governance"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    $$("[data-fb-respond]").forEach((b) => b.addEventListener("click", async () => {
      const inp = $("#fbResp-" + b.dataset.fbRespond);
      await WW.api("POST", "/governance/feedback/" + b.dataset.fbRespond + "/respond", { response: inp ? inp.value : "", status: "closed" });
      WW.toast("Response sent."); WW.render("governance");
    }));
    $$("[data-gval],[data-grej]").forEach((b) => b.addEventListener("click", async () => {
      const id = b.dataset.gval || b.dataset.grej;
      await WW.api("PUT", "/demand/" + id, { status: b.dataset.gval ? "validated" : "rejected", validation_note: "Steward review (governance)" });
      WW.toast("Entry updated."); WW.render("governance");
    }));
  };
})();
