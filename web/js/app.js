/* Weavewise SPA core: auth, API client, router, helpers. Views register in window.Views. */
(function () {
  "use strict";
  window.WW = {
    user: null,
    token: localStorage.getItem("ww_token") || "",
    designsCache: [],
    Views: {},
  };
  const $ = (s, el) => (el || document).querySelector(s);
  const $$ = (s, el) => Array.from((el || document).querySelectorAll(s));
  WW.$ = $; WW.$$ = $$;
  WW.esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  WW.settings = { currency_symbol: "₹", currency: "INR", currency_decimals: "2", gst_rate: "5", invoice_prefix: "BILL", default_payment_mode: "UPI", invoice_format: "a4" };
  WW.money = (v, decimals = 0) => {
    const code = (WW.settings.currency || "INR").toUpperCase();
    const locales = { INR: "en-IN", USD: "en-US", EUR: "de-DE", GBP: "en-GB", AED: "en-AE",
      SAR: "en-SA", QAR: "en-QA", KWD: "en-KW", SGD: "en-SG", AUD: "en-AU", CAD: "en-CA",
      JPY: "ja-JP", CNY: "zh-CN", CHF: "de-CH", MYR: "en-MY", THB: "th-TH", KRW: "ko-KR" };
    try {
      return new Intl.NumberFormat(locales[code] || "en-US", {
        style: "currency", currency: code,
        minimumFractionDigits: decimals, maximumFractionDigits: decimals,
      }).format(Number(v) || 0);
    } catch (e) {
      return (WW.settings.currency_symbol || "") +
        Number(v || 0).toLocaleString("en-IN", { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    }
  };
  WW.inr = (v) => WW.money(v, 0);
  WW.inr2 = (v) => WW.money(v, 2);
  WW.num = (v) => Number(v || 0).toLocaleString("en-IN");
  WW.today = () => new Date().toISOString().slice(0, 10);
  WW.monthNow = () => new Date().toISOString().slice(0, 7);
  WW.perm = (k) => !!(WW.user && WW.user.permissions && WW.user.permissions[k]);
  WW.isManufacturer = () => WW.user && WW.user.org_type === "manufacturer";
  WW.isRetailer = () => WW.user && WW.user.org_type === "retailer";
  WW.isSteward = () => WW.user && WW.user.role === "steward";
  WW.badge = (text, cls) => `<span class="badge ${cls || "grey"}">${WW.esc(text)}</span>`;

  /* Soft Web-Audio chimes — login welcome + notification alerts (mutable in Settings) */
  let audioCtx = null;
  const _tone = (ctx, freq, delay, dur, peak) => {
    const osc = ctx.createOscillator();
    const gain = ctx.createGain();
    const start = ctx.currentTime + delay;
    osc.type = "sine";
    osc.frequency.value = freq;
    gain.gain.setValueAtTime(0.0001, start);
    gain.gain.exponentialRampToValueAtTime(peak, start + 0.02);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + dur);
    osc.connect(gain).connect(ctx.destination);
    osc.start(start);
    osc.stop(start + dur + 0.05);
  };
  WW.chime = (kind) => {
    try {
      if (localStorage.getItem("ww_sound") === "off") return false;
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return false;
      audioCtx = audioCtx || new AC();
      if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
      if (kind === "login") {
        _tone(audioCtx, 659.25, 0.0, 0.38, 0.12);   // E5
        _tone(audioCtx, 880.0, 0.12, 0.42, 0.12);   // A5
        _tone(audioCtx, 1318.5, 0.24, 0.5, 0.08);   // E6
      } else if (kind === "error") {
        _tone(audioCtx, 392.0, 0.0, 0.22, 0.09);    // G4
        _tone(audioCtx, 311.1, 0.13, 0.3, 0.09);    // Eb4
      } else {
        _tone(audioCtx, 880.0, 0.0, 0.2, 0.07);     // A5
        _tone(audioCtx, 1174.7, 0.09, 0.26, 0.05);  // D6
      }
      return true;
    } catch (e) { return false; }
  };

  WW.toast = (msg, isErr) => {
    if (WW._muteNextChime) { WW._muteNextChime = false; }
    else { WW.chime(isErr ? "error" : "notify"); }
    const t = document.createElement("div");
    t.className = "toast" + (isErr ? " err" : "");
    t.innerHTML = msg;
    $("#toasts").appendChild(t);
    setTimeout(() => { t.classList.add("toast-out"); setTimeout(() => t.remove(), 260); }, 5200);
  };

  WW.api = async (method, path, body) => {
    const opts = { method, headers: { "Content-Type": "application/json" }, credentials: "same-origin" };
    if (WW.token) opts.headers["X-Session-Token"] = WW.token;
    if (body !== undefined) opts.body = JSON.stringify(body);
    const res = await fetch("/api" + path, opts);
    const text = await res.text();
    let data = {};
    try { data = JSON.parse(text); } catch (e) { data = { error: text }; }
    if (res.status === 401 && WW.user) { WW.logout(false); throw new Error("Session expired. Please log in again."); }
    if (!res.ok) throw new Error(data.error || ("Request failed (" + res.status + ")"));
    return data;
  };

  WW.downloadCsv = (type) => {
    const url = "/api/reports/" + type + "?format=csv";
    const a = document.createElement("a");
    a.href = url; a.download = "weavewise-" + type + ".csv";
    // cookie auth works same-origin; token header cannot be used on <a download>, cookie covers browser use
    document.body.appendChild(a); a.click(); a.remove();
  };

  WW.modal = (html) => { $("#modalCard").innerHTML = html; $("#modalWrap").classList.remove("hidden"); };
  WW.closeModal = () => { if (typeof _helpTimer !== "undefined" && _helpTimer) { clearInterval(_helpTimer); _helpTimer = null; } $("#modalWrap").classList.add("hidden"); $("#modalCard").innerHTML = ""; $("#modalCard").classList.remove("report-tile"); $("#modalCard").classList.remove("chart-tile"); $("#modalCard").classList.remove("help-tile"); };
  $("#modalWrap").addEventListener("click", (e) => { if (e.target.id === "modalWrap") WW.closeModal(); });

  /* woven pattern swatch generated from colour names (no images needed) */
  const colourHex = (name) => {
    const n = String(name || "").toLowerCase();
    const map = { maroon: "#7f1d2d", ivory: "#f1e6cf", cream: "#f5ecd7", indigo: "#1e3a8a", navy: "#1e3a8a",
      white: "#f8f6f0", mustard: "#d97706", gold: "#c98a2b", sage: "#7d8c6f", teal: "#0f766e",
      sand: "#d6c49a", rose: "#b76e79", red: "#991b1b", blue: "#2563eb", green: "#15803d", pink: "#db2777" };
    for (const k in map) if (n.includes(k)) return map[k];
    let h = 0; for (const ch of n) h = (h * 31 + ch.charCodeAt(0)) % 360;
    return `hsl(${h},45%,42%)`;
  };
  WW.colourHex = colourHex;
  WW.swatch = (colors, h) => {
    const cols = (colors && colors.length ? colors : ["Teal", "Ivory"]).slice(0, 3);
    const c1 = colourHex(cols[0]), c2 = colourHex(cols[1] || cols[0]);
    return `<div class="swatch" style="height:${h || 120}px;background:
      repeating-linear-gradient(45deg, ${c1} 0 14px, ${c2} 14px 22px, ${c1} 22px 30px),
      linear-gradient(${c1},${c2})"></div>`;
  };

  WW.barChart = (series) => {
    if (!series || !series.length) return `<div class="empty">No monthly demand in this window yet.</div>`;
    const max = Math.max(...series.map((s) => s.confirmed + s.indicative), 1);
    const bars = series.map((s) => {
      const ch = Math.round((s.confirmed / max) * 100), ih = Math.round((s.indicative / max) * 100);
      return `<div class="bar-group">
        <div class="bar-val">${WW.num(s.confirmed + s.indicative)}</div>
        <div class="bar-stack" style="height:${Math.max(ch + ih, 4)}%">
          <div class="seg-confirmed" style="height:${ch}%"></div>
          <div class="seg-indicative" style="height:${ih}%"></div>
        </div>
        <div class="bar-lab">${WW.esc(s.month)}</div></div>`;
    }).join("");
    return `<div class="bars">${bars}</div>
      <div class="legend"><span><i style="background:#1529BC"></i>Confirmed demand (sales + pre-orders)</span>
      <span><i style="background:#FF8F6F"></i>Indicative demand (enquiries)</span></div>`;
  };

  /* donut: UI-Kit style segmented ring. Accepts segments array or (confirmed, indicative) legacy args. */
  WW.donutChart = (a, b) => {
    const segments = Array.isArray(a) ? a : [
      { label: "Confirmed", value: a || 0, color: "#1529BC" },
      { label: "Indicative", value: b || 0, color: "#FF8F6F" },
    ];
    const total = segments.reduce((sum, s) => sum + (s.value || 0), 0);
    const C = 2 * Math.PI * 54;
    const GAP = 3;
    let offset = 0;
    const circles = segments.filter((s) => (s.value || 0) > 0).map((s) => {
      const len = total > 0 ? (s.value / total) * C : 0;
      const dash = Math.max(len - GAP, 0);
      const el = `<circle cx="70" cy="70" r="54" fill="none" stroke="${s.color}" stroke-width="20"
        stroke-dasharray="${dash.toFixed(1)} ${(C - dash).toFixed(1)}" stroke-dashoffset="${(-offset).toFixed(1)}"
        transform="rotate(-90 70 70)" stroke-linecap="round"><title>${WW.esc(s.label)}: ${WW.num(s.value)}</title></circle>`;
      offset += len;
      return el;
    }).join("");
    const legend = segments.map((s) => {
      const pct = total > 0 ? Math.round((s.value / total) * 100) : 0;
      return `<div style="margin-top:5px"><span class="dot" style="background:${s.color}"></span><b>${WW.num(s.value)}</b> ${WW.esc(s.label)} <span class="muted small">(${pct}%)</span></div>`;
    }).join("");
    const note = segments.length === 3
      ? "Sales + pre-orders = confirmed demand.<br>Enquiries are indicative only."
      : "Confirmed = sales + pre-orders.<br>Indicative = enquiries (not orders).";
    return `<div class="donut-wrap">
      <svg width="150" height="150" viewBox="0 0 140 140" role="img" aria-label="Demand mix donut chart">
        <circle cx="70" cy="70" r="54" fill="none" stroke="#ECEEF6" stroke-width="20"/>
        ${circles}
        <text x="70" y="68" text-anchor="middle" font-size="20" font-weight="800" fill="var(--ink)" font-family="Poppins,sans-serif">${WW.num(total)}</text>
        <text x="70" y="88" text-anchor="middle" font-size="11" fill="var(--muted)">total units</text>
      </svg>
      <div>${legend}
        <div class="muted small" style="margin-top:8px">${note}</div>
      </div></div>`;
  };

  /* trend line: monthly confirmed vs indicative for one design */
  WW.lineChart = (series) => {
    if (!series || series.length < 1) return `<div class="empty">No trend data yet.</div>`;
    const W = 560, H = 190, pad = 34;
    const max = Math.max(...series.map((s) => Math.max(s.confirmed, s.indicative)), 1);
    const X = (i) => pad + (series.length === 1 ? (W - pad * 2) / 2 : (i * (W - pad * 2)) / (series.length - 1));
    const Y = (v) => H - 26 - (v / max) * (H - 52);
    const line = (key) => series.map((s, i) => `${i === 0 ? "M" : "L"}${X(i).toFixed(1)},${Y(s[key]).toFixed(1)}`).join(" ");
    const dots = (key, color) => series.map((s, i) =>
      `<circle cx="${X(i)}" cy="${Y(s[key])}" r="4" fill="${color}"><title>${WW.esc(s.month)}: ${WW.num(s[key])}</title></circle>`).join("");
    const labels = series.map((s, i) =>
      `<text x="${X(i)}" y="${H - 6}" text-anchor="middle" font-size="11" fill="var(--muted)">${WW.esc(s.month)}</text>`).join("");
    return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto" role="img" aria-label="Demand trend chart">
      <path d="${line("confirmed")}" fill="none" stroke="#1529BC" stroke-width="3" pathLength="100" stroke-linecap="round" stroke-linejoin="round"/>
      <path d="${line("indicative")}" fill="none" stroke="#FF8F6F" stroke-width="3" pathLength="100" stroke-linecap="round" stroke-linejoin="round"/>
      ${dots("confirmed", "#1529BC")}${dots("indicative", "#FF8F6F")}${labels}
      <text x="${W - pad}" y="16" text-anchor="end" font-size="11" font-weight="700" fill="#1529BC">— Confirmed</text>
      <text x="${W - pad}" y="32" text-anchor="end" font-size="11" font-weight="700" fill="#E66A4A">— Indicative</text>
      <text x="6" y="16" font-size="11" fill="var(--muted)">max ${WW.num(max)}</text>
    </svg>`;
  };

  /* horizontal ranking bars */
  WW.hBars = (rows, labelOf, valueOf) => {
    if (!rows || !rows.length) return `<div class="empty">No data to rank yet.</div>`;
    const max = Math.max(...rows.map(valueOf), 1);
    return rows.map((r) => `<div class="hbar-row">
      <span title="${WW.esc(labelOf(r))}">${WW.esc(labelOf(r))}</span>
      <span class="hbar-track"><span class="hbar-fill" style="--w:${Math.max((valueOf(r) / max) * 100, 2)}%;width:${Math.max((valueOf(r) / max) * 100, 2)}%"></span></span>
      <b style="text-align:right">${WW.num(valueOf(r))}</b></div>`).join("");
  };

  WW.statusBadge = (s) => {
    const map = { active: ["Active", "green"], available: ["Available", "green"], validated: ["Validated", "green"],
      submitted: ["Submitted", "amber"], proposed: ["Proposed", "blue"], accepted: ["Accepted", "green"],
      edited: ["Edited by weaver", "blue"], rejected: ["Rejected", "red"], planned: ["Planned", "blue"],
      in_progress: ["In production", "amber"], completed: ["Completed", "green"], cancelled: ["Cancelled", "grey"],
      draft: ["Draft", "grey"], received: ["Received", "green"], partial: ["Partially received", "amber"],
      paid: ["Paid", "green"], voided: ["Voided", "red"], open: ["Open", "amber"], resolved: ["Resolved", "green"],
      closed: ["Closed", "grey"], processed: ["Processed", "green"] };
    const m = map[s] || [s, "grey"];
    return WW.badge(m[0], m[1]);
  };

  /* ---------------- navigation ---------------- */
  /* Feather-style inline SVG icons (stroke = currentColor) */
  const SVG = (inner) =>
    `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${inner}</svg>`;
  const ICO = {
    grid: SVG(`<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/>`),
    layers: SVG(`<polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/>`),
    bag: SVG(`<path d="M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4z"/><line x1="3" y1="6" x2="21" y2="6"/><path d="M16 10a4 4 0 0 1-8 0"/>`),
    chart: SVG(`<line x1="18" y1="20" x2="18" y2="10"/><line x1="12" y1="20" x2="12" y2="4"/><line x1="6" y1="20" x2="6" y2="14"/>`),
    factory: SVG(`<path d="M2 21h20"/><path d="M4 21V11l5 3v-3l5 3V8h6v13"/><line x1="7" y1="17" x2="7.01" y2="17"/><line x1="11" y1="17" x2="11.01" y2="17"/>`),
    users: SVG(`<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>`),
    package: SVG(`<path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>`),
    archive: SVG(`<polyline points="21 8 21 21 3 21 3 8"/><rect x="1" y="3" width="22" height="5" rx="1"/><line x1="10" y1="12" x2="14" y2="12"/>`),
    cart: SVG(`<circle cx="9" cy="21" r="1"/><circle cx="20" cy="21" r="1"/><path d="M1 1h4l2.68 13.39a2 2 0 0 0 2 1.61h9.72a2 2 0 0 0 2-1.61L23 6H6"/>`),
    book: SVG(`<path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"/><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"/>`),
    dollar: SVG(`<line x1="12" y1="1" x2="12" y2="23"/><path d="M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/>`),
    trend: SVG(`<polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/>`),
    key: SVG(`<path d="M21 2l-2 2m-7.61 7.61a5.5 5.5 0 1 1-7.778 7.778 5.5 5.5 0 0 1 7.777-7.777zm0 0L15.5 7.5m0 0 3 3L22 7l-3-3m-3.5 3.5L19 4"/>`),
    shield: SVG(`<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>`),
    list: SVG(`<line x1="8" y1="6" x2="21" y2="6"/><line x1="8" y1="12" x2="21" y2="12"/><line x1="8" y1="18" x2="21" y2="18"/><line x1="3" y1="6" x2="3.01" y2="6"/><line x1="3" y1="12" x2="3.01" y2="12"/><line x1="3" y1="18" x2="3.01" y2="18"/>`),
    plus: SVG(`<line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/>`),
    clipboard: SVG(`<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/>`),
    sliders: SVG(`<line x1="4" y1="21" x2="4" y2="14"/><line x1="4" y1="10" x2="4" y2="3"/><line x1="12" y1="21" x2="12" y2="12"/><line x1="12" y1="8" x2="12" y2="3"/><line x1="20" y1="21" x2="20" y2="16"/><line x1="20" y1="12" x2="20" y2="3"/><line x1="1" y1="14" x2="7" y2="14"/><line x1="9" y1="8" x2="15" y2="8"/><line x1="17" y1="16" x2="23" y2="16"/>`),
    chat: SVG(`<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>`),
    receipt: SVG(`<path d="M4 2h16v20l-3-2-2 2-3-2-3 2-2-2-3 2z"/><line x1="8" y1="7" x2="16" y2="7"/><line x1="8" y1="11" x2="16" y2="11"/><line x1="8" y1="15" x2="12" y2="15"/>`),
    warehouse: SVG(`<path d="M3 21V9l9-6 9 6v12"/><path d="M8 21v-6h8v6"/><path d="M8 17.5h8"/>`),
    sparkles: SVG(`<path d="M12 3l1.9 5.8L20 10.2l-6.1 1.2L12 17l-1.9-5.6L4 10.2l6.1-1.4z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>`),
    receipt: SVG(`<path d="M4 2h16v20l-3-2-2 2-3-2-3 2-2-2-3 2z"/><line x1="8" y1="7" x2="16" y2="7"/><line x1="8" y1="11" x2="16" y2="11"/><line x1="8" y1="15" x2="12" y2="15"/>`),
    warehouse: SVG(`<path d="M3 21V9l9-6 9 6v12"/><path d="M8 21v-6h8v6"/><path d="M8 17.5h8"/>`),
    sparkles: SVG(`<path d="M12 3l1.9 5.8L20 10.2l-6.1 1.2L12 17l-1.9-5.6L4 10.2l6.1-1.4z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/>`),
    receipt: SVG(`<path d="M4 2h16v20l-3-2-2 2-3-2-3 2-2-2-3 2z"/><line x1="8" y1="7" x2="16" y2="7"/><line x1="8" y1="11" x2="16" y2="11"/><line x1="8" y1="15" x2="12" y2="15"/>`),
    warehouse: SVG(`<path d="M3 21V9l9-6 9 6v12"/><path d="M8 21v-6h8v6"/><path d="M8 17.5h8"/>`),
    leaf: SVG(`<path d="M11 20A7 7 0 0 1 4 13c0-4 3-8 8-9 3-.6 6-1 8-1 0 2-.4 5-1 8-1 5-5 8-8 9z"/><path d="M4 21c4-6 8-9 12-11"/>`),
    clock: SVG(`<circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/>`),
    printer: SVG(`<polyline points="6 9 6 2 18 2 18 9"/><path d="M6 18H4a2 2 0 0 1-2-2v-5a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v5a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="8"/>`),
  };
  const NAV = [
    { head: "Intelligence commons" },
    { route: "dashboard", label: "Home", ico: ICO.grid },
    { route: "parties", label: "Parties", ico: ICO.users },
    { route: "catalogue", label: "Items · Design Catalogue", ico: ICO.layers, when: "any" },
    { route: "demand", label: "Retailer Demand Board", ico: ICO.bag },
    { route: "intelligence", label: "Shared Demand Intelligence", ico: ICO.chart },
    { route: "planner", label: "Production Planner", ico: ICO.factory, when: "mfr" },
    { route: "smartdesigner", label: "AI Smart Designer", ico: ICO.sparkles, when: "mfr" },
    { route: "carboncalc", label: "Smart Carbon Calculator", ico: ICO.leaf, when: "mfr" },
    { route: "governance", label: "Community & Governance", ico: ICO.shield },
    { route: "messages", label: "Messages", ico: ICO.chat },
    { head: "ERP operations" },
    { route: "pricing", label: "Item Pricing", ico: ICO.receipt },
    { route: "invoices", label: "Invoice List", ico: ICO.clipboard },
    { route: "transactions", label: "Transactions · Day Book", ico: ICO.list },
    { route: "orders", label: "Orders & Documents", ico: ICO.clipboard },
    { route: "wholesale", label: "Wholesale Billing", ico: ICO.receipt, when: "mfr" },
    { route: "raw", label: "Raw Materials & Purchases", ico: ICO.package, when: "mfr" },
    { route: "inventory", label: "Inventory & Dead Stock", ico: ICO.archive },
    { route: "warehouse", label: "Warehouses & Transfers", ico: ICO.warehouse },
    { route: "pos", label: "POS Billing", ico: ICO.cart, when: "retailer" },
    { route: "stockplanner", label: "Stock Purchase Planner", ico: ICO.chart, when: "retailer" },
    { route: "finance", label: "Accounting", ico: ICO.book, when: "finance" },
    { route: "payroll", label: "Payroll", ico: ICO.dollar, when: "payroll" },
    { route: "reports", label: "MIS Reports", ico: ICO.trend },
    { head: "Administration" },
    { route: "privacy", label: "Privacy Policy", ico: ICO.shield },
    { route: "settings", label: "Business Settings", ico: ICO.sliders },
    { route: "users", label: "Users & Accounts", ico: ICO.key },
    { head: "Print" },
    { route: "print-settings", label: "Print Settings & Templates", ico: ICO.printer },
    { head: "About" },
    { route: "version-history", label: "Version History", ico: ICO.clock },
  ];
  function navVisible(item) {
    if (item.head) return true;
    if (item.when === "mfr") return WW.isManufacturer();
    if (item.when === "retailer") return WW.isRetailer();
    if (item.when === "finance") return WW.perm("finance_view");
    if (item.when === "payroll") return WW.perm("payroll_view");
    return true;
  }
  /* collapsible sidebar groups (persisted) */
  let navOpenState = {};
  try { navOpenState = JSON.parse(localStorage.getItem("ww_nav_groups") || "{}"); } catch (e) { navOpenState = {}; }
  function saveNavGroups() { try { localStorage.setItem("ww_nav_groups", JSON.stringify(navOpenState)); } catch (e) {} }
  function groupForRoute(route) {
    let head = "Weavewise";
    for (const item of NAV) {
      if (item.head) head = item.head;
      else if (item.route === route) return head;
    }
    return head;
  }
  function labelForRoute(route) {
    const item = NAV.find((x) => x.route === route);
    return item ? item.label.replace(/^\d+ · /, "") : route;
  }

  /* unread message badge (+ chime when the count grows while polling) */
  let lastUnread = null;
  async function refreshMsgBadge(chimeOnIncrease) {
    if (!WW.user || WW.isSteward()) return;
    try {
      const r = await WW.api("GET", "/messages?folder=inbox");
      const c = r.unread_count || 0;
      if (lastUnread !== null && c > lastUnread && chimeOnIncrease) WW.chime("notify");
      lastUnread = c;
      const el = $("#msgCount");
      if (el) { el.textContent = c; el.style.display = c ? "" : "none"; }
      const cb = $("#chatLauncherBadge");
      if (cb) { cb.textContent = c; cb.style.display = c ? "" : "none"; }
      const ch = $("#chatUnread");
      if (ch) { ch.textContent = c; ch.style.display = c ? "" : "none"; }
    } catch (e) { /* badge is best-effort */ }
  }
  WW.refreshMsgBadge = refreshMsgBadge;

  function renderNav(active) {
    const nav = $("#nav");
    if (!nav) return;
    const groups = [];
    let cur = null;
    for (const item of NAV) {
      if (item.head) { cur = { head: item.head, items: [] }; groups.push(cur); continue; }
      if (!navVisible(item) || !cur) continue;
      cur.items.push(item);
    }
    nav.innerHTML = groups.filter((g) => g.items.length).map((g) => {
      const open = navOpenState[g.head] !== false;
      const links = g.items.map((item) => `<a href="#${item.route}" title="${WW.esc(item.label)} (Alt+${g.items.indexOf(item) + 1} in group)"
        class="${active === item.route ? "active" : ""}">
        <span class="ico">${item.ico}</span><span class="nav-label">${WW.esc(item.label)}</span>
        ${item.route === "governance" && WW.isSteward() ? `<span class="count" id="govCount"></span>` : ""}
        ${item.route === "messages" && !WW.isSteward() ? `<span class="count" id="msgCount" style="display:none"></span>` : ""}
        ${active === item.route ? `<span class="nav-dot" aria-hidden="true"></span>` : ""}</a>`).join("");
      return `<button type="button" class="nav-head-btn" data-head="${WW.esc(g.head)}" aria-expanded="${open}">
          <span>${WW.esc(g.head)}</span><span class="chev">▾</span></button>
        <div class="nav-group ${open ? "" : "collapsed"}"><div class="nav-group-inner">${links}</div></div>`;
    }).join("");
    $$(".nav-head-btn", nav).forEach((btn) => btn.addEventListener("click", () => {
      const head = btn.dataset.head;
      const currentlyOpen = navOpenState[head] !== false;
      navOpenState[head] = !currentlyOpen;
      saveNavGroups();
      const grp = btn.nextElementSibling;
      if (grp) grp.classList.toggle("collapsed", currentlyOpen);
      btn.setAttribute("aria-expanded", String(!currentlyOpen));
    }));
    renderMobileNav(active);
  }

  function setDrawer(open) {
    document.body.classList.toggle("nav-open", !!open);
    const bd = $("#sideBackdrop");
    if (bd) bd.classList.toggle("hidden", !open);
  }

  /* mobile bottom navigation (5 thumb-friendly destinations) */
  const ICO_MENU = SVG(`<line x1="3" y1="6" x2="21" y2="6"/><line x1="3" y1="12" x2="21" y2="12"/><line x1="3" y1="18" x2="21" y2="18"/>`);
  function renderMobileNav(active) {
    const mn = $("#mobileNav");
    if (!mn || !WW.user) return;
    mn.classList.remove("hidden");
    const contextual = WW.isRetailer()
      ? { route: "demand", label: "Demand", ico: ICO.bag }
      : WW.isManufacturer()
        ? { route: "planner", label: "Plan", ico: ICO.factory }
        : { route: "governance", label: "Govern", ico: ICO.users };
    const items = [
      { route: "dashboard", label: "Home", ico: ICO.grid },
      { route: "catalogue", label: "Catalogue", ico: ICO.layers },
      { route: "intelligence", label: "Intel", ico: ICO.chart },
      contextual,
    ];
    mn.innerHTML = items.map((i) => `<a href="#${i.route}" class="mn-item ${active === i.route ? "active" : ""}">
        <span class="ico">${i.ico}</span><span>${i.label}</span></a>`).join("") +
      `<button type="button" class="mn-item" id="mobileMenuBtn"><span class="ico">${ICO_MENU}</span><span>Menu</span></button>`;
    const mb = $("#mobileMenuBtn");
    if (mb) mb.addEventListener("click", () => setDrawer(true));
  }

  /* ---------------- command palette (Ctrl+K) ---------------- */
  let palFiltered = [];
  let palIndex = 0;
  function paletteCatalogue() {
    const items = [];
    let head = "";
    for (const item of NAV) {
      if (item.head) { head = item.head; continue; }
      if (!navVisible(item)) continue;
      items.push({
        label: item.label, group: head, route: item.route, ico: item.ico,
        kw: `${item.label} ${item.route} ${head}`.toLowerCase(),
      });
    }
    const acts = [
      { label: "Toggle dark / light mode", group: "Quick actions", ico: "☀️", kw: "theme dark light mode",
        action: () => applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark") },
    ];
    if (WW.isManufacturer()) {
      acts.push(
        { label: "Run a production suggestion", group: "Quick actions", route: "planner", ico: ICO.factory, kw: "planner produce suggestion quantity stop dead stock" },
        { label: "Create a purchase order", group: "Quick actions", route: "raw", ico: ICO.package, kw: "purchase order yarn buy supplier" },
        { label: "Register a new design", group: "Quick actions", route: "catalogue", ico: ICO.layers, kw: "new design register catalogue add" },
        { label: "Check dead-stock watch", group: "Quick actions", route: "inventory", ico: ICO.archive, kw: "dead stock unsold stop producing" },
      );
    }
    if (WW.isRetailer()) {
      acts.push(
        { label: "Create a POS bill", group: "Quick actions", route: "pos", ico: ICO.cart, kw: "pos bill billing checkout sell" },
        { label: "Submit a demand update", group: "Quick actions", route: "demand", ico: ICO.bag, kw: "demand sales enquiries stock submit" },
        { label: "Check unsold stock", group: "Quick actions", route: "inventory", ico: ICO.archive, kw: "dead stock unsold reorder" },
      );
    }
    return items.concat(acts);
  }
  function renderPaletteList() {
    const list = $("#paletteList");
    if (!list) return;
    if (!palFiltered.length) {
      list.innerHTML = `<div class="empty" style="padding:22px">No matches — try “demand”, “pos”, “dead stock”…</div>`;
      return;
    }
    list.innerHTML = palFiltered.map((it, i) =>
      `<button type="button" class="pal-item ${i === palIndex ? "sel" : ""}" data-pal="${i}">
        <span class="ico">${it.ico}</span>
        <span class="pal-text"><b>${WW.esc(it.label)}</b><small>${WW.esc(it.group)}</small></span>
        ${i === palIndex ? `<span class="pal-enter">↵</span>` : ""}
      </button>`).join("");
    $$("[data-pal]", list).forEach((b) => {
      b.addEventListener("click", () => activatePalette(+b.dataset.pal));
      b.addEventListener("mouseenter", () => { palIndex = +b.dataset.pal; renderPaletteList(); });
    });
    const sel = $(".pal-item.sel", list);
    if (sel) sel.scrollIntoView({ block: "nearest" });
  }
  function filterPalette(q) {
    const all = paletteCatalogue();
    const needle = (q || "").trim().toLowerCase();
    palFiltered = !needle ? all : all.filter((it) => it.kw.includes(needle));
    palIndex = 0;
    renderPaletteList();
  }
  function activatePalette(idx) {
    const it = palFiltered[idx != null ? idx : palIndex];
    if (!it) return;
    closePalette();
    if (it.action) { it.action(); return; }
    if (it.route) {
      if ((location.hash || "").slice(1) === it.route) render(it.route);
      else location.hash = it.route;
    }
  }
  function openPalette() {
    const wrap = $("#paletteWrap");
    if (!wrap || !WW.user) return;
    wrap.classList.remove("hidden");
    const input = $("#paletteInput");
    input.value = "";
    filterPalette("");
    setTimeout(() => input.focus(), 30);
  }
  function closePalette() {
    const wrap = $("#paletteWrap");
    if (wrap) wrap.classList.add("hidden");
  }
  WW.openPalette = openPalette;
  WW.closePalette = closePalette;

  /* ---------------- Business-style “+ New Transaction” FAB ---------------- */
  function fabActions() {
    const acts = [
      { label: "Messages", route: "messages", ico: ICO.chat },
      { label: "View Parties", route: "parties", ico: ICO.users },
      { label: "View Day Book", route: "transactions", ico: ICO.list },
    ];
    if (WW.isRetailer()) {
      acts.unshift(
        { label: "New Sale Bill (POS)", route: "pos", ico: ICO.cart },
        { label: "Demand Update", route: "demand", ico: ICO.bag },
        { label: "Stock Purchase Planner", route: "stockplanner", ico: ICO.chart },
      );
    } else if (WW.isManufacturer()) {
      acts.unshift(
        { label: "New Purchase Order", route: "raw", ico: ICO.package },
        { label: "Production Suggestion", route: "planner", ico: ICO.factory },
        { label: "Wholesale Invoice", route: "wholesale", ico: ICO.receipt },
        { label: "AI Smart Designer", route: "smartdesigner", ico: ICO.sparkles },
        { label: "Carbon Calculator", route: "carboncalc", ico: ICO.leaf },
      );
    } else if (WW.isSteward()) {
      acts.unshift({ label: "Validation Queue", route: "governance", ico: ICO.shield });
    }
    if (WW.perm("finance_view")) acts.push({ label: "New Journal Entry", route: "finance", ico: ICO.book });
    return acts;
  }
  function renderFabMenu() {
    const menu = $("#fabMenu");
    if (!menu) return;
    menu.innerHTML = `<div class="fab-menu-title">New transaction</div>` + fabActions().map((a) =>
      `<button type="button" class="fab-item" data-fab-route="${a.route}"><span class="ico">${a.ico}</span><span>${WW.esc(a.label)}</span></button>`).join("");
    $$("[data-fab-route]", menu).forEach((b) => b.addEventListener("click", () => {
      menu.classList.add("hidden");
      location.hash = b.dataset.fabRoute === (location.hash || "").slice(1)
        ? b.dataset.fabRoute : b.dataset.fabRoute;
      if ((location.hash || "").slice(1) === b.dataset.fabRoute) render(b.dataset.fabRoute);
    }));
  }
  function toggleFabMenu(force) {
    const menu = $("#fabMenu");
    if (!menu) return;
    const show = force != null ? force : menu.classList.contains("hidden");
    if (show) renderFabMenu();
    menu.classList.toggle("hidden", !show);
  }
  WW.toggleFabMenu = toggleFabMenu;

  /* ---------------- Minimizable chat window ---------------- */
  let chatThreads = [];
  let chatSelected = null;
  let chatRecipients = null;
  function chatShow(view) {
    const list = $("#chatListView"), thread = $("#chatThreadView"), compose = $("#chatComposeForm");
    if (list) list.classList.toggle("hidden", view !== "list");
    if (thread) thread.classList.toggle("hidden", view !== "thread");
    if (compose) compose.classList.toggle("hidden", view !== "compose");
    const back = $("#chatBackBtn");
    if (back) back.classList.toggle("hidden", view === "list");
  }
  function chatSetTitle(text) {
    const t = $("#chatTitleText");
    if (t) t.textContent = text;
  }
  async function loadChatThreads() {
    const r = await WW.api("GET", "/messages");
    const byThread = new Map();
    const myOrg = WW.user.org_id;
    for (const m of r.messages) {
      if (!byThread.has(m.thread_id)) {
        const otherName = WW.isSteward() ? `${m.sender_org} → ${m.recipient_org}`
          : (m.org_id === myOrg ? m.recipient_org : m.sender_org);
        byThread.set(m.thread_id, { id: m.thread_id, subject: m.subject || "(No subject)", otherName, messages: [], unread: 0 });
      }
      const th = byThread.get(m.thread_id);
      th.messages.push(m);
      if (m.recipient_org_id === myOrg && !m.is_read) th.unread++;
    }
    chatThreads = [...byThread.values()].sort((a, b) =>
      b.messages[b.messages.length - 1].id - a.messages[a.messages.length - 1].id);
    renderChatList();
    if (chatSelected && byThread.has(chatSelected)) renderChatThread(chatSelected);
  }
  function renderChatList() {
    const box = $("#chatThreadList");
    if (!box) return;
    box.innerHTML = chatThreads.length ? chatThreads.map((th) => {
      const last = th.messages[th.messages.length - 1];
      const initials = (th.otherName || "?").split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
      return `<button type="button" class="msg-thread-row" data-chat-thread="${th.id}">
        <span class="avatar" style="background:#000">${WW.esc(initials)}</span>
        <span class="party-main"><b>${WW.esc(th.otherName)}</b>
        <small>${WW.esc(th.subject)}</small>
        <small class="muted" style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:210px">${WW.esc((last.body || "").slice(0, 60))}</small></span>
        ${th.unread ? `<span class="count" style="background:#000;color:#fff;border-radius:999px;padding:1px 8px;font-size:11px;font-weight:800">${th.unread}</span>` : ""}
      </button>`;
    }).join("") : `<div class="empty" style="padding:22px 10px">No conversations yet.<br>Start one with “New message”.</div>`;
    $$("[data-chat-thread]", box).forEach((b) => b.addEventListener("click", () => openChatThread(+b.dataset.chatThread)));
  }
  function renderChatThread(tid) {
    const th = chatThreads.find((t) => t.id === tid);
    if (!th) return;
    chatSetTitle(th.otherName);
    chatShow("thread");
    const bub = $("#chatBubbles");
    if (bub) {
      bub.innerHTML = th.messages.map((m) => {
        const mine = m.org_id === WW.user.org_id && !WW.isSteward();
        return `<div class="msg-bubble ${mine ? "mine" : ""}">${WW.esc(m.body)}
          <span class="msg-meta">${WW.esc(m.subject ? m.subject + " · " : "")}${WW.esc(m.sender_org)} · ${WW.esc((m.created_at || "").slice(0, 16).replace("T", " "))}</span></div>`;
      }).join("");
      bub.scrollTop = bub.scrollHeight;
    }
    th.messages.filter((m) => m.recipient_org_id === WW.user.org_id && !m.is_read).forEach((m) => {
      WW.api("POST", "/messages/" + m.id + "/read", {}).catch(() => {});
    });
    if (th.unread) { th.unread = 0; refreshMsgBadge(false); }
  }
  function openChatThread(tid) {
    chatSelected = tid;
    renderChatThread(tid);
    renderChatList();
  }
  async function populateChatRecipients() {
    const sel = $("#chatRecipient");
    if (!sel || chatRecipients) return;
    try {
      const parties = (await WW.api("GET", "/parties")).parties;
      chatRecipients = WW.isRetailer() ? parties.filter((p) => p.type === "manufacturer")
        : WW.isManufacturer() ? parties.filter((p) => p.type === "retailer") : [];
      sel.innerHTML = `<option value="">Choose organisation…</option>` +
        chatRecipients.map((p) => `<option value="${p.id}">${WW.esc(p.name)}${p.city ? " · " + WW.esc(p.city) : ""}</option>`).join("");
      const prefill = +(localStorage.getItem("ww_msg_recipient") || 0);
      if (prefill && chatRecipients.some((p) => p.id === prefill)) sel.value = prefill;
    } catch (e) {}
  }
  function showChatList(second) {
    chatSelected = null;
    chatSetTitle("Messages");
    chatShow("list");
    loadChatThreads().catch(() => {});
  }
  function bindChat() {
    const btn = $("#chatBtn");
    const widget = $("#chatWidget");
    if (!btn || !widget) return;
    btn.addEventListener("click", () => {
      const opening = widget.classList.contains("hidden");
      widget.classList.remove("hidden");
      widget.classList.remove("chat-minimized");
      const minBtn = $("#chatMinBtn");
      if (minBtn) minBtn.textContent = "–";
      if (opening) {
        chatShow("list");
        chatSetTitle("Messages");
        loadChatThreads().catch(() => {});
      }
    });
    const closeBtn = $("#chatCloseBtn");
    if (closeBtn) closeBtn.addEventListener("click", () => widget.classList.add("hidden"));
    const minBtn = $("#chatMinBtn");
    if (minBtn) minBtn.addEventListener("click", () => {
      const minimized = widget.classList.toggle("chat-minimized");
      minBtn.textContent = minimized ? "+" : "–";
      minBtn.title = minimized ? "Restore chat" : "Minimise chat";
    });
    const backBtn = $("#chatBackBtn");
    if (backBtn) backBtn.addEventListener("click", showChatList);
    const newBtn = $("#chatNewBtn");
    if (newBtn) newBtn.addEventListener("click", async () => {
      chatSetTitle("New message");
      chatShow("compose");
      await populateChatRecipients();
    });
    const cancelBtn = $("#chatComposeCancel");
    if (cancelBtn) cancelBtn.addEventListener("click", showChatList);
    const replyForm = $("#chatReplyForm");
    if (replyForm) replyForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const bodyEl = $("#chatReplyBody");
      const text = (bodyEl.value || "").trim();
      if (!text || !chatSelected) return;
      try {
        await WW.api("POST", "/messages", { thread_id: chatSelected, body: text });
        bodyEl.value = "";
        WW.toast("Message sent.");
        await loadChatThreads();
      } catch (err) { WW.toast(esc(err.message), true); }
    });
    const composeForm = $("#chatComposeForm");
    if (composeForm) composeForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      const errEl = $("#chatError");
      if (errEl) errEl.textContent = "";
      try {
        const r = await WW.api("POST", "/messages", {
          recipient_org_id: +$("#chatRecipient").value,
          subject: $("#chatSubject").value.trim(),
          body: $("#chatComposeBody").value.trim(),
        });
        chatSelected = r.thread_id;
        $("#chatComposeBody").value = "";
        $("#chatSubject").value = "";
        WW.toast("Message sent.");
        await loadChatThreads();
      } catch (err) { if (errEl) errEl.textContent = err.message; }
    });
    if (WW.isSteward()) {
      if (newBtn) newBtn.style.display = "none";
      if (replyForm) replyForm.style.display = "none";
    }
  }
  WW.bindChat = bindChat;
  WW.loadChatThreads = loadChatThreads;

  const TITLES = {
    dashboard: ["Home", "Your business at a glance — sales, purchases, receivables, payables and textile intelligence."],
    parties: ["Parties", "Everyone you trade with — weavers, retailers and customers — in one Business-style party list."],
    transactions: ["Transactions · Day Book", "Every transaction for your organisation in date order: sales, purchases, production, payroll and journals."],
    catalogue: ["Textile Design Catalogue", "Browse and contribute textile designs from participating weavers and producer groups. Weavers register designs, fabrics, colours, availability, MOQ and lead times."],
    demand: ["Retailer Demand Board", "Share sales, stock, enquiries, pre-orders and reorder requirements for participating designs. Confidential prices and margins are never shared."],
    intelligence: ["Shared Demand Intelligence", "Aggregated, consent-based demand signals from participating retailers — confirmed sales clearly separated from indicative enquiries."],
    planner: ["Weaver Production Planner", "Advisory, rules-based suggestions from shared demand signals. You decide what and how much to produce — accept, edit or reject retains final authority with the weaver."],
    governance: ["Community Feedback & Governance", "Manage consent, access permissions, corrections, withdrawal and feedback — community ownership of the data commons."],
    messages: ["Messages", "Direct conversations between retailers and manufacturers — new threads, replies, and unread alerts with chimes."],
    raw: ["Raw Material Purchase", "Yarn, dyes and trims: stock, reorder levels, suppliers, purchase orders and goods receipt (which posts to your accounting books)."],
    inventory: ["Inventory Management", "Raw material, finished goods and retail stock, with a dead-stock watch so unsold products stop accumulating."],
    pos: ["POS Billing", "Retailer billing counter. Prices, discounts, margins and revenue are confidential to your organisation — manufacturers never see this data."],
    finance: ["Accounting", "Your organisation’s own double-entry books: chart of accounts, journals, trial balance, profit & loss and balance sheet."],
    payroll: ["Payroll", "Employees, monthly payroll runs and payslips for your own organisation. Processed payroll posts automatically to accounting."],
    reports: ["MIS Reports", "Management information system reports, exportable to CSV. Every report respects the confidentiality firewall."],
    orders: ["Orders & Documents", "Purchase & production orders, estimates, quotations, delivery and job-work challans — your Business-style document centre."],
    pricing: ["Item Pricing & Live Sales", "Wholesale price for every unique item, plus live per-item sales quantities from retailers. Retail prices, customer and invoice details stay confidential to the retailer."],
    wholesale: ["Wholesale Billing", "Manufacturer → retailer sale invoices with recorded payment modes — visible only to the two parties; costs and margins stay private."],
    warehouse: ["Warehouses & Transfers", "Godowns, rack/bin locations, stock by location, inter-warehouse transfers, QC batches and the item stock ledger."],
    stockplanner: ["Stock Purchase Planner", "Sales-velocity reorder suggestions for your store — accept, edit or reject per design."],
    smartdesigner: ["AI Smart Designer", "Generate priced, code-ready design concepts from your brief, scored against live demand intelligence — then save them to your catalogue."],
    carboncalc: ["Smart Carbon Calculator", "How much CO₂e, water and energy textile intelligence saves by not producing dead stock — per design and for your mill."],
    settings: ["Business Settings", "Business profile, currency, GST rate, invoice prefix — Business-style settings that apply across billing and reports."],
    users: ["Users & Accounts", "Manufacturer and retailer user accounts for your organisation."],
    privacy: ["Privacy Policy", "How Weavewise protects retailer confidentiality, what is shared with manufacturers, and the controls you have."],
    "version-history": ["Version History", "Release notes for every Weavewise version — features that were added and are still in the app today."],
    invoices: ["Invoice List", "Every POS and wholesale invoice in one place — filter by party, item, status or date window, then print or add notes."],
    "print-settings": ["Print Settings & Templates", "Choose the invoice and barcode printers for this organisation, pick invoice/barcode print templates, preview and test-print."],
  };

  async function render(route) {
    if (!WW.user) return;
    route = route || "dashboard";
    if (!WW.Views[route]) route = "dashboard";
    renderNav(route);
    refreshMsgBadge(false);
    setDrawer(false);
    closeAvatarMenu();
    if (route !== "pos") document.body.classList.remove("billing-focus");
    const t = TITLES[route] || TITLES.dashboard;
    const crumb = $("#crumb");
    if (crumb) crumb.innerHTML =
      `Weavewise <span class="crumb-sep">›</span> ${WW.esc(groupForRoute(route))} <span class="crumb-sep">›</span> <b>${WW.esc(t[0])}</b>`;
    $("#pageTitle").textContent = t[0];
    document.body.classList.toggle("dash-fill", route === "dashboard");
    $("#pageSub").textContent = t[1];
    $("#topbarBadges").innerHTML =
      WW.badge(WW.user.org_name, "teal") + WW.badge(WW.user.permissions.role_label, "grey") +
      (WW.isRetailer() ? WW.badge("🔒 Confidential Vault: your own only", "green") :
        WW.isManufacturer() ? WW.badge("Aggregated demand only", "blue") : WW.badge("Platform steward", "amber"));
    const view = $("#view");
    view.innerHTML = `<div class="empty">Loading…</div>`;
    try {
      const html = await WW.Views[route]();
      view.innerHTML = html;
      if (WW.binders && WW.binders[route]) WW.binders[route]();
      const _mainEl = $("#main");
      if (_mainEl) _mainEl.scrollTop = 0;
      window.scrollTo({ top: 0 });
    } catch (e) {
      view.innerHTML = `<div class="notice red"><b>Could not load this module.</b><br>${WW.esc(e.message)}</div>`;
    }
  }
  WW.render = render;
  WW.binders = {};

  function currentRoute() {
    return (location.hash || "#dashboard").slice(1).split("?")[0] || "dashboard";
  }
  window.addEventListener("hashchange", () => render(currentRoute()));

  /* ---------------- auth UI ---------------- */
  const DEMOS = [
    ["🧑‍⚖️ Steward", "steward@weavewise.example"],
    ["🏭 Manufacturer · Kaveri", "owner@kaveri.example"],
    ["🏭 Manufacturer · Heritage", "owner@heritage.example"],
    ["🏪 Retailer · Chennai", "shop@chennaisilk.example"],
    ["🏪 Retailer · Jaipur", "shop@jaipurcraft.example"],
    ["🏪 Retailer · Bengaluru", "shop@blrtextiles.example"],
  ];
  function showLogin() {
    $("#app").classList.add("hidden");
    setDrawer(false);
    closePalette();
    const mn = $("#mobileNav");
    if (mn) mn.classList.add("hidden");
    const fw = $("#fabWrap");
    if (fw) fw.classList.add("hidden");
    const cwgt = $("#chatWidget");
    if (cwgt) cwgt.classList.add("hidden");
    $("#loginScreen").classList.remove("hidden");
    $("#demoBtns").innerHTML = DEMOS.map(([label, email]) =>
      `<button type="button" data-email="${email}"><span class="demo-name">${WW.esc(label)}</span><span class="demo-email">${WW.esc(email)}</span></button>`).join("");
    $$("#demoBtns button").forEach((b) => b.addEventListener("click", () => doLogin(b.dataset.email, "Weavewise@123")));
  }
  /* ---------------- account avatar (top-right circle + menu) ---------------- */
  const AVATAR_COLORS = ["#1529BC", "#0d7a43", "#b45309", "#9333ea", "#db2777", "#0e7490", "#b91c1c", "#3f6212", "#9a3412", "#1e40af"];
  function avatarColorFor(u) {
    const s = `${u.email || ""}|${u.full_name || ""}|${u.id || ""}`;
    let h = 0;
    for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) >>> 0;
    return AVATAR_COLORS[h % AVATAR_COLORS.length];
  }
  function paintAvatarCircle(el, u) {
    if (!el || !u) return;
    el.innerHTML = "";
    el.style.background = "";
    if (u.avatar_path) {
      const img = document.createElement("img");
      img.src = "/" + String(u.avatar_path).replace(/^\//, "");
      img.alt = "";
      el.appendChild(img);
    } else {
      el.textContent = ((u.full_name || "?").trim().charAt(0) || "?").toUpperCase();
      el.style.background = avatarColorFor(u);
    }
  }
  function updateAvatarUI() {
    const u = WW.user;
    if (!u) return;
    const qp = $("#quickPosBtn");
    if (qp) qp.style.display = WW.isRetailer() ? "" : "none";
    paintAvatarCircle($("#avatarCircle"), u);
    paintAvatarCircle($("#avCircleBig"), u);
    const set = (id, v) => { const el = $(id); if (el) el.textContent = v; };
    set("#avName", u.full_name || "");
    set("#avEmail", u.email || "");
    set("#avMeta", `${(u.permissions || {}).role_label || u.role || ""} · ${u.org_name || ""}`);
    const rm = $("#avRemovePic");
    if (rm) rm.classList.toggle("hidden", !u.avatar_path);
  }
  WW.updateAvatarUI = updateAvatarUI;
  function closeAvatarMenu() {
    const m = $("#avatarMenu"), b = $("#avatarBtn");
    if (m) m.classList.add("hidden");
    if (b) b.setAttribute("aria-expanded", "false");
  }
  function openProfileModal() {
    const u = WW.user;
    if (!u) return;
    WW.modal(`<h3>Edit profile</h3>
      <form id="profileForm">
        <label>Full name<input id="pfName" required maxlength="100" value="${WW.esc(u.full_name || "")}"></label>
        <label>Email<input id="pfEmail" type="email" required value="${WW.esc(u.email || "")}"></label>
        ${u.is_demo_account ? `<p class="muted small">Demo account: your email and password are fixed — demo accounts can only sign in with the default demo password.</p>` : `
        <label>Current password<input id="pfCurrent" type="password" autocomplete="current-password" placeholder="Only needed to change password"></label>
        <label>New password (leave blank to keep)<input id="pfNew" type="password" autocomplete="new-password"></label>`}
        <div class="actions"><button class="btn primary" type="submit">Save profile</button>
        <button class="btn" type="button" onclick="WW.closeModal()">Cancel</button></div>
        <p class="error" id="pfError"></p></form>`);
    if (u.is_demo_account) {
      const em = $("#pfEmail");
      if (em) em.readOnly = true;
    }
    $("#profileForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const err = $("#pfError");
      err.textContent = "";
      try {
        const newPwEl = $("#pfNew");
        if (newPwEl && newPwEl.value) {
          await WW.api("POST", "/me/password", { current_password: $("#pfCurrent").value, new_password: $("#pfNew").value });
        }
        const data = await WW.api("PUT", "/me/profile", {
          full_name: $("#pfName").value.trim(), email: $("#pfEmail").value.trim(),
        });
        WW.user = { ...WW.user, ...data };
        updateAvatarUI();
        WW.closeModal();
        WW.toast("Profile updated.");
        render();
      } catch (err2) { err.textContent = err2.message; }
    });
  }
  function wireAvatarMenu() {
    const btn = $("#avatarBtn"), menu = $("#avatarMenu"), wrap = $("#avatarWrap");
    if (!btn || !menu) return;
    btn.addEventListener("click", (e) => {
      e.stopPropagation();
      const opening = menu.classList.contains("hidden");
      if (opening) updateAvatarUI();
      menu.classList.toggle("hidden");
      btn.setAttribute("aria-expanded", opening ? "true" : "false");
    });
    document.addEventListener("click", (e) => {
      if (wrap && !wrap.contains(e.target)) closeAvatarMenu();
    });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeAvatarMenu(); });
    const logout = $("#avLogout");
    if (logout) logout.addEventListener("click", () => { closeAvatarMenu(); WW.logout(true); });
    const quickPos = $("#quickPosBtn");
    if (quickPos) quickPos.addEventListener("click", () => { location.hash = "#pos"; });
    const edit = $("#avEditProfile");
    if (edit) edit.addEventListener("click", () => { closeAvatarMenu(); openProfileModal(); });
    const themeItem = $("#avTheme");
    if (themeItem) themeItem.addEventListener("click", () => {
      closeAvatarMenu();
      const tb = $("#themeBtn");
      if (tb) tb.click();
    });
    const changePic = $("#avChangePic"), fileEl = $("#avatarFile");
    if (changePic && fileEl) changePic.addEventListener("click", () => { closeAvatarMenu(); fileEl.click(); });
    if (fileEl) fileEl.addEventListener("change", async () => {
      const f = fileEl.files && fileEl.files[0];
      fileEl.value = "";
      if (!f) return;
      if (f.size > 2000000) { WW.toast("Picture must be under 2 MB.", true); return; }
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const data = await WW.api("POST", "/me/avatar", { image_data: reader.result });
          WW.user = { ...WW.user, ...(data.user || {}) };
          updateAvatarUI();
          WW.toast("Profile picture updated.");
        } catch (err) { WW.toast(WW.esc(err.message), true); }
      };
      reader.readAsDataURL(f);
    });
    const removePic = $("#avRemovePic");
    if (removePic) removePic.addEventListener("click", async () => {
      closeAvatarMenu();
      try {
        const data = await WW.api("DELETE", "/me/avatar", {});
        WW.user = { ...WW.user, ...(data.user || {}) };
        updateAvatarUI();
        WW.toast("Profile picture removed.");
      } catch (err) { WW.toast(WW.esc(err.message), true); }
    });
    $$("#avatarMenu a.am-item").forEach((a) => a.addEventListener("click", closeAvatarMenu));
  }


  /* ---------------- Privacy Policy (in-app, also linked from login) ---------------- */
  const PRIVACY_HTML = `
    <h3>Privacy Policy</h3>
    <p class="muted small">Weavewise — Textile Intelligence &amp; Dead-Stock Elimination · Last updated: December 2026 · v1.2.0</p>
    <h4>1. Where your data lives</h4>
    <p>Weavewise is a local-first system: it runs on your own Host PC (or your office LAN) and stores data in two SQLite databases on that PC — a shared <b>core</b> database and a confidential <b>Vault</b> database. Weavewise does not send your business data to any external cloud service. Backups are made only by you (e.g. the Share-with-CA ZIP export).</p>
    <h4>2. What is stored</h4>
    <ul>
      <li><b>Core (shared operational data):</b> organisations, users, catalogue designs, demand entries (sales, pre-orders, enquiries, stock snapshots), production, raw materials &amp; purchases, wholesale invoices/credit notes, way-bills, warehouses/transfers, messages, consents and audit records.</li>
      <li><b>Confidential Vault (per-organisation):</b> retail prices and unit costs, POS bills and credit notes, margins and revenue, ledger journals, payroll, bank reconciliation and loyalty records.</li>
    </ul>
    <h4>3. What manufacturers can see</h4>
    <ul>
      <li><b>Aggregated demand intelligence</b> built from consenting retailers' submitted quantities (sales, pre-orders, enquiries, retail stock levels) — shown from the first contributing retailer.</li>
      <li><b>Live sold quantities for their own designs</b> (Item Pricing → Live Sales): item, quantity and time of each sale, so weavers can react the same day. Figures are shown from the first contributing retailer (no minimum-count suppression).</li>
      <li><b>Wholesale invoice data for invoices they are party to:</b> items, quantities, wholesale prices charged, totals, status, and recorded payment mode + reference. <b>Item Pricing</b> lists every catalogue item's wholesale price.</li>
      <li><b>Retailer names</b> only where that retailer has granted identity visibility (consent toggle or access grant); otherwise entries appear unattributed.</li>
    </ul>
    <h4>4. What is NEVER shared</h4>
    <ul>
      <li><b>Retail prices, unit costs, margins and revenue</b> — these live only in the retailer's Vault; manufacturer-facing code paths never open that database.</li>
      <li><b>Customer details</b> (names, payment references on retail bills) and <b>retail invoice/bill details</b> — live sales and intelligence carry quantities only.</li>
      <li><b>Another organisation's books</b> — journals, payroll and POS records are scoped to the owning organisation (admins; steward oversight for governance only).</li>
      <li><b>Peer manufacturers' finished-stock levels</b> and any pricing beyond the wholesale price shown in Item Pricing.</li>
    </ul>
    <h4>5. Wholesale confidentiality</h4>
    <p>A wholesale invoice record shared between seller and buyer contains only counterparty-visible fields (items, wholesale unit price, totals, status, payment recording). The seller's own unit cost is used once for its private cost-of-goods journal and is <b>never stored on the shared invoice</b>. Invoices, credit notes and way-bills are visible only to their two parties (plus steward oversight).</p>
    <h4>6. Accounts &amp; security</h4>
    <ul>
      <li>Passwords are stored as salted hashes; sign-in is rate-limited after repeated failures.</li>
      <li>Changing your password signs out your other sessions. Deactivated accounts cannot sign in and their sessions are revoked immediately.</li>
      <li><b>Demo accounts</b> use a fixed, publicly known demo password by design: they <b>cannot manage user accounts</b> (create, change privileges or deactivate anyone — including the demo steward), <b>cannot change their password</b>, and cannot change their email. Register a real organisation to manage your team.</li>
      <li>Your profile picture and company logo are stored as files on the Host and served only to signed-in users.</li>
    </ul>
    <h4>7. Your controls</h4>
    <ul>
      <li>Retailers control consent scopes (aggregate demand, identity visibility) and can withdraw participation at any time in <b>Community &amp; Governance</b>; withdrawn data is excluded from future aggregates.</li>
      <li>Submit correction requests for your own entries; the steward resolves them transparently. All sensitive actions are recorded in the audit log.</li>
      <li>Export your books anytime with <b>Share-with-CA</b> (Reports). Uninstalling the app preserves your databases; delete the <code>data</code> folder manually for complete removal.</li>
    </ul>
    <h4>8. Demo &amp; sample data</h4>
    <p>Seeded demo organisations (Kaveri, Heritage, Chennai, Jaipur, Bengaluru) and their figures are synthetic samples for evaluation, flagged <code>is_demo</code> and kept separate from live organisations you register. Demo data can be purged and recreated ('python -m weavewise.seed') without touching live data.</p>
    <h4>9. Contact</h4>
    <p>Platform steward: steward@weavewise.example · Implemented practices are enforced server-side (database separation, role/privilege checks, session and consent rules), not merely hidden in the interface.</p>`;
  WW.privacyHtml = () => PRIVACY_HTML;

  /* ---------------- Get Help: animated guide + quick answers + ask ---------------- */
  const HELP_STEPS = [
    { icon: "👋", title: "Welcome to Weavewise", mock: "CHOOSE · LOG IN / DEMO / CREATE ACCOUNT",
      scene: `<div class="hs-login"><div class="hs-line" style="width:38%"></div><div class="hs-input">you@example.com<span class="hs-caret"></span></div><div class="hs-btn">Log in to Weavewise</div><div class="hs-chips"><span>Demo accounts</span><span>Create account</span></div></div>`,
      body: `<p>Weavewise runs in its <b>own app window</b> — on the Host PC use the <b>Weavewise Host</b> app; on other PCs use the <b>Weavewise Client</b> app. Browsers are intentionally blocked.</p>
      <ul><li>Sign in with your account, pick a <b>Demo account</b> on the login screen, or <b>Create account</b> for your own organisation.</li>
      <li>Retailer prices, margins and revenue stay in the retailer's private Vault — manufacturers never see them.</li></ul>` },
    { icon: "🏠", title: "Home dashboard", mock: "KPIs · QUICK ACTIONS · RECENT ACTIVITY",
      scene: `<div class="hs-kpis hs-stagger"><div><b>374</b><small>Confirmed</small></div><div><b>₹3,580</b><small>Revenue</small></div><div><b>152</b><small>Enquiries</small></div></div><div class="hs-chips"><span>🧾 New Bill</span><span>Jump to… Ctrl K</span></div>`,
      body: `<ul><li>Your business at a glance: sales, purchases, receivables/payables and demand signals.</li>
      <li><b>🧾 New Bill</b> (retailers) jumps straight to POS billing; <b>Jump to… (Ctrl+K)</b> finds any module.</li>
      <li>Light/Dark switch and your account circle live at the extreme top-right.</li></ul>` },
    { icon: "🧵", title: "Design Catalogue", mock: "DESIGNS · PHOTOS · BARCODE LABELS",
      scene: `<div class="hs-swatches hs-stagger"><i style="background:repeating-linear-gradient(45deg,#7f1d2d 0 6px,#f1e6cf 6px 12px)"></i><i style="background:repeating-linear-gradient(45deg,#1e3a8a 0 6px,#f8f6f0 6px 12px)"></i><i style="background:repeating-linear-gradient(45deg,#d97706 0 6px,#fff7ed 6px 12px)"></i></div><div class="hs-barcode"></div><div class="hs-filechip">MW-2-WW-D128 · RT-11-WW-D128</div>`,
      body: `<ul><li>Browse every woven design with photos, codes and availability.</li>
      <li>Open a design to print its <b>barcode labels</b> (Manufacturer MW-series and Retailer RT-series).</li>
      <li>Manufacturers: <b>＋ New design</b> and <b>Bulk CSV import</b> add catalogue items with custom codes.</li></ul>` },
    { icon: "📋", title: "Retailer Demand Board", mock: "SALES · STOCK · ENQUIRIES · PRE-ORDERS",
      scene: `<div class="hs-stagger"><div class="hs-row"><span>Sales</span><span class="hs-check">✓ 12</span></div><div class="hs-row"><span>Stock on hand</span><span class="hs-check">✓ 32</span></div><div class="hs-row"><span>Pre-orders</span><span class="hs-check">✓</span></div></div><div class="hs-filechip">🔒 Prices never leave your Vault</div>`,
      body: `<ul><li>Retailers submit daily <b>sales, stock, enquiries and pre-orders</b> per design — quantities only, never prices.</li>
      <li>Your <b>consent</b> controls whether your identity is shown as a contributor (Community &amp; Governance).</li>
      <li>Manufacturers receive <b>aggregated</b> demand only.</li></ul>` },
    { icon: "📊", title: "Shared Demand Intelligence", mock: "BY DESIGN / CATEGORY / COLOUR + PERIOD",
      scene: `<div style="display:flex;gap:14px;align-items:center"><div class="hs-bars" style="flex:1"><i style="height:45%;animation-delay:.05s"></i><i style="height:75%;animation-delay:.15s"></i><i style="height:60%;animation-delay:.25s"></i><i style="height:95%;animation-delay:.35s"></i><i style="height:70%;animation-delay:.45s"></i></div><div class="hs-donut"></div></div><div class="hs-chips"><span>Confirmed</span><span>Indicative</span><span>Period: 90d</span></div>`,
      body: `<ul><li>Switch <b>By Design / Category / Colour</b> and pick a <b>Period</b> (30/90/180 days).</li>
      <li><b>Confirmed</b> (sales + pre-orders) is always shown separately from <b>indicative</b> (enquiries).</li>
      <li>Click <b>View chart</b> on any row — the chart opens as a <b>tile in front of you</b>, no scrolling needed.</li></ul>` },
    { icon: "🏷️", title: "Item Pricing & Live Sales", mock: "EDIT-PRICE INLINE · LIVE QUANTITIES FEED",
      scene: `<div style="display:flex;gap:10px;align-items:center"><span class="hs-tag">₹950.00</span><span class="hs-live-dot"></span><b style="font-size:12px">LIVE</b></div><div class="hs-stagger"><div class="hs-row"><span>WW-D128 sold</span><b>×3 just now</b></div><div class="hs-row"><span>WW-D140 sold</span><b>×1 just now</b></div></div>`,
      body: `<ul><li>Retailers edit <b>retail price &amp; cost</b> inline; manufacturers edit their <b>own wholesale price</b> here (not on the bill).</li>
      <li>The <b>live feed</b> shows quantities sold per item as they happen — never customer or bill details.</li>
      <li>Each row's barcode button prints shelf labels.</li></ul>` },
    { icon: "🧾", title: "POS Billing (retailers)", mock: "SCAN / TAP ITEMS · PAYMENT MODE · PRINT",
      scene: `<div class="hs-beamwrap"><div class="hs-barcode" style="height:44px"></div><div class="hs-beam"></div></div><div class="hs-stagger"><div class="hs-row"><span>WW-D128 Ikat Ripple</span><b>₹950.00</b></div><div class="hs-row"><span><b>Total</b></span><b>₹9,500.00</b></div></div>`,
      body: `<ul><li><b>Scan a barcode</b> (or type the code) or tap items to add them; use a wedge scanner or the scan box.</li>
      <li>Record the <b>payment mode + reference</b> on every bill; invoice numbers/dates are automatic.</li>
      <li><b>Focus billing</b> clears distractions (Esc exits focus); <b>← Exit billing</b> leaves the counter. Invoice format (Thermal 80/58, A4, A5) is set in Business Settings.</li></ul>` },
    { icon: "📦", title: "Purchase Orders & Wholesale Bills", mock: "RETAILER PO → ACCEPT → WHOLESALE BILL → RECEIVE & PAY",
      scene: `<div class="hs-flow"><div class="node" style="animation-delay:0s">🧾 Issue PO</div><span>→</span><div class="node" style="animation-delay:.8s">✓ Accept</div><span>→</span><div class="node" style="animation-delay:1.6s">🏷 Wholesale bill</div></div><div class="hs-chips"><span>🚚 E-way bill</span><span>💳 Record payment</span></div>`,
      body: `<ul><li>Retailers issue a <b>Purchase Order</b> in Orders &amp; Documents (manufacturer, expected date, lines).</li>
      <li>The manufacturer <b>Accepts</b> (or Rejects with a reason), then <b>Converts</b> it into a wholesale bill.</li>
      <li>Retailers confirm <b>receipt</b> (stock arrives) and record payment, with e-way bills where needed — visible only to the two parties.</li></ul>` },
    { icon: "🏬", title: "Inventory, Warehouses & QC", mock: "STOCK · TRANSFERS · BATCH QC PASS",
      scene: `<div class="hs-boxes hs-stagger"><div class="hs-box"></div><div class="hs-box tall"></div><div class="hs-box"></div></div><div style="text-align:center"><span class="hs-stamp">QC PASS ✓</span></div>`,
      body: `<ul><li>Track finished + raw stock per warehouse; move it with <b>transfers/challans</b> and follow the stock ledger.</li>
      <li>The <b>Dead-Stock Watch</b> flags designs sitting unsold — stop reordering those.</li>
      <li>Batches must <b>pass QC</b> before they can be invoiced or dispatched.</li></ul>` },
    { icon: "💰", title: "Accounting, Payroll & Reports", mock: "JOURNALS · P&L · BALANCE SHEET · MIS TILES",
      scene: `<div class="hs-bars"><i style="height:80%;animation-delay:.05s;background:#15803D"></i><i style="height:55%;animation-delay:.2s;background:#B45309"></i><i style="height:92%;animation-delay:.35s"></i></div><div class="hs-chips"><span>Revenue</span><span>Expenses</span><span>✓ Balanced</span></div>`,
      body: `<ul><li>Double-entry books: post journals (debits must equal credits), view <b>P&amp;L, Balance Sheet, Trial Balance</b> and the <b>Chart of Accounts</b>.</li>
      <li>POS bills, receipts and payroll post automatically; Day Book + bank reconciliation keep cash honest.</li>
      <li><b>MIS Reports</b> open as tiles in front of the page with CSV download, plus a one-click <b>Share-with-CA</b> ZIP.</li></ul>` },
    { icon: "💾", title: "Backup & Restore (admins)", mock: "ONE ENCRYPTED .WWBAK FILE + YOUR PASSWORD",
      scene: `<div class="hs-lock">🔒</div><div class="hs-filechip">weavewise-backup.wwbak</div><div class="hs-chips"><span>Custom path</span><span>Your password</span><span>Restore in-app</span></div>`,
      body: `<ul><li>In <b>Business Settings → Backup &amp; restore</b> (admins), save <b>all data</b> to a custom location on the Host PC as a single password-locked <code>.wwbak</code> file.</li>
      <li>Only the Weavewise app — with your password — can read it. Keep the password safe; it cannot be recovered.</li>
      <li>Restoring replaces all current data (a safety backup is taken first). Demo accounts cannot back up or restore.</li></ul>` },
    { icon: "💬", title: "Messages, Notes, Updates & Help", mock: "CHAT · NOTES EVERYWHERE · TRAY UPDATES",
      scene: `<div class="hs-stagger" style="display:flex;flex-direction:column;gap:8px"><div class="hs-bubble">Po accepted — converting to a bill today.</div><div class="hs-bubble me">Received, thank you!</div></div><div class="hs-chips"><span class="hs-bell">🔔</span><span>⬆ Update ready</span><span>🧭 Discover Host</span></div>`,
      body: `<ul><li>The chat bubble (bottom-right) messages your trading partners; the window <b>minimises</b> but stays alive.</li>
      <li><b>Notes</b> buttons attach private notes to bills, designs, invoices and orders.</li>
      <li>Client app (tray): <b>Discover Host</b>, <b>Check for updates</b> (progress shows in the tray), <b>Start with Windows</b>.</li>
      <li>Stuck? Tap the <b>?</b> button just above the chat bubble (bottom-right) any time for this guide, quick answers, or to ask a question.</li></ul>` },
  ];
  const HELP_FAQS = [
    { q: "I can't open Weavewise in Chrome / a browser", a: "By design. On the Host PC open the Weavewise Host app; on client PCs open the Weavewise Client app. The browser shows a “open from the app window” page — that's the privacy lock working.", kw: "browser chrome edge open blocked 403 app window" },
    { q: "I forgot my password / sign-in is locked", a: "After 5 failed attempts sign-in pauses for a few minutes — wait, then try again. A live organisation admin can reset a team member's access via Users & Accounts (rotate their password with them). Demo accounts have the fixed public password shown on the login screen.", kw: "forgot password locked login reset access" },
    { q: "How do I change a retail price or wholesale price?", a: "Open Item Pricing (ERP Operations): retailers edit retail price/cost inline; manufacturers edit their own wholesale price inline. Prices are not edited on the bill itself, so the next bill uses the new price immediately.", kw: "price change retail wholesale edit pricing" },
    { q: "A barcode won't scan at billing", a: "Click into the scan box (or just start scanning — wedge scanners type very fast). Codes work as printed (MW-…, RT-…) or bare product codes (e.g. WW-D128). The label button is on each Item Pricing row and in the catalogue detail.", kw: "barcode scan scanner pos code not working" },
    { q: "My Purchase Order hasn't been accepted", a: "The manufacturer sees it in Orders & Documents → “Purchase orders from retailers”. If it sits pending, message them from the chat bubble — check the expected date and quantities/MOQ. You can Cancel a PO any time before it is invoiced.", kw: "purchase order pending accepted manufacturer po" },
    { q: "Stock quantities look wrong", a: "Check Warehouses & Transfers for movements, then the Item Stock Ledger. Remember: challans deduct on dispatch, wholesale receipts add on confirm-receipt, and QC-passed batches are required before invoicing.", kw: "stock wrong mismatch quantity ledger warehouse transfer" },
    { q: "The day is locked / I can't bill today", a: "Day-End Closing locks the day so books can't change. An admin can reopen it from POS Billing → Records & closing → Day-End Closing → Reopen day.", kw: "day locked closed reopen billing" },
    { q: "How do I change the invoice print format?", a: "Business Settings → Invoice format: Thermal 80mm, Thermal 58mm, A4 or A5. Your company logo and details (same page) print at the top of every invoice.", kw: "invoice print format thermal a4 a5 printer logo" },
    { q: "The Client app can't find the Host", a: "Both PCs must be on the same Wi-Fi/LAN with the Host app running. In the Client tray choose Discover Host (it auto-rediscovers after DHCP changes), or type the IP shown in the Host tray status. On the Host PC, approve firewall prompts / use “Allow LAN firewall access”.", kw: "client connect host not found discover dhcp network ip" },
    { q: "What can't demo accounts do?", a: "Demo accounts use a fixed public password, so by design they cannot manage user accounts (create/privileges/deactivate), change their password/email, or back up/restore data. Register a real organisation to manage your own team and backups.", kw: "demo restrictions cannot manage users deactivate backup" },
    { q: "How do I back up, and how do I restore?", a: "Admins: Business Settings → Backup & restore. Pick a custom path on the Host PC, set an 8+ character password, and Create backup — one encrypted .wwbak file with everything. To restore, enter the path + password and confirm; a safety backup of current data is saved first. Keep the password safe — it can't be recovered.", kw: "backup restore wwBAK password recovery data loss" },
    { q: "Where do reports come from / can I send them to my CA?", a: "MIS Reports (ERP Operations) opens each report as a tile with CSV download. The Share-with-CA button packs Day Book, journal, payroll, inventory and bill registers into one ZIP for your accountant.", kw: "reports mis csv ca accountant download tile" },
    { q: "How do I add a team member or change privileges?", a: "Users & Accounts (top-right account circle, or Administration menu): live org admins create accounts and tick individual privileges per user; the platform steward can act across organisations. Demo accounts are blocked from this page's actions.", kw: "add user team member privileges roles permissions deactivate" },
    { q: "The Client says an update is available — what happens?", a: "Tray → Install update: you'll see download progress (bar + tray percentage), approve the Windows prompt, the app closes, installs, and reopens by itself at the new version. If you cancel the prompt, the app stays open and tells you to retry.", kw: "update upgrading client progress install version" },
  ];
  let _helpStep = 0, _helpTimer = null;
  const helpMock = (label) => `<div class="help-mock" aria-hidden="true">
      <div class="help-mock-bar" style="width:42%"></div>
      <div class="help-pulse"><div class="help-mock-bar" style="width:82%"></div>
      <div style="font-size:11px;font-weight:800;letter-spacing:.06em">${WW.esc(label)}</div>
      <div class="help-mock-bar" style="width:64%;margin-top:8px"></div></div>
      <div class="help-mock-bar" style="width:73%"></div></div>`;
  const HELP_HISTORY = [
    { version: "1.8.0", notes: [
      "AI Design Studio upgrade: describe your design in your own words — the prompt steers weave, colours, fabric, use and price band above the form",
      "Upload reference images and videos in the Design Studio: their dominant colours bias the generated palettes, and the first reference becomes the saved concept’s product photo",
      "Smarter concept scoring: category + colour demand, prompt/media fit, catalogue novelty and price-band fit, with varied, de-duplicated concepts",
      "Get Help guide steps now have per-step animated scenes (direction-aware, responsive transitions)",
      "The “?” Get Help button (above the chat button) is frosted glass",
    ] },
    { version: "1.7.0", notes: [
      "Invoice List (ERP Operations): every POS and wholesale invoice in one place — filter by party, item, status, type and date window, with a running count and total; print or add notes per invoice",
      "Print section in the sidebar — Print Settings & Templates: choose the invoice printer and barcode/label printer for your organisation",
      "Invoice print templates to select from: Thermal 80mm (Classic and Modern), Thermal 58mm Compact, A4 (Classic and Modern banded) and A5 — with preview and test print",
      "Barcode print templates: 58×40 / 50×30 / 38×25 label sizes in Single, Roll and A4-sheet grid types — applied from every barcode dialog",
    ] },
    { version: "1.6.0", notes: [
      "Version History page in the sidebar (About section) with release notes per version and a live current-version badge",
    ] },
    { version: "1.5.0", notes: [
      "Get Help tile with animated, responsive step-by-step guide (direction-aware transitions, per-step animated scenes, hover-pausable autoplay)",
      "Opaque-glass “?” button above the chat button; searchable Quick answers and instant Weavewise AI answers inside the tile",
      "Shared Demand Intelligence: corrected Period spacing; View chart opens the design’s data as a tile in front of the page",
      "Accounting tiles: tidied spacing inside and between tiles",
      "Locked sidebar: fixed in place with scrolling contained at its borders",
    ] },
    { version: "1.4.0", notes: [
      "Backup & Restore (admins): all data into one encrypted .wwbak file at a custom location, locked with your own password; restore with integrity checks and an automatic safety backup first",
      "Client update progress bar + status text, including tray-tooltip progress and balloons while updating from the background; clearer handling if the installer prompt is cancelled",
      "Demo steward now correctly flagged as a demo account everywhere — demo accounts are fully blocked from managing user accounts",
    ] },
    { version: "1.3.0", notes: [
      "Native Client app for retailer/manufacturer PCs: its own app window (no browser), tray background operation, Start-with-Windows, LAN discovery and self-update",
      "Browser access revoked on client PCs too — client apps receive the Host’s app token via discovery and present it automatically",
      "Retailer Purchase Orders to manufacturers: issue → accept/reject → convert to a wholesale bill, with receipt and payment recording",
      "MIS Reports open as wide tiles in front of the page with CSV download and the Share-with-CA pack",
    ] },
    { version: "1.2.0", notes: [
      "Weavewise Host: native Windows app + bundled server, tray operation with Restart Server, LAN dual-stack serving, DHCP-aware address detection and one-click Renew IP, discovery beacon for clients",
      "Textile Intelligence Commons: Design Catalogue, Retailer Demand Board, Shared Demand Intelligence, Production Planner, Community Feedback & Governance",
      "Complete ERP: POS billing (barcodes/scanner, focus mode, payment modes, thermal/A4/A5 invoices), wholesale billing, credit notes, e-way bills, inventory & warehouses with QC batches, purchasing, double-entry accounting, payroll, day-end closing, MIS reports",
      "Item Pricing & Live Sales: inline retail/wholesale price editing, per-item live quantities to the item’s manufacturer, barcode labels (MW/RT series)",
      "AI Smart Designer (demand-scored design concepts) and AI Smart Carbon Calculator (CO₂e/water saved by avoiding dead stock)",
      "Confidentiality architecture: shared core database + per-retailer Confidential Vault; retail prices, margins, revenue, customers and bill references never reach manufacturers or peer retailers",
      "Security hardening: login throttling, session revocation on password change/deactivation, security headers, JSON content-type guard; demo accounts fixed-password and blocked from account management",
      "Company logo & details on invoices, multi-currency (17 currencies), in-app Privacy Policy, minimizable chat with chimes, notes everywhere, mobile web app (PWA)",
      "GUI wizard installers for Host and Client (default C:\\Program Files, data preserved across upgrades, silent mode), client self-update from the Host",
    ] },
  ];
  /* Version History page (sidebar → About → Version History) */
  WW.Views["version-history"] = async () => `<div class="card">
      <h3>🕘 Version History — release notes</h3>
      <p class="muted small">Features listed were added in that version and are still included in the current app. <span id="vhCurrent" class="badge teal">Current version: …</span></p>
      ${HELP_HISTORY.map((h) => `<div class="vh-item">
        <div class="vh-head"><span class="vh-badge">v${h.version}</span></div>
        <ul>${h.notes.map((n) => `<li>${WW.esc(n)}</li>`).join("")}</ul>
      </div>`).join("")}
    </div>`;
  WW.binders["version-history"] = async () => {
    try {
      const d = await WW.api("GET", "/health");
      const el = $("#vhCurrent");
      if (el) el.textContent = "Current version: v" + d.version;
    } catch (e) {}
  };
  const helpShell = (tab) => {
    const tabs = [["guide", "🧭 How to use"], ["faq", "💬 Quick answers"], ["ask", "❓ Ask a question"]];
    return `<div class="card-head"><h3 style="margin:0">❓ Get Help</h3>
      <button class="btn small" type="button" onclick="WW.closeModal()">✕ Close</button></div>
      <div class="help-tabs">${tabs.map(([k, l]) => `<button class="btn small ${tab === k ? "primary" : ""}" type="button" data-help-tab="${k}">${l}</button>`).join("")}</div>
      <div id="helpBody"></div>`;
  };
  let _helpAutoWanted = false;
  const helpStartAuto = () => {
    if (_helpTimer || !_helpAutoWanted || _helpStep >= HELP_STEPS.length - 1) return;
    _helpTimer = setInterval(() => {
      if ($("#modalWrap").classList.contains("hidden")) { if (_helpTimer) { clearInterval(_helpTimer); _helpTimer = null; } return; }
      if (_helpStep < HELP_STEPS.length - 1) { _helpStep++; renderGuide(1); } else helpStopAuto();
    }, 6000);
  };
  const helpStopAuto = () => { _helpAutoWanted = false; if (_helpTimer) { clearInterval(_helpTimer); _helpTimer = null; } };
  const renderGuide = (dir = 0) => {
    const s = HELP_STEPS[_helpStep];
    const pct = Math.round(((_helpStep + 1) / HELP_STEPS.length) * 100);
    const animCls = dir < 0 ? "help-step-prev" : "help-step-next";
    $("#helpBody").innerHTML = `
      <div class="help-step ${animCls}">
        <div class="help-cols">
          <div>
            <div class="help-icon" style="font-size:34px;line-height:1">${s.icon}</div>
            <h4 style="margin:8px 0 6px;font-size:18px">${_helpStep + 1}. ${WW.esc(s.title)}</h4>
            ${s.body}
          </div>
          <div>${s.scene ? `<div class="help-scene">${s.scene}</div>` : helpMock(s.mock)}</div>
        </div>
      </div>
      <div class="help-prog"><i style="width:${pct}%"></i></div>
      <div class="help-dots">${HELP_STEPS.map((_, i) => `<button class="help-dot ${i === _helpStep ? "active" : ""}" type="button" data-help-dot="${i}" aria-label="Step ${i + 1}"></button>`).join("")}</div>
      <div class="actions" style="justify-content:space-between">
        <button class="btn" type="button" id="helpPrev" ${_helpStep === 0 ? "disabled" : ""}>← Back</button>
        <span class="muted small">Step ${_helpStep + 1} of ${HELP_STEPS.length}</span>
        ${_helpStep === HELP_STEPS.length - 1
          ? `<button class="btn primary" type="button" onclick="WW.closeModal()">Start using Weavewise</button>`
          : `<button class="btn primary" type="button" id="helpNext">Next →</button>`}
      </div>`;
    const prev = $("#helpPrev"), next = $("#helpNext");
    if (prev) prev.addEventListener("click", () => { helpStopAuto(); _helpStep = Math.max(0, _helpStep - 1); renderGuide(-1); });
    if (next) next.addEventListener("click", () => { helpStopAuto(); _helpStep = Math.min(HELP_STEPS.length - 1, _helpStep + 1); renderGuide(1); });
    $$("[data-help-dot]").forEach((d) => d.addEventListener("click", () => {
      helpStopAuto();
      const target = +d.dataset.helpDot;
      const dir2 = target >= _helpStep ? 1 : -1;
      _helpStep = target;
      renderGuide(dir2);
    }));
    helpStartAuto();
  };
  const renderFaq = (query = "") => {
    const q = query.trim().toLowerCase();
    const list = HELP_FAQS.filter((f) => !q || (f.q + " " + f.a + " " + f.kw).toLowerCase().includes(q));
    $("#helpBody").innerHTML = `
      <label style="margin-bottom:12px">Search quick answers<input id="helpSearch" placeholder="e.g. barcode, backup, password, purchase order…" value="${WW.esc(query)}"></label>
      ${list.length ? list.map((f) => `<details class="help-faq"><summary>${WW.esc(f.q)}</summary><p class="muted" style="margin:8px 0 0;line-height:1.65">${WW.esc(f.a)}</p></details>`).join("")
        : WW.empty("No quick answers match that — try different words, or ask us below.")}
      <div class="actions"><button class="btn" type="button" data-help-goto="ask">❓ Still stuck? Ask a question →</button></div>`;
    const inp = $("#helpSearch");
    if (inp) {
      inp.addEventListener("input", (e) => {
        const v = e.target.value, pos = e.target.selectionStart;
        renderFaq(v);
        const ni = $("#helpSearch");
        if (ni) { ni.focus(); try { ni.setSelectionRange(pos, pos); } catch (err) {} }
      });
    }
    $$("[data-help-goto]").forEach((b) => b.addEventListener("click", () => { renderAsk(); markHelpTab("ask"); }));
  };
  const markHelpTab = (tab) => $$("[data-help-tab]").forEach((b) => b.classList.toggle("primary", b.dataset.helpTab === tab));
  /* Weavewise AI: instant on-device answers scored transparently against the
     built-in guide + quick answers (no network call, no steward queue). */
  const AI_STOP = new Set(["the", "and", "for", "how", "what", "where", "when", "can", "cant", "can't", "does", "do", "i", "my", "me", "is", "it", "in", "on", "to", "of", "a", "an", "weavewise", "app", "please", "tell", "show", "get"]);
  const AI_SYNONYMS = {
    bill: ["invoice", "pos", "billing"], billing: ["invoice", "pos"], invoice: ["bill", "pos"],
    price: ["pricing", "rate"], pricing: ["price", "rate"], rate: ["price", "pricing"],
    stock: ["inventory", "warehouse"], inventory: ["stock", "warehouse"],
    password: ["login", "locked", "sign"], login: ["sign", "password", "locked"],
    backup: ["wwbak", "restore"], restore: ["wwbak", "backup"],
    update: ["client", "version", "upgrade"], upgrade: ["update", "version"],
    scan: ["barcode"], barcode: ["scan", "label"],
    order: ["purchase", "po", "wholesale"], po: ["purchase", "order"],
    report: ["mis", "tile", "csv"], user: ["account", "team", "member"],
    account: ["user", "login"], print: ["invoice", "format", "thermal"],
    qc: ["quality", "batch", "pass"], quality: ["qc", "batch"],
    day: ["closing", "locked", "close"], locked: ["close", "closing", "day"],
  };
  const aiEntries = () => {
    const strip = (html) => { const d = document.createElement("div"); d.innerHTML = html; return d.textContent; };
    const faqs = HELP_FAQS.map((f) => ({ kind: "faq", title: f.q, text: f.a, kw: f.kw, flat: (f.q + " " + f.a + " " + f.kw).toLowerCase() }));
    const steps = HELP_STEPS.map((s, i) => ({ kind: "guide", title: s.title, text: strip(s.body), kw: s.mock.toLowerCase(), step: i, flat: (s.title + " " + strip(s.body) + " " + s.mock).toLowerCase() }));
    return [...faqs, ...steps];
  };
  const aiAnswer = (question) => {
    const raw = String(question || "").toLowerCase();
    let tokens = raw.split(/[^a-z0-9]+/).filter((w) => w.length > 2 && !AI_STOP.has(w));
    const expanded = new Set(tokens);
    tokens.forEach((w) => (AI_SYNONYMS[w] || []).forEach((s) => expanded.add(s)));
    const scored = aiEntries().map((e) => {
      let score = 0;
      expanded.forEach((w) => {
        if (e.kw.includes(w)) score += 3;
        if (e.title.toLowerCase().includes(w)) score += 2;
        if (e.flat.includes(w)) score += 1;
      });
      return { e, score };
    }).filter((x) => x.score > 0).sort((a, b) => b.score - a.score);
    return { best: scored[0] || null, second: scored[1] || null, tokens: [...expanded] };
  };
  const renderAsk = () => {
    $("#helpBody").innerHTML = `
      <p class="muted small" style="margin-top:0">Ask <b>Weavewise AI</b> anything about using the app — it answers instantly from the built-in guide and quick answers, right here in this tile. No waiting, nothing leaves your app window.</p>
      <label>Your question<textarea id="helpQuestion" rows="4" placeholder="e.g. How do I reopen a locked day? What does QC pass mean? How do I change a price?"></textarea></label>
      <p class="error" id="helpAskError"></p>
      <div class="actions"><button class="btn primary" type="button" id="helpAskSend">✦ Ask Weavewise AI</button></div>
      <div id="helpAskResult" aria-live="polite"></div>`;
    const ask = async () => {
      const msg = $("#helpQuestion").value.trim();
      const err = $("#helpAskError"), res = $("#helpAskResult");
      err.textContent = "";
      if (msg.length < 8) { err.textContent = "Please write a little more detail (8+ characters)."; return; }
      const btn = $("#helpAskSend");
      btn.disabled = true;
      res.innerHTML = `<div class="ai-thinking"><span class="ai-badge">✦ Weavewise AI</span> thinking<span class="ai-dots"><i></i><i></i><i></i></span></div>`;
      await new Promise((r) => setTimeout(r, 750));
      const { best, second } = aiAnswer(msg);
      const guideBtn = (idx) => `<button class="btn small" type="button" data-ai-guide="${idx}">🧭 Open guide step ${idx + 1}</button>`;
      const faqBtn = (title) => `<button class="btn small" type="button" data-ai-faq="${WW.esc(title)}">💬 Open in Quick answers</button>`;
      if (!best) {
        res.innerHTML = `<div class="ai-answer"><span class="ai-badge">✦ Weavewise AI</span>
          <p style="margin:8px 0 0">I couldn't confidently match that to the guide yet. Try naming the screen or action (for example <i>“barcode won't scan”</i>, <i>“locked day”</i>, <i>“backup password”</i>) — or browse the steps above.</p>
          <div class="actions">${guideBtn(0)}<button class="btn small" type="button" data-ai-tab="faq">💬 Browse quick answers</button></div></div>`;
      } else {
        const conf = Math.min(97, 55 + best.score * 4);
        const e = best.e;
        const chip = e.kind === "guide" ? guideBtn(e.step) : faqBtn(e.title);
        const secondNote = second && second.score >= Math.max(3, best.score * 0.6)
          ? `<p class="muted small" style="margin:10px 0 0">Also related: <b>${WW.esc(second.e.title)}</b></p>` : "";
        res.innerHTML = `<div class="ai-answer">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap">
            <span class="ai-badge">✦ Weavewise AI</span><span class="muted small">Match ${conf}% · from ${e.kind === "guide" ? "the guide" : "Quick answers"}</span></div>
          <h4 style="margin:10px 0 4px">${WW.esc(e.title)}</h4>
          <p style="margin:0;line-height:1.65">${WW.esc(e.text)}</p>
          ${secondNote}
          <div class="actions">${chip}${second && second.score >= Math.max(3, best.score * 0.6) ? (second.e.kind === "guide" ? guideBtn(second.e.step) : faqBtn(second.e.title)) : ""}</div>
        </div>`;
      }
      btn.disabled = false;
      $$("[data-ai-guide]").forEach((b) => b.addEventListener("click", () => {
        _helpStep = +b.dataset.aiGuide; markHelpTab("guide"); helpStopAuto(); renderGuide(1);
      }));
      $$("[data-ai-faq]").forEach((b) => b.addEventListener("click", () => { markHelpTab("faq"); renderFaq(b.dataset.aiFaq.split(" ")[0]); }));
      $$("[data-ai-tab]").forEach((b) => b.addEventListener("click", () => { markHelpTab(b.dataset.aiTab); renderFaq(); }));
    };
    $("#helpAskSend").addEventListener("click", ask);
    $("#helpQuestion").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) ask(); });
  };
  WW.openHelp = (tab = "guide") => {
    if (_helpTimer) { clearInterval(_helpTimer); _helpTimer = null; }
    _helpAutoWanted = true;
    _helpStep = 0;
    const mc = $("#modalCard");
    mc.classList.add("help-tile");
    if (!mc.dataset.helpHoverWired) {
      mc.dataset.helpHoverWired = "1";
      mc.addEventListener("mouseenter", () => { if (_helpTimer) { clearInterval(_helpTimer); _helpTimer = null; } });
      mc.addEventListener("mouseleave", () => { if (!$("#modalWrap").classList.contains("hidden")) helpStartAuto(); });
    }
    WW.modal(helpShell(tab));
    $$("[data-help-tab]").forEach((b) => b.addEventListener("click", () => {
      if (_helpTimer) { clearInterval(_helpTimer); _helpTimer = null; }
      _helpAutoWanted = true;
      markHelpTab(b.dataset.helpTab);
      if (b.dataset.helpTab === "guide") renderGuide(1);
      else if (b.dataset.helpTab === "faq") renderFaq();
      else renderAsk();
    }));
    if (tab === "faq") renderFaq();
    else if (tab === "ask") renderAsk();
    else renderGuide(1);
  };

  function showApp() {
    $("#loginScreen").classList.add("hidden");
    $("#app").classList.remove("hidden");
    const fw = $("#fabWrap");
    if (fw) fw.classList.remove("hidden");
    updateAvatarUI();
    WW.api("GET", "/settings").then((d) => { WW.settings = { ...WW.settings, ...(d.settings || {}) }; }).catch(() => {})
      .finally(() => render(currentRoute()));
  }
  async function afterAuth(data) {
    WW.token = data.session_token || WW.token;
    if (WW.token) localStorage.setItem("ww_token", WW.token);
    delete data.session_token;
    WW.user = data;
    showApp();
    WW._muteNextChime = true;
    WW.chime("login");
    WW.toast(`Welcome, <b>${WW.esc(data.full_name.split(" ")[0])}</b> — signed in to ${WW.esc(data.org_name)}.`);
  }
  async function doLogin(email, password) {
    $("#loginError").textContent = "";
    try {
      const data = await WW.api("POST", "/login", { email, password });
      await afterAuth(data);
    } catch (e) { $("#loginError").textContent = e.message; }
  }
  WW.logout = async (callApi = true) => {
    if (callApi) { try { await WW.api("POST", "/logout", {}); } catch (e) {} }
    WW.user = null; WW.token = "";
    localStorage.removeItem("ww_token");
    showLogin();
  };

  /* ---------------- theme (light / dark, persisted) ---------------- */
  const applyTheme = (theme) => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("ww_theme", theme); } catch (e) {}
    const btn = $("#themeBtn");
    if (btn) {
      if (!btn.querySelector(".lts-opt")) btn.textContent = theme === "dark" ? "☀️" : "🌙";
      btn.setAttribute("aria-checked", theme === "dark" ? "true" : "false");
    }
    const loginBtn = $("#loginThemeBtn");
    if (loginBtn) loginBtn.setAttribute("aria-checked", theme === "dark" ? "true" : "false");
  };
  const toggleTheme = () =>
    applyTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");
  applyTheme(localStorage.getItem("ww_theme") ||
    (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));

  document.addEventListener("DOMContentLoaded", async () => {
    applyTheme(document.documentElement.dataset.theme || "light");
    const themeBtn = $("#themeBtn");
    if (themeBtn) themeBtn.addEventListener("click", toggleTheme);
    const loginThemeBtn = $("#loginThemeBtn");
    if (loginThemeBtn) loginThemeBtn.addEventListener("click", toggleTheme);
    setInterval(() => { if (WW.user && !WW.isSteward()) refreshMsgBadge(true); }, 30000);
    /* navigation chrome: rail mode, mobile drawer, command palette, shortcuts */
    if (localStorage.getItem("ww_rail") === "1") document.body.classList.add("nav-rail");
    const railBtn = $("#railBtn");
    if (railBtn) railBtn.addEventListener("click", () => {
      const on = document.body.classList.toggle("nav-rail");
      try { localStorage.setItem("ww_rail", on ? "1" : "0"); } catch (e) {}
    });
    const menuBtn = $("#menuBtn");
    if (menuBtn) menuBtn.addEventListener("click", () => setDrawer(true));
    const backdrop = $("#sideBackdrop");
    if (backdrop) backdrop.addEventListener("click", () => setDrawer(false));
    const cmdBtn = $("#cmdBtn");
    if (cmdBtn) cmdBtn.addEventListener("click", openPalette);
    const fabBtn = $("#fabBtn");
    if (fabBtn) fabBtn.addEventListener("click", (e) => { e.stopPropagation(); toggleFabMenu(); });
    bindChat();
    document.addEventListener("click", (e) => {
      const fw = $("#fabWrap");
      if (fw && !e.target.closest("#fabWrap")) toggleFabMenu(false);
    });
    const paletteInput = $("#paletteInput");
    if (paletteInput) {
      paletteInput.addEventListener("input", () => filterPalette(paletteInput.value));
      paletteInput.addEventListener("keydown", (e) => {
        if (e.key === "ArrowDown") { e.preventDefault(); palIndex = Math.min(palIndex + 1, palFiltered.length - 1); renderPaletteList(); }
        else if (e.key === "ArrowUp") { e.preventDefault(); palIndex = Math.max(palIndex - 1, 0); renderPaletteList(); }
        else if (e.key === "Enter") { e.preventDefault(); activatePalette(); }
        else if (e.key === "Escape") { e.preventDefault(); closePalette(); }
      });
    }
    const paletteWrap = $("#paletteWrap");
    if (paletteWrap) paletteWrap.addEventListener("click", (e) => { if (e.target === paletteWrap) closePalette(); });
    document.addEventListener("keydown", (e) => {
      if ((e.ctrlKey || e.metaKey) && (e.key === "k" || e.key === "K")) {
        e.preventDefault();
        if (!WW.user) return;
        const wrap = $("#paletteWrap");
        if (wrap && !wrap.classList.contains("hidden")) closePalette();
        else openPalette();
      } else if (e.altKey && /^[1-9]$/.test(e.key) && WW.user) {
        const routes = NAV.filter((x) => !x.head && navVisible(x)).map((x) => x.route);
        const target = routes[+e.key - 1];
        if (target) { e.preventDefault(); location.hash = target; }
      } else if (e.key === "Escape") {
        closePalette();
        setDrawer(false);
      }
    });
    $("#tabLogin").addEventListener("click", () => {
      $("#tabLogin").classList.add("active"); $("#tabRegister").classList.remove("active");
      $("#loginForm").classList.remove("hidden"); $("#registerForm").classList.add("hidden");
    });
    $("#tabRegister").addEventListener("click", () => {
      $("#tabRegister").classList.add("active"); $("#tabLogin").classList.remove("active");
      $("#registerForm").classList.remove("hidden"); $("#loginForm").classList.add("hidden");
    });
    $("#loginForm").addEventListener("submit", (e) => {
      e.preventDefault();
      doLogin($("#loginEmail").value.trim(), $("#loginPassword").value);
    });
    $("#registerForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      $("#regError").textContent = "";
      try {
        const data = await WW.api("POST", "/register", {
          org_type: $("#regType").value, org_name: $("#regOrg").value.trim(),
          full_name: $("#regName").value.trim(), email: $("#regEmail").value.trim(),
          password: $("#regPassword").value, city: $("#regCity").value.trim(),
          state: $("#regState").value.trim(), gstin: $("#regGstin").value.trim(),
        });
        await afterAuth(data);
      } catch (err) { $("#regError").textContent = err.message; }
    });
    wireAvatarMenu();
    const privacyLink = $("#privacyLink");
    if (privacyLink) privacyLink.addEventListener("click", () => WW.modal(`<div class="privacy-doc">${PRIVACY_HTML}</div><div class="actions"><button class="btn" onclick="WW.closeModal()">Close</button></div>`));
    const helpFabBtn = $("#helpFabBtn");
    if (helpFabBtn) helpFabBtn.addEventListener("click", () => WW.openHelp("guide"));
    try {
      const me = await WW.api("GET", "/me");
      WW.user = me; showApp();
    } catch (e) { showLogin(); }
  });

  /* shared helpers for views */
  WW.loadDesigns = async () => {
    const d = await WW.api("GET", "/designs");
    WW.designsCache = d.designs;
    return d;
  };
  WW.designOptions = (selected) => WW.designsCache.map((x) =>
    `<option value="${x.id}" ${x.id === selected ? "selected" : ""}>${WW.esc(x.code)} — ${WW.esc(x.name)}</option>`).join("");
  WW.empty = (msg) => `<div class="empty">${msg}</div>`;
  WW.guard = (msg) => `<div class="notice amber">${msg}</div>`;
})();
