"""Weavewise GUI installer wizard (Tkinter) + silent mode.

Bundled by PyInstaller with two data files placed next to the frozen app:
  payload.zip         - the app payload extracted into the destination folder
  wizard_config.json  - {app_name, display_name, subdir, exe_name,
                         shortcut_name, uninstall_key, show_firewall, version}
Behaviour mirrors the former install.ps1 steps: extract payload, Start Menu
+ Desktop shortcuts, Add/Remove Programs registry entry, optional Windows
Firewall rule (elevated helper), optional launch.

Usage:
  Weavewise-Host-Setup.exe                 GUI wizard
  Weavewise-Host-Setup.exe --silent [--dest DIR] [--no-shortcut]
      [--no-firewall] [--launch]
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import tkinter as tk
import zipfile
from tkinter import filedialog, messagebox, ttk

INK = "#000"
CREAM = "#F5F5F5"
MUTED = "#737373"


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_config():
    for candidate in (resource_path("wizard_config.json"),
                      os.path.join(os.path.dirname(os.path.abspath(__file__)), "wizard_config.json")):
        if os.path.isfile(candidate):
            with open(candidate, encoding="utf-8") as fh:
                return json.load(fh)
    return {
        "app_name": "Weavewise", "subdir": os.path.join("Programs", "Weavewise"),
        "exe_name": "WeavewiseHost.exe", "shortcut_name": "Weavewise",
        "uninstall_key": "Weavewise", "show_firewall": False, "version": "1.2.0",
    }


def default_dest(cfg):
    """Default install folder: Program Files when configured (the GUI setup
    runs elevated via its UAC manifest), else per-user LOCALAPPDATA."""
    if cfg.get("program_files"):
        base = os.environ.get("ProgramFiles") or r"C:\Program Files"
        return os.path.join(base, cfg.get("install_dir_name") or cfg.get("app_name", "Weavewise"))
    return os.path.join(os.environ.get("LOCALAPPDATA", "."), cfg["subdir"])


def migrate_existing_data(cfg, dest, log=lambda m: None):
    """Copy data from a previous per-user install (LOCALAPPDATA\\Programs\\...)
    into the new destination when the destination has none yet, so upgrades
    to Program Files keep the user's databases and uploaded photos."""
    import shutil
    name = cfg.get("install_dir_name") or cfg.get("app_name", "")
    old_root = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", name)
    if not name or os.path.abspath(old_root) == os.path.abspath(dest):
        return
    for sub in ("data", os.path.join("_internal", "web", "uploads")):
        src = os.path.join(old_root, sub)
        dst = os.path.join(dest, sub)
        if os.path.isdir(src) and not os.path.isdir(dst):
            shutil.copytree(src, dst)
            log(f"Migrated existing {sub} from previous install.")


def payload_zip_path():
    for candidate in (resource_path("payload.zip"),
                      os.path.join(os.path.dirname(os.path.abspath(__file__)), "payload.zip")):
        if os.path.isfile(candidate):
            return candidate
    raise FileNotFoundError("payload.zip not found next to the installer")


SHORTCUT_PS = r"""
$ErrorActionPreference = 'Stop'
$AppDir = $env:WW_APPDIR
$Target = Join-Path $AppDir $env:WW_EXE
$Wsh = New-Object -ComObject WScript.Shell
if ($env:WW_SHORTCUT -eq '1') {
    $SmDir = Join-Path $env:APPDATA ('Microsoft\Windows\Start Menu\Programs\' + $env:WW_NAME)
    New-Item -ItemType Directory -Force -Path $SmDir | Out-Null
    $Lnk = $Wsh.CreateShortcut((Join-Path $SmDir ($env:WW_NAME + '.lnk')))
    $Lnk.TargetPath = $Target; $Lnk.WorkingDirectory = $AppDir
    $Lnk.IconLocation = "$Target,0"; $Lnk.Description = $env:WW_DESC; $Lnk.Save()
    if ($env:WW_DESKTOP -eq '1') {
        $Desktop = [Environment]::GetFolderPath('Desktop')
        $Lnk = $Wsh.CreateShortcut((Join-Path $Desktop ($env:WW_NAME + '.lnk')))
        $Lnk.TargetPath = $Target; $Lnk.WorkingDirectory = $AppDir
        $Lnk.IconLocation = "$Target,0"; $Lnk.Description = $env:WW_DESC; $Lnk.Save()
    }
    if ($env:WW_FIREWALL_LNK -eq '1') {
        $Fw = $Wsh.CreateShortcut((Join-Path $SmDir 'Allow LAN firewall access.lnk'))
        $Fw.TargetPath = Join-Path $AppDir 'firewall-setup.cmd'
        $Fw.WorkingDirectory = $AppDir
        $Fw.Description = 'Allow other PCs on this network to connect to Weavewise Host'
        $Fw.Save()
    }
}
"""


