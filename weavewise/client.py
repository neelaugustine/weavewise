"""Weavewise Client launcher (for retailer/manufacturer PCs on the LAN).

The packaged Client is the native WebView2 app (``native-client/``): it runs
in its own app window like the Host — no browser involved — stores the Host
address (and per-launch app token, fetched via discovery) in
``%LOCALAPPDATA%\\WeavewiseClient\\config.json``, and holds no data itself.
This Tkinter module is retained as the dev/fallback launcher and shared
logic (config, discovery, connection tests, self-update checks); all data
stays on the Host and login credentials are the Host accounts.

Run:  python -m weavewise.client        (fallback launcher)
"""
from __future__ import annotations

import http.client
import json
import os
import queue
import socket
import sys
import threading
import time
import tkinter as tk
import webbrowser
from tkinter import messagebox, ttk

try:
    import winreg
except Exception:  # non-Windows fallback
    winreg = None

INK = "#000000"
MUTED = "#737373"
CREAM = "#F5F5F5"
DEFAULT_PORT = 8765
CLIENT_VERSION = "1.8.0"


RUN_VALUE = "WeavewiseClient"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def get_autostart() -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_VALUE)
            return True
    except OSError:
        return False


def set_autostart(enabled: bool) -> bool:
    if winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, f'"{sys.executable}"')
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except OSError:
                    pass
        return True
    except OSError:
        return False


def config_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "WeavewiseClient")
    os.makedirs(path, exist_ok=True)
    return path


def config_path() -> str:
    return os.path.join(config_dir(), "config.json")


def load_config():
    try:
        # utf-8-sig tolerates a BOM if the file was saved by an editor that adds one
        with open(config_path(), encoding="utf-8-sig") as fh:
            data = json.load(fh)
        host = str(data.get("host") or "").strip()
        port = int(data.get("port") or DEFAULT_PORT)
        token = str(data.get("token") or "").strip()
        if host and 0 < port < 65536:
            return {"host": host, "port": port, "token": token}
    except Exception:
        pass
    return None


def save_config(host: str, port: int, token: str = "") -> dict:
    cfg = {"host": host, "port": port, "token": token or ""}
    with open(config_path(), "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
    return cfg


def server_url(cfg) -> str:
    return f"http://{cfg['host']}:{cfg['port']}"


def parse_host_port(host_text: str, port_text: str):
    """Accept '192.168.1.20', 'http://192.168.1.20:8765', 'my-pc.local', ..."""
    h = (host_text or "").strip().rstrip("/")
    port = None
    if "://" in h:
        h = h.split("://", 1)[1].split("/", 1)[0]
    if ":" in h:
        h, _, p = h.rpartition(":")
        if p.isdigit():
            port = int(p)
    h = h.strip().strip("[]")
    if port is None:
        port = int((port_text or "").strip() or DEFAULT_PORT)
    if not h or any(c.isspace() for c in h):
        raise ValueError("Enter the Host PC's IP address or computer name (no spaces).")
    if not (1 <= port <= 65535):
        raise ValueError("Port must be between 1 and 65535 (default 8765).")
    return h, port


def _http_health(ip: str, port: int, timeout: float):
    """One HTTP health probe against a literal IPv4 address."""
    conn = http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", "/api/health")
        resp = conn.getresponse()
        body = resp.read().decode("utf-8", "replace")
        if resp.status == 200 and '"Weavewise"' in body:
            return True, f"Connected to Weavewise Host at http://{ip}:{port}"
        return False, (f"Reached http://{ip}:{port} but it is not a Weavewise Host "
                       f"(HTTP {resp.status}). Check the address/port.")
    except (socket.timeout, TimeoutError):
        return False, (f"No response from {ip}:{port} (timed out). Either the Host PC is "
                       "off/asleep, this PC is on a different network, or Windows Firewall "
                       "blocked it — on the Host PC approve the firewall prompt (or run the "
                       "Start Menu shortcut 'Allow LAN firewall access'), and keep "
                       "'Weavewise Host' running there.")
    except ConnectionRefusedError:
        return False, (f"A device answered at {ip}:{port} but nothing is listening there. "
                       "Start 'Weavewise Host' on that PC (its window shows the exact "
                       "address & port under 'Other PCs'), then try again.")
    except OSError as exc:
        return False, f"Could not reach {ip}:{port} ({exc}). Check both PCs are on the same network."
    finally:
        conn.close()


def test_connection(host: str, port: int, timeout=4.0):
    """Return (ok, message). Resolves the host to IPv4 addresses first (PC
    names often resolve to IPv6 first, which naive clients then fail on),
    then probes the Host's /api/health endpoint over HTTP."""
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        return False, (f'"{host}" was not found on the network (name resolution failed). '
                       "Use the numeric IP shown on the Host window under 'Other PCs' "
                       "(e.g. 192.168.1.20) instead of a computer name.")
    except OSError as exc:
        return False, f"Could not look up {host} ({exc}). Try the numeric IP from the Host window."
    ips = []
    for info in infos:
        ip = info[4][0]
        if ip not in ips:
            ips.append(ip)
    if not ips:
        return False, f'No IPv4 address found for "{host}". Use the numeric IP from the Host window.'
    last_msg = ""
    for ip in ips:
        ok, msg = _http_health(ip, port, timeout)
        if ok:
            suffix = f" (resolved {host} → {ip})" if ip != host else ""
            return True, msg + suffix
        last_msg = msg
    return False, last_msg


DISCOVERY_PORT = 8768
DISCOVER_REQ = b"WEAVEWISE_DISCOVER_V1"


def _local_ipv4s():
    ips = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("8.8.8.8", 80))
            ips.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips


