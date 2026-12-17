/* Weavewise ERP views: Raw-material purchase, Inventory, POS Billing,
   Accounting, Payroll, MIS Reports, Users & Accounts. */
(function () {
  "use strict";
  const WW = window.WW;
  const $ = WW.$, $$ = WW.$$;
  const esc = WW.esc;

  /* ---------------- Raw materials & purchases ---------------- */
  WW.Views.raw = async () => {
    if (!WW.isManufacturer()) return WW.guard("Raw-material purchase is a manufacturer workspace (yarn, dyes and trims for production).");
    const [mats, sups, pos] = await Promise.all([
      WW.api("GET", "/raw-materials"), WW.api("GET", "/suppliers"), WW.api("GET", "/purchase-orders"),
    ]);
    const lowCount = mats.materials.filter((m) => m.low_stock).length;
    return `
    <div class="grid kpis" style="margin-bottom:16px">
      <div class="card kpi"><div class="k-label">Materials tracked</div><div class="k-value">${mats.materials.length}</div></div>
      <div class="card kpi ${lowCount ? "warn" : ""}"><div class="k-label">At / below reorder level</div><div class="k-value">${lowCount}</div><div class="k-sub">needs purchase</div></div>
      <div class="card kpi"><div class="k-label">Suppliers</div><div class="k-value">${sups.suppliers.length}</div></div>
      <div class="card kpi"><div class="k-label">Purchase orders</div><div class="k-value">${pos.purchase_orders.length}</div></div>
    </div>
    <div class="grid two" style="align-items:start">
      <div>
        <div class="card"><h3>Raw materials</h3>
          ${mats.materials.length ? `<table><tr><th>Code</th><th>Material</th><th class="num">Stock</th><th class="num">Reorder</th><th class="num">Unit cost</th><th></th></tr>
            ${mats.materials.map((m) => `<tr><td><b>${esc(m.code)}</b></td><td>${esc(m.name)}<br><span class="muted small">${esc(m.category)}</span></td>
              <td class="num">${WW.num(m.stock_qty)} ${esc(m.uom)}</td><td class="num">${WW.num(m.reorder_level)}</td><td class="num">${WW.inr2(m.unit_cost)}</td>
              <td>${m.low_stock ? WW.badge("Reorder", "amber") : WW.badge("OK", "green")}</td></tr>`).join("")}</table>`
            : WW.empty("No materials yet — add yarn, dyes and trims below.")}
          <form id="matForm" style="margin-top:16px"><h3>Add raw material</h3><div class="form-grid">
            <label>Code<input name="code" required placeholder="RM-YARN30"></label>
            <label>Name<input name="name" required placeholder="Cotton yarn 30s"></label>
            <label>Category<select name="category"><option>Yarn</option><option>Dye</option><option>Thread</option><option>Fabric</option><option>Other</option></select></label>
            <label>Unit<input name="uom" value="kg"></label>
            <label>Unit cost ₹<input name="unit_cost" type="number" min="0" step="any"></label>
            <label>Opening stock<input name="stock_qty" type="number" min="0" step="any"></label>
            <label>Reorder level<input name="reorder_level" type="number" min="0" step="any"></label>
          </div><button class="btn primary" type="submit">Add material</button></form>
        </div>
        <div class="card" style="margin-top:16px"><h3>Suppliers</h3>
          ${sups.suppliers.length ? `<table><tr><th>Supplier</th><th>Contact</th><th>City</th><th>Lead</th></tr>
            ${sups.suppliers.map((s) => `<tr><td><b>${esc(s.name)}</b></td><td>${esc(s.contact_name)}<br><span class="muted small">${esc(s.phone)}</span></td><td>${esc(s.city)}</td><td>${s.lead_time_days}d</td></tr>`).join("")}</table>`
            : WW.empty("Add your first yarn / dye supplier below.")}
          <form id="supForm" style="margin-top:16px"><h3>Add supplier</h3><div class="form-grid">
            <label>Name<input name="name" required></label><label>Contact person<input name="contact_name"></label>
            <label>Phone<input name="phone"></label><label>City<input name="city"></label>
            <label>Category<select name="category"><option>Yarn</option><option>Dye</option><option>Thread</option><option>Fabric</option></select></label>
            <label>Lead time (days)<input name="lead_time_days" type="number" value="10"></label>
          </div><button class="btn primary" type="submit">Add supplier</button></form>
        </div>
      </div>
      <div class="card"><h3>Create purchase order (raw material)</h3>
        <form id="poForm">
          <div class="row2">
            <label>Supplier<select id="poSupplier" required>${sups.suppliers.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("") || `<option value="">Add a supplier first</option>`}</select></label>
            <label>Expected date<input id="poDate" type="date" value="${WW.today()}"></label>
          </div>
          <div id="poLines"></div>
          <div class="actions"><button class="btn" type="button" id="poAddLine">＋ Add line</button>
          <button class="btn primary" type="submit">Create purchase order</button></div>
          <p class="muted small">On goods receipt, stock increases and the value posts to Accounting as Dr Raw Material Inventory / Cr Accounts Payable.</p>
        </form>
        <h3 style="margin-top:22px">Purchase orders</h3><div id="poList">
          ${pos.purchase_orders.length ? pos.purchase_orders.map((po) => `<div style="border:1px solid var(--line);border-radius:11px;padding:13px;margin-bottom:10px">
            <b>${esc(po.po_no)}</b> · ${esc(po.supplier_name)} ${WW.statusBadge(po.status)}
            <span class="muted small">· ${esc(po.order_date)} → expected ${esc(po.expected_date)} · <b>${WW.inr2(po.total)}</b></span>
            <table style="margin-top:6px"><tr><th>Material</th><th class="num">Qty</th><th class="num">Received</th><th class="num">Unit cost</th></tr>
            ${po.items.map((i) => `<tr><td>${esc(i.material_code)} ${esc(i.material_name)}</td><td class="num">${WW.num(i.qty)}</td><td class="num">${WW.num(i.received_qty)}</td><td class="num">${WW.inr2(i.unit_cost)}</td></tr>`).join("")}</table>
            ${po.status !== "received" && po.status !== "cancelled" ? `<div class="actions"><button class="btn small primary" data-receive="${po.id}">Record goods receipt</button></div>` : ""}
          </div>`).join("") : WW.empty("No purchase orders yet.")}
        </div>
      </div>
    </div>`;
  };
  WW.binders.raw = async () => {
    let mats = [];
    try { mats = (await WW.api("GET", "/raw-materials")).materials; } catch (e) {}
    const linesBox = $("#poLines");
    const addLine = () => {
      if (!linesBox) return;
      const row = document.createElement("div");
      row.className = "row2 po-line";
      row.innerHTML = `<label>Material<select class="po-mat">${mats.map((m) => `<option value="${m.id}" data-cost="${m.unit_cost}">${esc(m.code)} — ${esc(m.name)}</option>`).join("")}</select></label>
        <label>Quantity<input class="po-qty" type="number" min="0" step="any" value="100"></label>
        <label>Unit cost ₹<input class="po-cost" type="number" min="0" step="any"></label>
        <button class="btn small danger" type="button">Remove</button>`;
      const sel = row.querySelector(".po-mat"), cost = row.querySelector(".po-cost");
      const sync = () => { cost.value = sel.selectedOptions[0] ? sel.selectedOptions[0].dataset.cost : ""; };
      sel.addEventListener("change", sync); sync();
      row.querySelector("button").addEventListener("click", () => row.remove());
      linesBox.appendChild(row);
    };
    addLine(); addLine();
    const addBtn = $("#poAddLine"); if (addBtn) addBtn.addEventListener("click", addLine);
    const mf = $("#matForm");
    if (mf) mf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("POST", "/raw-materials", Object.fromEntries(new FormData(mf).entries())); WW.toast("Raw material added."); WW.render("raw"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    const sf = $("#supForm");
    if (sf) sf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("POST", "/suppliers", Object.fromEntries(new FormData(sf).entries())); WW.toast("Supplier added."); WW.render("raw"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    const pf = $("#poForm");
    if (pf) pf.addEventListener("submit", async (e) => {
      e.preventDefault();
      const items = $$(".po-line").map((r) => ({
        material_id: +r.querySelector(".po-mat").value,
        qty: +r.querySelector(".po-qty").value || 0,
        unit_cost: +r.querySelector(".po-cost").value || 0,
      })).filter((i) => i.material_id && i.qty > 0);
      try {
        const r = await WW.api("POST", "/purchase-orders", { supplier_id: +$("#poSupplier").value, expected_date: $("#poDate").value, items });
        WW.toast(`Purchase order <b>${esc(r.po_no)}</b> created. Record the goods receipt when material arrives.`);
        WW.render("raw");
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    $$("[data-receive]").forEach((b) => b.addEventListener("click", async () => {
      const pos = (await WW.api("GET", "/purchase-orders")).purchase_orders;
      const po = pos.find((x) => x.id === +b.dataset.receive);
      if (!po) return;
      WW.modal(`<h3>Goods receipt — ${esc(po.po_no)}</h3><p class="muted">Enter quantities received today. Stock and accounting update automatically.</p>
        <form id="grnForm">${po.items.filter((i) => i.received_qty < i.qty).map((i) =>
          `<label>${esc(i.material_code)} — ${esc(i.material_name)} (ordered ${WW.num(i.qty)}, received ${WW.num(i.received_qty)})
            <input type="number" min="0" step="any" value="${i.qty - i.received_qty}" data-grn-item="${i.id}"></label>`).join("")}
        <div class="actions"><button class="btn primary" type="submit">Receive stock</button><button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div></form>`);
      $("#grnForm").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        const received = $$("[data-grn-item]").map((inp) => ({ item_id: +inp.dataset.grnItem, qty: +inp.value || 0 }));
        try {
          const r = await WW.api("POST", "/purchase-orders/" + po.id + "/receive", { received });
          WW.closeModal();
          WW.toast(`Goods received (${WW.inr2(r.received_value)}). Raw stock &amp; payables updated.`);
          WW.render("raw");
        } catch (err) { WW.toast(esc(err.message), true); }
      });
    }));
  };

  /* ---------------- Inventory ---------------- */
  WW.Views.inventory = async () => {
    const inv = await WW.api("GET", "/inventory");
    let sections = "";
    if (WW.isManufacturer()) {
      sections += `<div class="grid two" style="align-items:start">
        <div class="card"><h3>Finished goods stock (your looms)</h3>
          ${inv.finished.length ? `<table><tr><th>Design</th><th class="num">Units in stock</th><th>Health</th></tr>
            ${inv.finished.map((f) => `<tr><td><b>${esc(f.code)}</b> ${esc(f.name)}</td><td class="num">${WW.num(f.qty)}</td>
              <td>${inv.dead_stock.some((d) => d.code === f.code) ? WW.badge("Dead-stock risk", "red") : f.qty > 0 ? WW.badge("In stock", "green") : WW.badge("None", "grey")}</td></tr>`).join("")}</table>`
            : WW.empty("No finished stock recorded yet — receive a production order from the Planner.")}
        </div>
        <div class="card"><h3>Raw material stock</h3>
          ${inv.raw.length ? `<table><tr><th>Material</th><th class="num">Stock</th><th class="num">Reorder</th></tr>
            ${inv.raw.map((m) => `<tr><td><b>${esc(m.code)}</b> ${esc(m.name)}</td><td class="num">${WW.num(m.stock_qty)}</td><td class="num">${WW.num(m.reorder_level)}</td></tr>`).join("")}</table>`
            : WW.empty("No raw materials yet.")}
          <div class="actions"><a class="btn" href="#raw">Manage purchases →</a></div>
        </div></div>`;
    }
    if (WW.isRetailer()) {
      sections += `<div class="card"><h3>Retail stock at your store</h3>
        ${inv.retail.length ? `<table><tr><th>Design</th><th class="num">On hand</th><th class="num">Reorder at</th><th>Status</th></tr>
          ${inv.retail.map((s) => `<tr><td><b>${esc(s.code)}</b> ${esc(s.name)}</td><td class="num">${s.qty_on_hand}</td><td class="num">${s.reorder_level}</td>
            <td>${s.qty_on_hand <= s.reorder_level ? WW.badge("Reorder now", "amber") : WW.badge("In stock", "green")}</td></tr>`).join("")}</table>`
          : WW.empty("No retail stock yet — submit a stock snapshot on the Demand Board or bill via POS.")}
      </div>`;
    }
    if (WW.isSteward()) {
      sections += `<div class="notice blue">Steward view: dead-stock risks across the commons. Each organisation manages its own stock levels.</div>`;
    }
    const adjustOptions = WW.isManufacturer()
      ? `<option value="raw">Raw material (by material)</option><option value="finished">Finished goods (by design)</option>`
      : WW.isRetailer() ? `<option value="retail">Retail stock (by design)</option>` : "";
    return `${sections}
    <div class="card ${WW.isManufacturer() ? "bad" : ""}" style="margin-top:16px;${inv.dead_stock.length ? "border-color:#fca5a5;background:rgba(220,38,38,.06)" : ""}">
      <h3>☠ Dead-stock watch — stop producing what isn’t selling</h3>
      <p class="muted small">Designs with stock but little/no confirmed demand in 90 days. Weavewise tells you <b>which products are not being sold</b> so production can stop before dead stock accumulates.</p>
      ${inv.dead_stock.length ? `<table><tr><th>Design</th><th class="num">Total stock</th><th class="num">Confirmed (90d)</th><th class="num">Indicative</th><th>Risk</th><th>Suggestion</th></tr>
        ${inv.dead_stock.map((d) => `<tr><td><b>${esc(d.code)}</b> ${esc(d.name)}<br><span class="muted small">${esc(d.manufacturer)}</span></td>
          <td class="num">${d.total_stock}</td><td class="num">${WW.num(d.confirmed_demand)}</td><td class="num">${WW.num(d.indicative_demand)}</td>
          <td>${WW.badge(d.risk, d.risk.includes("Dead") ? "red" : "amber")}</td><td class="small">${esc(d.suggestion)}</td></tr>`).join("")}</table>`
        : `<div class="empty">No dead-stock risks detected. ✅ Every stocked design has confirmed demand signal.</div>`}
    </div>
    <div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h3>Stock movement ledger</h3>
        ${inv.movements.length ? `<table><tr><th>When</th><th>Type</th><th class="num">Δ Qty</th><th>Reason</th></tr>
          ${inv.movements.slice(0, 30).map((m) => `<tr><td class="small">${esc((m.ts || "").slice(0, 16).replace("T", " "))}</td><td>${esc(m.item_type)}</td>
            <td class="num">${m.qty_delta > 0 ? "+" : ""}${WW.num(m.qty_delta)}</td><td class="small">${esc(m.reason)} ${esc(m.ref || "")}</td></tr>`).join("")}</table>`
          : WW.empty("No movements yet.")}
      </div>
      ${adjustOptions ? `<div class="card"><h3>Manual stock adjustment</h3>
        <form id="adjForm">
          <label>Stock type<select id="adjType">${adjustOptions}</select></label>
          <label id="adjIdLabel">Item ID<input id="adjId" type="number" min="1" required placeholder="Material / design ID from tables above"></label>
          <label>Quantity change (+ add / − remove)<input id="adjQty" type="number" step="any" required placeholder="-10 / 25"></label>
          <label>Reason<input id="adjReason" placeholder="e.g. damage, opening count"></label>
          <button class="btn primary" type="submit">Apply adjustment</button>
        </form><p class="muted small">For manufacturers, finished-goods adjustments use catalogue design IDs; for retailers, design IDs. IDs are shown in the tables above.</p>
      </div>` : ""}
    </div>`;
  };
  WW.binders.inventory = async () => {
    const f = $("#adjForm");
    if (f) f.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await WW.api("POST", "/inventory/adjust", {
          item_type: $("#adjType").value, item_id: +$("#adjId").value,
          qty_delta: +$("#adjQty").value, reason: $("#adjReason").value,
        });
        WW.toast("Stock adjusted."); WW.render("inventory");
      } catch (err) { WW.toast(esc(err.message), true); }
    });
  };

  /* ---------------- POS ---------------- */
  let cart = [];
  /* ---------------- Invoice printing (formats: thermal-80/58, a4, a5) ---------------- */
  function invoiceFmt() { return WW.settings.invoice_format || "a4"; }
  function invoiceLogoImg(path, h) {
    return path ? `<img src="/${esc(path)}" alt="" style="height:${h}px;max-width:200px;object-fit:contain">` : "";
  }
  function invoiceDocHtml(o, fmtOverride) {
    const fmt = fmtOverride || invoiceFmt();
    const thermal = fmt.startsWith("thermal");
    const modern = fmt.endsWith("-modern");
    if (thermal) {
      const small = fmt.includes("58");
      const w = small ? "52mm" : "72mm";
      const fs = small ? "11.5px" : "13px";
      const itemRows = o.items.map((i) => modern
        ? `<div class="inv-line"><span>${esc(i.desc)} <span style="opacity:.65">×${esc(i.qty)}</span></span><b>${WW.inr2(i.amount)}</b></div>`
        : `<div>${esc(i.desc)}</div><div class="inv-line"><span>${esc(i.qty)} x ${WW.inr2(i.rate)}</span><b>${WW.inr2(i.amount)}</b></div>`).join("");
      const totalRow = modern
        ? `<div style="background:#000;color:#fff;padding:6px 8px;border-radius:6px" class="inv-line"><span>TOTAL</span><b>${WW.inr2(o.total)}</b></div>`
        : `<div class="inv-line" style="font-size:1.25em;font-weight:800"><span>TOTAL</span><span>${WW.inr2(o.total)}</span></div>`;
      return `<div id="printArea" class="inv-thermal" style="width:${w};margin:0 auto;font-family:ui-monospace,Consolas,monospace;font-size:${fs};line-height:1.45;color:#000">
        <div style="text-align:center">${invoiceLogoImg(o.logoPath, modern ? 54 : 36)}<div style="font-weight:800;font-size:${modern ? "1.3em" : "1.15em"}">${esc(o.orgName)}</div>
        ${o.gstin ? `<div>GSTIN ${esc(o.gstin)}</div>` : ""}${o.city ? `<div>${esc(o.city)}</div>` : ""}</div>
        <div style="border-top:1px dashed #000;margin:8px 0"></div>
        <div style="text-align:center;font-weight:800">${esc(o.title)}</div>
        <div class="inv-line"><span>${esc(o.docNo)}</span><span>${esc(o.docDate)}</span></div>
        <div><b>${esc(o.partyLabel)}:</b> ${esc(o.partyName)}${o.partySub ? `<br><span>${esc(o.partySub)}</span>` : ""}</div>
        <div style="border-top:1px dashed #000;margin:8px 0"></div>
        ${itemRows}
        <div style="border-top:1px dashed #000;margin:8px 0"></div>
        <div class="inv-line"><span>Subtotal</span><span>${WW.inr2(o.subtotal)}</span></div>
        ${o.discount ? `<div class="inv-line"><span>Discount</span><span>- ${WW.inr2(o.discount)}</span></div>` : ""}
        <div class="inv-line"><span>${esc(o.taxLabel || "GST")}</span><span>${WW.inr2(o.tax)}</span></div>
        ${totalRow}
        ${o.paymentLine ? `<div style="margin-top:6px">${esc(o.paymentLine)}</div>` : ""}
        ${o.notes ? `<div style="margin-top:6px">${esc(o.notes)}</div>` : ""}
        <div style="text-align:center;margin-top:10px">${esc(o.footer || "")}</div>
        <div style="text-align:center;margin-top:8px">- - - - - - - - - - - -</div></div>`;
    }
    const maxW = fmt === "a5" ? "148mm" : "170mm";
    const headStyle = modern
      ? "background:#000;color:#fff;padding:14px 16px;border-radius:10px;-webkit-print-color-adjust:exact;print-color-adjust:exact"
      : "display:flex;gap:14px;align-items:center;border-bottom:2px solid var(--line);padding-bottom:10px";
    const thStyle = modern ? ' style="background:#000;color:#fff;-webkit-print-color-adjust:exact;print-color-adjust:exact"' : "";
    return `<div id="printArea" style="max-width:${maxW};margin:0 auto">
      <div style="${headStyle}">
        ${invoiceLogoImg(o.logoPath, 54)}
        <div><h2 style="margin:0;${modern ? "color:#fff" : ""}">${esc(o.orgName)}</h2>
        <div class="${modern ? "" : "muted"} small" ${modern ? 'style="color:#ddd"' : ""}>${esc(o.title)} ${esc(o.docNo)} · ${esc(o.docDate)}${o.gstin ? " · GSTIN " + esc(o.gstin) : ""}${o.city ? " · " + esc(o.city) : ""}</div></div>
      </div>
      <p><b>${esc(o.partyLabel)}:</b> ${esc(o.partyName)}${o.partySub ? ` <span class="muted small">${esc(o.partySub)}</span>` : ""}${o.paymentLine ? ` · ${esc(o.paymentLine)}` : ""}</p>
      ${o.notes ? `<p class="muted small">Note: ${esc(o.notes)}</p>` : ""}
      <table><tr><th${thStyle}>Item</th><th class="num"${thStyle}>Qty</th><th class="num"${thStyle}>Rate</th><th class="num"${thStyle}>Amount</th></tr>
      ${o.items.map((i) => `<tr><td>${esc(i.desc)}</td><td class="num">${esc(i.qty)}</td><td class="num">${WW.inr2(i.rate)}</td><td class="num">${WW.inr2(i.amount)}</td></tr>`).join("")}</table>
      <dl class="kv"><dt>Subtotal</dt><dd>${WW.inr2(o.subtotal)}</dd>
      ${o.discount ? `<dt>Discount</dt><dd>- ${WW.inr2(o.discount)}</dd>` : ""}
      <dt>${esc(o.taxLabel || "GST")}</dt><dd>${WW.inr2(o.tax)}</dd>
      <dt>Total</dt><dd style="font-size:20px">${WW.inr2(o.total)}</dd></dl>
      <p class="muted small">${esc(o.footer || "")}</p></div>`;
  }
  WW.invoiceDocHtml = invoiceDocHtml;
  WW.printInvoice = (fmtOverride) => {
    const fmt = fmtOverride || invoiceFmt();
    const page = fmt.includes("58") ? "size:58mm auto;margin:3mm"
      : fmt.startsWith("thermal") ? "size:80mm auto;margin:4mm"
      : fmt === "a5" ? "size:A5 portrait;margin:10mm" : "size:A4 portrait;margin:12mm";
    if (WW.printWithPage) WW.printWithPage(page); else window.print();
  };

  WW.Views.pos = async () => {
    if (!WW.isRetailer()) return `<div class="notice red"><b>Confidentiality firewall.</b> POS billing, retail prices, margins and revenue belong to retailer accounts only. Manufacturer accounts always receive “403 — retailer only” from these endpoints, and this data lives in a separate Confidential Vault database that manufacturer code paths never open.</div>`;
    const [prices, bills] = await Promise.all([WW.api("GET", "/pos/prices"), WW.api("GET", "/pos/bills")]);
    cart = [];
    return `
    <div class="actions" style="margin:0 0 12px"><button class="btn" type="button" id="posFocusBtn">⛶ Focus billing</button><button class="btn" type="button" id="posExitBtn">← Exit billing</button><span class="muted small">Prices are edited in <a href="#pricing">Item Pricing</a>. Scan a barcode or tap items to bill.</span></div>
    <div class="notice green">🔒 <b>Confidential to ${esc(WW.user.org_name)}.</b> Retail prices, unit costs, margins and revenue below are visible only to your own organisation. Manufacturers receive aggregated demand quantities only — never prices or revenue.</div>
    <div class="pos-layout">
      <div>
        <div class="card"><h3>1 · Pick or scan items to bill</h3>
          <div class="actions" style="margin:0 0 12px"><button class="btn small" type="button" id="copyStoreLink">🔗 Copy online-store link</button><span class="muted small">Online-store listings are public; everything else here stays confidential.</span></div>
          ${prices.prices.length ? prices.prices.map((p) => `<div class="pos-item-row" style="display:flex;gap:8px;margin-bottom:8px">
            <button type="button" class="pos-item" style="flex:1;margin:0" data-add="${p.design_id}">
            <span><b>${esc(p.code)}</b> ${esc(p.name)}<br><span class="muted small">Stock at your store updates on billing</span></span>
            <span><b>${WW.inr2(p.retail_price)}</b> <span class="badge teal">＋ Add</span></span></button>
            <button class="btn small ${p.online_active ? "primary" : ""}" data-online="${p.design_id}" title="Toggle public online-store listing">${p.online_active ? "● Live" : "○ Off"}</button></div>`).join("")
            : WW.empty('No priced items yet — set retail prices in <a href="#pricing">Item Pricing</a> first, then they appear here.')}
        </div>
      </div>
      <div class="card" style="position:sticky;top:118px"><h3>🧾 New bill</h3>
        <label>Scan barcode<input id="scanInput" autocomplete="off" placeholder="Scan, or type MW-… / RT-… / WW-D128 and press Enter"></label>
        <div id="cartBox">${WW.empty("Cart is empty — tap an item to add it.")}</div>
        <form id="billForm">
          <label>Customer<input id="billCustomer" value="Walk-in customer"></label>
          <div class="row2">
            <label>Invoice date (automatic)<input id="billDateAuto" value="${WW.today()}" readonly></label>
            <label>Invoice No (automatic)<input id="billNoAuto" value="…" readonly></label>
          </div>
          <div class="row2">
            <label>Payment mode<select id="billPayment"><option>UPI</option><option>Bank Transfer</option><option>Cash</option><option>Card</option><option>Cheque</option><option>Credit</option></select></label>
            <label>Discount (${esc(WW.settings.currency_symbol || "₹")})<input id="billDiscount" type="number" min="0" step="any" value="0"></label>
          </div>
          <div class="row2">
            <label>Payment reference / UTR (optional)<input id="billPayRef" placeholder="e.g. UTR123456789"></label>
            <label>Bill notes (printed)<input id="billNotes" placeholder="Optional note for the customer"></label>
          </div>
          <label>Loyalty points to redeem (100 pts = ${WW.money(10)})<input id="billRedeem" type="number" min="0" step="1" value="0"></label>
          <div id="billTotals" style="margin:10px 0"></div>
          <button class="btn primary big" type="submit" id="billSubmit">✓ Complete bill (posts to accounting)</button>
          <p class="muted small">GST ${esc(WW.settings.gst_rate || "5")}% (Business Settings) is added. Named customers earn 1 loyalty point per ${WW.money(100)} billed. Billing also records a <b>sale quantity</b> on the shared Demand Board (no prices!) and reduces your retail stock.</p>
        </form>
      </div>
    </div>
    <details class="pos-more"><summary>Records &amp; closing — purchases, credit notes, loyalty, day-end &amp; recent bills</summary>
    <div class="card" style="margin-top:16px"><h3>⭐ Loyalty points (your customers)</h3><div id="loyaltyBox">${WW.empty("Loading loyalty…")}</div></div>
    <div class="card" style="margin-top:16px"><h3>Purchase bills from manufacturers</h3>
      <p class="muted small" style="margin-top:0">Wholesale invoices issued to you. Confirm receipt to take the stock in; record payment with its mode &amp; reference. Your resale prices stay private — manufacturers only ever see quantities sold.</p>
      <div id="wsPurchases">${WW.empty("Loading purchase bills…")}</div>
      <h4 style="margin:16px 0 6px">Credit notes received</h4><div id="wsCredits">${WW.empty("Loading credit notes…")}</div>
    </div>
    <div class="card" style="margin-top:16px"><h3>Credit notes to customers</h3>
      <form id="posCreditForm"><div class="form-grid">
        <label>Against bill<select id="pcBill">${bills.bills.filter((b) => b.status === "paid").map((b) => `<option value="${b.id}">${esc(b.bill_no)} · ${esc(b.customer_name)} · ${WW.inr2(b.total)}</option>`).join("")}</select></label>
        <label>Credit amount (${esc(WW.settings.currency_symbol || "₹")})<input id="pcAmount" type="number" min="0" step="any" required></label>
        <label>Refund mode<select id="pcMode"><option>UPI</option><option>Bank Transfer</option><option>Cash</option><option>Card</option><option>Cheque</option></select></label>
        <label>Reference / UTR<input id="pcRef" placeholder="Optional"></label>
      </div>
      <label>Reason<input id="pcReason" required placeholder="e.g. Damaged piece returned"></label>
      <label style="display:flex;gap:9px;align-items:center"><input type="checkbox" id="pcGoods" style="width:auto"> Goods returned to stock (add return lines below)</label>
      <div id="pcLines"></div>
      <div class="actions"><button class="btn" type="button" id="pcAddLine">+ Return line</button>
      <button class="btn primary" type="submit">Issue credit note</button> <span class="error" id="pcError"></span></div></form>
      <div id="posCreditList" style="margin-top:12px"></div>
    </div>
    <div class="card" style="margin-top:16px"><h3>Day-End Closing</h3><div id="dayCloseBox">${WW.empty("Loading day summary…")}</div></div>
    <div class="card" style="margin-top:16px"><h3>Recent bills (confidential)</h3>
      ${bills.bills.length ? `<div style="overflow:auto"><table><tr><th>Bill</th><th>Date</th><th>Customer</th><th>Payment</th><th>Items</th><th class="num">Total</th><th>Status</th><th></th></tr>
        ${bills.bills.slice(0, 25).map((b) => `<tr><td><b>${esc(b.bill_no)}</b></td><td>${esc(b.bill_date)}</td><td>${esc(b.customer_name)}</td><td>${esc(b.payment_mode)}${b.payment_ref ? `<br><span class="muted small">${esc(b.payment_ref)}</span>` : ""}</td>
          <td class="small">${(b.items || []).map((i) => `${esc(i.description)} ×${i.qty}`).join("<br>")}</td>
          <td class="num"><b>${WW.inr2(b.total)}</b></td><td>${WW.statusBadge(b.status)}</td>
          <td style="white-space:nowrap"><button class="btn small" data-print="${b.id}">Print</button> <button class="btn small" data-share="${b.id}">WhatsApp</button> <button class="btn small" data-notes-bill="${b.id}">Notes</button>
          ${b.status === "paid" && WW.perm("finance_view") ? ` <button class="btn small danger" data-void="${b.id}">Void</button>` : ""}</td></tr>`).join("")}</table></div>`
        : WW.empty("No bills yet this session.")}
    </div></details>`;
  };
  WW.binders.pos = async () => {
    if (!WW.isRetailer()) return;
    const prices = (await WW.api("GET", "/pos/prices")).prices;
    const byId = {}; prices.forEach((p) => (byId[p.design_id] = p));
    const renderCart = () => {
      const box = $("#cartBox"); if (!box) return;
      if (!cart.length) {
        box.innerHTML = WW.empty("Cart is empty — tap an item to add it.");
        $("#billTotals").innerHTML = ""; return;
      }
      box.innerHTML = cart.map((c, idx) => {
        const p = byId[c.design_id];
        return `<div class="cart-line"><span><b>${esc(p.code)}</b> ${esc(p.name)}<br><span class="muted small">${WW.inr2(p.retail_price)} each</span></span>
          <span style="display:flex;gap:6px;align-items:center">
            <input type="number" min="1" class="qty-input" value="${c.qty}" data-cartqty="${idx}">
            <b>${WW.inr2(p.retail_price * c.qty)}</b>
            <button class="btn small danger" type="button" data-cartdel="${idx}">✕</button></span></div>`;
      }).join("");
      const subtotal = cart.reduce((a, c) => a + byId[c.design_id].retail_price * c.qty, 0);
      const redeemDisc = Math.min((+($("#billRedeem").value || 0)) / 10, subtotal);
      const discount = Math.min(+($("#billDiscount").value || 0) + redeemDisc, subtotal);
      const gstRate = parseFloat(WW.settings.gst_rate || "5") / 100;
      const tax = Math.round((subtotal - discount) * gstRate * 100) / 100;
      $("#billTotals").innerHTML = `
        <div style="display:flex;justify-content:space-between"><span class="muted">Subtotal</span><b>${WW.inr2(subtotal)}</b></div>
        <div style="display:flex;justify-content:space-between"><span class="muted">Discount</span><span>− ${WW.inr2(discount)}</span></div>
        <div style="display:flex;justify-content:space-between"><span class="muted">GST (${esc(WW.settings.gst_rate || "5")}%)</span><span>${WW.inr2(tax)}</span></div>
        <div style="display:flex;justify-content:space-between;margin-top:6px"><span><b>Total</b></span><span class="cart-total">${WW.inr2(subtotal - discount + tax)}</span></div>`;
      $$("[data-cartqty]").forEach((inp) => inp.addEventListener("change", () => { cart[+inp.dataset.cartqty].qty = Math.max(1, +inp.value || 1); renderCart(); }));
      $$("[data-cartdel]").forEach((b) => b.addEventListener("click", () => { cart.splice(+b.dataset.cartdel, 1); renderCart(); }));
    };
    $$("[data-add]").forEach((b) => b.addEventListener("click", () => {
      const id = +b.dataset.add;
      const line = cart.find((c) => c.design_id === id);
      if (line) line.qty += 1; else cart.push({ design_id: id, qty: 1 });
      renderCart();
    }));
    const addToCartById = (id) => {
      const line = cart.find((c) => c.design_id === id);
      if (line) line.qty += 1; else cart.push({ design_id: id, qty: 1 });
      renderCart();
    };
    const scanLookup = async (raw) => {
      const v = (raw || "").trim();
      if (!v) return;
      try {
        const r = await WW.api("GET", "/barcode/lookup?value=" + encodeURIComponent(v));
        const d = r.design;
        if (!byId[d.id]) {
          WW.toast(`<b>${esc(d.code)}</b> found but has no retail price yet — set its price first.`, true);
          return;
        }
        addToCartById(d.id);
        WW.toast(`Scanned <b>${esc(d.code)} — ${esc(d.name)}</b> added to bill.`);
      } catch (e) { WW.toast(esc(e.message), true); }
    };
    const scanEl = $("#scanInput");
    if (scanEl) scanEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); scanLookup(scanEl.value); scanEl.value = ""; }
    });
    /* Keyboard-wedge barcode scanners: rapid burst of characters + Enter
       anywhere on the POS screen (outside text fields) adds the product. */
    if (window._posScanHandler) document.removeEventListener("keydown", window._posScanHandler);
    let _scanBuf = "", _scanTimes = [];
    window._posScanHandler = (e) => {
      if (!(location.hash || "").startsWith("#pos")) return;
      const tEl = e.target;
      const tag = (tEl && tEl.tagName) || "";
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || (tEl && tEl.isContentEditable)) {
        _scanBuf = ""; _scanTimes = []; return;
      }
      const now = Date.now();
      if (e.key === "Enter") {
        const v = _scanBuf, times = _scanTimes;
        _scanBuf = ""; _scanTimes = [];
        if (v.length >= 4 && times.length >= 2) {
          let fast = true;
          for (let i = 1; i < times.length; i++) if (times[i] - times[i - 1] > 80) { fast = false; break; }
          if (fast) { e.preventDefault(); scanLookup(v); }
        }
        return;
      }
      if (e.key && e.key.length === 1) {
        if (_scanTimes.length && now - _scanTimes[_scanTimes.length - 1] > 300) { _scanBuf = ""; _scanTimes = []; }
        _scanBuf += e.key; _scanTimes.push(now);
        if (_scanBuf.length > 64) { _scanBuf = ""; _scanTimes = []; }
      }
    };
    document.addEventListener("keydown", window._posScanHandler);
    const posFocusBtn = $("#posFocusBtn");
    if (posFocusBtn) posFocusBtn.addEventListener("click", () => document.body.classList.add("billing-focus"));
    const posExitBtn = $("#posExitBtn");
    if (posExitBtn) posExitBtn.addEventListener("click", () => { document.body.classList.remove("billing-focus"); location.hash = "#dashboard"; });
    if (!window._posFocusEscWired) {
      window._posFocusEscWired = true;
      document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") document.body.classList.remove("billing-focus");
      });
    }
    const disc = $("#billDiscount"); if (disc) disc.addEventListener("input", renderCart);
    const red = $("#billRedeem"); if (red) red.addEventListener("input", renderCart);
    $$("[data-saveprice]").forEach((b) => b.addEventListener("click", async () => {
      const id = b.dataset.saveprice;
      try {
        await WW.api("PUT", "/pos/prices", { design_id: +id, retail_price: +$(`[data-price="${id}"]`).value, unit_cost: +$(`[data-cost="${id}"]`).value });
        WW.toast("Retail price updated in your Confidential Vault."); WW.render("pos");
      } catch (e) { WW.toast(esc(e.message), true); }
    }));
    const pf = $("#priceForm");
    if (pf) pf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("PUT", "/pos/prices", { design_id: +$("#priceDesign").value, retail_price: +$("#priceRetail").value, unit_cost: +$("#priceCost").value }); WW.toast("Price set."); WW.render("pos"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    const bf = $("#billForm");
    if (bf) bf.addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!cart.length) { WW.toast("Add at least one item to the bill.", true); return; }
      try {
        const r = await WW.api("POST", "/pos/bills", {
          items: cart.map((c) => ({ design_id: c.design_id, qty: c.qty })),
          customer_name: $("#billCustomer").value, payment_mode: $("#billPayment").value,
          discount: +$("#billDiscount").value || 0, payment_ref: ($("#billPayRef") || {}).value || "",
          notes: ($("#billNotes") || {}).value || "", redeem_points: +$("#billRedeem").value || 0,
        });
        cart = [];
        WW.modal(`<h3>✓ Bill ${esc(r.bill_no)} complete</h3>
          <div class="kv"><dt>Subtotal</dt><dd>${WW.inr2(r.subtotal)}</dd><dt>Discount</dt><dd>− ${WW.inr2(r.discount)}</dd>
          <dt>GST ${esc(WW.settings.gst_rate || "5")}%</dt><dd>${WW.inr2(r.tax)}</dd><dt>Total paid</dt><dd style="font-size:20px">${WW.inr2(r.total)}</dd>
          ${r.points_earned ? `<dt>Loyalty earned</dt><dd>+${r.points_earned} pts</dd>` : ""}</div>
          <p class="muted small">Posted to your accounting (sales, tax payable, COGS). A price-free sale quantity went to the shared Demand Board. Use Print on the bill row to print/share the invoice.</p>
          <div class="actions"><button class="btn primary" onclick="WW.closeModal()">Done</button></div>`);
        setTimeout(() => WW.render("pos"), 600);
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    $$("[data-void]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Void this bill? Stock will be restored and accounting reversed.")) return;
      try { await WW.api("POST", "/pos/bills/" + b.dataset.void + "/void", {}); WW.toast("Bill voided and reversed."); WW.render("pos"); }
      catch (e) { WW.toast(esc(e.message), true); }
    }));
    /* loyalty balances */
    WW.api("GET", "/pos/loyalty").then((r) => {
      const box = $("#loyaltyBox");
      if (!box) return;
      box.innerHTML = r.loyalty && r.loyalty.length
        ? `<table><tr><th>Customer</th><th class="num">Earned</th><th class="num">Redeemed</th><th class="num">Balance (pts)</th></tr>
           ${r.loyalty.map((l) => `<tr><td><b>${esc(l.customer_name)}</b></td><td class="num">${l.earned}</td><td class="num">${l.redeemed}</td><td class="num"><b>${l.balance}</b></td></tr>`).join("")}</table>
           <p class="muted small">Earn 1 pt per ${WW.money(100)} · redeem 100 pts = ${WW.money(10)} off (enter the customer name exactly on the bill).</p>`
        : WW.empty("No loyalty activity yet — named customers earn points on bills over " + WW.money(100) + ".");
    }).catch(() => {});
    /* online-store toggles + link */
    $$("[data-online]").forEach((b) => b.addEventListener("click", async () => {
      const p = byId[+b.dataset.online];
      try {
        const r = await WW.api("PUT", "/pos/online", { design_id: p.design_id, active: !p.online_active, online_price: p.online_price || p.retail_price });
        WW.toast(r.active ? `“${p.code}” is now live on your online store.` : `“${p.code}” removed from online store.`);
        WW.render("pos");
      } catch (e) { WW.toast(esc(e.message), true); }
    }));
    const copyBtn = $("#copyStoreLink");
    if (copyBtn) copyBtn.addEventListener("click", async () => {
      const link = `${location.origin}/store.html?org=${WW.user.org_id}`;
      try { await navigator.clipboard.writeText(link); WW.toast("Online-store link copied: " + esc(link)); }
      catch (e) { WW.modal(`<h3>Your online store</h3><p>Share this link:</p><p><code>${esc(link)}</code></p><div class="actions"><button class="btn primary" onclick="WW.closeModal()">Done</button></div>`); }
    });
    /* print + WhatsApp share invoice */
    let billsCache = [];
    WW.api("GET", "/pos/bills").then((r) => { billsCache = r.bills; }).catch(() => {});
    const invoiceText = (b) => {
      const lines = (b.items || []).map((i) => `• ${i.description} ×${i.qty} — ${WW.inr2(i.line_total)}`).join("\n");
      return `${WW.user.org_name}\nTax Invoice ${b.bill_no} · ${b.bill_date}\nCustomer: ${b.customer_name}\n${lines}\nSubtotal ${WW.inr2(b.subtotal)} · Discount ${WW.inr2(b.discount)} · GST ${WW.inr2(b.tax)}\nTotal: ${WW.inr2(b.total)} (${b.payment_mode}${b.payment_ref ? " · Ref " + b.payment_ref : ""})${b.notes ? "\nNote: " + b.notes : ""}`;
    };
    $$("[data-print]").forEach((b) => b.addEventListener("click", async () => {
      const bill = billsCache.find((x) => x.id === +b.dataset.print);
      if (!bill) return buyToast();
      function buyToast() { WW.toast("Bill data still loading — try again in a moment.", true); }
      let gstin = "";
      try { gstin = (await WW.api("GET", "/settings")).org.gstin || ""; } catch (e) {}
      WW.modal(invoiceDocHtml({
        logoPath: WW.user.logo_path, orgName: WW.user.org_name, gstin, city: "",
        title: "Tax Invoice", docNo: bill.bill_no, docDate: bill.bill_date,
        partyLabel: "Customer", partyName: bill.customer_name,
        items: (bill.items || []).map((i) => ({ desc: i.description, qty: i.qty, rate: i.unit_price, amount: i.line_total })),
        subtotal: bill.subtotal, discount: bill.discount, tax: bill.tax,
        taxLabel: `GST (${WW.settings.gst_rate || "5"}%)`, total: bill.total,
        paymentLine: `Payment: ${bill.payment_mode}${bill.payment_ref ? " · Ref " + bill.payment_ref : ""}`,
        notes: bill.notes, footer: "Thank you for shopping with us. Generated by Weavewise POS.",
      }) + `<div class="actions"><button class="btn primary" onclick="WW.printInvoice()">🖨 Print invoice</button>
        <button class="btn" onclick="WW.closeModal()">Close</button></div>`);
    }));
    $$("[data-share]").forEach((b) => b.addEventListener("click", () => {
      const bill = billsCache.find((x) => x.id === +b.dataset.share);
      if (!bill) { WW.toast("Bill data still loading — try again in a moment.", true); return; }
      window.open("https://wa.me/?text=" + encodeURIComponent(invoiceText(bill)), "_blank");
    }));
    /* automatic next invoice number + date */
    WW.api("GET", "/pos/next-number").then((r) => {
      const el = $("#billNoAuto"); if (el) el.value = r.bill_no;
      const dc = $("#billDateAuto"); if (dc) dc.value = r.invoice_date;
    }).catch(() => {});
    /* purchase bills from manufacturers */
    let wsPurchCache = [];
    async function loadPurchases() {
      const box = $("#wsPurchases");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/wholesale-invoices");
        wsPurchCache = r.invoices;
        box.innerHTML = r.invoices.length ? r.invoices.map((inv) => wsRow(inv, "buyer")).join("")
          : WW.empty("No purchase bills yet — manufacturers issue them from Wholesale Billing.");
        $$("[data-ws-receive]", box).forEach((b) => b.addEventListener("click", async () => {
          try { await WW.api("POST", "/wholesale-invoices/" + b.dataset.wsReceive + "/receive", {}); WW.toast("Goods received into your stock."); WW.render("pos"); }
          catch (err) { WW.toast(esc(err.message), true); }
        }));
        $$("[data-ws-pay]", box).forEach((b) => b.addEventListener("click", () => {
          const inv = wsPurchCache.find((x) => x.id === +b.dataset.wsPay);
          if (inv) openPayModal(inv);
        }));
        $$("[data-ws-waybill]", box).forEach((b) => b.addEventListener("click", () => showWaybillsFor("wholesale_invoice", +b.dataset.wsWaybill)));
        $$("[data-ws-notes]", box).forEach((b) => b.addEventListener("click", () => {
          WW.modal(`<h3>Notes — purchase bill</h3>${notesHtml("wholesale_invoice", +b.dataset.wsNotes)}
            <div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
          WW.bindNotes($("#modalCard"));
        }));
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    }
    async function loadWsCredits() {
      const box = $("#wsCredits");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/wholesale-credit-notes");
        box.innerHTML = r.credit_notes.length ? r.credit_notes.map((cn) => `
          <div class="user-row"><span class="avatar" style="background:#404040">${esc((cn.seller_name || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase())}</span>
            <div class="user-main"><b>${esc(cn.credit_no)} · ${esc(cn.seller_name)}</b>
            <span class="user-email">${esc(cn.credit_date)} · ${esc(cn.reason || "")}</span>
            <small>${cn.items.map((i) => `${esc(i.code)} ×${i.qty}`).join(" · ")}</small>
            <span class="user-badges">${WW.badge(cn.status === "accepted" ? "Accepted" : "Issued", cn.status === "accepted" ? "green" : "amber")} ${WW.badge(WW.inr2(cn.total), "teal")}</span></div>
            <div class="user-actions">${!cn.accepted_at ? `<button class="btn small primary" data-ws-credit-accept="${cn.id}">Accept credit note</button>` : ""}</div></div>`).join("")
          : WW.empty("No credit notes from manufacturers yet.");
        $$("[data-ws-credit-accept]", box).forEach((b) => b.addEventListener("click", async () => {
          try { await WW.api("POST", "/wholesale-credit-notes/" + b.dataset.wsCreditAccept + "/accept", {}); WW.toast("Credit note accepted — payable and stock adjusted."); WW.render("pos"); }
          catch (err) { WW.toast(esc(err.message), true); }
        }));
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    }
    /* POS credit notes */
    const pcDesignOpts = prices.map((p) => `<option value="${p.design_id}">${esc(p.code)} — ${esc(p.name)}</option>`).join("");
    const pcAddLine = () => {
      const box = $("#pcLines");
      if (!box) return;
      const row = document.createElement("div");
      row.className = "ws-line";
      row.innerHTML = `<label style="flex:1;min-width:170px;margin:0">Design<select class="pc-design">${pcDesignOpts}</select></label>
        <label style="margin:0">Qty returned<input class="pc-qty" type="number" min="0" step="any" value="1" style="width:100px"></label>
        <button class="btn small danger" type="button">Remove</button>`;
      row.querySelector("button").addEventListener("click", () => row.remove());
      box.appendChild(row);
    };
    const pcAddBtn = $("#pcAddLine");
    if (pcAddBtn) pcAddBtn.addEventListener("click", pcAddLine);
    pcAddLine();
    async function loadPosCredits() {
      const box = $("#posCreditList");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/pos/credit-notes");
        box.innerHTML = r.credit_notes.length ? `<table><tr><th>Credit Note</th><th>Date</th><th>Bill · Customer</th><th>Reason</th><th>Refund</th><th class="num">Amount</th></tr>
          ${r.credit_notes.map((cn) => `<tr><td><b>${esc(cn.credit_no)}</b></td><td>${esc(cn.credit_date)}</td><td>${esc(cn.bill_no)} · ${esc(cn.customer_name)}</td>
            <td>${esc(cn.reason || "")}</td><td>${esc(cn.payment_mode || "")}${cn.payment_ref ? " · " + esc(cn.payment_ref) : ""}${cn.goods_returned ? ` · ${WW.badge("Goods returned", "teal")}` : ""}</td>
            <td class="num">−${WW.inr2(cn.amount)}</td></tr>`).join("")}</table>`
          : WW.empty("No credit notes issued yet.");
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    }
    const pcForm = $("#posCreditForm");
    if (pcForm) pcForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#pcError").textContent = "";
      const items = $$("#pcLines .ws-line").map((row) => ({
        design_id: +row.querySelector(".pc-design").value, qty: +row.querySelector(".pc-qty").value || 0,
      })).filter((i) => i.qty > 0);
      try {
        const r = await WW.api("POST", "/pos/credit-notes", {
          pos_sale_id: +$("#pcBill").value, amount: +$("#pcAmount").value || 0,
          payment_mode: $("#pcMode").value, payment_ref: $("#pcRef").value.trim(),
          reason: $("#pcReason").value.trim(), goods_returned: $("#pcGoods").checked, items,
        });
        WW.toast(`Credit note <b>${esc(r.credit_note.credit_no)}</b> issued against the bill.`);
        WW.render("pos");
      } catch (err) { $("#pcError").textContent = err.message; }
    });
    /* day-end closing */
    async function loadDayClose() {
      const box = $("#dayCloseBox");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/pos/day-close");
        const s = r.summary;
        if (r.closed) {
          const rec = s.close_record || {};
          box.innerHTML = `<div class="notice green" style="margin:0">🔒 Day <b>${esc(s.date)}</b> closed · Counted <b>${WW.inr2(rec.counted_cash)}</b> · Variance <b>${WW.inr2(rec.variance)}</b> · ${rec.bills_count} bill(s)
            ${WW.perm("finance_view") ? `<button class="btn small" id="dcReopenBtn" type="button" style="float:right">Reopen day</button>` : ""}</div>`;
          const rb = $("#dcReopenBtn");
          if (rb) rb.addEventListener("click", async () => {
            if (!confirm("Reopen today? Bills and credit notes can be corrected again, then re-close the day.")) return;
            try { await WW.api("POST", "/pos/day-close/reopen", { close_date: s.date }); WW.toast("Day reopened."); WW.render("pos"); }
            catch (err) { WW.toast(esc(err.message), true); }
          });
          return;
        }
        const rows = [
          ["Opening cash", s.opening_cash], ["Cash sales", s.cash_sales],
          ["Bank Transfer / Cheque sales", s.bank_sales], ["UPI sales", s.upi_sales],
          ["Card sales", s.card_sales], ["Credit sales", s.credit_sales],
          ["Total sales", s.total_sales], ["Discounts given", s.discounts],
          ["GST collected", s.tax_collected], ["Credit notes today", s.credit_notes_total],
          ["Expected cash (opening + cash − cash refunds)", s.expected_cash],
          ["Bills today", s.bills_count + " bill(s)"],
        ];
        box.innerHTML = `<table><tr><th>Day summary — ${esc(s.date)}</th><th class="num">Amount</th></tr>
          ${rows.map(([k, v]) => `<tr><td>${k}</td><td class="num">${typeof v === "number" ? WW.inr2(v) : esc(v)}</td></tr>`).join("")}</table>
          <form id="dcForm" style="margin-top:14px"><div class="form-grid">
            <label>Counted cash in hand<input id="dcCounted" type="number" min="0" step="any" required></label>
            <label>Notes<input id="dcNotes" placeholder="Optional"></label>
          </div>
          <p class="small">Expected cash <b>${WW.inr2(s.expected_cash)}</b> · Variance <b id="dcVariance">${WW.inr2(0)}</b></p>
          <button class="btn primary" type="submit" ${WW.perm("finance_view") ? "" : "disabled"}>Close day</button>
          ${WW.perm("finance_view") ? "" : '<span class="muted small">Only an admin can close the day.</span>'}
          <span class="error" id="dcError"></span></form>`;
        const countedEl = $("#dcCounted");
        if (countedEl) countedEl.addEventListener("input", () => {
          const v = $("#dcVariance");
          if (v) v.textContent = WW.inr2((+countedEl.value || 0) - s.expected_cash);
        });
        const dcForm = $("#dcForm");
        if (dcForm) dcForm.addEventListener("submit", async (e) => {
          e.preventDefault();
          try {
            await WW.api("POST", "/pos/day-close", { counted_cash: +$("#dcCounted").value || 0, notes: $("#dcNotes").value.trim() });
            WW.toast("Day closed. New bills are locked until an admin reopens the day.");
            WW.render("pos");
          } catch (err) { $("#dcError").textContent = err.message; }
        });
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    }
    $$("[data-notes-bill]").forEach((b) => b.addEventListener("click", () => {
      WW.modal(`<h3>Bill notes</h3>${notesHtml("pos_bill", +b.dataset.notesBill)}
        <div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
      WW.bindNotes($("#modalCard"));
    }));
    loadPurchases(); loadWsCredits(); loadPosCredits(); loadDayClose();
    renderCart();
  };

  /* ---------------- Accounting ---------------- */
  WW.Views.finance = async () => {
    if (!WW.perm("finance_view")) return WW.guard("Accounting is visible to organisation admins (and the platform steward). Your books are private to your organisation.");
    const [fin, journals] = await Promise.all([WW.api("GET", "/finance/accounts"), WW.api("GET", "/finance/journal")]);
    const pl = fin.profit_loss, bs = fin.balance_sheet;
    const tbOk = Math.abs(fin.trial_balance.reduce((a, t) => a + t.debit_balance, 0) -
                          fin.trial_balance.reduce((a, t) => a + t.credit_balance, 0)) < 0.01;
    const lines = (rows) => rows.map((a) => `<tr><td><b>${esc(a.code)}</b> ${esc(a.name)}</td><td class="num">${WW.inr2(Math.abs(a.balance))}</td></tr>`).join("");
    const journalRows = (n) => Array.from({ length: n }, () => `
      <div class="jl" style="display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:10px">
        <select class="jl-code">${fin.accounts.map((a) => `<option value="${a.code}">${esc(a.code)} — ${esc(a.name)}</option>`).join("")}</select>
        <input class="jl-debit" type="number" min="0" step="any" placeholder="Debit ₹">
        <input class="jl-credit" type="number" min="0" step="any" placeholder="Credit ₹"></div>`).join("");
    return `
    <div class="grid kpis fin-kpis" style="margin-bottom:16px">
      <div class="card kpi"><div class="k-label">Total revenue</div><div class="k-value" style="font-size:24px">${WW.inr2(pl.total_revenue)}</div></div>
      <div class="card kpi"><div class="k-label">Total expenses</div><div class="k-value" style="font-size:24px">${WW.inr2(pl.total_expenses)}</div></div>
      <div class="card kpi ${pl.net_profit < 0 ? "bad" : ""}"><div class="k-label">Net profit</div><div class="k-value" style="font-size:24px">${WW.inr2(pl.net_profit)}</div></div>
      <div class="card kpi"><div class="k-label">Total assets</div><div class="k-value" style="font-size:24px">${WW.inr2(bs.total_assets)}</div><div class="k-sub">Balance sheet ${bs.balanced ? "balances ✓" : "CHECK — does not balance"}</div></div>
      <div class="card kpi"><div class="k-label">Trial balance</div><div class="k-value" style="font-size:24px">${tbOk ? "✓ Balanced" : "✖ Out"}</div></div>
    </div>
    <div class="grid three fin-tiles" style="align-items:start">
      <div class="card"><h3>Profit &amp; Loss</h3>
        <table><tr><th>Revenue</th><th class="num">₹</th></tr>${lines(pl.revenue_lines.filter((a) => a.balance)) || `<tr><td colspan="2" class="empty">No revenue yet</td></tr>`}</table>
        <table class="fin-stack"><tr><th>Expenses</th><th class="num">₹</th></tr>${lines(pl.expense_lines.filter((a) => a.balance)) || `<tr><td colspan="2" class="empty">No expenses yet</td></tr>`}</table>
        <div class="fin-net"><b>Net profit</b><b>${WW.inr2(pl.net_profit)}</b></div>
      </div>
      <div class="card"><h3>Balance Sheet</h3>
        <table><tr><th>Assets</th><th class="num">₹</th></tr>${lines(bs.asset_lines)}</table>
        <table class="fin-stack"><tr><th>Liabilities &amp; equity</th><th class="num">₹</th></tr>${lines(bs.liability_lines)}${lines(bs.equity_lines)}</table>
      </div>
      <div class="card"><h3>Chart of accounts</h3>
        <table><tr><th>Code</th><th>Account</th><th>Type</th><th class="num">Balance</th></tr>
        ${fin.accounts.map((a) => `<tr><td><b>${esc(a.code)}</b></td><td>${esc(a.name)}</td><td>${WW.badge(a.type, a.type === "asset" ? "blue" : a.type === "revenue" ? "green" : a.type === "expense" ? "amber" : "grey")}</td><td class="num">${WW.inr2(a.balance)}</td></tr>`).join("")}</table>
      </div>
    </div>
    <div class="grid two fin-tiles" style="margin-top:16px;align-items:start">
      <div class="card"><h3>Post a journal entry (double-entry)</h3>
        <form id="journalForm">
          <div class="row2"><label>Date<input id="jDate" type="date" value="${WW.today()}"></label>
          <label>Memo<input id="jMemo" required placeholder="e.g. Paid exhibition stall rent"></label></div>
          <div id="jlWrap" style="display:flex;flex-direction:column;gap:8px;margin-bottom:12px">${journalRows(3)}</div>
          <div class="actions"><button class="btn" type="button" id="jAddLine">＋ Add line</button>
          <button class="btn primary" type="submit">Post journal</button></div>
          <p class="muted small">Debits must equal credits. POS bills, goods receipts and payroll post automatically — manual journals are for rent, payments, adjustments, etc.</p>
          <p class="error" id="jError"></p>
        </form>
      </div>
      <div class="card"><h3>Journal history — ${esc(WW.user.org_name)}</h3>
        <div style="max-height:520px;overflow:auto">
        ${journals.journals.length ? journals.journals.map((j) => `<div class="fin-jhist-item">
          <b>${esc(j.entry_date)}</b> · ${esc(j.memo)} <span class="badge grey">${esc(j.source)}</span>
          <table>${j.lines.map((l) => `<tr><td>${esc(l.account_code)}</td><td class="num">${l.debit ? "Dr " + WW.inr2(l.debit) : ""}</td><td class="num">${l.credit ? "Cr " + WW.inr2(l.credit) : ""}</td></tr>`).join("")}</table>
        </div>`).join("") : WW.empty("No journals yet.")}
        </div>
      </div>
    </div>
    <div class="card" style="margin-top:16px"><h3>🏦 Bank reconciliation</h3>
      <p class="muted small" style="margin-top:0">Match your Cash/Bank journal lines against your bank statement (Business-style bank recon). Enter the statement reference/date and mark each line reconciled.</p>
      <div id="reconBox">${WW.empty("Loading bank lines…")}</div>
    </div>`;
  };
  WW.binders.finance = async () => {
    if (!$("#journalForm")) return;
    $("#jAddLine").addEventListener("click", () => {
      const div = document.createElement("div");
      div.className = "jl"; div.style.cssText = "display:grid;grid-template-columns:1.4fr 1fr 1fr;gap:10px";
      div.innerHTML = $$("#jlWrap .jl-code")[0].outerHTML.replace('class="jl-code"', 'class="jl-code"') +
        `<input class="jl-debit" type="number" min="0" step="any" placeholder="Debit ₹"><input class="jl-credit" type="number" min="0" step="any" placeholder="Credit ₹">`;
      $("#jlWrap").appendChild(div);
    });
    $("#journalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#jError").textContent = "";
      const lines = $$("#jlWrap .jl").map((r) => ({
        account_code: r.querySelector(".jl-code").value,
        debit: +r.querySelector(".jl-debit").value || 0,
        credit: +r.querySelector(".jl-credit").value || 0,
      })).filter((l) => l.debit > 0 || l.credit > 0);
      try {
        await WW.api("POST", "/finance/journal", { entry_date: $("#jDate").value, memo: $("#jMemo").value, lines });
        WW.toast("Journal posted. Books updated (trial balance stays balanced).");
        WW.render("finance");
      } catch (err) { $("#jError").textContent = err.message; }
    });
    /* bank reconciliation */
    WW.api("GET", "/finance/reconcile").then((r) => {
      const box = $("#reconBox");
      if (!box) return;
      const lines = r.lines || [];
      const pending = lines.filter((l) => !l.reconciled);
      box.innerHTML = lines.length ? `
        <p class="small">${pending.length} of ${lines.length} cash/bank line(s) pending reconciliation.</p>
        <div style="max-height:380px;overflow:auto"><table><tr><th>Date</th><th>Memo</th><th>Account</th><th class="num">Amount</th><th>Status</th><th>Statement ref</th><th></th></tr>
        ${lines.slice(0, 60).map((l) => `<tr><td>${esc(l.entry_date)}</td><td>${esc(l.memo)}</td><td>${esc(l.account_code)}</td>
          <td class="num">${l.debit ? "Dr " + WW.inr2(l.debit) : "Cr " + WW.inr2(l.credit)}</td>
          <td>${l.reconciled ? WW.badge("Reconciled", "green") : WW.badge("Pending", "amber")}</td>
          <td>${l.reconciled ? esc(l.recon_ref || "—") : `<input id="reconRef-${l.line_id}" placeholder="e.g. UTR123" style="width:130px;padding:6px 9px">`}</td>
          <td>${l.reconciled ? "" : `<button class="btn small primary" data-recon="${l.line_id}">Match</button>`}</td></tr>`).join("")}</table></div>`
        : WW.empty("No cash/bank journal lines yet.");
      $$("[data-recon]", box).forEach((b) => b.addEventListener("click", async () => {
        const inp = $("#reconRef-" + b.dataset.recon);
        try {
          await WW.api("POST", "/finance/reconcile", { line_id: +b.dataset.recon, ref: inp ? inp.value : "", statement_date: WW.today() });
          WW.toast("Line marked reconciled against your statement.");
          WW.render("finance");
        } catch (err) { WW.toast(esc(err.message), true); }
      }));
    }).catch(() => { const box = $("#reconBox"); if (box) box.innerHTML = WW.empty("Reconciliation unavailable for your role."); });
  };

  /* ---------------- Payroll ---------------- */
  WW.Views.payroll = async () => {
    if (!WW.perm("payroll_view")) return WW.guard("Payroll is visible to organisation admins. Employee pay is confidential to your own organisation’s books.");
    const [emps, runs] = await Promise.all([WW.api("GET", "/employees"), WW.api("GET", "/payroll/runs")]);
    return `
    <div class="grid kpis" style="margin-bottom:16px">
      <div class="card kpi"><div class="k-label">Active employees</div><div class="k-value">${emps.employees.filter((e) => e.active).length}</div></div>
      <div class="card kpi"><div class="k-label">Monthly gross payroll</div><div class="k-value" style="font-size:24px">${WW.inr2(emps.employees.filter((e) => e.active).reduce((a, e) => a + e.base_salary + e.hra + e.allowances, 0))}</div></div>
      <div class="card kpi"><div class="k-label">Payroll runs done</div><div class="k-value">${runs.runs.length}</div><div class="k-sub">${runs.runs[0] ? "latest " + esc(runs.runs[0].period) : "none yet"}</div></div>
    </div>
    <div class="grid two" style="align-items:start">
      <div class="card"><h3>Employees — ${esc(WW.user.org_name)}</h3>
        ${emps.employees.length ? `<table><tr><th>Employee</th><th>Role</th><th class="num">Gross / month</th><th class="num">Deductions</th><th></th></tr>
          ${emps.employees.map((e) => `<tr><td><b>${esc(e.code)}</b> ${esc(e.name)}<br><span class="muted small">${esc(e.department)}</span></td>
            <td>${esc(e.designation)}</td><td class="num">${WW.inr2(e.base_salary + e.hra + e.allowances)}</td><td class="num">${WW.inr2(e.deductions)}</td>
            <td>${e.active ? WW.badge("Active", "green") : WW.badge("Inactive", "grey")}</td></tr>`).join("")}</table>`
          : WW.empty("No employees yet — add weavers, dyers, sales staff below.")}
        <form id="empForm" style="margin-top:16px"><h3>Add employee</h3><div class="form-grid">
          <label>Code<input name="code" required placeholder="EMP-04"></label>
          <label>Full name<input name="name" required></label>
          <label>Designation<input name="designation" placeholder="Master Weaver"></label>
          <label>Department<input name="department" placeholder="Production"></label>
          <label>Base salary ₹<input name="base_salary" type="number" min="0" value="25000"></label>
          <label>HRA ₹<input name="hra" type="number" min="0" value="3000"></label>
          <label>Allowances ₹<input name="allowances" type="number" min="0" value="2000"></label>
          <label>Deductions ₹<input name="deductions" type="number" min="0" value="1500"></label>
        </div><button class="btn primary" type="submit">Add employee</button></form>
      </div>
      <div>
        <div class="card"><h3>Run payroll</h3>
          <p class="muted small" style="margin-top:0">Computes gross (base + HRA + allowances), deductions and net for every active employee, generates payslips, and posts one journal: Dr Salaries &amp; Wages, Cr Bank (net), Cr Payroll Payable (deductions).</p>
          <form id="payRunForm"><div class="row2">
            <label>Period (YYYY-MM)<input id="payPeriod" value="${WW.monthNow()}" required></label>
            <label style="align-self:end"><button class="btn primary" type="submit" style="width:100%">Process payroll</button></label>
          </div><p class="error" id="payError"></p></form>
        </div>
        <div class="card" style="margin-top:16px"><h3>Payroll runs</h3>
          ${runs.runs.length ? `<table><tr><th>Period</th><th class="num">Gross</th><th class="num">Deductions</th><th class="num">Net paid</th><th></th></tr>
            ${runs.runs.map((r) => `<tr><td><b>${esc(r.period)}</b></td><td class="num">${WW.inr2(r.total_gross)}</td><td class="num">${WW.inr2(r.total_deductions)}</td><td class="num"><b>${WW.inr2(r.total_net)}</b></td>
              <td><button class="btn small" data-payslips="${r.id}">Payslips</button></td></tr>`).join("")}</table>`
            : WW.empty("No payroll runs yet.")}
          <div id="payslipBox"></div>
        </div>
      </div>
    </div>`;
  };
  WW.binders.payroll = async () => {
    const f = $("#empForm");
    if (f) f.addEventListener("submit", async (e) => {
      e.preventDefault();
      try { await WW.api("POST", "/employees", Object.fromEntries(new FormData(f).entries())); WW.toast("Employee added."); WW.render("payroll"); }
      catch (err) { WW.toast(esc(err.message), true); }
    });
    const rf = $("#payRunForm");
    if (rf) rf.addEventListener("submit", async (e) => {
      e.preventDefault(); $("#payError").textContent = "";
      try {
        const r = await WW.api("POST", "/payroll/run", { period: $("#payPeriod").value.trim() });
        WW.toast(`Payroll <b>${esc(r.period)}</b> processed: ${WW.inr2(r.total_net)} net to ${r.employees_paid} employees (journal #${r.journal_id}).`);
        WW.render("payroll");
      } catch (err) { $("#payError").textContent = err.message; }
    });
    $$("[data-payslips]").forEach((b) => b.addEventListener("click", async () => {
      const r = await WW.api("GET", "/payroll/runs/" + b.dataset.payslips + "/payslips");
      $("#payslipBox").innerHTML = `<h3 style="margin-top:16px">Payslips — ${esc(r.run.period)}</h3>
        <table><tr><th>Employee</th><th class="num">Gross</th><th class="num">Deductions</th><th class="num">Net</th></tr>
        ${r.payslips.map((p) => `<tr><td><b>${esc(p.code)}</b> ${esc(p.name)}<br><span class="muted small">${esc(p.designation)}</span></td>
          <td class="num">${WW.inr2(p.gross)}</td><td class="num">${WW.inr2(p.deductions)}</td><td class="num"><b>${WW.inr2(p.net)}</b></td></tr>`).join("")}</table>`;
    }));
  };

  /* ---------------- MIS reports ---------------- */
  const REPORTS = [
    { type: "demand-summary", title: "Demand Summary (MIS)", desc: "Confirmed vs indicative demand by design from shared intelligence. No prices or revenue.", roles: "any" },
    { type: "dead-stock", title: "Dead-Stock Report", desc: "Designs accumulating stock with little/no confirmed sales — tells you what not to produce next.", roles: "mfr" },
    { type: "sales-by-design", title: "Sales by Design", desc: "Retailers: own POS units & revenue (confidential). Manufacturers: aggregated demand units only.", roles: "any" },
    { type: "pos-summary", title: "POS Summary", desc: "Daily bills, revenue, cost and gross margin by payment mode. Retailer-own (or steward) only — never for manufacturers.", roles: "retailer" },
    { type: "purchases", title: "Raw-Material Purchases", desc: "Purchase orders, suppliers and values for your mill/cooperative.", roles: "mfr" },
    { type: "production", title: "Production Status", desc: "Production orders by design, quantity, due date and status.", roles: "mfr" },
    { type: "payroll-summary", title: "Payroll Summary", desc: "Gross, deductions and net paid per period (admins / steward).", roles: "payroll" },
    { type: "inventory", title: "Inventory Valuation", desc: "Raw-material stock value, or retail stock by design.", roles: "any" },
    { type: "day-book", title: "Day Book (Transactions)", desc: "Business-style day book: sales, purchases, production, payroll and journals in date order. Exportable to CSV.", roles: "any" },
    { type: "intelligence-trend", title: "Demand Trend (monthly)", desc: "Month-by-month confirmed vs indicative demand for every design — spot momentum before you weave.", roles: "any" },
    { type: "sell-through", title: "Sell-Through Analysis", desc: "Sold vs still stocked per design — fast, steady, slow and dead-stock signals at a glance.", roles: "any" },
    { type: "stock-cover", title: "Stock Cover & Dead-Stock Days", desc: "Days of stock cover per design (retail + finished) with dead-stock/overstock risk tiers.", roles: "any" },
    { type: "demand-heatmap", title: "Category × Colour Heatmap", desc: "Where demand concentrates: confirmed/indicative units by weave category and colour.", roles: "any" },
    { type: "enquiry-conversion", title: "Enquiry Conversion", desc: "Enquiries → pre-orders → sales conversion per design: which interest actually becomes orders.", roles: "any" },
    { type: "forecast-history", title: "Forecast & Decision History", desc: "Every planner suggestion with confidence, your decision and quantity — your textile-intelligence audit trail.", roles: "mfr" },
    { type: "production-vs-demand", title: "Production vs Demand", desc: "What you produced vs confirmed demand, retail/finished stock and the gap — weave only the gap.", roles: "mfr" },
    { type: "supplier-performance", title: "Supplier Performance", desc: "Raw-material suppliers ranked by orders, ordered vs received value.", roles: "mfr" },
    { type: "retailer-coverage", title: "Retailer Coverage", desc: "Which retailers carry how much of the catalogue (identity-consented; steward sees activity).", roles: "any" },
    { type: "low-stock-summary", title: "Low Stock Summary", desc: "Business-style low-stock list across raw materials and retail stock.", roles: "any" },
    { type: "stock-summary", title: "Stock Summary", desc: "Consolidated stock by section with values: raw, finished and retail.", roles: "any" },
    { type: "item-profit", title: "Item-wise Profit", desc: "Retailers: own POS revenue, cost and margin per design. Manufacturers: aggregated demand valued at wholesale.", roles: "any" },
    { type: "category-profit", title: "Category-wise Profit", desc: "Profit/sales grouped by weave category to see which craft lines earn.", roles: "any" },
    { type: "party-statement", title: "Party Statement", desc: "Customer-wise bill statement (retailers) or designs-carried statement (manufacturers) — amounts stay private.", roles: "any" },
    { type: "sale-purchase-by-party", title: "Sale/Purchase by Party", desc: "Totals by party: your customers & suppliers vs carried-design counts, by role.", roles: "any" },
    { type: "discount-report", title: "Discount Report", desc: "Bills where discount was given (retailer-confidential).", roles: "retailer" },
    { type: "expense-report", title: "Expense Report", desc: "Spend by expense head from your journals.", roles: "payroll" },
    { type: "income-report", title: "Income Report", desc: "Income by revenue account from your journals.", roles: "payroll" },
    { type: "cash-flow", title: "Cash Flow", desc: "Money in/out by counterpart account from your cash & bank lines.", roles: "payroll" },
    { type: "bank-statement", title: "Bank/Cash Statement", desc: "Chronological cash & bank lines with running balance.", roles: "payroll" },
    { type: "gst-summary", title: "GST / HSN Summary", desc: "HSN-wise supplies & tax (retailers) or HSN demand units (manufacturers) — prototype summary, not a filed return.", roles: "any" },
    { type: "tax-rate-report", title: "Tax Rate Report", desc: "GST rate in force, taxable base and tax collected/payable.", roles: "any" },
    { type: "trial-balance", title: "Trial Balance", desc: "Debit/credit balances across your chart of accounts.", roles: "payroll" },
    { type: "profit-loss", title: "Profit & Loss", desc: "Revenue, expenses and net profit for your books.", roles: "payroll" },
    { type: "balance-sheet", title: "Balance Sheet", desc: "Assets, liabilities and equity snapshot.", roles: "payroll" },
    { type: "audit-trail", title: "Audit Trail", desc: "Who did what, when — the full activity log for your organisation.", roles: "any" },
    { type: "order-report", title: "Order Report", desc: "Purchase/production/challan/pre-order/estimate documents in one list.", roles: "any" },
    { type: "stock-transfer", title: "Stock Transfer Report", desc: "Delivery & job-work challan movements by design.", roles: "mfr" },
    { type: "manufacturing-consumption", title: "Manufacturing Consumption", desc: "Raw material issued vs finished goods produced (value at cost/wholesale).", roles: "mfr" },
    { type: "sale-ageing", title: "Sale Ageing (Credit Bills)", desc: "Credit-mode bills bucketed by age for follow-up (retailers).", roles: "retailer" },
    { type: "loyalty-report", title: "Loyalty Report", desc: "Points earned/redeemed/balance per customer (retailers).", roles: "retailer" },
    { type: "wholesale-sales", title: "Wholesale Sales by Retailer", desc: "Your B2B billings per retailer: invoiced, collected and pending (manufacturers).", roles: "mfr" },
    { type: "purchase-bills", title: "Purchase Bills by Manufacturer", desc: "What you bought from each weaver: invoiced, paid and pending (retailers).", roles: "retailer" },
    { type: "warehouse-stock", title: "Warehouse Stock", desc: "Tracked stock by warehouse and rack/bin location.", roles: "any" },
    { type: "stock-ledger", title: "Stock Ledger (Tracking)", desc: "Every stock movement with running balance per item — full inventory tracking.", roles: "any" },
    { type: "way-bills", title: "E-Way Bills", desc: "Generated way bills for invoices, challans and transfers, with validity and vehicle details.", roles: "any" },
    { type: "credit-notes", title: "Credit Notes", desc: "Wholesale and POS credit notes: issued, accepted and amounts.", roles: "any" },
    { type: "day-close", title: "Day-End Closing Register", desc: "Retailer POS day closings: expected vs counted cash and variance by date.", roles: "retailer" },
  ];
  WW.Views.reports = async () => {
    const avail = REPORTS.filter((r) =>
      r.roles === "any" || (r.roles === "mfr" && (WW.isManufacturer() || WW.isSteward())) ||
      (r.roles === "retailer" && (WW.isRetailer() || WW.isSteward())) ||
      (r.roles === "payroll" && WW.perm("payroll_view")));
    return `<div class="notice blue">📦 <b>Share with your CA:</b> download one ZIP with your Day Book, journal, payroll, inventory and bill registers.
      <span style="white-space:nowrap">&nbsp;<a href="/api/reports/ca-pack" download><b>Download CA pack (.zip) →</b></a></span></div>
    <div class="grid three">
      ${avail.map((r) => `<div class="card"><h3>${esc(r.title)}</h3><p class="muted" style="line-height:1.6">${esc(r.desc)}</p>
        <div class="actions"><button class="btn primary" data-report="${r.type}">View report</button>
        <button class="btn" data-csv="${r.type}">⬇ CSV</button></div></div>`).join("")}
    </div>`;
  };
  WW.binders.reports = async () => {
    $$("[data-csv]").forEach((b) => b.addEventListener("click", () => WW.downloadCsv(b.dataset.csv)));
    $$("[data-report]").forEach((b) => b.addEventListener("click", async () => {
      try {
        const r = await WW.api("GET", "/reports/" + b.dataset.report);
        const meta = REPORTS.find((x) => x.type === r.type) || {};
        const colMax = r.columns.map((_, ci) => Math.max(...r.rows.map((row) => Math.abs(Number(row[ci]) || 0)), 1));
        const cell = (c, ci) => {
          const isNum = typeof c === "number";
          const txt = isNum && Math.abs(c) >= 1000 ? WW.inr2(c) : esc(c);
          const bar = (isNum && ci > 0) ? `<span class="data-bar"><i style="width:${Math.max(Math.min(Math.abs(c) / colMax[ci] * 100, 100), 2)}%"></i></span>` : "";
          return `<td>${bar}${txt}</td>`;
        };
        // Report opens as a wide tile in front of the page (modal), not in-page below the gallery.
        $("#modalCard").classList.add("report-tile");
        WW.modal(`<h3>${esc(meta.title || r.type)} <span class="muted small">— MIS report</span></h3>
          <p class="muted small">Generated ${esc(r.generated_at.slice(0, 19).replace("T", " "))} · ${esc(r.note)}</p>
          ${r.rows.length ? `<div class="report-table-wrap"><table><tr>${r.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr>
            ${r.rows.map((row) => `<tr>${row.map((c, ci) => cell(c, ci)).join("")}</tr>`).join("")}</table></div>`
            : WW.empty("No rows in this report yet.")}
          <div class="actions"><button class="btn" data-csv2="${r.type}">⬇ Download CSV</button>
          <button class="btn primary" type="button" onclick="WW.closeModal()">Close</button></div>`);
        const c = $(`[data-csv2="${r.type}"]`);
        if (c) c.addEventListener("click", () => WW.downloadCsv(r.type));
      } catch (e) { WW.toast(esc(e.message), true); }
    }));
  };

  /* ---------------- Invoice List (ERP) ---------------- */
  WW.Views.invoices = async () => `
    <div class="card">
      <div class="card-head"><h3 style="margin:0">🧾 Invoice list</h3><span class="muted small" id="invSummary">Loading…</span></div>
      <div class="inv-filters">
        <label>Search invoice no.<input id="invSearch" placeholder="e.g. BILL-1001"></label>
        <label>Type<select id="invType"><option value="">All invoices</option><option value="pos">POS bills (retail)</option><option value="ws">Wholesale invoices</option></select></label>
        <label>Status<select id="invStatus"><option value="">Any status</option><option value="completed">Completed / Billed</option><option value="voided">Voided</option><option value="issued">Issued (awaiting receipt)</option><option value="received">Received</option><option value="paid">Paid</option></select></label>
        <label>Party (customer / seller / retailer)<input id="invParty" list="invPartyList" placeholder="Any party…"><datalist id="invPartyList"></datalist></label>
        <label>Item (code or name)<input id="invItem" list="invItemList" placeholder="e.g. WW-D128 or Ikat…"><datalist id="invItemList"></datalist></label>
        <label>From date<input id="invFrom" type="date"></label>
        <label>To date<input id="invTo" type="date"></label>
      </div>
      <div class="actions"><button class="btn small" type="button" id="invClear">Clear filters</button>
      <span class="muted small">Item-wise filtering matches any line on the invoice. Amounts are invoice totals incl. tax.</span></div>
      <div id="invListWrap" style="margin-top:12px;overflow:auto">${WW.empty("Loading invoices…")}</div>
    </div>`;
  WW.binders.invoices = async () => {
    let rows = [];
    const wrap = $("#invListWrap");
    if (!wrap) return;
    const loadAll = async () => {
      rows = [];
      if (WW.isRetailer()) {
        try {
          const r = await WW.api("GET", "/pos/bills");
          (r.bills || []).forEach((b) => rows.push({
            kind: "pos", id: b.id, no: b.bill_no, date: b.bill_date, party: b.customer_name || "Walk-in customer",
            amount: +b.total || 0, mode: b.payment_mode || "", status: b.status === "voided" ? "voided" : "completed",
            items: (b.items || []).map((i) => ({ desc: i.description, qty: i.qty, rate: i.unit_price, amount: i.line_total })), raw: b,
          }));
        } catch (e) {}
      }
      try {
        const r = await WW.api("GET", "/wholesale-invoices");
        (r.invoices || []).forEach((inv) => rows.push({
          kind: "ws", id: inv.id, no: inv.invoice_no, date: inv.invoice_date,
          party: WW.isManufacturer() ? inv.recipient_name : inv.seller_name,
          amount: +inv.total || 0, mode: inv.payment_mode || "", status: inv.status || "issued",
          items: (inv.items || []).map((i) => ({ desc: `${i.code} ${i.name}`, qty: i.qty, rate: i.unit_price, amount: Math.round(i.qty * i.unit_price * 100) / 100 })), raw: inv,
        }));
      } catch (e) {}
      rows.sort((a, b) => String(b.date).localeCompare(String(a.date)));
      const parties = [...new Set(rows.map((r) => r.party).filter(Boolean))].sort();
      const items = [...new Set(rows.flatMap((r) => r.items.map((i) => i.desc)))].sort();
      const dl = (id, vals) => { const el = $(id); if (el) el.innerHTML = vals.map((v) => `<option value="${esc(v)}">`).join(""); };
      dl("#invPartyList", parties); dl("#invItemList", items);
      draw();
    };
    const draw = () => {
      const q = ($("#invSearch").value || "").toLowerCase();
      const partyQ = ($("#invParty").value || "").toLowerCase();
      const itemQ = ($("#invItem").value || "").toLowerCase();
      const type = $("#invType").value, status = $("#invStatus").value;
      const from = $("#invFrom").value, to = $("#invTo").value;
      const list = rows.filter((r) =>
        (!type || r.kind === type) &&
        (!status || r.status === status) &&
        (!q || r.no.toLowerCase().includes(q)) &&
        (!partyQ || r.party.toLowerCase().includes(partyQ)) &&
        (!itemQ || r.items.some((i) => i.desc.toLowerCase().includes(itemQ))) &&
        (!from || r.date >= from) && (!to || r.date <= to));
      const total = list.reduce((a, r) => a + r.amount, 0);
      const sum = $("#invSummary");
      if (sum) sum.textContent = `${list.length} invoice(s) · ${WW.inr2(total)}`;
      wrap.innerHTML = list.length ? `<table><tr><th>Date</th><th>Invoice no.</th><th>Type</th><th>Party</th><th>Items</th><th class="num">Amount</th><th>Payment</th><th>Status</th><th></th></tr>
        ${list.map((r) => `<tr>
          <td style="white-space:nowrap">${esc(r.date)}</td><td><b>${esc(r.no)}</b></td>
          <td>${WW.badge(r.kind === "pos" ? "POS" : "Wholesale", r.kind === "pos" ? "teal" : "blue")}</td>
          <td>${esc(r.party)}</td>
          <td class="muted small">${r.items.length ? `${esc(r.items[0].desc)}${r.items.length > 1 ? ` <span class="badge grey">+${r.items.length - 1} more</span>` : ""}` : "—"}</td>
          <td class="num"><b>${WW.inr2(r.amount)}</b></td><td>${esc(r.mode || "—")}</td>
          <td>${WW.statusBadge(r.status)}</td>
          <td style="white-space:nowrap"><button class="btn small primary" data-inv-print="${r.kind}:${r.id}">🖨 Print</button>
          <button class="btn small" data-inv-notes="${r.kind}:${r.id}">Notes</button></td></tr>`).join("")}</table>
        <p class="muted small" style="margin-top:8px">Showing the latest invoices on record (POS bills are confidential to your organisation; wholesale invoices are visible only to seller and buyer).</p>`
        : WW.empty("No invoices match these filters. Try widening the date window or clearing filters.");
      $$("[data-inv-print]", wrap).forEach((b) => b.addEventListener("click", async () => {
        const [kind, id] = b.dataset.invPrint.split(":");
        const row = rows.find((x) => x.kind === kind && x.id === +id);
        if (!row) return;
        if (kind === "pos") {
          let gstin = "";
          try { gstin = (await WW.api("GET", "/settings")).org.gstin || ""; } catch (e) {}
          const bill = row.raw;
          WW.modal(invoiceDocHtml({
            logoPath: WW.user.logo_path, orgName: WW.user.org_name, gstin, city: "",
            title: "Tax Invoice", docNo: bill.bill_no, docDate: bill.bill_date,
            partyLabel: "Customer", partyName: bill.customer_name,
            items: row.items, subtotal: bill.subtotal, discount: bill.discount, tax: bill.tax,
            taxLabel: `GST (${WW.settings.gst_rate || "5"}%)`, total: bill.total,
            paymentLine: `Payment: ${bill.payment_mode}${bill.payment_ref ? " · Ref " + bill.payment_ref : ""}`,
            notes: bill.notes, footer: "Thank you for shopping with us. Generated by Weavewise POS.",
          }) + `<div class="actions"><button class="btn primary" onclick="WW.printInvoice()">🖨 Print invoice</button><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
        } else {
          const inv = row.raw;
          WW.modal(invoiceDocHtml({
            logoPath: inv.seller_logo_path, orgName: inv.seller_name, gstin: inv.seller_gstin || "", city: inv.seller_city || "",
            title: "Tax Invoice", docNo: inv.invoice_no, docDate: inv.invoice_date,
            partyLabel: "Billed to", partyName: inv.recipient_name, items: row.items,
            subtotal: inv.subtotal, discount: inv.discount, tax: inv.tax,
            taxLabel: `GST (${WW.settings.gst_rate || "5"}%)`, total: inv.total,
            paymentLine: `Payment mode: ${inv.payment_mode || ""} · Status: ${inv.status}`,
            notes: inv.notes, footer: "Generated by Weavewise Wholesale Billing.",
          }) + `<div class="actions"><button class="btn primary" onclick="WW.printInvoice()">🖨 Print invoice</button><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
        }
      }));
      $$("[data-inv-notes]", wrap).forEach((b) => b.addEventListener("click", () => {
        const [kind, id] = b.dataset.invNotes.split(":");
        WW.modal(`<h3>Notes</h3>${notesHtml(kind === "pos" ? "pos_bill" : "wholesale_invoice", +id)}
          <div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
        WW.bindNotes($("#modalCard"));
      }));
    };
    ["invSearch", "invType", "invStatus", "invParty", "invItem", "invFrom", "invTo"].forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.addEventListener("input", draw);
      if (el) el.addEventListener("change", draw);
    });
    const clr = $("#invClear");
    if (clr) clr.addEventListener("click", () => {
      ["invSearch", "invParty", "invItem", "invFrom", "invTo"].forEach((id) => { const el = document.getElementById(id); if (el) el.value = ""; });
      ["invType", "invStatus"].forEach((id) => { const el = document.getElementById(id); if (el) el.value = ""; });
      draw();
    });
    loadAll();
  };

  /* ---------------- Print settings & templates ---------------- */
  const INV_TEMPLATES = [
    { key: "thermal-80", name: "Thermal 80mm — Classic", desc: "Standard 80mm receipt layout", thumb: "thermal" },
    { key: "thermal-80-modern", name: "Thermal 80mm — Modern", desc: "Bigger logo, single-line items, bold total strip", thumb: "thermal-modern" },
    { key: "thermal-58", name: "Thermal 58mm — Compact", desc: "Small-format receipt printer", thumb: "thermal" },
    { key: "a4", name: "A4 — Classic", desc: "Full-page document layout", thumb: "a4" },
    { key: "a4-modern", name: "A4 — Modern Banded", desc: "Black header band, shaded table head", thumb: "a4-modern" },
    { key: "a5", name: "A5 — Half-page", desc: "Compact document layout", thumb: "a4" },
  ];
  const BC_TEMPLATES = [
    { size: "58x40", type: "roll", name: "Roll labels · 58×40", desc: "Continuous label roll (thermal label printer)" },
    { size: "58x40", type: "single", name: "Single label · 58×40", desc: "One label per cut (auto-cutter printers)" },
    { size: "58x40", type: "sheet", name: "A4 sheet · 58×40 grid", desc: "Grid of labels on A4 for laser/inkjet — cut along guides" },
    { size: "50x30", type: "single", name: "Single label · 50×30", desc: "Mid-size shelf labels" },
    { size: "38x25", type: "roll", name: "Roll labels · 38×25", desc: "Small tags / jewellery labels" },
    { size: "38x25", type: "sheet", name: "A4 sheet · 38×25 grid", desc: "Many small labels per A4 page" },
  ];
  const tplThumb = (kind) => {
    if (kind === "thermal") return `<div class="tpl-thumb"><div class="t-center"><div class="t-logo"></div></div><div class="t-line" style="width:55%;margin:2px auto 6px"></div><div class="t-line"></div><div class="t-line" style="width:78%"></div><div class="t-line" style="width:64%"></div></div>`;
    if (kind === "thermal-modern") return `<div class="tpl-thumb"><div class="t-center"><div class="t-logo" style="width:34px;height:20px"></div></div><div class="t-line" style="width:88%"></div><div class="t-line" style="width:72%"></div><div class="t-total"><span>TOTAL</span><span>₹9,500</span></div></div>`;
    if (kind === "a4-modern") return `<div class="tpl-thumb"><div class="t-band">SHOP NAME · TAX INVOICE</div><div class="t-line"></div><div class="t-line" style="width:82%"></div><div class="t-line" style="width:66%"></div><div class="t-row"><span class="t-line" style="flex:1"></span><span class="t-line" style="flex:.4"></span></div></div>`;
    return `<div class="tpl-thumb"><div class="t-row"><div class="t-logo"></div><div style="flex:1"><div class="t-line"></div><div class="t-line" style="width:60%"></div></div></div><div class="t-line" style="margin-top:6px"></div><div class="t-line" style="width:84%"></div><div class="t-line" style="width:70%"></div></div>`;
  };
  WW.Views["print-settings"] = async () => {
    const r = await WW.api("GET", "/settings");
    const s = r.settings || {};
    const admin = WW.user.role.endsWith("_admin") || WW.isSteward();
    const dis = admin ? "" : "disabled";
    return `<div class="grid two" style="align-items:start">
      <div class="card"><h3>🖨️ Printers</h3>
        <p class="muted small" style="margin-top:0">Name the exact Windows printer for invoices and for barcode labels on this organisation. The system print dialog still confirms the printer at print time — saved names keep each station's setup consistent.</p>
        <label>Invoice printer<input id="psInvPrinter" list="psPrinterList" placeholder="e.g. HP LaserJet Pro M404" value="${esc(s.invoice_printer || "")}" ${dis}></label>
        <label>Barcode / label printer<input id="psBcPrinter" list="psPrinterList" placeholder="e.g. TVS LP 46 / Epson TM-T88" value="${esc(s.barcode_printer || "")}" ${dis}></label>
        <datalist id="psPrinterList">
          <option value="Microsoft Print to PDF"><option value="HP LaserJet Pro"><option value="Canon imageCLASS">
          <option value="Epson TM-T88"><option value="Epson EcoTank"><option value="TVS LP 46">
          <option value="Zebra ZD230"><option value="Generic / Text Only">
        </datalist>
        <div class="actions"><button class="btn" type="button" id="psTestInv" ${dis}>🖨 Test invoice print</button>
        <button class="btn" type="button" id="psTestBc" ${dis}>▦ Test barcode print</button></div>
        <p class="muted small">Test prints use the templates selected below and open the normal system print dialog.</p>
      </div>
      <div class="card"><h3>🧾 Invoice templates</h3>
        <p class="muted small" style="margin-top:0">Pick a design for POS and wholesale invoices — thermal receipt printers and full-size document printers.</p>
        <div class="tpl-grid" id="psInvTpls">
          ${INV_TEMPLATES.map((t) => `<button class="tpl-card ${s.invoice_format === t.key || (!s.invoice_format && t.key === "a4") ? "sel" : ""}" type="button" data-inv-tpl="${t.key}" ${dis}>${tplThumb(t.thumb)}<b>${esc(t.name)}</b><small>${esc(t.desc)}</small></button>`).join("")}
        </div>
        <div class="actions"><button class="btn" type="button" id="psInvPreview" ${dis}>👁 Preview selected</button></div>
      </div>
      <div class="card"><h3>▦ Barcode templates</h3>
        <p class="muted small" style="margin-top:0">Label sizes and print types used by the barcode buttons (Item Pricing &amp; Catalogue). Sheet templates print a cut-guide grid on A4.</p>
        <div class="tpl-grid" id="psBcTpls">
          ${BC_TEMPLATES.map((t, i) => `<button class="tpl-card ${(s.barcode_print_size || "58x40") === t.size && (s.barcode_print_type || "single") === t.type ? "sel" : ""}" type="button" data-bc-tpl="${i}" ${dis}>
            <div class="tpl-thumb">${t.type === "sheet" ? `<div class="t-sheet"><i></i><i></i><i></i><i></i><i></i><i></i></div>` : `<div class="t-bc"></div><div class="t-line" style="margin-top:5px;width:70%"></div>`}</div>
            <b>${esc(t.name)}</b><small>${esc(t.desc)}</small></button>`).join("")}
        </div>
      </div>
      <div class="card"><h3>💾 Apply print settings</h3>
        ${admin ? `<p class="muted small" style="margin-top:0">Saves the printers, invoice template and barcode template above for this organisation. New prints use them immediately on every station signed in here.</p>
        <div class="actions"><button class="btn primary" type="button" id="psSaveBtn">Save print settings</button></div>
        <p class="error" id="psError"></p><div id="psResult"></div>`
        : `<p class="muted small">Only organisation admins can change print settings.</p>`}
      </div>
    </div>`;
  };
  WW.binders["print-settings"] = async () => {
    let invTpl = (WW.settings.invoice_format || "a4");
    let bcTplIdx = BC_TEMPLATES.findIndex((t) => t.size === (WW.settings.barcode_print_size || "58x40") && t.type === (WW.settings.barcode_print_type || "single"));
    if (bcTplIdx < 0) bcTplIdx = 0;
    $$("[data-inv-tpl]").forEach((b) => b.addEventListener("click", () => {
      invTpl = b.dataset.invTpl;
      $$("[data-inv-tpl]").forEach((x) => x.classList.toggle("sel", x === b));
    }));
    $$("[data-bc-tpl]").forEach((b) => b.addEventListener("click", () => {
      bcTplIdx = +b.dataset.bcTpl;
      $$("[data-bc-tpl]").forEach((x) => x.classList.toggle("sel", x === b));
    }));
    const sampleOrder = () => ({
      logoPath: WW.user.logo_path || "", orgName: WW.user.org_name, gstin: "22AAAAA0000A1Z5", city: "Chennai",
      title: "Tax Invoice (Sample)", docNo: "SAMPLE-001", docDate: WW.today(),
      partyLabel: "Billed to", partyName: "Sample Retail Store", partySub: "Chennai",
      items: [
        { desc: "WW-D128 Ikat Ripple — Maroon / Ivory", qty: 2, rate: 950, amount: 1900 },
        { desc: "WW-D140 Jamdani Meadow", qty: 1, rate: 950, amount: 950 },
      ],
      subtotal: 2850, discount: 0, taxLabel: `GST (${WW.settings.gst_rate || "5"}%)`, tax: 142.5, total: 2992.5,
      paymentLine: "Payment: UPI · Ref UTR123456789", notes: "Sample preview — not a real bill.",
      footer: "Thank you for your business!",
    });
    const previewInvoice = () => {
      const old = WW.settings.invoice_format;
      WW.modal(invoiceDocHtml(sampleOrder(), invTpl) + `<div class="actions"><button class="btn primary" type="button" id="psPrevPrint">🖨 Print sample</button><button class="btn" type="button" onclick="WW.closeModal()">Close</button></div>`);
      $("#psPrevPrint").addEventListener("click", () => {
        WW.settings.invoice_format = invTpl;
        WW.printInvoice(invTpl);
        setTimeout(() => { WW.settings.invoice_format = old; }, 900);
      });
    };
    const pv = $("#psInvPreview");
    if (pv) pv.addEventListener("click", previewInvoice);
    const testInv = $("#psTestInv");
    if (testInv) testInv.addEventListener("click", previewInvoice);
    const testBc = $("#psTestBc");
    if (testBc) testBc.addEventListener("click", () => {
      const t = BC_TEMPLATES[bcTplIdx] || BC_TEMPLATES[0];
      const sizes = { "58x40": [58, 40], "50x30": [50, 30], "38x25": [38, 25] };
      const [wMm, hMm] = sizes[t.size] || sizes["58x40"];
      const label = `<div class="bc-label" style="width:${wMm}mm;height:${hMm}mm"><div class="bc-series">RETAILER LABEL</div>${WW.barcodeSvg("RT-" + WW.user.org_id + "-WW-D128", 40)}<div class="bc-value">RT-${WW.user.org_id}-WW-D128</div><div class="bc-name">WW-D128 — Ikat Ripple</div></div>`;
      const holder = document.createElement("div");
      holder.id = "printArea";
      holder.innerHTML = t.type === "sheet" ? `<div class="bc-sheet">${label.repeat(6)}</div>` : label.repeat(t.type === "roll" ? 3 : 1);
      document.body.appendChild(holder);
      const page = t.type === "sheet" ? "size:A4 portrait;margin:10mm" : (t.type === "roll" ? `size:${wMm}mm auto;margin:0` : `size:${wMm}mm ${hMm}mm;margin:0`);
      if (WW.printWithPage) WW.printWithPage(page); else window.print();
      holder.remove();
    });
    const saveBtn = $("#psSaveBtn");
    if (saveBtn) saveBtn.addEventListener("click", async () => {
      const err = $("#psError"), res = $("#psResult");
      err.textContent = ""; res.innerHTML = "";
      const t = BC_TEMPLATES[bcTplIdx] || BC_TEMPLATES[0];
      try {
        const r = await WW.api("PUT", "/settings", {
          invoice_printer: $("#psInvPrinter").value.trim(),
          barcode_printer: $("#psBcPrinter").value.trim(),
          invoice_format: invTpl,
          barcode_print_size: t.size, barcode_print_type: t.type,
        });
        WW.settings = { ...WW.settings, ...r.settings };
        res.innerHTML = `<div class="notice green"><b>Print settings saved.</b><br><span class="small muted">Invoice template: ${esc(invTpl)} · Barcode: ${esc(t.name)} · Applies to new prints right away.</span></div>`;
        WW.toast("Print settings saved.");
      } catch (e) { err.textContent = e.message; }
    });
  };

  /* ---------------- Users & accounts ---------------- */
  /* ---------------- Users, Admin Accounts & Privileges ---------------- */
  let usersCache = [];
  const ROLE_LABELS_JS = {
    manufacturer_admin: "Manufacturer · Admin",
    manufacturer_staff: "Manufacturer · Team",
    retailer_admin: "Retailer · Admin",
    retailer_staff: "Retailer · Staff",
    steward: "Platform Steward",
  };
  const ROLE_OPTIONS = {
    manufacturer: [
      ["manufacturer_admin", "Manufacturer · Admin (full organisation access)"],
      ["manufacturer_staff", "Manufacturer · Team (day-to-day operations)"],
    ],
    retailer: [
      ["retailer_admin", "Retailer · Admin (full organisation access)"],
      ["retailer_staff", "Retailer · Staff (POS & demand)"],
    ],
    platform: [["steward", "Platform Steward (commons oversight)"]],
  };
  function roleDefaults(role) {
    const isM = role.startsWith("manufacturer"), isR = role.startsWith("retailer");
    const adm = role.endsWith("_admin"), stw = role === "steward";
    return {
      catalogue_write: isM, demand_write: isR, production_write: isM, purchase_write: isM,
      pos_write: isR, inventory_write: isM || isR,
      finance_view: adm || stw, margin_view: (isR && adm) || stw,
      payroll_view: adm || stw, payroll_run: adm || stw, consent_write: isR,
    };
  }
  WW.Views.users = async () => {
    const isAdmin = WW.user.role.endsWith("_admin") || WW.isSteward();
    const meIsDemo = !!(WW.user.is_demo_account || WW.user.org_is_demo ||
      ((WW.user.email || "").toLowerCase() === "steward@weavewise.example"));
    let catalogue = {};
    let canList = true;
    try {
      const r = await WW.api("GET", "/users");
      usersCache = r.users;
      catalogue = r.privilege_catalogue || {};
    } catch (e) { canList = false; usersCache = []; }
    let orgs = [];
    if (WW.isSteward()) {
      try { orgs = (await WW.api("GET", "/orgs")).orgs; } catch (e) {}
    }
    const privCount = (u) => u.effective_permissions ? Object.values(u.effective_permissions).filter(Boolean).length : 0;
    const hasCustom = (u) => u.permission_overrides && Object.keys(u.permission_overrides).length > 0;
    const defaultRole = WW.isManufacturer() ? "manufacturer_staff" : WW.isRetailer() ? "retailer_staff" : "steward";
    const defaultOrgType = WW.isSteward() ? (orgs[0] ? orgs[0].type : "manufacturer")
      : WW.isManufacturer() ? "manufacturer" : WW.isRetailer() ? "retailer" : "manufacturer";
    const roleOpts = (ROLE_OPTIONS[defaultOrgType] || []).map(([v, l]) =>
      `<option value="${v}" ${v === defaultRole ? "selected" : ""}>${l}</option>`).join("");
    const privChecks = Object.entries(catalogue).map(([k, [label, desc]]) => `
      <label class="priv-row"><input type="checkbox" data-priv="${k}" ${roleDefaults(defaultRole)[k] ? "checked" : ""}>
      <span><b>${esc(label)}</b><small>${esc(desc)}</small></span></label>`).join("");
    const initialsOf = (name) => (name || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    const userTable = (list) => list.length ? list.map((u) => `
      <div class="user-row">
        <span class="avatar" style="background:${u.is_demo_account ? "#000000" : "#404040"}">${esc(initialsOf(u.full_name))}</span>
        <div class="user-main">
          <b>${esc(u.full_name)}</b>
          <span class="user-email">${esc(u.email)}</span>
          <small>${esc(ROLE_LABELS_JS[u.role] || u.role)}${WW.isSteward() ? ` · ${esc(u.org_name)}` : ""} · ${privCount(u)} privileges</small>
          <span class="user-badges">${u.is_active ? WW.badge("Active", "green") : WW.badge("Deactivated", "grey")} ${u.is_demo_account ? WW.badge("Demo", "grey") : WW.badge("Live", "teal")} ${hasCustom(u) ? WW.badge("Custom", "blue") : WW.badge("Defaults", "grey")}</span>
        </div>
        <div class="user-actions">${isAdmin && !meIsDemo && u.id !== WW.user.id ? `<button class="btn small" data-privileges="${u.id}">Privileges</button> <button class="btn small danger" data-deactivate="${u.id}">Deactivate</button>` : ""}</div>
      </div>`).join("")
      : WW.empty("No users in this group.");
    const demoUsers = usersCache.filter((u) => u.is_demo_account);
    const liveUsers = usersCache.filter((u) => !u.is_demo_account);
    return `
    <div class="grid two" style="align-items:start">
      <div class="card"><h3>Accounts ${WW.isSteward() ? "(all organisations)" : "in " + esc(WW.user.org_name)}</h3>
        <p class="muted small">Admins create accounts and define each employee’s privileges. <b>Custom</b> means this user’s privileges differ from their role defaults. <b>Demo</b> accounts belong to seeded demo organisations and stay separate from <b>Live</b> accounts in organisations registered in the system.</p>
        ${canList ? (WW.isSteward() ? `
          <h4 style="margin:14px 0 6px">Demo accounts (${demoUsers.length})</h4>${userTable(demoUsers)}
          <h4 style="margin:18px 0 6px">System (live) accounts (${liveUsers.length})</h4>${userTable(liveUsers)}`
          : userTable(usersCache))
        : WW.empty("Only organisation admins can list users. Ask your admin to add team accounts.")}
      </div>
      <div>
        ${isAdmin && meIsDemo ? `<div class="card"><h3>Demo account</h3>
          <p class="muted small">Demo accounts cannot create accounts, change privileges, or deactivate users — for anyone's protection while the shared demo password is public. Register a real organisation (Create account on the login screen) to manage your own team.</p></div>` : ""}
        ${isAdmin && !meIsDemo ? `<div class="card"><h3>${WW.isSteward() ? "Create an account (any organisation)" : "Create a team user account"}</h3>
          <p class="muted small">${WW.isSteward()
            ? "As platform steward you can create accounts in any organisation — including <b>Admin accounts</b> — and define their privileges below."
            : "Create staff accounts — or another <b>Admin</b> account — for your organisation, then fine-tune each employee’s privileges."}</p>
          <form id="userForm">
            <label>Full name<input name="full_name" required></label>
            <label>Email<input name="email" type="email" required></label>
            <label>Password<input name="password" type="password" required placeholder="8+ characters"></label>
            ${WW.isSteward() ? `<label>Organisation<select id="userOrg" name="org_id">
              ${orgs.map((o) => `<option value="${o.id}" data-type="${esc(o.type)}">${esc(o.name)} — ${esc(o.type)} (${o.is_demo ? "demo" : "live"})</option>`).join("")}</select></label>` : ""}
            <label>Role<select id="userRole" name="role">${roleOpts}</select></label>
            <p class="muted small" id="roleHelp"></p>
            <details ${WW.isSteward() ? "" : "open"} style="margin:6px 0 14px">
              <summary style="cursor:pointer;font-weight:700;font-size:13.5px">Individual privileges (defaults by role — adjust as needed)</summary>
              <div class="priv-grid" id="privChecks" style="margin-top:10px">${privChecks}</div>
            </details>
            <button class="btn primary" type="submit">Create user account</button>
            <p class="error" id="userError"></p>
          </form></div>` : ""}
        <div class="card" style="margin-top:16px"><h3>New organisation?</h3>
          <p class="muted" style="line-height:1.65">Any new manufacturer (weaver cooperative / mill) or retailer can self-register from the login screen — “Create account” — and becomes its own Admin. The platform steward can also create Admin accounts for existing organisations here.</p>
          <div class="actions"><button class="btn" id="switchHint">How demo logins work</button></div>
          <p class="muted small">Demo password for all seeded accounts: <code>Weavewise@123</code>. Log out from the account circle (top-right) and pick a demo account, or register a brand-new organisation.</p>
        </div>
      </div>
    </div>`;
  };
  WW.binders.users = async () => {
    const catalogue = {};
    try {
      const r = await WW.api("GET", "/users");
      Object.assign(catalogue, r.privilege_catalogue || {});
      usersCache = r.users || usersCache;
    } catch (e) {}
    const renderPrivChecks = (container, state) => {
      if (!container) return;
      container.innerHTML = Object.entries(catalogue).map(([k, [label, desc]]) => `
        <label class="priv-row"><input type="checkbox" data-priv="${k}" ${state && state[k] ? "checked" : ""}>
        <span><b>${esc(label)}</b><small>${esc(desc)}</small></span></label>`).join("");
    };
    const collectPrivs = (root) => {
      const out = {};
      $$("[data-priv]", root || document).forEach((cb) => { out[cb.dataset.priv] = cb.checked; });
      return out;
    };
    const roleSel = $("#userRole");
    const orgSel = $("#userOrg");
    const syncRoleOptions = () => {
      if (!roleSel) return;
      let orgType = WW.isManufacturer() ? "manufacturer" : WW.isRetailer() ? "retailer" : "manufacturer";
      if (WW.isSteward() && orgSel) {
        const opt = orgSel.selectedOptions[0];
        orgType = (opt && opt.dataset.type) || orgType;
      }
      const opts = ROLE_OPTIONS[orgType] || ROLE_OPTIONS.manufacturer;
      roleSel.innerHTML = opts.map(([v, l]) => `<option value="${v}">${l}</option>`).join("");
      renderPrivChecks($("#privChecks"), roleDefaults(roleSel.value));
      const help = $("#roleHelp");
      if (help) help.textContent = roleSel.value.endsWith("_admin")
        ? "Admins can create accounts, define employee privileges, and access finance/payroll for their organisation."
        : "Team accounts start from role defaults below — admins can fine-tune every privilege individually after creation.";
    };
    if (orgSel) orgSel.addEventListener("change", syncRoleOptions);
    if (roleSel) roleSel.addEventListener("change", () => renderPrivChecks($("#privChecks"), roleDefaults(roleSel.value)));
    syncRoleOptions();
    const f = $("#userForm");
    if (f) f.addEventListener("submit", async (e) => {
      e.preventDefault(); $("#userError").textContent = "";
      try {
        const payload = Object.fromEntries(new FormData(f).entries());
        payload.permissions = collectPrivs(f);
        const r = await WW.api("POST", "/users", payload);
        WW.toast(`Account created for <b>${esc(r.user.full_name)}</b> (${esc(ROLE_LABELS_JS[r.user.role] || r.user.role)}). Share the credentials securely.`);
        WW.render("users");
      } catch (err) { $("#userError").textContent = err.message; }
    });
    $$("[data-privileges]").forEach((b) => b.addEventListener("click", async () => {
      const u = usersCache.find((x) => x.id === +b.dataset.privileges);
      if (!u) return;
      const state = u.effective_permissions || roleDefaults(u.role);
      WW.modal(`<h3>Privileges — ${esc(u.full_name)}</h3>
        <p class="muted small">${esc(ROLE_LABELS_JS[u.role] || u.role)} @ ${esc(u.org_name)}. Role defaults are pre-ticked; adjust each privilege, then save. Changes apply immediately.</p>
        <form id="privForm"><div class="priv-grid" id="privModalChecks"></div>
        <div class="actions"><button class="btn primary" type="submit">Save privileges</button>
        <button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div>
        <p class="error" id="privError"></p></form>`);
      renderPrivChecks($("#privModalChecks"), state);
      $("#privForm").addEventListener("submit", async (ev) => {
        ev.preventDefault();
        try {
          await WW.api("PUT", "/users/" + u.id + "/permissions", { permissions: collectPrivs($("#privModalChecks")) });
          WW.closeModal();
          WW.toast(`Privileges updated for <b>${esc(u.full_name)}</b>.`);
          WW.render("users");
        } catch (err) { const el = $("#privError"); if (el) el.textContent = err.message; }
      });
    }));
    $$("[data-deactivate]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Deactivate this user? They will be signed out immediately.")) return;
      try { await WW.api("POST", "/users/" + b.dataset.deactivate + "/deactivate", {}); WW.toast("User deactivated."); WW.render("users"); }
      catch (e) { WW.toast(esc(e.message), true); }
    }));
    const hint = $("#switchHint");
    if (hint) hint.addEventListener("click", () => WW.toast("Log out using the button at the bottom-left, then choose any demo account or register a new organisation."));
  };

  /* ---------------- Business-style Parties ---------------- */
  const AVATAR_COLORS = ["#0075E8", "#ED1A3B", "#08BD7C", "#DE762D", "#9747FF", "#0B8FC5", "#F1C350"];
  let partiesCache = [];
  WW.Views.parties = async () => {
    const r = await WW.api("GET", "/parties");
    partiesCache = r.parties;
    const types = [...new Set(partiesCache.map((p) => p.type))];
    const typeLabel = { manufacturer: "Suppliers · Weavers", retailer: "Retailers", customer: "Customers" };
    const note = WW.isManufacturer()
      ? "Retailers shown by name only where they consented to identity visibility. You see <b>which of your designs they carry</b> — never their per-store quantities, prices or revenue."
      : WW.isRetailer()
        ? "Your weaver suppliers (with the designs you stock from them) and your own POS customers. Customer totals come only from <b>your</b> confidential bills."
        : "Full party directory of the commons. Amounts are never shown here.";
    return `<div class="notice blue">${note}</div>
    <div class="toolbar">
      <div class="grow"><label>Search parties<input id="partySearch" type="search" placeholder="Search by name, city or design code…"></label></div>
      <div class="segmented" id="partyFilter">
        <button type="button" data-ptype="all" class="active">All</button>
        ${types.map((t) => `<button type="button" data-ptype="${esc(t)}">${esc(typeLabel[t] || t)}</button>`).join("")}
      </div>
    </div>
    <div class="card" style="padding:8px 14px"><div id="partyList"></div></div>
    <p class="muted small" style="margin-top:10px">${partiesCache.length} parties · Tap a party for details. New organisations appear here automatically when they register and consent to identity sharing.</p>`;
  };
  WW.binders.parties = async () => {
    let ptype = "all";
    const initials = (name) => (name || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    const draw = () => {
      const q = (($("#partySearch") || {}).value || "").toLowerCase();
      const rows = partiesCache.filter((p) =>
        (ptype === "all" || p.type === ptype) &&
        (!q || (p.name + " " + (p.city || "") + " " + (p.designs_carried || []).join(" ")).toLowerCase().includes(q)));
      $("#partyList").innerHTML = rows.length ? rows.map((p, i) => {
        const idx = partiesCache.indexOf(p);
        return `<button type="button" class="party-row" data-party="${idx}">
          <span class="avatar" style="background:${AVATAR_COLORS[idx % AVATAR_COLORS.length]}">${esc(initials(p.name))}</span>
          <span class="party-main"><b>${esc(p.name)}</b>
            <small>${esc(p.party_type)}${p.city ? " · " + esc(p.city) + (p.state ? ", " + esc(p.state) : "") : ""}${p.gstin ? " · GSTIN " + esc(p.gstin) : ""}</small>
            ${(p.designs_carried || []).length ? `<span class="party-designs">${p.designs_carried.slice(0, 5).map((c) => `<span class="badge teal">${esc(c)}</span>`).join(" ")}${p.designs_carried.length > 5 ? ` <span class="muted small">+${p.designs_carried.length - 5} more</span>` : ""}</span>` : ""}
          </span>
          <span class="party-side">${p.amount != null ? `<b>${WW.inr2(p.amount)}</b><small>${p.bills} bill(s)</small>` : `<small>${p.designs_count || 0} design(s)</small>`}<span class="chev">›</span></span>
        </button>`;
      }).join("") : WW.empty("No parties match — try another search.");
      $$("#partyList [data-party]").forEach((b) => b.addEventListener("click", () => {
        const p = partiesCache[+b.dataset.party];
        WW.modal(`<h3>${esc(p.name)}</h3>
          <dl class="kv">
            <dt>Party type</dt><dd>${esc(p.party_type)}</dd>
            ${p.city ? `<dt>Location</dt><dd>${esc(p.city)}${p.state ? ", " + esc(p.state) : ""}</dd>` : ""}
            ${p.gstin ? `<dt>GSTIN</dt><dd>${esc(p.gstin)}</dd>` : ""}
            ${p.amount != null ? `<dt>POS purchases</dt><dd>${WW.inr2(p.amount)} across ${p.bills} bill(s) (your records only)</dd>` : ""}
            <dt>Designs</dt><dd>${(p.designs_carried || []).length ? esc(p.designs_carried.join(", ")) : "—"}</dd>
          </dl>
          <div class="actions">
            ${p.id && !WW.isSteward() ? `<a class="btn primary" href="#messages" onclick="localStorage.setItem('ww_msg_recipient','${p.id}');WW.closeModal()">💬 Message</a>` : ""}
            <button class="btn" onclick="WW.closeModal()">Done</button></div>`);
      }));
    };
    $$("#partyFilter button").forEach((b) => b.addEventListener("click", () => {
      $$("#partyFilter button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active"); ptype = b.dataset.ptype; draw();
    }));
    const s = $("#partySearch");
    if (s) s.addEventListener("input", draw);
    draw();
  };

  /* ---------------- Business-style Transactions / Day Book ---------------- */
  let txnsCache = [];
  WW.Views.transactions = async () => {
    const r = await WW.api("GET", "/transactions");
    txnsCache = r.transactions;
    const types = [...new Set(txnsCache.map((t) => t.type))];
    const sumType = (t) => txnsCache.filter((x) => x.type === t).reduce((a, x) => a + (x.amount || 0), 0);
    const tiles = types.map((t) => `<div class="card kpi biz-tile"><div class="biz-top"><span class="badge tx-${esc(t)}">${esc(t)}</span></div>
      <div class="k-value" style="font-size:22px">${sumType(t) ? WW.inr2(sumType(t)) : txnsCache.filter((x) => x.type === t).length + " entries"}</div></div>`).join("");
    return `
    ${tiles ? `<div class="grid kpis" style="margin-bottom:16px">${tiles}</div>` : ""}
    <div class="toolbar">
      <div class="grow"><label>Search transactions<input id="txnSearch" type="search" placeholder="Search bill no, party, design…"></label></div>
      <div class="segmented" id="txnFilter">
        <button type="button" data-ttype="all" class="active">All</button>
        ${types.map((t) => `<button type="button" data-ttype="${esc(t)}">${esc(t)}</button>`).join("")}
      </div>
      <button class="btn" type="button" id="txnCsv">⬇ Day Book CSV</button>
    </div>
    <div class="card" style="margin-bottom:16px"><h3>💸 Record money in / out (Business app vouchers)</h3>
      <p class="muted small" style="margin-top:0">Receipt (money in), Payment (money out), Expense and Other Income — each posts a balanced journal to your books and appears in the Day Book below.</p>
      <form id="payForm"><div class="form-grid">
        <label>Type<select id="payKind"><option value="receipt">Receipt — money in from a party</option><option value="payment">Payment — money out to a party</option><option value="expense">Expense</option><option value="income">Other income</option></select></label>
        <label>Party / payee<input id="payParty" placeholder="e.g. Chennai Silk House"></label>
        <label>Amount ${esc(WW.settings.currency_symbol || "₹")}<input id="payAmount" type="number" min="0" step="any" required></label>
        <label>Mode<select id="payMode"><option>Bank</option><option>Cash</option><option>UPI</option></select></label>
        <label>Date<input id="payDate" type="date" value="${WW.today()}"></label>
        <label>Expense head (expenses only)<select id="payAccount"><option value="5900">Other expenses</option><option value="5200">Rent</option><option value="5300">Utilities</option><option value="5400">Marketing</option><option value="5500">Travel</option></select></label>
      </div>
      <label>Note<input id="payNote" placeholder="Against bill / advance / monthly rent…"></label>
      <button class="btn primary" type="submit">Record voucher</button> <span class="error" id="payError"></span></form>
      <div id="payList" style="margin-top:14px">${WW.empty("Loading payments…")}</div>
    </div>
    <div class="card"><h3>Day Book — ${esc(WW.user.org_name)}</h3>
      <p class="muted small" style="margin-top:0">Every transaction type for your organisation, newest first — exactly like the business app’s transaction list. Amounts appear only for your own books.</p>
      <div id="txnList"></div>
    </div>`;
  };
  WW.binders.transactions = async () => {
    let ttype = "all";
    const draw = () => {
      const q = (($("#txnSearch") || {}).value || "").toLowerCase();
      const rows = txnsCache.filter((t) =>
        (ttype === "all" || t.type === ttype) &&
        (!q || (t.description + " " + t.party + " " + t.date).toLowerCase().includes(q)));
      $("#txnList").innerHTML = rows.length ? `<table><tr><th>Date</th><th>Type</th><th>Description</th><th>Party</th><th class="num">Amount</th><th class="num">Qty</th></tr>
        ${rows.map((t) => `<tr><td>${esc(t.date)}</td><td><span class="badge tx-${esc(t.type)}">${esc(t.type)}</span></td>
          <td><b>${esc(t.description)}</b></td><td>${esc(t.party)}</td>
          <td class="num">${t.amount == null ? "—" : WW.inr2(t.amount)}</td>
          <td class="num">${t.qty == null ? "—" : WW.num(t.qty)}</td></tr>`).join("")}</table>`
        : WW.empty("No transactions match. Create one with the + button (sale bill, purchase order, demand update…).");
    };
    $$("#txnFilter button").forEach((b) => b.addEventListener("click", () => {
      $$("#txnFilter button").forEach((x) => x.classList.remove("active"));
      b.classList.add("active"); ttype = b.dataset.ttype; draw();
    }));
    const s = $("#txnSearch");
    if (s) s.addEventListener("input", draw);
    const csv = $("#txnCsv");
    if (csv) csv.addEventListener("click", () => WW.downloadCsv("day-book"));
    /* payments / expenses / income vouchers */
    const drawPayments = async () => {
      const box = $("#payList");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/payments");
        box.innerHTML = r.payments.length ? `<table><tr><th>Date</th><th>Type</th><th>Party</th><th>Note</th><th class="num">Amount</th></tr>
          ${r.payments.slice(0, 20).map((p) => `<tr><td>${esc(p.entry_date)}</td>
            <td><span class="badge tx-${esc(p.kind === "receipt" ? "Receipt" : p.kind === "payment" ? "Payment" : p.kind === "expense" ? "Expense" : "Income")}">${esc(p.kind)}</span></td>
            <td>${esc(p.party_name)}</td><td class="muted">${esc(p.note)}</td><td class="num"><b>${WW.inr2(p.amount)}</b></td></tr>`).join("")}</table>`
          : WW.empty("No money vouchers yet — record your first receipt, payment, expense or income above.");
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    };
    const pf = $("#payForm");
    if (pf) pf.addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#payError").textContent = "";
      try {
        await WW.api("POST", "/payments", {
          kind: $("#payKind").value, party_name: $("#payParty").value.trim(),
          amount: +$("#payAmount").value || 0, mode: $("#payMode").value,
          account_code: $("#payAccount").value, entry_date: $("#payDate").value, note: $("#payNote").value.trim(),
        });
        WW.toast("Voucher recorded and posted to your books.");
        WW.render("transactions");
      } catch (err) { $("#payError").textContent = err.message; }
    });
    drawPayments();
    draw();
  };

  /* ---------------- Business-style Orders & Documents ---------------- */
  WW.Views.orders = async () => {
    const d = await WW.loadDesigns();
    const [ests, challans] = await Promise.all([
      WW.api("GET", "/estimates").catch(() => ({ estimates: [] })),
      WW.api("GET", "/challans").catch(() => ({ challans: [] })),
    ]);
    let parties = [];
    try { parties = (await WW.api("GET", "/parties")).parties; } catch (e) {}
    const myDesigns = WW.isManufacturer() ? d.designs.filter((x) => x.org_id === WW.user.org_id) : d.designs;
    const designOpts = (list) => list.map((x) => `<option value="${x.id}">${esc(x.code)} — ${esc(x.name)}</option>`).join("");
    const retailers = parties.filter((p) => p.type === "retailer");
    const manufacturers = parties.filter((p) => p.type === "manufacturer");
    let poBits = "";
    if (WW.isRetailer()) {
      poBits = `<div class="card" style="margin-top:16px"><h3>🧾 Purchase orders to manufacturers</h3>
        <form id="mpoForm">
          <div class="row2">
            <label>Manufacturer<select id="mpoMfr">${manufacturers.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></label>
            <label>Expected delivery<input id="mpoExpected" type="date"></label>
          </div>
          <label>Notes (for the manufacturer)<input id="mpoNotes" placeholder="Optional — sizes, colours, delivery instructions…"></label>
          <div id="mpoLines"></div>
          <div class="actions"><button class="btn" type="button" id="mpoAddLine">＋ Add line</button>
          <button class="btn primary" type="submit">Issue purchase order</button></div>
          <p class="muted small">Rates default to the catalogue wholesale price; you can quote your own rate per line. The manufacturer accepts or rejects, then converts an accepted PO into a wholesale bill you can receive and pay from Wholesale Billing / Records.</p>
          <p id="mpoError" class="error"></p>
        </form>
        <div id="mpoList" style="margin-top:16px"></div></div>`;
    } else if (WW.isManufacturer() || WW.isSteward()) {
      poBits = `<div class="card" style="margin-top:16px"><h3>🧾 Purchase orders ${WW.isManufacturer() ? "from retailers" : "(all organisations)"}</h3>
        <div id="mpoList"></div>
        <p class="muted small">${WW.isManufacturer() ? "Accept a PO, then convert it into a wholesale bill — stock, payment modes and receipt confirmation then flow through Wholesale Billing as usual." : "Steward oversight view — actions belong to the retailer and manufacturer on each PO."}</p></div>`;
    }
    let orderBits = "";
    if (WW.isManufacturer()) {
      const pos = (await WW.api("GET", "/purchase-orders").catch(() => ({ purchase_orders: [] }))).purchase_orders;
      const prods = (await WW.api("GET", "/production").catch(() => ({ production_orders: [] }))).production_orders;
      orderBits = `<div class="grid two" style="align-items:start">
        <div class="card"><h3>Purchase orders</h3>${pos.length ? `<table><tr><th>PO</th><th>Supplier</th><th class="num">Value</th><th>Status</th></tr>
          ${pos.slice(0, 10).map((p) => `<tr><td><b>${esc(p.po_no)}</b></td><td>${esc(p.supplier_name)}</td><td class="num">${WW.inr2(p.total)}</td><td>${WW.statusBadge(p.status)}</td></tr>`).join("")}</table>` : WW.empty("No purchase orders yet.")}
          <div class="actions"><a class="btn small" href="#raw">New purchase order →</a></div></div>
        <div class="card"><h3>Production orders</h3>${prods.length ? `<table><tr><th>PO</th><th>Design</th><th class="num">Qty</th><th>Status</th></tr>
          ${prods.slice(0, 10).map((p) => `<tr><td><b>${esc(p.po_no)}</b></td><td>${esc(p.design_code)}</td><td class="num">${p.qty}</td><td>${WW.statusBadge(p.status)}</td></tr>`).join("")}</table>` : WW.empty("No production orders yet.")}
          <div class="actions"><a class="btn small" href="#planner">Plan production →</a></div></div></div>`;
    } else if (WW.isRetailer()) {
      const dem = (await WW.api("GET", "/demand").catch(() => ({ entries: [] }))).entries.filter((e) => e.entry_type === "preorder");
      orderBits = `<div class="card"><h3>Customer pre-orders (from Demand Board + converted estimates)</h3>
        ${dem.length ? `<table><tr><th>Date</th><th>Design</th><th class="num">Qty</th><th>Note</th></tr>
        ${dem.slice(0, 12).map((e) => `<tr><td>${esc(e.entry_date)}</td><td><b>${esc(e.design_code)}</b> ${esc(e.design_name)}</td><td class="num">${WW.num(e.qty)}</td><td class="muted">${esc(e.note)}</td></tr>`).join("")}</table>`
        : WW.empty("No pre-orders yet — submit one on the Demand Board or convert an estimate below.")}</div>`;
    }
    return `
    ${orderBits}
    ${poBits}
    <div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h3>📄 Estimates · Quotations · Proforma</h3>
        <form id="estForm">
          <div class="row2">
            <label>Document type<select id="estType"><option value="estimate">Estimate</option><option value="quotation">Quotation</option><option value="proforma">Proforma invoice</option></select></label>
            <label>Party name<input id="estParty" placeholder="Customer / retailer name"></label>
          </div>
          <div id="estLines"></div>
          <div class="actions"><button class="btn" type="button" id="estAddLine">＋ Add line</button>
          <button class="btn primary" type="submit">Create document</button></div>
        </form>
        <div id="estList" style="margin-top:16px"></div>
      </div>
      <div class="card"><h3>🚚 Delivery &amp; job-work challans</h3>
        ${WW.isManufacturer() ? `<form id="chForm">
          <div class="row2">
            <label>Type<select id="chKind"><option value="delivery">Delivery challan</option><option value="jobwork">Job-work challan</option></select></label>
            <label>Retailer (delivery)<select id="chRetailer"><option value="">— party name below —</option>
              ${retailers.map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("")}</select></label>
          </div>
          <label>Party name (job worker / other)<input id="chParty" placeholder="e.g. Dyeing unit, Chennai"></label>
          <div id="chLines"></div>
          <div class="actions"><button class="btn" type="button" id="chAddLine">＋ Add line</button>
          <button class="btn primary" type="submit">Issue challan</button></div>
          <p class="muted small">Dispatching a delivery challan deducts finished stock; returning job-work adds it back.</p>
        </form>` : `<p class="muted small">Challans issued to your store by weavers appear below.</p>`}
        <div id="chList" style="margin-top:16px"></div>
      </div>
    </div>`;
  };
  WW.binders.orders = async () => {
    if (!window._wbChallanBound) {
      window._wbChallanBound = true;
      document.addEventListener("click", (e) => {
        const b = e.target.closest("[data-waybill-challan]");
        if (b) openWaybill("challan", +b.dataset.waybillChallan);
      });
    }
    const designs = WW.designsCache || [];
    const myDesigns = WW.isManufacturer() ? designs.filter((x) => x.org_id === WW.user.org_id) : designs;
    const opts = myDesigns.map((x) => `<option value="${x.id}">${esc(x.code)} — ${esc(x.name)}</option>`).join("");
    const makeLine = (boxSel, isEst) => {
      const box = $(boxSel);
      if (!box || !opts) return;
      const row = document.createElement("div");
      row.className = "row2 doc-line";
      row.innerHTML = `<label>Design<select class="doc-design">${opts}</select></label>
        <label>Qty<input class="doc-qty" type="number" min="0" step="any" value="10"></label>
        ${isEst ? `<label>Unit price ${esc(WW.settings.currency_symbol || "₹")}<input class="doc-price" type="number" min="0" step="any" value="0"></label>` : ""}
        <button class="btn small danger" type="button">Remove</button>`;
      row.querySelector("button").addEventListener("click", () => row.remove());
      box.appendChild(row);
    };
    const collect = (boxSel, isEst) => $$(boxSel + " .doc-line").map((r) => ({
      design_id: +r.querySelector(".doc-design").value,
      qty: +r.querySelector(".doc-qty").value || 0,
      ...(isEst ? { unit_price: +r.querySelector(".doc-price").value || 0 } : {}),
    })).filter((i) => i.design_id && i.qty > 0);
    makeLine("#estLines", true);
    const ea = $("#estAddLine"); if (ea) ea.addEventListener("click", () => makeLine("#estLines", true));
    const ca = $("#chAddLine"); if (ca) ca.addEventListener("click", () => makeLine("#chLines", false));
    if (WW.isManufacturer()) makeLine("#chLines", false);
    const drawEsts = async () => {
      const box = $("#estList");
      if (!box) return;
      const docs = (await WW.api("GET", "/estimates").catch(() => ({ estimates: [] }))).estimates;
      box.innerHTML = docs.length ? docs.map((doc) => `<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:9px">
        <b>${esc(doc.doc_no)}</b> <span class="badge teal">${esc(doc.doc_type)}</span> ${WW.statusBadge(doc.status)}
        <span class="muted small">· ${esc(doc.doc_date)} · ${esc(doc.party_name || "")} · <b>${WW.inr2(doc.total)}</b></span>
        <div class="small muted">${doc.items.map((i) => `${esc(i.code)} ×${i.qty}`).join(" · ")}</div>
        <div class="actions">
          ${doc.status === "draft" ? `<button class="btn small" data-est-status="${doc.id}">Mark accepted</button>` : ""}
          ${doc.status !== "converted" ? `<button class="btn small primary" data-est-convert="${doc.id}">Convert</button>` : ""}
        </div></div>`).join("") : WW.empty("No estimates or quotations yet.");
      $$("[data-est-status]", box).forEach((b) => b.addEventListener("click", async () => {
        await WW.api("POST", "/estimates/" + b.dataset.estStatus + "/status", { status: "accepted" }); drawEsts();
      }));
      $$("[data-est-convert]", box).forEach((b) => b.addEventListener("click", async () => {
        try {
          await WW.api("POST", "/estimates/" + b.dataset.estConvert + "/convert", {});
          WW.toast(WW.isRetailer() ? "Converted — quantities added as customer pre-orders on your Demand Board." : "Document marked converted.");
          drawEsts();
        } catch (e) { WW.toast(esc(e.message), true); }
      }));
    };
    const drawChallans = async () => {
      const box = $("#chList");
      if (!box) return;
      const docs = (await WW.api("GET", "/challans").catch(() => ({ challans: [] }))).challans;
      box.innerHTML = docs.length ? docs.map((doc) => `<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:9px">
        <b>${esc(doc.challan_no)}</b> <span class="badge ${doc.kind === "jobwork" ? "amber" : "blue"}">${esc(doc.kind)}</span> ${WW.statusBadge(doc.status)}
        <span class="muted small">· ${esc(doc.challan_date)} · ${esc(doc.party_name || "")}</span>
        <div class="small muted">${doc.items.map((i) => `${esc(i.code)} ×${i.qty}`).join(" · ")}</div>
        ${WW.isManufacturer() && doc.status === "issued" ? `<div class="actions"><button class="btn small primary" data-ch-dispatch="${doc.id}">Dispatch</button><button class="btn small" data-waybill-challan="${doc.id}">E-Way Bill</button></div>` : ""}
        ${WW.isManufacturer() && doc.status === "dispatched" ? `<div class="actions"><button class="btn small" data-ch-return="${doc.id}">Mark returned</button><button class="btn small" data-waybill-challan="${doc.id}">E-Way Bill</button></div>` : ""}
      </div>`).join("") : WW.empty("No challans yet.");
      $$("[data-ch-dispatch]", box).forEach((b) => b.addEventListener("click", async () => {
        await WW.api("POST", "/challans/" + b.dataset.chDispatch + "/dispatch", {}); WW.toast("Dispatched — finished stock updated."); drawChallans();
      }));
      $$("[data-ch-return]", box).forEach((b) => b.addEventListener("click", async () => {
        await WW.api("POST", "/challans/" + b.dataset.chReturn + "/return", {}); WW.toast("Marked returned — finished stock restored."); drawChallans();
      }));
    };
    const ef = $("#estForm");
    if (ef) ef.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await WW.api("POST", "/estimates", { doc_type: $("#estType").value, party_name: $("#estParty").value.trim(), items: collect("#estLines", true) });
        WW.toast(`Document <b>${esc(r.doc_no)}</b> created.`); drawEsts();
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    const cf = $("#chForm");
    if (cf) cf.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await WW.api("POST", "/challans", {
          kind: $("#chKind").value, party_name: $("#chParty").value.trim(),
          retailer_org_id: +$("#chRetailer").value || null, items: collect("#chLines", false),
        });
        WW.toast(`Challan <b>${esc(r.challan_no)}</b> issued.`); drawChallans();
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    /* Retailer -> manufacturer purchase orders */
    const mpoOptFor = (mfrId) => designs.filter((x) => x.org_id === +mfrId)
      .map((x) => `<option value="${x.id}">${esc(x.code)} — ${esc(x.name)}</option>`).join("");
    const makeMpoLine = () => {
      const box = $("#mpoLines");
      if (!box) return;
      const row = document.createElement("div");
      row.className = "row2 doc-line";
      row.innerHTML = `<label>Design<select class="po-design">${mpoOptFor($("#mpoMfr").value)}</select></label>
        <label>Qty<input class="po-qty" type="number" min="0" step="any" value="10"></label>
        <label>Rate ${esc(WW.settings.currency_symbol || "₹")} (blank = catalogue wholesale)<input class="po-rate" type="number" min="0" step="any" placeholder="0"></label>
        <button class="btn small danger" type="button">Remove</button>`;
      row.querySelector("button").addEventListener("click", () => row.remove());
      box.appendChild(row);
    };
    const mpoForm = $("#mpoForm");
    if (mpoForm) {
      makeMpoLine();
      const ma = $("#mpoAddLine"); if (ma) ma.addEventListener("click", makeMpoLine);
      const mfrSel = $("#mpoMfr");
      if (mfrSel) mfrSel.addEventListener("change", () => {
        $$("#mpoLines .po-design").forEach((sel) => { sel.innerHTML = mpoOptFor(mfrSel.value); });
      });
      mpoForm.addEventListener("submit", async (e) => {
        e.preventDefault();
        $("#mpoError").textContent = "";
        try {
          const items = $$("#mpoLines .doc-line").map((r) => {
            const rate = +r.querySelector(".po-rate").value || 0;
            return { design_id: +r.querySelector(".po-design").value, qty: +r.querySelector(".po-qty").value || 0, ...(rate > 0 ? { unit_rate: rate } : {}) };
          }).filter((i) => i.design_id && i.qty > 0);
          const r = await WW.api("POST", "/mfr-purchase-orders", {
            manufacturer_org_id: +$("#mpoMfr").value, expected_date: $("#mpoExpected").value,
            notes: $("#mpoNotes").value.trim(), items,
          });
          WW.toast(`Purchase order <b>${esc(r.purchase_order.po_no)}</b> issued to the manufacturer.`);
          $("#mpoNotes").value = ""; $("#mpoExpected").value = "";
          $("#mpoLines").innerHTML = ""; makeMpoLine();
          drawMpo();
        } catch (err) { $("#mpoError").textContent = err.message; }
      });
    }
    const drawMpo = async () => {
      const box = $("#mpoList");
      if (!box) return;
      const pos = (await WW.api("GET", "/mfr-purchase-orders").catch(() => ({ purchase_orders: [] }))).purchase_orders;
      box.innerHTML = pos.length ? pos.map((po) => `<div style="border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:9px">
        <b>${esc(po.po_no)}</b> ${WW.statusBadge(po.status)}
        <span class="muted small">· ${esc(po.order_date)}${po.expected_date ? " · expected " + esc(po.expected_date) : ""} · ${esc(WW.isManufacturer() ? po.retailer_name : po.manufacturer_name)} · <b>${WW.inr2(po.total)}</b></span>
        ${po.notes ? `<div class="small muted">“${esc(po.notes)}”</div>` : ""}
        ${po.response_note ? `<div class="small muted">Manufacturer: “${esc(po.response_note)}”</div>` : ""}
        <div class="small muted">${po.items.map((i) => `${esc(i.design_code)} ×${i.qty} @ ${WW.inr2(i.unit_rate)}`).join(" · ")}</div>
        <div class="actions">
          ${WW.isRetailer() && (po.status === "pending" || po.status === "accepted") ? `<button class="btn small danger" data-mpo-cancel="${po.id}">Cancel PO</button>` : ""}
          ${WW.isManufacturer() && po.status === "pending" ? `<button class="btn small primary" data-mpo-accept="${po.id}">Accept</button><button class="btn small danger" data-mpo-reject="${po.id}">Reject…</button>` : ""}
          ${WW.isManufacturer() && po.status === "accepted" ? `<button class="btn small primary" data-mpo-convert="${po.id}">Convert to wholesale bill</button>` : ""}
          ${po.status === "invoiced" ? `<span class="muted small">Wholesale bill issued — see Wholesale Billing / Records &amp; closing.</span>` : ""}
        </div></div>`).join("")
        : WW.empty(WW.isRetailer() ? "No purchase orders yet — issue your first PO above." : "No purchase orders from retailers yet.");
      $$("[data-mpo-cancel]", box).forEach((b) => b.addEventListener("click", async () => {
        try { await WW.api("POST", "/mfr-purchase-orders/" + b.dataset.mpoCancel + "/cancel", {}); WW.toast("Purchase order cancelled."); drawMpo(); }
        catch (e) { WW.toast(esc(e.message), true); }
      }));
      $$("[data-mpo-accept]", box).forEach((b) => b.addEventListener("click", async () => {
        try { await WW.api("POST", "/mfr-purchase-orders/" + b.dataset.mpoAccept + "/accept", {}); WW.toast("Purchase order accepted — convert it to a wholesale bill when ready to dispatch."); drawMpo(); }
        catch (e) { WW.toast(esc(e.message), true); }
      }));
      $$("[data-mpo-convert]", box).forEach((b) => b.addEventListener("click", async () => {
        try {
          const r = await WW.api("POST", "/mfr-purchase-orders/" + b.dataset.mpoConvert + "/convert", {});
          WW.toast(`Wholesale bill <b>${esc(r.invoice.invoice_no)}</b> issued for ${esc(r.purchase_order.po_no)}.`);
          drawMpo();
        } catch (e) { WW.toast(esc(e.message), true); }
      }));
      $$("[data-mpo-reject]", box).forEach((b) => b.addEventListener("click", () => {
        const id = b.dataset.mpoReject;
        const po = pos.find((x) => x.id === +id);
        WW.modal(`<h3>Reject purchase order ${esc(po ? po.po_no : "")}</h3>
          <label>Reason (shown to the retailer)<textarea id="rejNote" rows="3" placeholder="e.g. Out of stock this month / MOQ not met"></textarea></label>
          <div class="actions"><button class="btn" type="button" onclick="WW.closeModal()">Keep it pending</button>
          <button class="btn danger" type="button" id="rejConfirm">Reject PO</button></div>`);
        $("#rejConfirm").addEventListener("click", async () => {
          try {
            await WW.api("POST", "/mfr-purchase-orders/" + id + "/reject", { response_note: $("#rejNote").value.trim() });
            WW.closeModal(); WW.toast("Purchase order rejected — the retailer can see your reason."); drawMpo();
          } catch (e) { WW.toast(esc(e.message), true); }
        });
      }));
    };
    drawMpo();
    drawEsts(); drawChallans();
  };

  /* ---------------- Business Settings ---------------- */
  WW.Views.settings = async () => {
    const r = await WW.api("GET", "/settings");
    const s = r.settings, o = r.org;
    const admin = WW.user.role.endsWith("_admin") || WW.isSteward();
    return `<div class="grid two" style="align-items:start">
      <div class="card"><h3>🏢 Business profile &amp; preferences</h3>
        ${o.logo_path ? `<div style="margin-bottom:12px"><img src="/${esc(o.logo_path)}" alt="Company logo" style="height:56px;max-width:220px;object-fit:contain;border:1px solid var(--line);border-radius:10px;padding:6px;background:#fff"></div>` : ""}
        ${admin ? `<label>Company logo — shown on invoices<input type="file" id="logoFile" accept="image/png,image/jpeg,image/webp"></label>
        <div class="actions" style="margin:0 0 14px"><button class="btn small" type="button" id="logoUploadBtn">Upload logo</button>
        ${o.logo_path ? `<button class="btn small danger" type="button" id="logoRemoveBtn">Remove logo</button>` : ""}</div>` : ""}
        <form id="settingsForm">
          <div class="row2">
            <label>Business / organisation name<input id="setName" value="${esc(o.name)}" ${admin ? "" : "disabled"}></label>
            <label>GSTIN<input id="setGstin" value="${esc(o.gstin || "")}" placeholder="22AAAAA0000A1Z5" ${admin ? "" : "disabled"}></label>
          </div>
          <div class="row2">
            <label>City<input id="setCity" value="${esc(o.city || "")}" ${admin ? "" : "disabled"}></label>
            <label>State<input id="setState" value="${esc(o.state || "")}" ${admin ? "" : "disabled"}></label>
          </div>
          <div class="row2">
            <label>Contact phone<input id="setPhone" value="${esc(o.contact_phone || "")}" ${admin ? "" : "disabled"}></label>
            <label>Contact email<input id="setEmail" type="email" value="${esc(o.contact_email || "")}" ${admin ? "" : "disabled"}></label>
          </div>
          <div class="row2">
            <label>Currency<select id="setCurrency" ${admin ? "" : "disabled"}>
              ${[["INR", "₹"], ["USD", "$"], ["EUR", "€"], ["GBP", "£"], ["AED", "AED "], ["SAR", "SAR "], ["QAR", "QR "], ["KWD", "KD "], ["SGD", "S$"], ["AUD", "A$"], ["CAD", "C$"], ["JPY", "¥"], ["CNY", "¥"], ["CHF", "CHF "], ["MYR", "RM"], ["THB", "฿"], ["KRW", "₩"]].map(([c, sym]) => `<option value="${c}" ${s.currency === c ? "selected" : ""}>${c} (${sym})</option>`).join("")}</select></label>
            <label>GST rate (%)<input id="setGst" type="number" min="0" max="28" step="any" value="${esc(s.gst_rate || "5")}" ${admin ? "" : "disabled"}></label>
          </div>
          <div class="row2">
            <label>Invoice prefix<input id="setPrefix" value="${esc(s.invoice_prefix || "BILL")}" maxlength="12" ${admin ? "" : "disabled"}></label>
            <label>Default payment mode<select id="setPayMode" ${admin ? "" : "disabled"}>
              ${["UPI", "Cash", "Card", "Bank"].map((m) => `<option ${s.default_payment_mode === m ? "selected" : ""}>${m}</option>`).join("")}</select></label>
          </div>
          <div class="row2">
            <label>Invoice format<select id="setFormat" ${admin ? "" : "disabled"}>
              <option value="a4" ${s.invoice_format === "a4" || !s.invoice_format ? "selected" : ""}>A4 — full-page document printer (Classic)</option>
              <option value="a4-modern" ${s.invoice_format === "a4-modern" ? "selected" : ""}>A4 — Modern banded document printer</option>
              <option value="a5" ${s.invoice_format === "a5" ? "selected" : ""}>A5 — half-page document printer</option>
              <option value="thermal-80" ${s.invoice_format === "thermal-80" ? "selected" : ""}>Thermal 80mm — receipt printer (Classic)</option>
              <option value="thermal-80-modern" ${s.invoice_format === "thermal-80-modern" ? "selected" : ""}>Thermal 80mm — Modern receipt printer</option>
              <option value="thermal-58" ${s.invoice_format === "thermal-58" ? "selected" : ""}>Thermal 58mm — compact receipt printer</option></select></label>
            <label>Notification sounds<select id="setSound">
              <option value="on" ${localStorage.getItem("ww_sound") !== "off" ? "selected" : ""}>On — login &amp; alert chimes</option>
              <option value="off" ${localStorage.getItem("ww_sound") === "off" ? "selected" : ""}>Off — silent</option></select></label>
          </div>
          ${admin ? `<button class="btn primary" type="submit">Save settings</button>` : `<p class="muted small">Only organisation admins can change settings. ${esc(o.name)} · ${esc(o.type)}</p>`}
          <p class="error" id="setError"></p>
        </form>
      </div>
      <div>
        <div class="card"><h3>What these settings drive</h3>
          <ul class="muted" style="line-height:1.8;padding-left:18px;margin:0">
            <li><b>GST rate</b> — applied on new POS bills &amp; shown on printed invoices</li>
            <li><b>Invoice prefix</b> — bill numbers like <code>${esc(s.invoice_prefix || "BILL")}-1001</code></li>
            <li><b>Currency</b> — symbol used across money displays (history stays in the currency billed)</li>
            <li><b>Profile</b> — name/GSTIN printed on invoices &amp; shared in the CA pack</li>
            <li><b>Company logo</b> — printed at the top of POS &amp; wholesale invoices</li>
            <li><b>Invoice format</b> — Thermal 80/58mm receipt or A4/A5 full-page layout for invoice printing</li>
          </ul></div>
        <div class="card" style="margin-top:16px"><h3>📦 Share with your CA</h3>
          <p class="muted small">One ZIP with your Day Book, journal, payroll, inventory and bill registers — a Share-with-CA pack for your accountant.</p>
          <a class="btn primary" href="/api/reports/ca-pack" download>⬇ Download CA pack (.zip)</a></div>
        ${admin ? `<div class="card" style="margin-top:16px"><h3>💾 Backup &amp; restore (admin)</h3>
          ${WW.user.is_demo_account ? `<p class="muted small">Demo accounts cannot back up or restore data — the shared demo password could compromise every organisation's records. Sign in with a real admin account to use backups.</p>` : `
          <p class="muted small">Creates <b>one encrypted file</b> (<code>.wwbak</code>) with both databases and all uploaded photos/logos, at a <b>custom location on this Host PC</b>. The file can only be read and restored by the Weavewise app — and only with your backup password.</p>
          <label>Backup file path (Host PC)<input id="bkPath" placeholder="D:\\Backups\\weavewise-backup.wwbak"></label>
          <div class="row2">
            <label>Set backup password<input id="bkPass" type="password" autocomplete="new-password" placeholder="At least 8 characters"></label>
            <label>Repeat password<input id="bkPass2" type="password" autocomplete="new-password" placeholder="Repeat to confirm"></label>
          </div>
          <div class="actions"><button class="btn primary" type="button" id="bkCreateBtn">💾 Create backup</button></div>
          <p class="error" id="bkError"></p><div id="bkResult"></div>
          <label style="margin-top:14px">Restore file path (Host PC)<input id="rsPath" placeholder="D:\\Backups\\weavewise-backup.wwbak"></label>
          <label>Backup password<input id="rsPass" type="password" autocomplete="current-password" placeholder="Password set when the backup was created"></label>
          <label class="priv-row"><input type="checkbox" id="rsConfirm"> <span><b>I understand restoring replaces ALL current data</b><small>A safety backup of the current data (same password) is saved first automatically.</small></span></label>
          <div class="actions"><button class="btn danger" type="button" id="rsBtn">Restore from backup</button></div>`}
        </div>` : ""}
      </div>
    </div>`;
  };
  WW.binders.settings = async () => {
    const f = $("#settingsForm");
    if (!f) return;
    const soundSel = $("#setSound");
    if (soundSel) soundSel.addEventListener("change", () => {
      try { localStorage.setItem("ww_sound", soundSel.value); } catch (e) {}
      if (soundSel.value === "on") WW.chime("notify");
      WW.toast(soundSel.value === "on" ? "Notification sounds on." : "Notification sounds off.");
    });
    const logoBtn = $("#logoUploadBtn");
    if (logoBtn) logoBtn.addEventListener("click", async () => {
      const fileEl = $("#logoFile");
      const ff = fileEl && fileEl.files && fileEl.files[0];
      if (!ff) { WW.toast("Choose a logo file first.", true); return; }
      if (ff.size > 2000000) { WW.toast("Logo must be under 2 MB.", true); return; }
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const r = await WW.api("POST", "/settings/logo", { image_data: reader.result });
          if (WW.user) WW.user.logo_path = r.logo_path;
          WW.toast("Company logo updated — it now appears on invoices.");
          WW.render("settings");
        } catch (e) { WW.toast(WW.esc(e.message), true); }
      };
      reader.readAsDataURL(ff);
    });
    const logoRm = $("#logoRemoveBtn");
    if (logoRm) logoRm.addEventListener("click", async () => {
      try {
        await WW.api("DELETE", "/settings/logo", {});
        if (WW.user) WW.user.logo_path = "";
        WW.toast("Company logo removed.");
        WW.render("settings");
      } catch (e) { WW.toast(WW.esc(e.message), true); }
    });
    f.addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#setError").textContent = "";
      try {
        const r = await WW.api("PUT", "/settings", {
          name: $("#setName").value.trim(), gstin: $("#setGstin").value.trim(),
          city: $("#setCity").value.trim(), state: $("#setState").value.trim(),
          contact_phone: $("#setPhone").value.trim(), contact_email: $("#setEmail").value.trim(),
          currency: $("#setCurrency").value, gst_rate: $("#setGst").value,
          invoice_prefix: $("#setPrefix").value.trim(), default_payment_mode: $("#setPayMode").value,
          invoice_format: $("#setFormat").value,
        });
        WW.settings = { ...WW.settings, ...r.settings };
        try { localStorage.setItem("ww_sound", $("#setSound").value); } catch (e) {}
        WW.toast("Settings saved — new bills and displays use them right away.");
        WW.render("settings");
      } catch (err) { $("#setError").textContent = err.message; }
    });
    /* Backup & restore (admin only) */
    const bkBtn = $("#bkCreateBtn");
    if (bkBtn) {
      WW.api("GET", "/backup").then((r) => {
        const el = $("#bkPath");
        if (el && !el.value) el.placeholder = r.default_path;
      }).catch(() => {});
      bkBtn.addEventListener("click", async () => {
        const err = $("#bkError"), res = $("#bkResult");
        err.textContent = ""; res.innerHTML = "";
        const pw = $("#bkPass").value, pw2 = $("#bkPass2").value;
        if (pw.length < 8) { err.textContent = "Set a backup password of at least 8 characters."; return; }
        if (pw !== pw2) { err.textContent = "The two passwords do not match."; return; }
        bkBtn.disabled = true;
        try {
          const r = await WW.api("POST", "/backup", { path: $("#bkPath").value.trim(), password: pw });
          res.innerHTML = `<div class="notice green"><b>Backup created.</b><br>Saved to <code>${esc(r.saved_to)}</code><br>` +
            `<span class="small muted">${(r.size / 1048576).toFixed(2)} MB · ${r.file_count} files (databases + uploads) · SHA-256 <code>${esc(String(r.sha256).slice(0, 16))}…</code><br>` +
            `Keep the password safe — the file can only be restored in Weavewise with it.</span></div>`;
          $("#bkPass").value = ""; $("#bkPass2").value = "";
          WW.toast("Backup created successfully.");
        } catch (e) { err.textContent = e.message; }
        bkBtn.disabled = false;
      });
      $("#rsBtn").addEventListener("click", async () => {
        const err = $("#bkError");
        err.textContent = "";
        if (!$("#rsConfirm").checked) { err.textContent = "Tick the confirmation box to acknowledge that restoring replaces ALL current data."; return; }
        const path = $("#rsPath").value.trim();
        if (!path) { err.textContent = "Enter the backup file path on the Host PC."; return; }
        const pw = $("#rsPass").value;
        if (pw.length < 8) { err.textContent = "Enter the backup password (at least 8 characters)."; return; }
        WW.modal(`<h3>Restore from backup?</h3>
          <p>This will <b>replace ALL current Weavewise data</b> on this Host with the contents of <code>${esc(path)}</code>.</p>
          <p class="muted small">A safety backup of the current data is saved first (same password). This cannot be undone afterwards except by restoring that safety backup.</p>
          <div class="actions"><button class="btn" type="button" onclick="WW.closeModal()">Cancel</button>
          <button class="btn danger" type="button" id="rsConfirmBtn">Restore now</button></div>`);
        $("#rsConfirmBtn").addEventListener("click", async () => {
          const btn = $("#rsConfirmBtn");
          btn.disabled = true; btn.textContent = "Restoring…";
          try {
            const r = await WW.api("POST", "/backup/restore", { path, password: pw, confirm: true });
            WW.closeModal();
            WW.toast(`Restored successfully. Safety backup saved to <b>${esc(r.pre_restore_backup)}</b>. Reloading…`);
            setTimeout(() => location.reload(), 1200);
          } catch (e) {
            btn.disabled = false; btn.textContent = "Restore now";
            err.textContent = e.message;
          }
        });
      });
    }
  };

  /* ---------------- Messaging: retailers <-> manufacturers ---------------- */
  WW.Views.messages = async () => {
    let parties = [];
    try { parties = (await WW.api("GET", "/parties")).parties; } catch (e) {}
    const options = WW.isRetailer() ? parties.filter((p) => p.type === "manufacturer")
      : WW.isManufacturer() ? parties.filter((p) => p.type === "retailer") : [];
    return `<div class="notice blue">💬 <b>Direct organisation messaging.</b>
      Retailers can message manufacturers, and manufacturers can reply — or start a thread with a retailer who consented to identity visibility (or who messaged them first).
      ${WW.isSteward() ? "As steward you can read conversations for oversight, but not send." : "New replies also play a soft chime (mutable in Business Settings)."}
      Messages are business communication between your organisations; shared demand intelligence itself remains aggregated and confidential by design.</div>
    <div class="msg-layout">
      <div class="card msg-threads">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px">
          <h3 style="margin:0">Conversations</h3>
          ${WW.isSteward() ? "" : `<button class="btn small primary" type="button" id="msgNewBtn">+ New</button>`}
        </div>
        <div id="msgThreadList">${WW.empty("Loading conversations…")}</div>
      </div>
      <div class="card msg-conv">
        <div id="msgThreadHead" class="muted" style="margin-bottom:10px">Select a conversation, or start a new one.</div>
        <div id="msgBubbles" class="msg-bubbles"></div>
        ${WW.isSteward() ? "" : `<form id="msgForm">
          <div class="row2">
            <label>To<select id="msgRecipient" required>
              <option value="">Choose organisation…</option>
              ${options.map((p) => `<option value="${p.id}">${esc(p.name)}${p.city ? " · " + esc(p.city) : ""}</option>`).join("")}
            </select></label>
            <label>Subject<input id="msgSubject" placeholder="e.g. Production enquiry — WW-D128"></label>
          </div>
          <label>Message<textarea id="msgBody" rows="4" required maxlength="2000" placeholder="Write your message…"></textarea></label>
          <div class="actions"><button class="btn primary" type="submit">Send message</button>
          <span class="muted small" id="msgReplyInfo"></span></div>
          <p class="error" id="msgError"></p>
        </form>`}
      </div>
    </div>`;
  };
  WW.binders.messages = async () => {
    let threads = [];
    let selectedThread = +(localStorage.getItem("ww_msg_thread") || 0) || null;
    const myOrg = WW.user.org_id;
    const initials = (n) => (n || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    const loadThreads = async () => {
      const r = await WW.api("GET", "/messages");
      const byThread = new Map();
      for (const m of r.messages) {
        if (!byThread.has(m.thread_id)) {
          const otherId = WW.isSteward() ? m.recipient_org_id : (m.org_id === myOrg ? m.recipient_org_id : m.org_id);
          const otherName = WW.isSteward() ? `${m.sender_org} → ${m.recipient_org}`
            : (m.org_id === myOrg ? m.recipient_org : m.sender_org);
          byThread.set(m.thread_id, { id: m.thread_id, subject: m.subject || "(No subject)", otherId, otherName, messages: [], unread: 0 });
        }
        const th = byThread.get(m.thread_id);
        th.messages.push(m);
        if (m.recipient_org_id === myOrg && !m.is_read) th.unread++;
      }
      threads = [...byThread.values()].sort((a, b) =>
        (b.messages[b.messages.length - 1].id - a.messages[a.messages.length - 1].id));
      drawThreadList();
      if (selectedThread && byThread.has(selectedThread)) drawThread(selectedThread);
    };
    const drawThreadList = () => {
      const box = $("#msgThreadList");
      if (!box) return;
      box.innerHTML = threads.length ? threads.map((th) => {
        const last = th.messages[th.messages.length - 1];
        return `<button type="button" class="msg-thread-row ${th.id === selectedThread ? "active" : ""}" data-thread="${th.id}">
          <span class="avatar" style="background:#000">${esc(initials(th.otherName.split("→")[0]))}</span>
          <span class="party-main"><b>${esc(th.otherName)}</b>
          <small>${esc(th.subject)}</small>
          <small class="muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:190px">${esc((last.body || "").slice(0, 60))}</small></span>
          ${th.unread ? `<span class="count" style="background:#000;color:#fff;border-radius:999px;padding:1px 8px;font-size:11px;font-weight:800">${th.unread}</span>` : ""}
        </button>`;
      }).join("") : WW.empty("No conversations yet — send your first message.");
      $$("[data-thread]", box).forEach((b) => b.addEventListener("click", () => {
        selectedThread = +b.dataset.thread;
        drawThread(selectedThread);
        drawThreadList();
      }));
    };
    const drawThread = (tid) => {
      const th = threads.find((t) => t.id === tid);
      if (!th) return;
      $("#msgThreadHead").innerHTML = `<b>${esc(th.subject)}</b> <span class="muted">· with ${esc(th.otherName)}</span>`;
      $("#msgBubbles").innerHTML = th.messages.map((m) => {
        const mine = m.org_id === myOrg && !WW.isSteward();
        return `<div class="msg-bubble ${mine ? "mine" : ""}">${esc(m.body)}
          <span class="msg-meta">${esc(m.sender_org)} · ${esc((m.created_at || "").slice(0, 16).replace("T", " "))}</span></div>`;
      }).join("");
      const bub = $("#msgBubbles");
      if (bub) bub.scrollTop = bub.scrollHeight;
      /* mark incoming as read */
      th.messages.filter((m) => m.recipient_org_id === myOrg && !m.is_read).forEach((m) => {
        WW.api("POST", "/messages/" + m.id + "/read", {}).catch(() => {});
      });
      if (th.unread) { th.unread = 0; if (WW.refreshMsgBadge) WW.refreshMsgBadge(false); }
      /* reply setup */
      const recipSel = $("#msgRecipient");
      if (recipSel && !WW.isSteward()) {
        if (![...recipSel.options].some((o) => +o.value === th.otherId)) {
          const opt = document.createElement("option");
          opt.value = th.otherId; opt.textContent = th.otherName;
          recipSel.appendChild(opt);
        }
        recipSel.value = th.otherId;
        const subj = $("#msgSubject");
        if (subj && !subj.value) subj.value = th.subject.startsWith("Re:") ? th.subject : "Re: " + th.subject;
        const info = $("#msgReplyInfo");
        if (info) info.textContent = "Replying in this conversation.";
      }
    };
    const newBtn = $("#msgNewBtn");
    if (newBtn) newBtn.addEventListener("click", () => {
      selectedThread = null;
      $("#msgBubbles").innerHTML = "";
      $("#msgThreadHead").textContent = "New conversation — choose who to message.";
      const info = $("#msgReplyInfo");
      if (info) info.textContent = "";
      const subj = $("#msgSubject");
      if (subj) subj.value = "";
      const recip = $("#msgRecipient");
      if (recip) recip.value = "";
      drawThreadList();
    });
    const form = $("#msgForm");
    if (form) form.addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#msgError").textContent = "";
      try {
        const r = await WW.api("POST", "/messages", {
          recipient_org_id: +$("#msgRecipient").value,
          subject: $("#msgSubject").value.trim(),
          body: $("#msgBody").value.trim(),
          ...(selectedThread ? { thread_id: selectedThread } : {}),
        });
        localStorage.setItem("ww_msg_thread", String(r.thread_id));
        WW.toast("Message sent.");
        WW.render("messages");
      } catch (err) { $("#msgError").textContent = err.message; }
    });
    /* prefill recipient chosen from Parties */
    const prefill = +(localStorage.getItem("ww_msg_recipient") || 0);
    if (prefill) {
      localStorage.removeItem("ww_msg_recipient");
      const recip = $("#msgRecipient");
      if (recip) recip.value = prefill;
    }
    await loadThreads();
  };
  /* ---------------- Shared helpers: notes, pay modal, way bills ---------------- */
  function notesHtml(type, id) {
    return `<div class="entity-notes" data-etype="${esc(type)}" data-eid="${id}">
      <h4>Notes <span class="muted small">(private to your organisation)</span></h4>
      <div class="entity-notes-list">${WW.empty("Loading notes…")}</div>
      <form class="entity-note-form"><input required maxlength="1000" placeholder="Add a note…"><button class="btn small primary" type="submit">Add</button></form>
    </div>`;
  }
  async function renderNotesInto(box) {
    const list = box.querySelector(".entity-notes-list");
    try {
      const r = await WW.api("GET", `/notes?entity_type=${encodeURIComponent(box.dataset.etype)}&entity_id=${box.dataset.eid}`);
      list.innerHTML = r.notes.length ? r.notes.map((n) => `
        <div class="entity-note"><b>${esc(n.author_name || "")}</b> <span class="muted small">${esc((n.created_at || "").slice(0, 16).replace("T", " "))}</span>
        <button class="btn small danger" type="button" data-note-del="${n.id}" style="float:right">Delete</button><br>${esc(n.body)}</div>`).join("")
        : WW.empty("No notes yet.");
      $$("[data-note-del]", list).forEach((b) => b.addEventListener("click", async () => {
        try { await WW.api("DELETE", "/notes/" + b.dataset.noteDel); renderNotesInto(box); }
        catch (err) { WW.toast(esc(err.message), true); }
      }));
    } catch (e) { list.innerHTML = WW.empty(esc(e.message)); }
  }
  WW.notesHtml = notesHtml;
  WW.bindNotes = (root) => {
    (root || document).querySelectorAll(".entity-notes").forEach((box) => {
      renderNotesInto(box);
      const f = box.querySelector(".entity-note-form");
      if (f) f.addEventListener("submit", async (e) => {
        e.preventDefault();
        const inp = f.querySelector("input");
        try {
          await WW.api("POST", "/notes", { entity_type: box.dataset.etype, entity_id: +box.dataset.eid, body: inp.value.trim() });
          inp.value = "";
          renderNotesInto(box);
        } catch (err) { WW.toast(esc(err.message), true); }
      });
    });
  };
  function openPayModal(inv) {
    const isBuyer = inv.recipient_org_id === WW.user.org_id;
    const modes = ["Bank Transfer", "UPI", "Cash", "Card", "Cheque", "Credit"];
    const selected = inv.payment_mode === "Bank" ? "Bank Transfer" : inv.payment_mode;
    WW.modal(`<h3>${isBuyer ? "Record payment" : "Record payment received"} — ${esc(inv.invoice_no)}</h3>
      <p class="muted small">${esc(inv.seller_name)} → ${esc(inv.recipient_name)} · Total <b>${WW.inr2(inv.total)}</b></p>
      <form id="payModalForm"><div class="form-grid">
        <label>Payment mode<select id="pmMode">${modes.map((m) => `<option ${m === selected ? "selected" : ""}>${m}</option>`).join("")}</select></label>
        <label>Reference / UTR / cheque no (optional)<input id="pmRef" placeholder="e.g. UTR123456789"></label>
        <label>Payment date<input id="pmDate" type="date" value="${WW.today()}"></label>
      </div>
      <div class="actions"><button class="btn primary" type="submit">Record payment</button>
      <button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div>
      <p class="error" id="pmError"></p></form>`);
    $("#payModalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await WW.api("POST", "/wholesale-invoices/" + inv.id + "/pay", {
          payment_mode: $("#pmMode").value, payment_ref: $("#pmRef").value.trim(), payment_date: $("#pmDate").value,
        });
        WW.closeModal();
        WW.toast("Payment recorded on the invoice (mode & reference saved).");
        WW.render((location.hash || "").slice(1).split("?")[0] || "dashboard");
      } catch (err) { $("#pmError").textContent = err.message; }
    });
  }
  WW.openPayModal = openPayModal;
  function showWaybill(wb) {
    WW.modal(`<div id="printArea"><h3>🛻 e-Way Bill ${esc(wb.waybill_no)}</h3>
      <dl class="kv">
        <dt>Generated</dt><dd>${esc((wb.generated_at || "").slice(0, 16).replace("T", " "))} (automatic)</dd>
        <dt>Valid until</dt><dd>${esc(wb.valid_until)}</dd>
        <dt>Source</dt><dd>${esc(wb.source_type)} #${wb.source_id}</dd>
        <dt>From</dt><dd>${esc(wb.from_place)}</dd>
        <dt>To</dt><dd>${esc(wb.to_place)}</dd>
        <dt>Vehicle</dt><dd>${esc(wb.vehicle_no)}${wb.transporter_name ? " · " + esc(wb.transporter_name) : ""}</dd>
        <dt>Distance</dt><dd>${esc(wb.distance_km)} km</dd>
        <dt>Document value</dt><dd>${WW.inr2(wb.doc_value)}</dd>
        ${wb.notes ? `<dt>Notes</dt><dd>${esc(wb.notes)}</dd>` : ""}
      </dl><p class="muted small">Prototype way bill generated by Weavewise — verify against the official e-Way Bill portal before dispatch.</p></div>
      <div class="actions"><button class="btn primary" onclick="window.print()">🖨 Print</button>
      <button class="btn" onclick="WW.closeModal()">Close</button></div>`);
  }
  function openWaybill(sourceType, sourceId) {
    WW.modal(`<h3>Generate e-Way Bill</h3>
      <p class="muted small">The way-bill number and today's date are generated automatically. Validity: 1 day per 200 km (minimum 1 day).</p>
      <form id="wbForm"><div class="form-grid">
        <label>Vehicle number<input id="wbVehicle" required placeholder="TN37AB1234"></label>
        <label>Transporter name<input id="wbTransporter" placeholder="Optional"></label>
        <label>Distance (km)<input id="wbDistance" type="number" min="1" step="any" required placeholder="450"></label>
        <label>Notes (optional)<input id="wbNotes" placeholder="e.g. NH-48 route"></label>
      </div>
      <div class="actions"><button class="btn primary" type="submit">Generate way bill</button>
      <button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div>
      <p class="error" id="wbError"></p></form>`);
    $("#wbForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await WW.api("POST", "/waybills", {
          source_type: sourceType, source_id: sourceId,
          vehicle_no: $("#wbVehicle").value, transporter_name: $("#wbTransporter").value.trim(),
          distance_km: +$("#wbDistance").value, notes: $("#wbNotes").value.trim(),
        });
        showWaybill(r.waybill);
      } catch (err) { $("#wbError").textContent = err.message; }
    });
  }
  WW.openWaybill = openWaybill;
  WW.showWaybill = showWaybill;
  async function showWaybillsFor(sourceType, sourceId) {
    try {
      const r = await WW.api("GET", `/waybills?source_type=${sourceType}&source_id=${sourceId}`);
      if (r.waybills && r.waybills.length) showWaybill(r.waybills[0]);
      else openWaybill(sourceType, sourceId);
    } catch (e) { openWaybill(sourceType, sourceId); }
  }
  WW.showWaybillsFor = showWaybillsFor;

  function wsRow(inv, side) {
    const initials = (n) => (n || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    const other = side === "seller" ? inv.recipient_name : inv.seller_name;
    const statusBadge = WW.badge(inv.status === "paid" ? "Paid" : inv.status === "received" ? "Received" : "Issued",
      inv.status === "paid" ? "green" : inv.status === "received" ? "amber" : "grey");
    return `<div class="user-row">
      <span class="avatar" style="background:#000">${esc(initials(other))}</span>
      <div class="user-main"><b>${esc(inv.invoice_no)} · ${esc(other)}</b>
        <span class="user-email">${esc(inv.invoice_date)} · ${esc(inv.payment_mode || "")}${inv.buyer_paid_ref ? " · Ref " + esc(inv.buyer_paid_ref) : ""}</span>
        <small>${inv.items.map((i) => `${esc(i.code)} ×${i.qty} @ ${WW.inr2(i.unit_price)}${i.batch_no ? ` [${esc(i.batch_no)}]` : ""}`).join(" · ")}</small>
        <span class="user-badges">${statusBadge} ${WW.badge(WW.inr2(inv.total), "teal")}</span>
      </div>
      <div class="user-actions">
        ${side === "seller" && !inv.seller_paid_recorded_at ? `<button class="btn small primary" data-ws-pay="${inv.id}">Record payment received</button>` : ""}
        ${side === "buyer" && !inv.received_at ? `<button class="btn small primary" data-ws-receive="${inv.id}">Confirm receipt</button>` : ""}
        ${side === "buyer" && !inv.buyer_paid_at ? `<button class="btn small" data-ws-pay="${inv.id}">Record payment</button>` : ""}
        ${side === "seller" ? `<button class="btn small" data-ws-credit="${inv.id}">Credit Note</button>` : ""}
        <button class="btn small" data-ws-waybill="${inv.id}">E-Way Bill</button>
        <button class="btn small" data-ws-print="${inv.id}">Print</button>
        <button class="btn small" data-ws-notes="${inv.id}">Notes</button>
      </div></div>`;
  }

  /* ---------------- Wholesale Billing (Manufacturer -> Retailer) ---------------- */
  let wsCache = [];
  WW.Views.wholesale = async () => {
    if (!WW.isManufacturer()) return WW.guard("Wholesale Billing is for manufacturer accounts. Retailers see purchase bills inside POS Billing.");
    const [partiesR, invR, nextR, batchesR] = await Promise.all([
      WW.api("GET", "/parties").catch(() => ({ parties: [] })),
      WW.api("GET", "/wholesale-invoices").catch(() => ({ invoices: [] })),
      WW.api("GET", "/wholesale-invoices/next-number").catch(() => null),
      WW.api("GET", "/batches").catch(() => ({ batches: [] })),
    ]);
    wsCache = invR.invoices;
    const designs = await WW.loadDesigns();
    const retailers = partiesR.parties.filter((p) => p.type === "retailer");
    const mine = designs.designs.filter((d) => d.org_id === WW.user.org_id);
    window._wsMine = mine;
    window._wsBatches = (batchesR.batches || []).filter((b) => b.qc_status === "passed" && b.item_type === "finished");
    return `
    <div class="notice blue">🧾 <b>Manufacturer → Retailer billing.</b> Invoice numbers and dates are automatic. Each invoice is visible only to you and the billed retailer — your unit costs/margins are never stored on the shared invoice, and the retailer’s resale prices stay in their private POS vault. Only the fact that the product sold (items, quantities, status) passes between you.</div>
    <div class="card"><h3>Create wholesale invoice</h3>
      <p class="muted small">Invoice No <b>${nextR ? esc(nextR.invoice_no) : "auto"}</b> · Date <b>${nextR ? esc(nextR.invoice_date) : WW.today()} (automatic)</b> · GST ${esc(WW.settings.gst_rate || "5")}% (Business Settings)</p>
      <form id="wsForm">
        <div class="row2">
          <label>Billed retailer<select id="wsRecipient" required><option value="">Choose retailer…</option>
            ${retailers.map((p) => `<option value="${p.id}">${esc(p.name)}${p.city ? " · " + esc(p.city) : ""}</option>`).join("")}</select></label>
          <label>Payment mode (agreed)<select id="wsMode">${["Bank Transfer", "UPI", "Cash", "Card", "Cheque", "Credit"].map((m) => `<option ${m === "Bank Transfer" ? "selected" : ""}>${m}</option>`).join("")}</select></label>
        </div>
        <div id="wsLines"></div>
        <div class="actions"><button class="btn" type="button" id="wsAddLine">+ Add line</button>
        <label style="margin:0">Discount (${esc(WW.settings.currency_symbol || "₹")})<input id="wsDiscount" type="number" min="0" step="any" value="0" style="width:130px"></label></div>
        <label>Notes (shared with retailer)<textarea id="wsNotes" placeholder="Delivery terms, packing…"></textarea></label>
        <div class="actions"><button class="btn primary" type="submit">Issue invoice</button><span class="error" id="wsError"></span></div>
      </form>
    </div>
    <div class="card" style="margin-top:16px"><h3>Your wholesale invoices</h3>
      ${invR.invoices.length ? invR.invoices.map((inv) => wsRow(inv, "seller")).join("") : WW.empty("No wholesale invoices yet. Issue your first above.")}
    </div>
    <div class="card" style="margin-top:16px"><h3>Credit notes you issued</h3><div id="wsCreditList">${WW.empty("Loading…")}</div></div>`;
  };
  WW.binders.wholesale = async () => {
    const mine = window._wsMine || [];
    const batches = window._wsBatches || [];
    const designOpts = mine.map((d) => `<option value="${d.id}" data-price="${d.wholesale_price}">${esc(d.code)} — ${esc(d.name)}</option>`).join("");
    const addLine = () => {
      const box = $("#wsLines");
      if (!box) return;
      const row = document.createElement("div");
      row.className = "ws-line";
      row.innerHTML = `<label style="flex:1;min-width:180px;margin:0">Design<select class="ws-design">${designOpts}</select></label>
        <label style="margin:0">Qty<input class="ws-qty" type="number" min="0" step="any" value="10" style="width:80px"></label>
        <label style="margin:0">Unit price ${esc(WW.settings.currency_symbol || "₹")}<input class="ws-price" type="number" min="0" step="any" style="width:110px"></label>
        <label style="margin:0">Batch (QC passed)<select class="ws-batch"><option value="">— any —</option></select></label>
        <label style="margin:0">Your cost (private)<input class="ws-cost" type="number" min="0" step="any" placeholder="0" style="width:96px"></label>
        <button class="btn small danger" type="button">Remove</button>`;
      const sel = row.querySelector(".ws-design"), price = row.querySelector(".ws-price"), batchSel = row.querySelector(".ws-batch");
      const sync = () => {
        price.value = sel.selectedOptions[0] ? sel.selectedOptions[0].dataset.price : "";
        const did = +sel.value;
        batchSel.innerHTML = `<option value="">— any —</option>` +
          batches.filter((b) => b.item_id === did).map((b) => `<option>${esc(b.batch_no)} (${esc(b.qty)} pcs)</option>`).join("");
      };
      sel.addEventListener("change", sync);
      row.querySelector("button").addEventListener("click", () => row.remove());
      box.appendChild(row);
      sync();
    };
    addLine(); addLine();
    const addBtn = $("#wsAddLine");
    if (addBtn) addBtn.addEventListener("click", addLine);
    const form = $("#wsForm");
    if (form) form.addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#wsError").textContent = "";
      const items = $$("#wsLines .ws-line").map((r) => ({
        design_id: +r.querySelector(".ws-design").value,
        qty: +r.querySelector(".ws-qty").value || 0,
        unit_price: +r.querySelector(".ws-price").value || 0,
        batch_no: r.querySelector(".ws-batch").value || "",
        unit_cost: +r.querySelector(".ws-cost").value || 0,
      })).filter((i) => i.design_id && i.qty > 0);
      try {
        const r = await WW.api("POST", "/wholesale-invoices", {
          recipient_org_id: +$("#wsRecipient").value, payment_mode: $("#wsMode").value,
          discount: +$("#wsDiscount").value || 0, notes: $("#wsNotes").value.trim(), items,
        });
        WW.toast(`Invoice <b>${esc(r.invoice.invoice_no)}</b> issued to the retailer.`);
        WW.render("wholesale");
      } catch (err) { $("#wsError").textContent = err.message; }
    });
    document.addEventListener("click", async (e) => {
      const payB = e.target.closest("[data-ws-pay]");
      if (payB) { const inv = wsCache.find((x) => x.id === +payB.dataset.wsPay); if (inv) openPayModal(inv); return; }
      const printB = e.target.closest("[data-ws-print]");
      if (printB) {
        const inv2 = wsCache.find((x) => x.id === +printB.dataset.wsPrint);
        if (!inv2) return;
        WW.modal(invoiceDocHtml({
          logoPath: inv2.seller_logo_path, orgName: inv2.seller_name,
          gstin: inv2.seller_gstin || "", city: inv2.seller_city || "",
          title: "Tax Invoice", docNo: inv2.invoice_no, docDate: inv2.invoice_date,
          partyLabel: "Billed to", partyName: inv2.recipient_name,
          items: (inv2.items || []).map((i) => ({ desc: `${i.code} ${i.name}`, qty: i.qty, rate: i.unit_price, amount: Math.round(i.qty * i.unit_price * 100) / 100 })),
          subtotal: inv2.subtotal, discount: inv2.discount, tax: inv2.tax,
          taxLabel: `GST (${WW.settings.gst_rate || "5"}%)`, total: inv2.total,
          paymentLine: `Payment mode: ${inv2.payment_mode || ""}` +
            (inv2.buyer_paid_ref ? ` · Buyer ref ${inv2.buyer_paid_ref}` : "") +
            (inv2.seller_paid_ref ? ` · Receipt ref ${inv2.seller_paid_ref}` : "") +
            ` · Status: ${inv2.status}`,
          notes: inv2.notes, footer: "Generated by Weavewise Wholesale Billing.",
        }) + `<div class="actions"><button class="btn primary" onclick="WW.printInvoice()">🖨 Print invoice</button>
          <button class="btn" onclick="WW.closeModal()">Close</button></div>`);
        return;
      }
      const wbB = e.target.closest("[data-ws-waybill]");
      if (wbB) { openWaybill("wholesale_invoice", +wbB.dataset.wsWaybill); return; }
      const notesB = e.target.closest("[data-ws-notes]");
      if (notesB) {
        WW.modal(`<h3>Notes</h3>${notesHtml("wholesale_invoice", +notesB.dataset.wsNotes)}
          <div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
        WW.bindNotes($("#modalCard"));
        return;
      }
      const creditB = e.target.closest("[data-ws-credit]");
      if (creditB) {
        const inv = wsCache.find((x) => x.id === +creditB.dataset.wsCredit);
        if (!inv) return;
        WW.modal(`<h3>Credit Note — ${esc(inv.invoice_no)}</h3>
          <p class="muted small">Crediting ${esc(inv.recipient_name)} at the invoiced prices. Tick “goods returned” only if stock physically comes back.</p>
          <form id="wsCreditForm">
            <label>Reason<input id="wcReason" required placeholder="e.g. Damaged pieces / rate difference"></label>
            <label style="display:flex;gap:9px;align-items:center"><input type="checkbox" id="wcGoods" style="width:auto"> Goods returned to finished stock</label>
            ${inv.items.map((i) => `<div class="row2"><label>${esc(i.code)} — ${esc(i.name)} (invoiced ${i.qty} @ ${WW.inr2(i.unit_price)})
              <input type="number" min="0" step="any" value="0" data-wc-qty="${i.design_id}"></label></div>`).join("")}
            <div class="actions"><button class="btn primary" type="submit">Issue credit note</button>
            <button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div>
            <p class="error" id="wcError"></p></form>`);
        $("#wsCreditForm").addEventListener("submit", async (ev) => {
          ev.preventDefault();
          const items = $$("[data-wc-qty]").map((inp) => ({ design_id: +inp.dataset.wcQty, qty: +inp.value || 0 })).filter((i) => i.qty > 0);
          try {
            const r = await WW.api("POST", "/wholesale-credit-notes", {
              wholesale_invoice_id: inv.id, reason: $("#wcReason").value.trim(),
              goods_returned: $("#wcGoods").checked, items,
            });
            WW.closeModal();
            WW.toast(`Credit note <b>${esc(r.credit_note.credit_no)}</b> issued.`);
            WW.render("wholesale");
          } catch (err) { $("#wcError").textContent = err.message; }
        });
      }
    });
    try {
      const r = await WW.api("GET", "/wholesale-credit-notes");
      const box = $("#wsCreditList");
      if (box) box.innerHTML = r.credit_notes.length ? r.credit_notes.map((cn) => `
        <div class="user-row"><span class="avatar" style="background:#404040">${esc((cn.recipient_name || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase())}</span>
          <div class="user-main"><b>${esc(cn.credit_no)} · ${esc(cn.recipient_name)}</b>
          <span class="user-email">${esc(cn.credit_date)} · ${esc(cn.reason || "")}</span>
          <small>${cn.items.map((i) => `${esc(i.code)} ×${i.qty}`).join(" · ")}</small>
          <span class="user-badges">${WW.badge(cn.status === "accepted" ? "Accepted" : "Issued", cn.status === "accepted" ? "green" : "amber")} ${WW.badge(WW.inr2(cn.total), "teal")}</span></div></div>`).join("")
        : WW.empty("No credit notes issued yet.");
    } catch (e) {}
  };

  /* ---------------- Warehouse management ---------------- */
  let _whCache = [], _rawCache = [], _designCacheAll = [];
  WW.Views.warehouse = async () => {
    const [whR, matsR] = await Promise.all([
      WW.api("GET", "/warehouses").catch(() => ({ warehouses: [] })),
      WW.api("GET", "/raw-materials").catch(() => ({ materials: [] })),
    ]);
    _whCache = whR.warehouses;
    _rawCache = matsR.materials;
    const designs = await WW.loadDesigns();
    _designCacheAll = designs.designs;
    const canManage = WW.perm("inventory_write");
    const whOpts = _whCache.map((w) => `<option value="${w.id}">${esc(w.name)}${w.is_default ? " (default)" : ""}</option>`).join("");
    return `
    <div class="notice blue">🏭 <b>Basic warehouse management:</b> godowns/warehouses with rack &amp; bin locations, stock by location, inter-warehouse transfers, QC batches and a running item stock ledger. Receipts (raw purchases, production, wholesale sales returns) land in your default warehouse automatically when one exists.</div>
    <div class="grid two" style="align-items:start">
      <div class="card"><h3>Warehouses / godowns</h3>
        ${_whCache.length ? _whCache.map((w) => `<div class="user-row">
          <span class="avatar" style="background:#000">${esc((w.name || "?").split(/\s+/).slice(0, 2).map((x) => x[0]).join("").toUpperCase())}</span>
          <div class="user-main"><b>${esc(w.name)} ${w.is_default ? WW.badge("Default", "teal") : ""}</b>
          <span class="user-email">${esc(w.code || "")} ${esc(w.city || "")} · ${esc(w.wh_type || "godown")}</span>
          <small>Locations: ${(w.locations || []).map((l) => esc(l.name)).join(", ") || "—"} · Stock units: ${WW.num(w.stock_units || 0)}</small></div>
          <div class="user-actions"><button class="btn small" data-wh-notes="${w.id}">Notes</button></div>
        </div>`).join("") : WW.empty("No warehouses yet — add your first godown/warehouse.")}
        ${canManage ? `<form id="whCreateForm" style="margin-top:16px"><h3>Add warehouse</h3><div class="form-grid">
          <label>Name<input name="name" required placeholder="Main Godown"></label>
          <label>Code<input name="code" placeholder="WH-01"></label>
          <label>City<input name="city" placeholder="City"></label>
          <label>Type<select name="wh_type"><option>godown</option><option>factory</option><option>store</option><option>cold_storage</option></select></label>
        </div>
        <label>Address<input name="address" placeholder="Full address (used on way bills)"></label>
        <label style="display:flex;gap:9px;align-items:center"><input type="checkbox" name="is_default" style="width:auto"> Set as default receiving warehouse</label>
        <button class="btn primary" type="submit">Add warehouse</button> <span class="error" id="whError"></span></form>` : ""}
      </div>
      <div>
        <div class="card"><h3>Stock by warehouse</h3>
          <label>Warehouse<select id="whStockSel">${whOpts}</select></label>
          <div id="whStockBox">${WW.empty("Select a warehouse to see its stock.")}</div>
        </div>
        ${canManage ? `<div class="card" style="margin-top:16px"><h3>Rack / bin locations</h3>
          <form id="whLocForm"><div class="row2">
            <label>Warehouse<select id="whLocSel">${whOpts}</select></label>
            <label>Location name<input id="whLocName" required placeholder="Rack A-01"></label>
          </div><button class="btn primary" type="submit">Add location</button></form></div>` : ""}
      </div>
    </div>
    <div class="grid two" style="margin-top:16px;align-items:start">
      <div class="card"><h3>Transfer stock between warehouses</h3>
        ${canManage ? `<form id="whTransferForm">
          <div class="row2">
            <label>From warehouse<select id="trFrom">${whOpts}</select></label>
            <label>To warehouse<select id="trTo">${whOpts}</select></label>
          </div>
          <div class="row2">
            <label>Item type<select id="trType">
              ${WW.isManufacturer() ? `<option value="finished">Finished goods (own designs)</option><option value="raw">Raw material</option>` : ""}
              ${WW.isRetailer() ? `<option value="retail">Retail stock (catalogue designs)</option>` : ""}
              ${WW.isSteward() ? `<option value="finished">Finished goods</option>` : ""}
            </select></label>
            <label>Item<select id="trItem"></select></label>
          </div>
          <div class="row2">
            <label>From location<select id="trFromLoc"><option value="">— anywhere in warehouse —</option></select></label>
            <label>To location<select id="trToLoc"><option value="">— warehouse default —</option></select></label>
          </div>
          <label>Quantity<input id="trQty" type="number" min="0" step="any" required></label>
          <button class="btn primary" type="submit">Transfer stock</button> <span class="error" id="trError"></span>
        </form>` : `<p class="muted small">Transfers need the Inventory privilege.</p>`}
        <h3 style="margin-top:18px">Transfer history</h3><div id="transferList">${WW.empty("Loading…")}</div>
      </div>
      <div>
        <div class="card"><h3>QC batches</h3>
          <p class="muted small">Batches are auto-created on production orders (finished) and purchase receipts (raw). Finished stock can only be received after its batch passes QC.</p>
          <div id="batchList">${WW.empty("Loading batches…")}</div>
          ${canManage ? `<form id="batchCreateForm" style="margin-top:14px"><h3>Register a manual batch</h3><div class="form-grid">
            <label>Type<select id="mbType"><option value="finished">Finished design</option><option value="raw">Raw material</option></select></label>
            <label>Item<select id="mbItem"></select></label>
            <label>Qty<input id="mbQty" type="number" min="0" step="any" required></label>
          </div><button class="btn" type="submit">Create batch</button></form>` : ""}
        </div>
        <div class="card" style="margin-top:16px"><h3>Item stock ledger</h3>
          <form id="ledgerForm"><div class="form-grid">
            <label>Type<select id="lgType"><option value="finished">Finished goods</option><option value="raw">Raw material</option><option value="retail">Retail stock</option></select></label>
            <label>Item<select id="lgItem"></select></label>
          </div><button class="btn primary" type="submit">Load ledger</button></form>
          <div id="ledgerBox" style="margin-top:12px">${WW.empty("Choose an item and load its running-balance ledger.")}</div>
        </div>
      </div>
    </div>`;
  };
  WW.binders.warehouse = async () => {
    const fillItemSelect = (sel, type) => {
      if (!sel) return;
      const items = type === "raw" ? _rawCache
        : WW.isManufacturer() && type === "finished" ? _designCacheAll.filter((d) => d.org_id === WW.user.org_id)
        : _designCacheAll;
      sel.innerHTML = items.map((d) => `<option value="${d.id}">${esc(d.code || d.name)} — ${esc(d.name)}</option>`).join("");
    };
    const fillLocSelect = (sel, wid) => {
      if (!sel) return;
      const wh = _whCache.find((w) => w.id === +wid);
      sel.innerHTML = `<option value="">— anywhere —</option>` +
        ((wh && wh.locations) || []).map((l) => `<option value="${l.id}">${esc(l.name)}</option>`).join("");
    };
    const loadStock = async () => {
      const sel = $("#whStockSel");
      const box = $("#whStockBox");
      if (!sel || !box || !sel.value) return;
      try {
        const r = await WW.api("GET", "/warehouses/" + sel.value + "/stock");
        box.innerHTML = r.stock.length ? `<div style="overflow:auto"><table><tr><th>Type</th><th>Code</th><th>Item</th><th>Location</th><th class="num">Qty</th></tr>
          ${r.stock.map((s) => `<tr><td>${esc(s.item_type)}</td><td>${esc(s.item_code)}</td><td>${esc(s.item_name)}</td><td>${esc(s.location_name || "(default)")}</td><td class="num">${WW.num(s.qty)}</td></tr>`).join("")}</table></div>`
          : WW.empty("No tracked stock in this warehouse yet (receipts land in the default warehouse).");
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    };
    const loadBatches = async () => {
      const box = $("#batchList");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/batches");
        box.innerHTML = r.batches.length ? `<div style="overflow:auto"><table><tr><th>Batch</th><th>Item</th><th class="num">Qty</th><th>QC</th><th></th></tr>
          ${r.batches.slice(0, 25).map((b) => `<tr><td><b>${esc(b.batch_no)}</b><br><span class="muted small">${esc(b.item_type)}</span></td>
            <td>${esc(b.item_code)} ${esc(b.item_name)}<br><span class="muted small">${esc(b.source_ref || "")}</span></td>
            <td class="num">${WW.num(b.qty)}</td>
            <td>${WW.badge(b.qc_status, b.qc_status === "passed" ? "green" : b.qc_status === "failed" ? "red" : b.qc_status === "hold" ? "amber" : "grey")}</td>
            <td style="white-space:nowrap"><button class="btn small good" data-bqc="${b.id}|passed">Pass</button> <button class="btn small danger" data-bqc="${b.id}|failed">Fail</button> <button class="btn small" data-bqc="${b.id}|hold">Hold</button></td></tr>`).join("")}</table></div>`
          : WW.empty("No batches yet — they are created automatically on production orders and purchase receipts.");
        $$("[data-bqc]", box).forEach((btn) => btn.addEventListener("click", async () => {
          const [bid, st] = btn.dataset.bqc.split("|");
          try { await WW.api("POST", "/batches/" + bid + "/qc", { qc_status: st }); WW.toast("Batch QC marked " + st + "."); loadBatches(); }
          catch (err) { WW.toast(esc(err.message), true); }
        }));
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    };
    const loadTransfers = async () => {
      const box = $("#transferList");
      if (!box) return;
      try {
        const r = await WW.api("GET", "/stock-transfers");
        box.innerHTML = r.transfers.length ? r.transfers.map((tr) => `
          <div class="user-row"><span class="avatar" style="background:#404040">⇄</span>
            <div class="user-main"><b>${esc(tr.transfer_no)}</b>
            <span class="user-email">${esc(tr.from_name)} → ${esc(tr.to_name)} · ${esc(tr.transfer_date)}</span>
            <small>${(tr.items || []).map((i) => `${esc(i.item_type)} #${i.item_id} ×${i.qty}`).join(" · ")}</small></div>
            <div class="user-actions"><button class="btn small" data-tr-waybill="${tr.id}">E-Way Bill</button></div></div>`).join("")
          : WW.empty("No transfers yet.");
        $$("[data-tr-waybill]", box).forEach((b) => b.addEventListener("click", () => openWaybill("transfer", +b.dataset.trWaybill)));
      } catch (e) { box.innerHTML = WW.empty(esc(e.message)); }
    };
    const whForm = $("#whCreateForm");
    if (whForm) whForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const fd = Object.fromEntries(new FormData(whForm).entries());
      try {
        await WW.api("POST", "/warehouses", { ...fd, is_default: !!whForm.querySelector('[name="is_default"]').checked });
        WW.toast("Warehouse added.");
        WW.render("warehouse");
      } catch (err) { $("#whError").textContent = err.message; }
    });
    const locForm = $("#whLocForm");
    if (locForm) locForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        await WW.api("POST", "/warehouses/" + $("#whLocSel").value + "/locations", { name: $("#whLocName").value.trim() });
        WW.toast("Location added.");
        WW.render("warehouse");
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    const stockSel = $("#whStockSel");
    if (stockSel) stockSel.addEventListener("change", loadStock);
    const trType = $("#trType"), trItem = $("#trItem"), trFrom = $("#trFrom"), trTo = $("#trTo");
    const syncTransferLocs = () => { fillLocSelect($("#trFromLoc"), trFrom && trFrom.value); fillLocSelect($("#trToLoc"), trTo && trTo.value); };
    if (trType) { fillItemSelect(trItem, trType.value); trType.addEventListener("change", () => fillItemSelect(trItem, trType.value)); }
    if (trFrom) trFrom.addEventListener("change", syncTransferLocs);
    if (trTo) trTo.addEventListener("change", syncTransferLocs);
    syncTransferLocs();
    const trForm = $("#whTransferForm");
    if (trForm) trForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = $("#trError");
      if (errEl) errEl.textContent = "";
      try {
        const r = await WW.api("POST", "/stock-transfers", {
          from_warehouse_id: +$("#trFrom").value, to_warehouse_id: +$("#trTo").value,
          items: [{
            item_type: $("#trType").value, item_id: +$("#trItem").value, qty: +$("#trQty").value || 0,
            from_location_id: +$("#trFromLoc").value || null, to_location_id: +$("#trToLoc").value || null,
          }],
        });
        WW.toast(`Transferred (${esc(r.transfer_no)}).`);
        WW.render("warehouse");
      } catch (err) { if (errEl) errEl.textContent = err.message; }
    });
    const mbType = $("#mbType"), mbItem = $("#mbItem");
    if (mbType) { fillItemSelect(mbItem, mbType.value); mbType.addEventListener("change", () => fillItemSelect(mbItem, mbType.value)); }
    const mbForm = $("#batchCreateForm");
    if (mbForm) mbForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const r = await WW.api("POST", "/batches", { item_type: $("#mbType").value, item_id: +$("#mbItem").value, qty: +$("#mbQty").value || 0 });
        WW.toast(`Batch <b>${esc(r.batch_no)}</b> created (QC pending).`);
        loadBatches();
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    const lgType = $("#lgType"), lgItem = $("#lgItem");
    if (lgType) { fillItemSelect(lgItem, lgType.value); lgType.addEventListener("change", () => fillItemSelect(lgItem, lgType.value)); }
    const lgForm = $("#ledgerForm");
    if (lgForm) lgForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const box = $("#ledgerBox");
      try {
        const r = await WW.api("GET", `/inventory/ledger?item_type=${$("#lgType").value}&item_id=${$("#lgItem").value}`);
        box.innerHTML = r.movements.length ? `<div style="overflow:auto"><table><tr><th>Date</th><th>Reason</th><th>Ref</th><th class="num">Change</th><th class="num">Balance</th></tr>
          ${r.movements.map((m) => `<tr><td>${esc(m.date || "")}</td><td>${esc(m.reason)}</td><td>${esc(m.ref || "")}</td><td class="num">${m.qty_delta > 0 ? "+" : ""}${WW.num(m.qty_delta)}</td><td class="num"><b>${WW.num(m.balance)}</b></td></tr>`).join("")}</table></div>`
          : WW.empty("No movements for this item yet.");
      } catch (err) { box.innerHTML = WW.empty(esc(err.message)); }
    });
    loadStock(); loadBatches(); loadTransfers();
    $$("[data-wh-notes]").forEach((b) => b.addEventListener("click", () => {
      WW.modal(`<h3>Warehouse notes</h3>${notesHtml("warehouse", +b.dataset.whNotes)}
        <div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`);
      WW.bindNotes($("#modalCard"));
    }));
  };

  /* ---------------- Retailer Stock Purchase Planner ---------------- */
  WW.Views.stockplanner = async () => {
    if (!WW.isRetailer()) return WW.guard("Stock Purchase Planner is for retailer accounts. Manufacturers plan production in the Production Planner.");
    return `
    <div class="notice green">🛒 <b>Stock Purchase Planner</b> — converts your own POS sales velocity, stock on hand and supplier lead times into reorder suggestions per design.
    Accepting a suggestion records a reorder on the Demand Board (shared signal) and optionally messages the weaver — quantities only, never your prices or margins.</div>
    <div class="card"><h3>Plan purchases</h3>
      <form id="spForm"><div class="form-grid">
        <label>Target stock cover<select id="spCover"><option value="14">14 days</option><option value="30" selected>30 days</option><option value="45">45 days</option><option value="60">60 days</option></select></label>
        <label>Sales window<select id="spWindow"><option value="30" selected>Last 30 days</option><option value="60">Last 60 days</option><option value="90">Last 90 days</option></select></label>
      </div>
      <label style="display:flex;gap:9px;align-items:center"><input type="checkbox" id="spNotify" checked style="width:auto"> Notify the manufacturer by message when I accept (quantities only)</label>
      <div class="actions"><button class="btn primary" type="submit">Load suggestions</button></div></form>
      <div id="spResults" style="margin-top:14px">${WW.empty("Load suggestions to see per-design reorder quantities.")}</div>
    </div>`;
  };
  WW.binders.stockplanner = async () => {
    const form = $("#spForm");
    if (!form) return;
    let suggestions = [];
    const load = async () => {
      const box = $("#spResults");
      box.innerHTML = `<div class="empty">Analysing your sales velocity…</div>`;
      try {
        const r = await WW.api("GET", `/planner/retailer?cover_days=${$("#spCover").value}&window_days=${$("#spWindow").value}`);
        suggestions = r.suggestions;
        if (!suggestions.length) { box.innerHTML = WW.empty("No stocked/sold designs yet — build stock via POS receipts first."); return; }
        box.innerHTML = suggestions.map((s, i) => `
          <div class="user-row" id="spRow-${s.design_id}">
            <span class="kit-thumb">${WW.swatch(s.colors, 46)}</span>
            <div class="user-main"><b>${esc(s.code)} — ${esc(s.name)}</b>
              <span class="user-email">${esc(s.manufacturer)} · ${esc(s.weave)} · lead ${s.lead_time_days}d · MOQ ${s.moq}</span>
              <small>In stock ${s.stock_on_hand} · sold ${s.sales_window} in ${r.window_days}d (${s.velocity_per_day}/day) · cover ${s.days_cover == null ? "—" : s.days_cover + " days"} · reorder point ${s.reorder_point} · enquiries ${s.enquiries_window}</small>
              <span class="muted small">${esc(s.explanation)}</span>
              <span class="user-badges">${WW.badge(s.action, s.action === "ORDER NOW" ? "red" : s.action === "DEAD STOCK" ? "grey" : s.action === "PLAN ORDER" ? "amber" : "green")} ${WW.badge(s.confidence + " confidence", "blue")}</span>
            </div>
            <div class="user-actions" style="align-items:center">
              ${s.suggested_qty > 0 ? `<label style="margin:0">Qty<input id="spQty-${s.design_id}" type="number" min="0" step="any" value="${s.suggested_qty}" style="width:86px"></label>
              <button class="btn small primary" data-sp-accept="${i}">Accept</button>
              <button class="btn small danger" data-sp-reject="${i}">Reject</button>` : `<span class="muted small">No order needed</span>`}
            </div>
          </div>`).join("");
        $$("[data-sp-accept]", box).forEach((b) => b.addEventListener("click", async () => {
          const s = suggestions[+b.dataset.spAccept];
          const qty = +($("#spQty-" + s.design_id) || {}).value || 0;
          if (qty <= 0) { WW.toast("Enter a quantity above zero.", true); return; }
          try {
            await WW.api("POST", "/demand", {
              design_id: s.design_id, entry_type: "reorder", qty,
              entry_date: WW.today(), channel: "Store",
              note: `Stock Purchase Planner suggestion (cover ${r.cover_days}d, ${s.action})`,
            });
            const notify = $("#spNotify") && $("#spNotify").checked;
            if (notify) {
              await WW.api("POST", "/messages", {
                recipient_org_id: s.manufacturer_org_id,
                subject: `Purchase enquiry — ${s.code}`,
                body: `Hello, we would like to order ${qty} units of ${s.code} (${s.name}). Please confirm availability, price and lead time. — ${WW.user.org_name}`,
              }).catch(() => {});
            }
            WW.toast(`Reorder recorded for <b>${esc(s.code)}</b> (${qty} units)${notify ? " and the weaver was messaged" : ""}.`);
            const row = $("#spRow-" + s.design_id);
            if (row) { row.style.opacity = "0.65"; const act = row.querySelector(".user-actions"); if (act) act.innerHTML = WW.badge("✓ Accepted", "green"); }
          } catch (err) { WW.toast(esc(err.message), true); }
        }));
        $$("[data-sp-reject]", box).forEach((b) => b.addEventListener("click", () => {
          const s = suggestions[+b.dataset.spReject];
          const row = $("#spRow-" + s.design_id);
          if (row) { row.style.opacity = "0.55"; const act = row.querySelector(".user-actions"); if (act) act.innerHTML = WW.badge("Rejected", "grey"); }
        }));
      } catch (err) { box.innerHTML = WW.empty(esc(err.message)); }
    };
    form.addEventListener("submit", (e) => { e.preventDefault(); load(); });
    load();
  };

})();