def create_shortcuts(cfg, dest):
    env = dict(os.environ)
    env.update({
        "WW_APPDIR": dest,
        "WW_EXE": cfg["exe_name"],
        "WW_NAME": cfg.get("shortcut_name") or cfg["app_name"],
        "WW_DESC": cfg.get("description", cfg["app_name"]),
        "WW_SHORTCUT": "1" if cfg.get("_opt_shortcut", True) else "0",
        "WW_DESKTOP": "1" if cfg.get("_opt_desktop", True) else "0",
        "WW_FIREWALL_LNK": "1" if cfg.get("show_firewall") else "0",
    })
    script = os.path.join(os.environ.get("TEMP", "."), "ww-shortcuts.ps1")
    with open(script, "w", encoding="utf-8") as fh:
        fh.write(SHORTCUT_PS)
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
                    "-File", script], env=env, timeout=120,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def register_uninstall(cfg, dest):
    import winreg
    key_path = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{cfg['uninstall_key']}"
    exe = os.path.join(dest, cfg["exe_name"])
    uninstall_bat = os.path.join(dest, "uninstall.bat")
    size_kb = 0
    for base, _dirs, files in os.walk(dest):
        for f in files:
            try:
                size_kb += os.path.getsize(os.path.join(base, f)) // 1024
            except OSError:
                pass
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as key:
        values = {
            "DisplayName": cfg.get("display_name") or cfg["app_name"],
            "DisplayVersion": cfg.get("version", ""),
            "Publisher": "Weavewise",
            "DisplayIcon": exe,
            "InstallLocation": dest,
            "UninstallString": f'"{uninstall_bat}"',
            "NoModify": 1,
            "NoRepair": 1,
            "EstimatedSize": int(size_kb),
        }
        for name, val in values.items():
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ if isinstance(val, str) else winreg.REG_DWORD, val)


def request_firewall(cfg, dest):
    """Ask Windows (UAC) to allow LAN connections - non-blocking."""
    fw_ps1 = os.path.join(dest, "firewall.ps1")
    if not os.path.isfile(fw_ps1):
        return
    exe = os.path.join(dest, cfg["exe_name"])
    args = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", fw_ps1]
    if cfg.get("server_exe"):
        args += ["-AppExe", exe, "-ServerExe", os.path.join(dest, "server", cfg["server_exe"])]
    else:
        args += ["-AppExe", exe]
    try:
        subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                        "Start-Process powershell.exe -Verb RunAs -WindowStyle Hidden -ArgumentList "
                        + "'" + " ".join(f'"{a}"' for a in args[1:]) + "'"],
                       timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception:
        pass