def discover_host(timeout=2.5, port=DISCOVERY_PORT, targets=None):
    """Broadcast a discovery probe on the LAN; the Weavewise Host answers
    with its current address. This is the DHCP-churn cure: when the router
    reassigns the Host's IP, the client finds it again automatically.
    Returns {"host", "hostname", "port"} or None."""
    if targets is None:
        targets = ["255.255.255.255"]
        for ip in _local_ipv4s():
            parts = ip.split(".")
            if len(parts) == 4:
                targets.append(".".join(parts[:3] + ["255"]))
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.settimeout(0.4)
        for t in targets:
            try:
                sock.sendto(DISCOVER_REQ, (t, port))
            except OSError:
                pass
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                data, addr = sock.recvfrom(1024)
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                break
            text = data.decode("utf-8", "ignore")
            if text.startswith("WEAVEWISE_HOST_V1|"):
                parts = text.split("|")
                try:
                    hp = int(parts[2])
                except (IndexError, ValueError):
                    continue
                return {"host": addr[0],
                        "hostname": parts[1] if len(parts) > 1 else "",
                        "port": hp,
                        "token": parts[4].strip() if len(parts) > 4 else ""}
        return None
    finally:
        sock.close()


def compare_versions(a: str, b: str) -> int:
    """-1/0/1 comparing dotted numeric versions (missing parts = 0)."""
    def parts(v):
        out = []
        for chunk in str(v or "").split("."):
            digits = "".join(c for c in chunk if c.isdigit())
            out.append(int(digits) if digits else 0)
        return out
    pa, pb = parts(a), parts(b)
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return (pa > pb) - (pa < pb)


