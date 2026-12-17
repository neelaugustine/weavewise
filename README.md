<p align="center"><img src="web/logo.png" alt="Weavewise logo" width="150"></p>

# 🧵 Weavewise — Textile Intelligence & Dead-Stock Elimination

*Prepared by Neel Augustine*

**Weavewise’s main function is textile intelligence and dead-stock elimination:** it connects textile
manufacturers (weavers / producer groups) to retailers, learns *which of a manufacturer’s products
sell in the market and which do not*, advises the manufacturer to stop producing unsold designs,
and thereby stops dead stock accumulating. A complete supporting ERP — POS billing, accounting,
payroll, inventory and raw-material purchase — is built around that intelligence loop.

Retailer **confidential information — retail price, profit margins, revenue, discounts — is never
disclosed to manufacturers.** Retailer *identity* is visible to manufacturers only where the
retailer consented. All of this is enforced **server-side with two physically separate databases**,
not merely hidden in the UI.

**Planned production direction:** Weavewise is planned as a **cloud-hosted online platform**
(multi-tenant, accessed over the internet) rather than a LAN product. The current Host/Client
LAN deployment (single Host PC, discovery beacon, app-token gate) is the **demonstration
topology** used to prove the product locally; the confidentiality model (per-retailer Vault
isolation, consent-based aggregation, masked manufacturer views) carries over unchanged to the
cloud design. See `Weavewise-Architecture-Report.pdf` §14 for the planned direction.

```
Retailer inputs → Validation → Aggregation → Transparent analysis → Producer planning → Human feedback
 (Demand Board)   (Steward)    (consent-based   (confirmed vs        (advisory range,     (accept / edit /
                                consent only)   indicative clearly    weaver decides)     reject + governance)
                                                  separated)
```

## Run it (Windows)

Requires Python 3.10+ (no pip installs needed — standard library only).