def install_to(cfg, dest, want_shortcut=True, want_desktop=True, want_firewall=True,
               log=lambda m: None):
    os.makedirs(dest, exist_ok=True)
    # Client self-update / upgrade while the app is running: stop the running
    # client first so payload files aren't locked. Kill ONLY that process
    # (no /T tree kill!): this installer was launched BY the client app, so a
    # tree kill would also terminate the installer itself mid-install.
    # The silent launcher (--launch) reopens the updated app afterwards.
    if cfg.get("exe_name") == "WeavewiseClient.exe":
        try:
            subprocess.run(["taskkill", "/IM", "WeavewiseClient.exe", "/F"],
                           capture_output=True, timeout=30,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            time.sleep(1)
        except Exception:
            pass
    payload = payload_zip_path()
    log(f"Extracting app files to {dest} …")
    with zipfile.ZipFile(payload) as zf:
        zf.extractall(dest)
    log("Program files installed.")
    migrate_existing_data(cfg, dest, log)
    # Program Files is admin-written by default: grant Users modify rights on
    # the writable data folders so the app runs unelevated with its data
    # stored inside the install directory.
    for sub in ("data", os.path.join("_internal", "web", "uploads")):
        target = os.path.join(dest, sub)
        try:
            os.makedirs(target, exist_ok=True)
            subprocess.run(["icacls", target, "/grant", "Users:(OI)(CI)M", "/T", "/Q"],
                           capture_output=True, timeout=120,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            log(f"Granted write access to {sub} (data stays in the install folder).")
        except Exception as exc:
            log(f"Could not grant write access to {sub}: {exc}")
    cfg["_opt_shortcut"] = want_shortcut
    cfg["_opt_desktop"] = want_desktop
    if want_shortcut:
        log("Creating shortcuts …")
        create_shortcuts(cfg, dest)
    log("Registering uninstall entry …")
    register_uninstall(cfg, dest)
    if want_firewall and cfg.get("show_firewall"):
        log("Requesting Windows Firewall allowance (approve the prompt) …")
        request_firewall(cfg, dest)
    log("Done.")


class Wizard(tk.Tk):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.title(f"{cfg.get('display_name') or cfg['app_name']} Setup")
        self.geometry("560x440")
        self.minsize(520, 400)
        self.configure(bg=CREAM)
        self.resizable(False, False)
        try:
            icon = resource_path("icon.ico")
            if os.path.isfile(icon):
                self.iconbitmap(icon)
        except Exception:
            pass
        self._styles()
        self.page = 0
        self.dest_var = tk.StringVar(value=default_dest(cfg))
        self.opt_shortcut = tk.BooleanVar(value=True)
        self.opt_desktop = tk.BooleanVar(value=True)
        self.opt_firewall = tk.BooleanVar(value=True)
        self.opt_launch = tk.BooleanVar(value=True)
        self._build()
        self._show(0)

    def _styles(self):
        s = ttk.Style(self)
        try:
            s.theme_use("clam")
        except Exception:
            pass
        s.configure("TFrame", background=CREAM)
        s.configure("Header.TFrame", background=INK)
        s.configure("TLabel", background=CREAM, foreground="#111", font=("Segoe UI", 10))
        s.configure("Header.TLabel", background=INK, foreground="white", font=("Segoe UI", 17, "bold"))
        s.configure("Muted.TLabel", background=CREAM, foreground=MUTED, font=("Segoe UI", 9))
        s.configure("Accent.TButton", font=("Segoe UI", 10, "bold"), padding=(14, 8))
        s.configure("TButton", font=("Segoe UI", 10), padding=(12, 7))

    def _build(self):
        header = ttk.Frame(self, style="Header.TFrame")
        header.pack(fill="x")
        inner = ttk.Frame(header, style="Header.TFrame")
        inner.pack(anchor="w", padx=20, pady=13)
        ttk.Label(inner, text=(self.cfg.get("display_name") or self.cfg["app_name"]).upper(),
                  style="Header.TLabel").pack(anchor="w")
        ttk.Label(inner, text=f"Setup wizard · version {self.cfg.get('version', '')}",
                  style="Header.TLabel", font=("Segoe UI", 9)).pack(anchor="w", pady=(2, 0))
        self.body = ttk.Frame(self, padding=20)
        self.body.pack(fill="both", expand=True)
        nav = ttk.Frame(self, padding=(16, 12))
        nav.pack(fill="x", side="bottom")
        self.back_btn = ttk.Button(nav, text="‹ Back", command=self._back)
        self.back_btn.pack(side="left")
        self.next_btn = ttk.Button(nav, text="Next ›", style="Accent.TButton", command=self._next)
        self.next_btn.pack(side="right")
        self.cancel_btn = ttk.Button(nav, text="Cancel", command=self.destroy)
        self.cancel_btn.pack(side="right", padx=(0, 8))

    def _clear(self):
        for ch in self.body.winfo_children():
            ch.destroy()

    def _show(self, page):
        self.page = page
        self._clear()
        name = self.cfg.get("display_name") or self.cfg["app_name"]
        if page == 0:
            ttk.Label(self.body, text=f"Welcome to {name} Setup", font=("Segoe UI", 15, "bold")).pack(anchor="w")
            ttk.Label(self.body, text=self.cfg.get("welcome", ""), wraplength=480).pack(anchor="w", pady=(10, 0))
            ttk.Label(self.body, text=self.cfg.get("welcome2", ""), wraplength=480).pack(anchor="w", pady=(8, 0))
            ttk.Label(self.body, text="Click Next to continue.", style="Muted.TLabel").pack(anchor="w", pady=(16, 0))
            self.back_btn.configure(state="disabled")
            self.next_btn.configure(text="Next ›")
        elif page == 1:
            ttk.Label(self.body, text="Choose destination", font=("Segoe UI", 13, "bold")).pack(anchor="w")
            ttk.Label(self.body, text="The app will be installed into this folder (per-user, no admin needed):",
                      wraplength=480).pack(anchor="w", pady=(8, 0))
            row = ttk.Frame(self.body)
            row.pack(fill="x", pady=(10, 0))
            ttk.Entry(row, textvariable=self.dest_var).pack(side="left", fill="x", expand=True)
            ttk.Button(row, text="Browse…", command=self._browse).pack(side="left", padx=(8, 0))
            self.back_btn.configure(state="normal")
            self.next_btn.configure(text="Next ›")
        elif page == 2:
            ttk.Label(self.body, text="Options", font=("Segoe UI", 13, "bold")).pack(anchor="w")
            ttk.Checkbutton(self.body, text="Start Menu shortcut", variable=self.opt_shortcut).pack(anchor="w", pady=(12, 0))
            ttk.Checkbutton(self.body, text="Desktop shortcut", variable=self.opt_desktop).pack(anchor="w", pady=(4, 0))
            if self.cfg.get("show_firewall"):
                ttk.Checkbutton(self.body, text="Allow other PCs on this network to connect (Windows Firewall prompt)",
                                variable=self.opt_firewall).pack(anchor="w", pady=(4, 0))
            ttk.Checkbutton(self.body, text=f"Launch {name} after setup", variable=self.opt_launch).pack(anchor="w", pady=(4, 0))
            self.back_btn.configure(state="normal")
            self.next_btn.configure(text="Install")
        elif page == 3:
            ttk.Label(self.body, text="Installing…", font=("Segoe UI", 13, "bold")).pack(anchor="w")
            self.progress = ttk.Progressbar(self.body, mode="indeterminate")
            self.progress.pack(fill="x", pady=(14, 10))
            self.progress.start(12)
            self.log_text = tk.Text(self.body, height=10, font=("Consolas", 9))
            self.log_text.pack(fill="both", expand=True)
            self.back_btn.configure(state="disabled")
            self.next_btn.configure(state="disabled")
            self.after(150, self._run_install)
        else:
            ttk.Label(self.body, text="Installation complete", font=("Segoe UI", 15, "bold")).pack(anchor="w")
            ttk.Label(self.body, text=f"{name} has been installed to:\n{self.dest_var.get()}", wraplength=480).pack(anchor="w", pady=(10, 0))
            ttk.Label(self.body, text="Uninstall anytime from Windows Settings → Apps.",
                      style="Muted.TLabel").pack(anchor="w", pady=(10, 0))
            self.back_btn.configure(state="disabled")
            self.next_btn.configure(text="Finish", state="normal")
            self.next_btn.configure(command=self._finish)

    def _browse(self):
        chosen = filedialog.askdirectory(initialdir=self.dest_var.get() or os.path.expanduser("~"))
        if chosen:
            self.dest_var.set(chosen)

    def _back(self):
        if self.page > 0:
            self.next_btn.configure(command=self._next, state="normal")
            self._show(self.page - 1)

    def _next(self):
        if self.page < 3:
            self._show(self.page + 1)

    def _log(self, msg):
        try:
            self.log_text.insert("end", msg + "\n")
            self.log_text.see("end")
            self.update_idletasks()
        except Exception:
            pass

    def _run_install(self):
        try:
            install_to(self.cfg, self.dest_var.get().strip(),
                       want_shortcut=self.opt_shortcut.get(),
                       want_desktop=self.opt_desktop.get(),
                       want_firewall=self.opt_firewall.get(),
                       log=self._log)
        except Exception as exc:
            self._log(f"ERROR: {exc}")
            messagebox.showerror("Setup failed", str(exc), parent=self)
            self.destroy()
            return
        try:
            self.progress.stop()
        except Exception:
            pass
        self._show(4)

    def _finish(self):
        if self.opt_launch.get():
            exe = os.path.join(self.dest_var.get().strip(), self.cfg["exe_name"])
            try:
                subprocess.Popen([exe], cwd=os.path.dirname(exe))
            except Exception:
                pass
        self.destroy()


def main():
    ap = argparse.ArgumentParser(description="Weavewise setup wizard")
    ap.add_argument("--silent", action="store_true")
    ap.add_argument("--dest", default="")
    ap.add_argument("--no-shortcut", action="store_true")
    ap.add_argument("--no-desktop", action="store_true")
    ap.add_argument("--no-firewall", action="store_true")
    ap.add_argument("--launch", action="store_true")
    args = ap.parse_args()
    cfg = load_config()
    if args.silent:
        dest = args.dest or default_dest(cfg)
        install_to(cfg, dest,
                   want_shortcut=not args.no_shortcut,
                   want_desktop=not args.no_desktop,
                   want_firewall=not args.no_firewall)
        if args.launch:
            exe = os.path.join(dest, cfg["exe_name"])
            subprocess.Popen([exe], cwd=dest)
        return 0
    Wizard(cfg).mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