def check_for_update(host: str, port: int, timeout=4.0):
    """Ask the Host which client version it bundles. Returns dict with
    keys version/setup_available/setup_size/update_available, or None."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", "/api/client-version")
        resp = conn.getresponse()
        if resp.status != 200:
            return None
        data = json.loads(resp.read().decode("utf-8", "replace"))
        data["update_available"] = bool(
            data.get("setup_available")
            and compare_versions(data.get("version", "0"), CLIENT_VERSION) > 0)
        return data
    except Exception:
        return None
    finally:
        conn.close()


def download_update(host: str, port: int, dest_path: str, timeout=30.0, progress=None):
    """Download Weavewise-Client-Setup.exe from the Host to dest_path.
    Calls progress(fraction 0..1) as data arrives. Returns True on success."""
    conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request("GET", "/api/client-setup")
        resp = conn.getresponse()
        if resp.status != 200:
            return False
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(dest_path, "wb") as fh:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(min(done / total, 1.0))
        return done > 0
    except Exception:
        return False
    finally:
        conn.close()


class ClientApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"Weavewise Client v{CLIENT_VERSION}")
        self.minsize(520, 340)
        self.geometry("560x380")
        self.configure(bg=CREAM)
        self._styles()
        self._cfg = load_config()
        self._ui_queue = queue.Queue()
        self._tray_icon = None
        self._tip_shown = False
        self._build()
        self.after(200, self._poll_ui)
        self.protocol("WM_DELETE_WINDOW", self._on_close_request)
        self._start_tray()
        if self._cfg:
            threading.Thread(target=self._autoheal, daemon=True, name="weavewise-client-heal").start()
            self.after(1500, lambda: self._check_updates(silent=True))

    def _on_update_btn(self):
        if getattr(self, "_pending_update", None):
            self._apply_update()
        else:
            self._check_updates()

    def _on_close_request(self):
        """Close button hides to the tray (background) when the tray icon is
        available; otherwise quits normally."""
        if self._tray_icon is not None:
            self.withdraw()
            if not self._tip_shown:
                self._tip_shown = True
                try:
                    self._tray_icon.notify(
                        "Weavewise Client keeps running in the background. "
                        "Double-click the tray icon to reopen.",
                        "Weavewise Client")
                except Exception:
                    pass
        else:
            self.destroy()

    def _show_window(self):
        self.deiconify()
        self.lift()
        try:
            self.focus_force()
        except Exception:
            pass

    def _quit_app(self):
        try:
            if self._tray_icon is not None:
                self._tray_icon.stop()
        except Exception:
            pass
        self.destroy()

    def _start_tray(self):
        try:
            import pystray
            from PIL import Image, ImageDraw
        except Exception:
            return
        try:
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.ellipse([2, 2, 62, 62], fill=(21, 41, 188, 255))
            try:
                draw.text((32, 33), "W", fill=(255, 255, 255, 255), anchor="mm", font_size=36)
            except TypeError:
                draw.text((22, 14), "W", fill=(255, 255, 255, 255))

            def on_open(icon, item):
                self._ui_queue.put(self._show_window)

            def on_discover(icon, item):
                self._ui_queue.put(lambda: (self._show_window(), self._discover()))

            def on_updates(icon, item):
                self._ui_queue.put(lambda: (self._show_window(), self._check_updates()))

            def on_autostart(icon, item):
                set_autostart(not get_autostart())

            def on_quit(icon, item):
                self._ui_queue.put(self._quit_app)

            menu = pystray.Menu(
                pystray.MenuItem("Open Weavewise Client", on_open, default=True),
                pystray.MenuItem("Discover Host", on_discover),
                pystray.MenuItem("Check for updates", on_updates),
                pystray.MenuItem("Start with Windows", on_autostart,
                                 checked=lambda item: get_autostart()),
                pystray.MenuItem("Quit", on_quit),
            )
            icon = pystray.Icon("WeavewiseClient", img, f"Weavewise Client v{CLIENT_VERSION} (running in background)", menu)
            self._tray_icon = icon
            threading.Thread(target=icon.run, daemon=True, name="weavewise-tray").start()
        except Exception:
            self._tray_icon = None

    def _poll_ui(self):
        """Run queued UI updates on the Tk main thread (worker threads must
        never touch Tk widgets directly - doing so can crash the app)."""
        try:
            while True:
                fn = self._ui_queue.get_nowait()
                try:
                    fn()
                except Exception:
                    pass
        except queue.Empty:
            pass
        self.after(200, self._poll_ui)

    def _autoheal(self):
        """If the saved Host address no longer answers (typical after a DHCP
        lease change), rediscover the Host on the LAN and update the saved
        address automatically."""
        cfg = self._cfg
        if not cfg:
            return
        ok, _msg = test_connection(cfg["host"], cfg["port"], timeout=2.0)
        if ok:
            return
        found = discover_host(timeout=3.0)
        if not found:
            return
        if found["host"] == cfg["host"] and found["port"] == cfg["port"]:
            return
        new_cfg = save_config(found["host"], found["port"], found.get("token", ""))

        def apply():
            self._cfg = new_cfg
            self.host_var.set(new_cfg["host"])
            self.port_var.set(str(new_cfg["port"]))
            self.url_var.set(
                f"Saved Host: {server_url(new_cfg)} (auto-updated via discovery)")
            self.status_var.set(
                f"● Host address changed (DHCP) — updated automatically to {server_url(new_cfg)}")

        self._ui_queue.put(apply)

    def _check_updates(self, silent=False):
        try:
            host, port = self._collect()
        except ValueError:
            if not silent:
                self.status_var.set("Enter the Host address first, then check for updates.")
            return
        if not silent:
            self.status_var.set(f"Checking for updates on {host}:{port}…")
            self.update_idletasks()

        def work():
            info = check_for_update(host, port)

            def done():
                if info is None:
                    if not silent:
                        self.status_var.set(
                            "✖ Could not check for updates (Host unreachable). "
                            "Is Weavewise Host running at that address?")
                    return
                if info.get("update_available"):
                    self._pending_update = info
                    self.update_btn.configure(text=f"⬆ Install update v{info['version']}")
                    self.status_var.set(
                        f"● Update available: v{info['version']} (you have v{CLIENT_VERSION}). "
                        "Click 'Install update' to download and install it now.")
                elif not silent:
                    self.status_var.set(
                        f"● You're up to date (client v{CLIENT_VERSION}, Host bundles v{info.get('version')}).")

            self._ui_queue.put(done)

        threading.Thread(target=work, daemon=True, name="weavewise-client-update-check").start()

    def _apply_update(self):
        info = getattr(self, "_pending_update", None)
        if not info:
            self._check_updates()
            return
        try:
            host, port = self._collect()
        except ValueError:
            self.status_var.set("Enter the Host address first.")
            return
        dest = os.path.join(os.environ.get("TEMP", "."), "Weavewise-Client-Setup.exe")
        self.status_var.set(f"Downloading update v{info.get('version', '')} from Host…")
        try:
            self.progress.pack(fill="x", pady=(0, 6))
            self.progress.configure(value=0)
        except Exception:
            pass
        self.update_idletasks()

        def work():
            def progress(frac):
                def show(f=frac):
                    self.status_var.set(f"Downloading update… {int(f * 100)}%")
                    try:
                        self.progress.configure(value=int(f * 100))
                    except Exception:
                        pass
                self._ui_queue.put(show)
            ok = download_update(host, port, dest, progress=progress)

            def done():
                if not ok:
                    try:
                        self.progress.pack_forget()
                    except Exception:
                        pass
                    self.status_var.set("✖ Download failed — check the Host connection and try again.")
                    try:
                        if self._tray_icon is not None:
                            self._tray_icon.notify("Update download failed — check the Host connection and try again.",
                                                    "Weavewise Client — update failed")
                    except Exception:
                        pass
                    return
                try:
                    self.progress.configure(value=100)
                except Exception:
                    pass
                # Notify, then hand over to the silent installer: it stops this
                # app, installs, and reopens the updated client only after the
                # update completes (saved Host address is preserved).
                self.status_var.set(
                    f"● Updating Weavewise Client to v{info.get('version', '')}… approve the Windows prompt "
                    "if shown. This app will close now and open automatically when the update completes — please wait.")
                self.update_idletasks()
                try:
                    if self._tray_icon is not None:
                        self._tray_icon.notify(
                            "Weavewise Client is updating — it will open automatically when the update completes.",
                            "Weavewise Client is updating")
                except Exception:
                    pass

                def launch():
                    try:
                        import subprocess
                        subprocess.Popen([dest, "--silent", "--launch"])
                    except Exception as exc:
                        # Installer never started (e.g. Windows prompt cancelled):
                        # keep the app open and tell the user instead of closing.
                        def fail(e=exc):
                            try:
                                self.progress.pack_forget()
                            except Exception:
                                pass
                            self.status_var.set(
                                f"✖ The installer could not start ({e}). If the Windows prompt was cancelled, "
                                "click Install update again and choose Yes.")
                            try:
                                if self._tray_icon is not None:
                                    self._tray_icon.notify(
                                        "The installer prompt was cancelled or failed to start. Click Install update again and choose Yes.",
                                        "Weavewise Client — update not started")
                            except Exception:
                                pass
                        self._ui_queue.put(fail)
                        return
                    self.after(1600, self.destroy)

                threading.Timer(1.5, launch).start()

            self._ui_queue.put(done)

        threading.Thread(target=work, daemon=True, name="weavewise-client-update-download").start()

    def _discover(self):
        self.status_var.set("Searching the network for a Weavewise Host… keep the Host app running there.")
        self.update_idletasks()

        def work():
            found = discover_host(timeout=3.5)

            def done():
                if found:
                    self.host_var.set(found["host"])
                    self.port_var.set(str(found["port"]))
                    self._cfg = save_config(found["host"], found["port"], found.get("token", ""))
                    self.url_var.set(
                        f"Saved Host: {server_url(self._cfg)}"
                        + (f" ({found['hostname']})" if found.get("hostname") else ""))
                    ok, msg = test_connection(found["host"], found["port"])
                    self.status_var.set(("● " if ok else "✖ ") + msg)
                else:
                    self.status_var.set(
                        "✖ No Host found on the network. Check: Host PC on with "
                        "'Weavewise Host' running, both PCs on the same Wi-Fi/LAN, "
                        "and firewall access allowed on the Host.")

            self._ui_queue.put(done)

        threading.Thread(target=work, daemon=True, name="weavewise-client-discover").start()

    def _styles(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except Exception:
            pass
        s.configure("TFrame", background=CREAM)
        s.configure("Header.TFrame", background=INK)
        s.configure("TLabel", background=CREAM, foreground=INK, font=("Segoe UI", 10))
        s.configure("Header.TLabel", background=INK, foreground="white",
                    font=("Segoe UI", 18, "bold"))
        s.configure("Muted.TLabel", background=CREAM, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Accent.TButton", font=("Segoe UI", 11, "bold"), padding=(14, 9))
        s.configure("TButton", font=("Segoe UI", 10), padding=(12, 8))

    def _build(self):
        header = ttk.Frame(self, style="Header.TFrame")
        header.pack(fill="x")
        inner = ttk.Frame(header, style="Header.TFrame")
        inner.pack(anchor="w", padx=22, pady=14)
        ttk.Label(inner, text="WEAVEWISE CLIENT", style="Header.TLabel").pack(anchor="w")
        ttk.Label(inner, text="Connects to the Weavewise Host on your office network — "
                              "all your data stays on the Host PC.",
                  style="Header.TLabel", font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 0))

        body = ttk.Frame(self, padding=20)
        body.pack(fill="both", expand=True)

        self.url_var = tk.StringVar(
            value=(f"Saved Host: {server_url(self._cfg)}" if self._cfg
                   else "Not connected yet — enter the Host PC address below."))
        ttk.Label(body, textvariable=self.url_var, font=("Segoe UI", 10, "bold")).pack(anchor="w")

        form = ttk.Frame(body)
        form.pack(anchor="w", pady=(14, 4))
        ttk.Label(form, text="Host PC IP / name:").grid(row=0, column=0, sticky="w", padx=(0, 10))
        self.host_var = tk.StringVar(value=self._cfg["host"] if self._cfg else "")
        ttk.Entry(form, textvariable=self.host_var, width=34).grid(row=0, column=1)
        ttk.Label(form, text="Port:").grid(row=0, column=2, sticky="w", padx=(12, 6))
        self.port_var = tk.StringVar(value=str(self._cfg["port"]) if self._cfg else str(DEFAULT_PORT))
        ttk.Entry(form, textvariable=self.port_var, width=8).grid(row=0, column=3)

        ttk.Label(body, text="You'll find the address on the Host PC's Weavewise window under "
                             "\"Network (other PCs)\". Default port is 8765.",
                  style="Muted.TLabel", wraplength=480).pack(anchor="w", pady=(6, 0))

        self.status_var = tk.StringVar(value="")
        ttk.Label(body, textvariable=self.status_var, wraplength=480).pack(anchor="w", pady=(14, 6))
        # Update progress bar (shown while downloading/installing an update,
        # including when the app is running from the tray in the background)
        self.progress = ttk.Progressbar(body, mode="determinate", minimum=0, maximum=100, value=0)
        self.progress.pack(fill="x", pady=(0, 6))
        self.progress.pack_forget()

        btns = ttk.Frame(body)
        btns.pack(anchor="w", pady=(6, 0))
        self.open_btn = ttk.Button(btns, text="Save & Open Weavewise", style="Accent.TButton",
                                   command=self._save_open)
        self.open_btn.pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="Test connection", command=self._test).pack(side="left", padx=(0, 8))
        ttk.Button(btns, text="🔍 Discover Host", command=self._discover).pack(side="left", padx=(0, 8))
        self.update_btn = ttk.Button(btns, text="⬆ Check for updates", command=self._on_update_btn)
        self.update_btn.pack(side="left")

        ttk.Label(body, text="Same login as on the Host system. If the connection fails, check: "
                             "Host PC on & Weavewise Host running there, both PCs on the same "
                             "network, and Windows Firewall access allowed on the Host.",
                  style="Muted.TLabel", wraplength=480).pack(side="bottom", anchor="w")

    def _collect(self):
        return parse_host_port(self.host_var.get(), self.port_var.get())

    def _test(self):
        try:
            host, port = self._collect()
        except ValueError as exc:
            self.status_var.set(str(exc))
            return
        self.status_var.set(f"Testing http://{host}:{port} …")
        self.update_idletasks()
        ok, msg = test_connection(host, port)
        self.status_var.set(("● " if ok else "✖ ") + msg)
        if ok:
            keep = self._cfg.get("token", "") if self._cfg and self._cfg["host"] == host and self._cfg["port"] == port else ""
            self._cfg = save_config(host, port, keep)
            self.url_var.set(f"Saved Host: {server_url(self._cfg)}")

    def _save_open(self):
        # Fallback launcher only (packaged client = native app window, no
        # browser): presents the saved app token so the gated Host accepts it.
        try:
            host, port = self._collect()
        except ValueError as exc:
            messagebox.showerror("Weavewise Client", str(exc))
            return
        keep = self._cfg.get("token", "") if self._cfg and self._cfg["host"] == host and self._cfg["port"] == port else ""
        self._cfg = save_config(host, port, keep)
        self.url_var.set(f"Saved Host: {server_url(self._cfg)}")
        url = server_url(self._cfg) + (f"/?app_token={self._cfg['token']}" if self._cfg.get("token") else "/")
        webbrowser.open(url)
        self.status_var.set("Opened Weavewise (saved for next time).")


def main():
    app = ClientApp()
    app.mainloop()


if __name__ == "__main__":
    main()