| How | Command |
|---|---|
| **Desktop app (recommended)** | Double-click **`Start-Weavewise.bat`** — a native Windows (Tkinter) shell that starts the local server and opens the modern web UI |
| Web app only | `python -m weavewise.server` then open <http://127.0.0.1:8765> (or `Start-Weavewise-Web.bat`) |
| Single-file `.exe` | Run **`Build-Weavewise-Exe.bat`** → `dist\Weavewise.exe` (PyInstaller, spec: `weavewise.spec`) |
| **Windows installer — Host System (server)** | Run **`Build-Weavewise-Installer.bat`** → **`installer\Output\Weavewise-Host-Setup.exe`** (~137 MB). Install on the one PC that holds the data. Per-user install to `%LOCALAPPDATA%\Programs\WeavewiseHost` (no admin for the app), Start Menu + Desktop shortcuts, Add/Remove Programs entry, and a **Windows Firewall prompt** to allow LAN access (approve it; or later use the Start Menu's *Allow LAN firewall access* shortcut). The Host binds **0.0.0.0:8765** by default, so every PC on the local network can reach it — the Host window shows the `http://<your-ip>:8765` address under "Network (other PCs)". Closing the Host window minimizes it to the **system tray** (server keeps running; tray menu: Open / Restart Server / Start with Windows / Quit, with live address status). Databases live in `...\WeavewiseHost\data\` and survive upgrades/uninstalls (delete manually for a clean slate). Set `WEAVEWISE_BIND=127.0.0.1` to restrict to the Host PC only; `WEAVEWISE_PORT` changes the port. |
| **Windows installer — Client systems** | **`installer\Output\Weavewise-Client-Setup.exe`** — install on each retailer/manufacturer PC. The Client is a **native app window** (C# WebView2 shell in `native-client/`, same pattern as the Host) — **no browser is opened**, and browser access to the Host is revoked on client PCs too: the Host's per-launch app token is required from every machine, and the client app fetches it via the discovery beacon at startup (refreshing it automatically after Host restarts). It stores the Host address (IP address **or PC name**, port 8765) in `%LOCALAPPDATA%\WeavewiseClient\config.json`, shows a built-in setup panel (Test connection / Discover Host / Save & Open) when unconfigured or unreachable, hides to the system tray on close (tray menu: Open / Change Host Address / Discover Host / Check for updates / Start with Windows / Quit), and auto-discovers the Host on first run and after DHCP lease changes. The Host listens dual-stack (IPv4 + IPv6), so name-based connections work too. **Updates:** the Client's **Check for updates** asks the Host which client version it bundles (the Host installer ships the current Client setup) and can download + install it in place, preserving the saved Host address. No data is stored on client PCs; logins are the accounts created on the Host. (The Tkinter launcher in `weavewise/client.py` remains as a dev/fallback.) |

Installers are **GUI wizard setups** (Welcome → Destination → Options → Progress → Finish;
also `--silent [--dest] [--no-shortcut] [--no-firewall] [--launch]` for scripted deploys),
built by `installer/build_installer.py` with PyInstaller. The Host payload contains the
**native Windows app** (`native-shell/`): a self-contained C# WinForms + Edge WebView2 shell
that launches the bundled Python server sidecar (`server\WeavewiseServer.exe`) and shows the
full web UI in a native window — no browser involved (the Tkinter shell in
`weavewise/desktop.py` remains as a fallback via `--skip-native`). The frozen server resolves
its data folder via `WEAVEWISE_HOME` (set by the shell to the install folder) and serves
bundled `web\` assets from `_internal\`, so uploaded catalogue photos persist. Building the
native shell needs the .NET SDK (`dotnet` on PATH); without it the build falls back to the
Tkinter shell automatically. Run the installers with
`Build-Weavewise-Installer.bat [host|client]` (default: both).

**Mobile apps (Android & iOS):** open `http://<HOST-IP>:8765/m` on the phone (same Wi-Fi/LAN as
the Host) and add it to the home screen — a touch-first app for Textile Intelligence
(donut, top designs, per-design figures), the full MIS Reports gallery (47 reports with CSV
download), ERP views (stock, dead-stock watch, production/purchase orders) and Accounts
(Day Book, Trial Balance, P&L, Balance Sheet — admin-gated server-side). It signs in with the
same accounts and always fetches live figures from the Host under your role's permissions.
For store-distributable native apps, `mobile-app/` contains Capacitor scaffolding
(`prepare.ps1`, `capacitor.config.json`) and step-by-step build instructions in
`mobile-app/BUILD.md` (Android via Android Studio; iOS requires a Mac with Xcode).

First run creates `data\weavewise_core.db` and `data\weavewise_confidential.db`, seeded with
synthetic demo data (figures are illustrative, as in the conceptual illustration).

### Demo accounts — password for all: `Weavewise@123`

| Account | Role |
|---|---|
| `steward@weavewise.example` | Platform Steward (validation & governance) |
| `owner@kaveri.example` | Manufacturer · Kaveri Weavers Cooperative |
| `owner@heritage.example` | Manufacturer · Handloom Heritage Mills |
| `shop@chennaisilk.example` | Retailer · Chennai Silk House |
| `shop@jaipurcraft.example` | Retailer · Jaipur Craft Store |
| `shop@blrtextiles.example` | Retailer · Bengaluru Textiles |

New manufacturers and retailers can self-register (“Create account” on the login screen);
admins can then create team/staff accounts under **Users & Accounts**.

Demo sample data can be recreated at any time for the demo accounts only with
`python -m weavewise.seed` (refuses if demo orgs already exist; live organisations and
everything entered through the app are never touched). The Host installer includes this same
seeder for first-run setup.

## The five core modules (per the illustration)

1. **Textile Design Catalogue** — weavers register designs, fabrics, colours, availability, MOQ and
   lead times (e.g. `WW-D128 Ikat Ripple`). Searchable/filterable catalogue with woven-pattern cards.
2. **Retailer Demand Board** — retailers submit sales, stock snapshots, customer enquiries,
   pre-orders and reorder requirements, plus optional feedback. Stewards validate/reject entries.
3. **Shared Demand Intelligence** — consent-based **aggregated** signals by design / category /
   colour and period, with stacked confirmed-vs-indicative charts, contributing-retailer counts
   (names only with consent). Figures are shown from the first contributing retailer —
   **no minimum-count suppression** (deployment policy).
4. **Weaver Production Planner** — transparent, rules-based suggested quantity ranges with
   explanations and confidence levels. The weaver **accepts, edits or rejects**; accepting creates
   a production order. STOP/REDUCE actions fire for unsold designs — the dead-stock elimination core.
5. **Community Feedback & Governance** — per-scope consent toggles, per-manufacturer identity
   permissions, correction requests (steward-resolved), participation withdrawal, feedback with
   steward responses, and a transparent data-use/audit record.

### How to verify the prototype (mapping to the brief)

- **Completeness:** all five modules above, plus the ERP below.
- **Information flow:** retailer entry → steward validation → aggregation (consented retailers,
  shown from the first contributor) → intelligence views → planner recommendation → weaver decision → production order.
- **Transparency:** confirmed demand (sales + pre-orders) is always shown separately from
  indicative demand (enquiries); every suggestion shows its inputs, rules and confidence.
- **Decision-making:** the planner never auto-produces — Accept / Edit quantity / Reject, with a
  decision note; only Accept/Edit creates a production order.
- **Community ownership:** granular consents, identity permissions, corrections, withdrawal,
  feedback and a data-use record.

### Transparent analytics rules (no black-box “AI”)

```
monthly_confirmed   = confirmed demand normalised to 30 days
monthly_indicative  = enquiries normalised to 30 days
gross_need          = monthly_confirmed + 0.35 × monthly_indicative
net_need            = max(gross_need − 0.5 × retail_stock_on_hand, 0)
suggested range     = net_need × 0.85–1.15, rounded to MOQ, capped at the weaver’s capacity
STOP  if confirmed = 0 and existing stock already covers indicative interest
REDUCE if confirmed demand is already covered by stock on hand
Confidence: points for contributing retailers (≥3 best), confirmed volume, and multi-month presence
```
The exact inputs for every suggestion are displayed in the Planner (“How this was calculated”).

## Supporting ERP (built around the intelligence loop)

- **POS billing (retailers, confidential):** set retail prices/costs/margins in the Vault, bill
  with discount + 5% GST; billing posts sales/tax/COGS to accounting, records a *price-free* sale
  quantity on the Demand Board, and decrements retail stock. Voiding reverses everything.
- **Accounting (each org’s own books):** double-entry chart of accounts, manual journals
  (balance-validated), trial balance, profit & loss and balance sheet. POS, goods receipts and
  payroll post automatically.
- **Payroll (own org, confidential):** employees, monthly runs, payslips; one balanced journal
  per run (Dr Salaries / Cr Bank net / Cr Payroll Payable).
- **Raw-material purchase (manufacturers):** yarn/dye/thread stock with reorder alerts, suppliers,
  purchase orders and goods receipt (updates stock + payables).
- **Inventory & dead-stock watch:** raw, finished and retail stock, movement ledger, manual
  adjustments, and a dead-stock report flagging designs whose stock has no demand — “stop
  producing what isn’t selling.”
- **MIS reports:** demand summary, dead-stock, sales-by-design, POS summary, purchases, production,
  payroll, inventory — viewable on screen and exportable to CSV, each respecting the firewall.
- **User accounts:** manufacturer & retailer self-registration, admin-managed team accounts,
  role-based permissions (owners vs staff vs steward), hashed passwords, expiring sessions.
  Seeded demo organisations/accounts are flagged **demo** and kept separate from **live**
  accounts in organisations registered in the system (the steward’s user list groups them,
  and the organisation picker labels each `(demo)` / `(live)`).
- **Messaging (retailers ↔ manufacturers):** threaded organisation-to-organisation conversations
  with unread badges and notification chimes — retailers can start threads with weavers,
  manufacturers can reply or start threads with consenting retailers (or anyone who messaged
  them first); the steward oversees read-only. Accessible from the sidebar, the “+” FAB, the
  Ctrl+K palette and each Party card.
- **Modern navigation:** collapsible sidebar groups (compact — every section fits the sidebar
  without scrolling, footer pinned), an icon-rail mode, breadcrumbs, **Ctrl+K command palette**
  (jump to any module or role quick-action by typing), `Alt+1…9` group shortcuts, a dark/light
  mode switch — on the **login screen itself** (top-right) and in the app topbar, persisted and
  applied before first paint — and, on mobile, a bottom navigation bar plus a slide-in drawer.

## Business-app modelling

Weavewise’s information architecture follows proven small-business accounting patterns — a Home
overview, Parties, Items, a Transactions/Day Book, a “+ New Transaction” action and a reports
gallery — re-pointed at textile intelligence:

| Business pattern | Weavewise equivalent |
|---|---|
| Home dashboard with business overview | **Home** — Sales / Purchases / *To receive* / *To pay* tiles (own books only), quick-action tiles, recent transactions |
| Parties (customers & suppliers with balances) | **Parties** — weaver suppliers & POS customers for retailers; consenting retailers + designs carried for manufacturers (no per-party quantities/prices — the firewall still applies) |
| Items | **Items · Design Catalogue** (designs as items, with stock & wholesale price) |
| Transactions / Day Book (Sale, Purchase, Payment, Journal…) | **Transactions · Day Book** — unified, colour-chipped list of Sale (POS), Purchase (POs), Production, Payroll, Journals and Demand entries; also an MIS/CSV report |
| “+ New Transaction” button | Red **FAB** (bottom-right) opening a New-Transaction menu tailored to your role |
| Left-nav desktop shell, reports gallery (Day Book, P&L, Balance Sheet, Stock, GST…) | Sidebar IA + **MIS Reports** gallery incl. Day Book; accounting/payroll/inventory modules |
| Monochrome chrome with kit chart colours | Black navigation rail, white active pills, black primary actions; all graphical data in the Sketch kit palette (royal blue, peach, yellow, pink, violet) — see UI-Kit design below |

## Business feature set, detailed intelligence reports & UI-Kit design

Beyond the modelled shell, Weavewise implements a complete small-business feature set for textiles:
**Parties** (statement, sale/purchase-by-party), **Items** (bulk CSV import, HSN codes), money
vouchers (**Receipt/Payment/Expense/Income**), **Estimates/Quotations/Proforma** (retailer convert →
pre-orders), **Delivery & Job-Work Challans** (dispatch/return moves finished stock), **Orders**,
**Bank Reconciliation**, POS **loyalty points** (earn 1 pt/₹100, redeem 100 pts = ₹10), **online-store
listings** with a public store page (`store.html?org=…`), **print/WhatsApp invoice sharing**,
**Business Settings** (currency, GST rate, invoice prefix, profile — all of which actually drive
billing), **Share-with-CA ZIP pack**, and multi-currency money displays.

**Reports gallery (40+, all CSV-exportable):** Day Book, Demand Summary/Trend, **Sell-Through,
Stock Cover & Dead-Stock Days, Category×Colour Heatmap, Enquiry Conversion, Forecast History,
Production-vs-Demand, Supplier Performance, Retailer Coverage**, Dead-Stock, Low-Stock & Stock
Summaries, Item/Category Profit, Party Statement, Discount, Expense/Income, Cash Flow,
Bank Statement, GST/HSN Summary, Tax-Rate, Trial Balance, Profit & Loss, Balance Sheet, Audit
Trail, Order, Stock Transfer, Manufacturing Consumption, Sale Ageing, Loyalty, plus the original
MIS set. (Pharma/UAE-specific modules — VAT, Schedule H1, UAE e-invoicing, van-sales —
are not textile-applicable and are intentionally omitted; GST is a prototype summary, not a filing.)

**Graphics:** Shared Demand Intelligence now includes a **donut chart** (confirmed vs indicative
mix), **trend line chart** (monthly confirmed vs indicative per design) and **Top-5 ranking bars**,
alongside the stacked monthly bars.

**Design:** exactly the attached **Sketch UI Kit** system (see below) — no other design
language is mixed in. The **app logo** is the supplied ribbon-“W” artwork (navy → violet → sky
gradient with the “Weavewise” wordmark, `web/logo.png`): the full lockup sits on the focused
login screen, and a ribbon-cropped variant (`web/icon.png` 512px / `web/icon.ico` 256px) is used
for the favicon, sidebar brand mark, desktop window icon and the PyInstaller `.exe`.

The layout/type system is taken from the attached **Sketch UI Kit**
(`download_Dashboard-Interface-UI-Kit-for-Sketch.sketch` — the “Earnings Report” dashboard kit:
Poppins, large floating white cards with 24px radii and deep soft shadows), rendered in **strict
black & white chrome** — black navigation rail with white active pill and monochrome icons, black
primary actions — while **all graphical data uses the kit’s exact chart palette** extracted from
the kit file (royal `#1529BC`, sky `#4BA0EA`, peach `#FF8F6F`, sand `#FFCE93`, yellow `#F5C600`,
pink `#ED71D7`, violet `#5735CE`): stacked bars, the three-segment Sales/Pre-orders/Enquiries
donut, trend lines, ranking bars, stat/category chips and report table data-bars. Colour also
survives in the supplied logo artwork and fabric catalogue swatches (product data). The
**login screen is a single focused centred card**
(440px, logo lockup, tabs, form, Light/Dark switch, collapsible demo accounts, one privacy line).
The **dashboards** follow the kit’s layout exactly: a black masthead band with period pill and
white-pill tabs (Overview · Textile Intelligence · Day Book), then three floating cards —
demand-mix donut, top-designs list with fabric thumbnails, and intelligence stat rows — on both
the Home dashboard and Shared Demand Intelligence (the masthead period selector drives the
intelligence window).

## Wholesale billing, warehouses, way-bills, credit notes & planners

- **Wholesale Billing (Manufacturer → Retailer):** auto-numbered/auto-dated sale invoices with
  **payment-mode recording** (mode + reference/UTR + date for both the buyer’s payment and the
  seller’s receipt; modes normalised to Cash · Bank Transfer · UPI · Card · Cheque · Credit).
  An invoice is visible **only to its two parties** (+ steward oversight): the shared record stores
  items, quantities, the wholesale price charged and totals only — the seller’s unit cost is used
  once for its own Vault COGS journal and never persisted on the invoice. Catalogue wholesale
  prices are masked (`null`) for every non-owner manufacturer, so peers never see each other’s
  price details. Retailer receipt posts stock (and warehouse stock) and “learns” the wholesale
  unit cost into the retailer’s private POS pricing. Reports: Wholesale Sales by Retailer /
  Purchase Bills by Manufacturer.
- **Warehouses & Transfers:** godowns/warehouses with rack/bin locations, tracked stock per
  warehouse + location, inter-warehouse transfers (source-stock validated, automatic numbers/dates)
  and an **item stock ledger** with running balances. Receipts (raw purchases, production, wholesale
  receipts/returns, challans) land in the organisation’s default warehouse when one exists.
- **Batches & QC:** every production order and raw-material receipt creates a **batch number**;
  finished stock cannot be received until its batch passes QC, and wholesale lines may reference
  QC-passed batches only.
- **E-Way Bills:** auto-generated way-bill numbers with validity of 1 day per 200 km from distance,
  generated from wholesale invoices, challans or transfers; visible only to the document’s parties.
- **Credit notes (both directions):** wholesale credit notes (seller-issued against a wholesale
  invoice, cumulative-quantity validated, optional goods return restocks the seller, retailer
  acceptance reverses payable/stock) and POS credit notes (retailer → customer, Vault-only,
  cumulative-amount validated, optional goods return + demand reversal). Both auto-numbered/dated
  and recorded with refund payment mode + reference.
- **POS day-end closing:** daily summary by payment mode with expected vs counted cash and variance;
  closing locks the day (new bills/credit notes → 409) until an admin reopens it. POS bills also
  show the automatic next bill number/date and record payment reference; print/WhatsApp share the
  mode + reference + note.
- **Catalogue:** custom product codes (auto-generated `WW-###` when blank, validated and unique)
  and **photo upload** per design (served from `web/uploads/designs/`, removable).
- **AI Smart Designer (manufacturers):** deterministic, seeded brief-driven concept engine scored
  against live aggregated demand intelligence (labelled as rules-based in the UI); one click saves
  a concept — code, price, MOQ, lead time, pattern preview — into the catalogue.
- **AI Smart Carbon Calculator (manufacturers):** estimates the **carbon footprint avoided by not
  producing dead stock** — per design and mill-wide CO₂e (tonnes + kg), water and energy saved,
  plus tree/car-km equivalences. Avoided units come from the design’s dead-stock rate baseline and
  its latest STOP/REDUCE planner decisions; fabric weights vary by weave and every factor
  (dead-stock rate, emission factor, water/energy per kg, weight) is adjustable with the full
  methodology shown. A strip on the Production Planner surfaces the headline saving.
- **Stock Purchase Planner (retailers):** sales-velocity reorder suggestions per design (stock on
  hand, velocity, days of cover, reorder point, MOQ-rounded quantity, confidence, plain-English
  explanation); accepting records a Demand Board reorder and optionally messages the weaver with
  quantities only — never prices or margins.
- **Notes everywhere:** private per-organisation notes on bills, wholesale invoices, warehouses,
  designs and other entities (steward read oversight only); each organisation sees only its own.
- **Item Pricing & Live Sales (sidebar, v1.1.0):** every unique catalogue item with its wholesale
  price (live-read, CSV-exportable; **only retail prices, customer details and invoice/bill
  references are masked**). Manufacturers get a **live feed of items sold** — per-item quantities
  the moment POS/manual sales post (auto-refresh every 10s, 24h/7d totals) — scoped to their own
  designs; retailers see their own live sales and their own retail price/margin per item. The feed
  is built from quantity-only CORE demand entries, so no Vault data crosses over; retailer names
  still follow identity-visibility consent. Delivered as an automatic in-place update: running the
  new Host setup upgrades program files and preserves `data\`; client PCs pick the new screens up
  automatically from the Host (no client reinstall needed for web-served features).

## Privacy architecture (the firewall)

| Database | Contents | Who can read it |
|---|---|---|
| `data\weavewise_core.db` (shared) | Orgs, users, designs, demand entries, production, raw materials/purchases, consents, governance | All participants — but demand is exposed to manufacturers **only as aggregates** |
| `data\weavewise_confidential.db` (Vault) | Retail prices & costs, POS bills, margins/revenue, each org’s ledger, payroll | **Only the owning retailer/org** (admins) via POS/finance endpoints. Manufacturer sessions get `403` from every POS/pricing endpoint and `analytics.py` never opens this file at all |

Retailer identity flows the other way: contributor names appear in intelligence views only where
the retailer’s `identity_visibility` consent/access grant allows it.

## Project structure

```
Start-Weavewise.bat            Windows desktop launcher
Start-Weavewise-Web.bat        Web-only launcher
Build-Weavewise-Exe.bat        Build dist\Weavewise.exe (PyInstaller, one-file)
Build-Weavewise-Installer.bat  Build Host + Client GUI wizard installers
installer/
  build_installer.py           builds both targets: zips each app payload, stages scripts, compiles setup
  gui_setup.py                 GUI wizard + silent installer (defaults to C:\Program Files)
  host/                        uninstall.bat, firewall.ps1/setup.cmd (LAN firewall rule)
  client/                      uninstall.bat (client install)
native-client/                 Native WebView2 client app (app window, tray, discovery, self-update)
weavewise/client.py            LAN client fallback launcher (stores Host address, tests connection)
weavewise/
  desktop.py                   Native Windows Tkinter shell (hosts the server)
  server.py                    JSON API + static UI server (auth, firewall, all endpoints)
  db.py                        Two-database schema (shared core + Confidential Vault)
  analytics.py                 Aggregation, privacy threshold, planner rules, dead-stock
  services.py                  Chart of accounts, double-entry posting, financial reports
  security.py                  Password hashing, sessions, role permissions
  seed.py                      Synthetic demo data (accounts, designs WW-D128…, demand, ERP)
web/                           Modern GUI: index.html, css/style.css, js/{app,views-core,views-erp}.js
tests/test_weavewise.py        49 end-to-end API tests (incl. firewall & masking proofs)
data/                          SQLite databases (created on first run)
```

## Tests

```
python -m unittest discover -s tests -v
```
Covers: catalogue, the confidentiality firewall (manufacturer ⇒ 403 on POS/prices/revenue,
no confidential keys in intelligence payloads), single-retailer figures visible (no <2 suppression),
aggregation across 3 retailers, POS posting to demand/accounting/stock, planner PRODUCE vs dead-stock STOP/REDUCE,
raw-material receipt, balanced accounting, payroll (incl. staff exclusion), governance
(consent/corrections/feedback/data-use), MIS + CSV, registration validation, money
vouchers, estimates/challans, loyalty & online store, settings-driven GST/invoice prefixes,
bank reconciliation, the CA-pack ZIP, the full report gallery, and the detailed
textile-intelligence reports, two-way messaging, wholesale billing with payment-mode recording
and peer privacy, warehouses/transfers/stock ledger/QC batches, e-way bills, both credit-note
types, catalogue custom codes & photos, POS day-end closing, the retailer Stock Purchase Planner,
private entity notes, the Smart Carbon Calculator, item pricing & live sales masking, LAN client connection logic,
retailer→manufacturer purchase orders, the Invoice List & print settings/templates, encrypted backup/restore,
and demo-account restrictions (49 tests).

## Notes & limitations (honest prototype scope)

- Seeded market figures are **synthetic** (mirroring the illustration, e.g. WW-D128); they are
  not market findings.
- Analytics are **transparent rules-based**, deliberately not an “AI forecasting engine.”
- Submitted demand entries are counted in aggregates labelled *submitted* until a steward
  validates them; rejected entries are excluded.
- Single-Host LAN deployment with SQLite (demonstration topology); the planned production
  direction is the cloud-hosted online platform (see “Planned production direction” above).
  Multi-branch sync and e-mail notifications are natural next steps and intentionally out of scope here.
