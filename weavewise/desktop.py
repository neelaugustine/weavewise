"""Weavewise Windows desktop shell (Tkinter, stdlib only - no installs needed).

Run:  python -m weavewise.desktop        (or double-click Start-Weavewise.bat)
This window hosts the local Weavewise server and opens the modern web
interface in the default browser. Build a single-file Weavewise.exe with
Build-Weavewise-Exe.bat (spec included: weavewise.spec).
"""

from __future__ import annotations

import os
import secrets
import subprocess
import threading
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

from . import db
from . import server as _server_mod
from .server import all_ipv4_addresses, lan_ipv4_addresses, make_server, start_discovery

TEAL = "#000000"
TEAL_DARK = "#000000"
CREAM = "#F5F5F5"
GOLD = "#737373"
INK = "#000000"
MUTED = "#737373"

MODULES = [
    ("Textile Design Catalogue", "", "Design catalogue"),
    ("Retailer Demand Board", "demand", "Demand board"),
    ("Shared Demand Intelligence", "intelligence", "Shared intelligence"),
    ("Weaver Production Planner", "planner", "Production planner"),
    ("Raw Materials & Purchases", "raw", "Raw materials & PV"),
    ("Inventory & Dead-Stock Watch", "inventory", "Inventory"),
    ("POS Billing (retailer, confidential)", "pos", "POS billing"),
    ("Accounting (own books)", "finance", "Accounting"),
    ("Payroll", "payroll", "Payroll"),
    ("MIS Reports", "reports", "MIS reports"),
    ("Community & Governance", "governance", "Governance"),
    ("Users & Accounts", "users", "Accounts"),
]

DEMO_ACCOUNTS = [
    ("Steward", "steward@weavewise.example"),
    ("Manufacturer — Kaveri", "owner@kaveri.example"),
    ("Manufacturer — Heritage", "owner@heritage.example"),
    ("Retailer — Chennai Silk House", "shop@chennaisilk.example"),
    ("Retailer — Jaipur Craft Store", "shop@jaipurcraft.example"),
    ("Retailer — Bengaluru Textiles", "shop@blrtextiles.example"),
]


class WeavewiseApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Weavewise v{_server_mod.VERSION} — Textile Intelligence & ERP")
        self.geometry("1280x800")
        self.minsize(900, 560)
        try:
            self.state("zoomed")  # maximised: bottom Restart/Quit bar always on screen
        except Exception:
            pass
        self.configure(bg=CREAM)
        # App icon (web/icon.png) — woven-diamond W monogram
        self._icon_img = None
        for _candidate in (os.path.join(db.BASE_DIR, "web", "icon.png"),
                           os.path.join(os.path.dirname(os.path.dirname(
                               os.path.abspath(__file__))), "web", "icon.png")):
            try:
                self._icon_img = tk.PhotoImage(file=_candidate)
                self.iconphoto(True, self._icon_img)
                break
            except Exception:
                continue
        self.server = None
        self.thread = None
        self.port = int(os.environ.get("WEAVEWISE_PORT", "8765"))
        # LAN deployment by default (Host System): client PCs on the same
        # network connect here. WEAVEWISE_BIND=127.0.0.1 restricts to this PC.
        self.bind = os.environ.get("WEAVEWISE_BIND", "0.0.0.0")
        self._app_token = secrets.token_urlsafe(24)
        _server_mod.APP_TOKEN = self._app_token
        self._disc_port_ref = {"port": self.port}
        self._discovery_started = False
        self._styles()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(300, self._start_server)

    # ------------------------------------------------------------- UI
    def _styles(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except Exception:
            pass
        s.configure("TFrame", background=CREAM)
        s.configure("Header.TFrame", background=TEAL_DARK)
        s.configure("TLabel", background=CREAM, foreground=INK, font=("Segoe UI", 10))
        s.configure("Header.TLabel", background=TEAL_DARK, foreground="white",
                    font=("Segoe UI", 20, "bold"))
        s.configure("Sub.TLabel", background=TEAL_DARK, foreground="#CDE8E2",
                    font=("Segoe UI", 10))
        s.configure("Muted.TLabel", background=CREAM, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Card.TLabelframe", background="white", bordercolor="#D8E2DF")
        s.configure("Card.TLabelframe.Label", background=CREAM, foreground=TEAL_DARK,
                    font=("Segoe UI", 11, "bold"))
        s.configure("TButton", font=("Segoe UI", 10), padding=(10, 6))
        s.configure("Accent.TButton", background=TEAL, foreground="white",
                    font=("Segoe UI", 10, "bold"), padding=(14, 8))
        s.map("Accent.TButton", background=[("active", TEAL_DARK), ("disabled", MUTED)])
        s.configure("Module.TButton", background="white", foreground=INK,
                    font=("Segoe UI", 10), padding=(10, 7), anchor="w")
        s.map("Module.TButton", background=[("active", "#E6F2EF")])

    def _build(self):
        # Root layout by grid: header (row 0), body (row 1, expands), action
        # bar (row 2) — the bottom Restart/Quit bar is therefore ALWAYS
        # visible at the window bottom, whatever the content above.
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        header = ttk.Frame(self, style="Header.TFrame")
        header.grid(row=0, column=0, sticky="ew")
        inner = ttk.Frame(header, style="Header.TFrame")
        inner.pack(anchor="w", padx=22, pady=14)
        ttk.Label(inner, text="🧵  WEAVEWISE", style="Header.TLabel").pack(anchor="w")
        ttk.Label(inner, text="A Community-Governed Textile Intelligence Commons  •  "
                              "Catalogue · Demand Intelligence · Production Planning · ERP",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))

        body = ttk.Frame(self, padding=16)
        body.grid(row=1, column=0, sticky="nsew")

        bar = ttk.Frame(self, padding=(16, 10))
        bar.grid(row=2, column=0, sticky="ew")
        ttk.Button(bar, text="▶  Open Weavewise", style="Accent.TButton",
                   command=lambda: self._open("")).pack(side="left", expand=True, fill="x", padx=(0, 6))
        ttk.Button(bar, text="↻  Restart Server", command=self._restart).pack(
            side="left", expand=True, fill="x", padx=6)
        ttk.Button(bar, text="⏻  Quit", command=self._on_close).pack(
            side="left", expand=True, fill="x", padx=(6, 0))
        body.columnconfigure(0, weight=3)
        body.columnconfigure(1, weight=2)
        body.rowconfigure(0, weight=1)

        left = ttk.LabelFrame(body, text="Open a module", style="Card.TLabelframe")
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        grid = ttk.Frame(left)
        grid.pack(fill="both", expand=True, padx=12, pady=10)
        for i, (_, route, label) in enumerate(MODULES):
            r, c = divmod(i, 2)
            grid.columnconfigure(c, weight=1)
            btn = ttk.Button(grid, text=label, style="Module.TButton",
                             command=lambda rt=route: self._open(rt))
            btn.grid(row=r, column=c, sticky="ew", padx=4, pady=4)
        ttk.Label(left, text="The intelligence modules follow the Weavewise illustration workflow; "
                             "the rest complete the ERP (raw-material purchase, inventory, "
                             "POS billing, accounting, payroll & MIS).",
                  style="Muted.TLabel", wraplength=480).pack(anchor="w", padx=12, pady=(0, 10))

        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="nsew", padx=(8, 0))
        status_card = ttk.LabelFrame(right, text="Application status", style="Card.TLabelframe")
        status_card.pack(fill="x", pady=(0, 10))
        self.status_var = tk.StringVar(value="● Starting local server…")
        ttk.Label(status_card, textvariable=self.status_var,
                  font=("Segoe UI", 10, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
        self.lan_var = tk.StringVar(value="")
        self.lan_label = ttk.Label(status_card, textvariable=self.lan_var,
                                   font=("Consolas", 10, "bold"), foreground="#0a7d33",
                                   wraplength=330)
        self.lan_label.pack(anchor="w", padx=12, pady=(0, 2))
        self._lan_timer_on = False
        ttk.Button(status_card, text="↻ Renew IP address (DHCP)…",
                   command=self._renew_ip).pack(anchor="w", padx=12, pady=(0, 8))
        files = db.db_files()
        ttk.Label(status_card,
                  text=f"Shared database (catalogue, demand, production):\n{files['core']}\n\n"
                       f"Confidential Vault (retail prices, margins, POS, own ledger & payroll):\n"
                       f"{files['vault']}\n\nManufacturer accounts never read the Vault.",
                  style="Muted.TLabel", wraplength=330).pack(anchor="w", padx=12, pady=(0, 8))

        demo_card = ttk.LabelFrame(right, text="Demo accounts (password: Weavewise@123)",
                                   style="Card.TLabelframe")
        demo_card.pack(fill="x", pady=(0, 10))
        for label, email in DEMO_ACCOUNTS:
            row = ttk.Frame(demo_card)
            row.pack(fill="x", padx=12, pady=2)
            ttk.Label(row, text=label, width=34).pack(side="left")
            ttk.Label(row, text=email, foreground=TEAL_DARK,
                      font=("Consolas", 9)).pack(side="left")

        ttk.Label(body, text="Server-side privacy: manufacturers receive aggregated demand only — "
                             "retail identity is visible where consented, but retail prices, margins "
                             "and revenue stay in the retailer's Confidential Vault. "
                             "Production suggestions are advisory; the weaver always decides.",
                  style="Muted.TLabel", wraplength=900).grid(
                      row=1, column=0, columnspan=2, sticky="w", pady=(10, 0))

    # ------------------------------------------------------------- server
    def _start_server(self):
        try:
            self.server = make_server(self.bind, self.port)
        except OSError:
            # port busy (another instance) - probe a nearby port
            for candidate in range(self.port + 1, self.port + 10):
                try:
                    self.server = make_server(self.bind, candidate)
                    self.port = candidate
                    break
                except OSError:
                    continue
        if self.server is None:
            self.status_var.set("✖ Could not start server (ports busy). Close other Weavewise windows.")
            return
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True, name="weavewise-server")
        self.thread.start()
        self.status_var.set(f"● Running at  http://127.0.0.1:{self.port}  (this PC)")
        self._disc_port_ref["port"] = self.port
        if self.bind in ("0.0.0.0", "") and not self._discovery_started:
            self._discovery_started = True
            start_discovery(lambda: self._disc_port_ref["port"])
        self._refresh_lan()
        self._open("")

    def _refresh_lan(self, from_timer=False):
        """Re-check the 'Other PCs' address line every 20s (enumeration runs
        on a worker thread so the window never freezes), so connecting Wi-Fi
        after startup is picked up without restarting the Host."""
        if from_timer or not self._lan_timer_on:
            self._lan_timer_on = True
            self.after(20000, lambda: self._refresh_lan(from_timer=True))
        if self.bind not in ("0.0.0.0", "") or getattr(self, "_lan_busy", False):
            return
        self._lan_busy = True

        def worker():
            try:
                data = (lan_ipv4_addresses(), all_ipv4_addresses())
            except Exception:
                data = ([], [])
            self._lan_data = data
            try:
                self.after(0, self._apply_lan)
            except Exception:
                self._lan_busy = False

        threading.Thread(target=worker, daemon=True, name="weavewise-lan-check").start()

    def _apply_lan(self):
        self._lan_busy = False
        if self.bind not in ("0.0.0.0", ""):
            return
        ips, all_ips = getattr(self, "_lan_data", ([], []))
        routable = [ip for ip in ips if not ip.startswith("169.254.")]
        link_local = [ip for ip in ips if ip.startswith("169.254.")]
        extra_routable = [ip for ip in all_ips
                          if not ip.startswith("169.254.") and ip not in routable]
        if routable:
            shown = "   ".join(f"http://{ip}:{self.port}" for ip in routable)
            txt = (f"Other PCs on your network open:\n{shown}\n"
                   "Enter that address in Weavewise Client on each PC. Keep this window open.")
            if link_local:
                txt += f"\n(also local-link only: {', '.join(link_local)})"
            self.lan_label.configure(foreground="#0a7d33")
            self.lan_var.set(txt)
        elif extra_routable:
            shown = "   ".join(f"http://{ip}:{self.port}" for ip in extra_routable)
            self.lan_label.configure(foreground="#b45309")
            self.lan_var.set(
                f"⚠ Network address seen but not confirmed: {shown}\n"
                "Windows is still verifying it or reports an IP conflict "
                "(another device may be using it). You can try it in "
                "Weavewise Client; if it fails, restart your router or "
                "renew the IP (Command Prompt: ipconfig /release, then "
                "ipconfig /renew). This line updates every 20 seconds.")
        elif link_local:
            self.lan_label.configure(foreground="#b91c1c")
            self.lan_var.set(
                f"⚠ No network address found for other PCs — only a local-link "
                f"address ({', '.join(link_local)}) exists, which means this PC is "
                "not connected to your Wi-Fi/LAN router yet. Fix: click the Wi-Fi "
                "icon → turn Wi-Fi off/on (or forget & rejoin your network). "
                "This line updates itself every 20 seconds — no restart needed.")
        else:
            self.lan_label.configure(foreground="#b91c1c")
            self.lan_var.set(
                "⚠ No network address found — this PC has no IP address at all. "
                "Fix: click the Wi-Fi icon → turn Wi-Fi off/on (or forget & rejoin "
                "your network). Client PCs cannot connect until then; this line "
                "updates itself every 20 seconds.")
        # visible proof the check keeps running (updates every tick)
        import datetime as _dt
        stamp = _dt.datetime.now().strftime("%H:%M:%S")
        self.lan_var.set(self.lan_var.get() + f"\n(last checked {stamp})")

    def _renew_ip(self):
        """Release + renew this PC's DHCP lease (elevated; fixes APIPA
        fallback and many IP-conflict states). The LAN line re-checks itself."""
        self.lan_var.set("Renewing IP address via DHCP — approve the Windows prompt if it appears…")

        def _run():
            try:
                subprocess.run(
                    ["powershell.exe", "-NoProfile", "-Command",
                     "Start-Process cmd -Verb RunAs -ArgumentList "
                     "'/c ipconfig /release & ipconfig /renew' -Wait"],
                    timeout=240)
            except Exception:
                pass
            try:
                self.after(0, self._refresh_lan)
            except Exception:
                pass

        threading.Thread(target=_run, daemon=True, name="weavewise-dhcp-renew").start()

    def _restart(self):
        self._stop()
        self._start_server()

    def _stop(self):
        if self.server is not None:
            try:
                self.server.shutdown()
                self.server.server_close()
            except Exception:
                pass
            self.server = None

    def _open(self, route):
        if self.server is None:
            messagebox.showwarning("Weavewise", "Server is not running yet.")
            return
        url = f"http://127.0.0.1:{self.port}/?app_token={self._app_token}" + (f"#{route}" if route else "")
        webbrowser.open(url)

    def _on_close(self):
        self._stop()
        self.destroy()


def main():
    try:  # crisp text on scaled displays (PerMonitorV2)
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    app = WeavewiseApp()
    app.mainloop()


if __name__ == "__main__":
    main()
