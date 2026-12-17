"""Build the Weavewise Windows installers (GUI wizard setups).

Two setups are produced in ``installer\\Output\\``:

* ``Weavewise-Host-Setup.exe``   — GUI wizard for the Host System (native
  WebView2 shell + bundled Python server sidecar). Installs per-user to
  ``%LOCALAPPDATA%\\Programs\\WeavewiseHost``; the payload also bundles the
  current Client setup under ``client-update\\`` so Client PCs can
  self-update from the Host ("Check for updates" in the Client app).
* ``Weavewise-Client-Setup.exe`` — GUI wizard for client PCs; installs the
  small launcher to ``%LOCALAPPDATA%\\Programs\\WeavewiseClient``.

Each setup is a PyInstaller windowed exe (installer/gui_setup.py) embedding
payload.zip + wizard_config.json. The Host payload is assembled from:
  - the native shell: ``dotnet publish`` of native-shell/ (WebView2 forms
    app, self-contained single file) when the .NET SDK is available;
    otherwise the Tkinter desktop shell (weavewise_entry.py) as fallback;
  - the Python server sidecar onedir (weavewise_server_entry.py);
  - uninstall/firewall helper scripts.

Usage:  python installer\\build_installer.py [host|client|both] [--skip-app] [--skip-native]
"""
from __future__ import annotations

import ctypes
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INSTALLER_DIR = os.path.join(ROOT, "installer")
OUTPUT_DIR = os.path.join(INSTALLER_DIR, "Output")
VERSION = "1.8.0"

TARGETS = {
    "host": {
        "entry": "weavewise_server_entry.py",
        "app_name": "WeavewiseServer",          # PyInstaller sidecar name
        "setup_name": "Weavewise-Host-Setup.exe",
        "display": "Weavewise Host",
        "src": os.path.join(INSTALLER_DIR, "host"),
        "payload_scripts": ["uninstall.bat", "firewall.ps1", "firewall-setup.cmd"],
        "hidden": ["weavewise.seed", "weavewise.analytics", "weavewise.services"],
        "add_data": True,
        "native": True,
        "wizard": {
            "app_name": "WeavewiseHost",
            "display_name": "Weavewise Host",
            "program_files": True,
            "install_dir_name": "WeavewiseHost",
            "subdir": os.path.join("Programs", "WeavewiseHost"),
            "exe_name": "WeavewiseHost.exe",
            "server_exe": "WeavewiseServer.exe",
            "shortcut_name": "Weavewise Host",
            "description": "Weavewise Host - textile intelligence & ERP server",
            "uninstall_key": "WeavewiseHost",
            "show_firewall": True,
            "version": VERSION,
            "welcome": "This wizard installs the Weavewise Host System — the server that "
                       "holds your catalogue, demand intelligence and books for the whole office network.",
            "welcome2": "Other PCs connect with the free Weavewise Client (or the mobile app). "
                        "Your data stays in this folder and survives upgrades.",
        },
    },
    "client": {
        "entry": "weavewise_client_entry.py",
        "app_name": "WeavewiseClient",
        "setup_name": "Weavewise-Client-Setup.exe",
        "display": "Weavewise Client",
        "src": os.path.join(INSTALLER_DIR, "client"),
        "payload_scripts": ["uninstall.bat"],
        "hidden": [],
        "add_data": False,
        "native": False,
        "wizard": {
            "app_name": "WeavewiseClient",
            "display_name": "Weavewise Client",
            "program_files": True,
            "install_dir_name": "WeavewiseClient",
            "subdir": os.path.join("Programs", "WeavewiseClient"),
            "exe_name": "WeavewiseClient.exe",
            "shortcut_name": "Weavewise Client",
            "description": "Weavewise Client - connects to the Weavewise Host on your network",
            "uninstall_key": "WeavewiseClient",
            "show_firewall": False,
            "version": VERSION,
            "welcome": "This wizard installs the Weavewise Client — an app window (not your "
                       "browser) that connects this PC to your Weavewise Host over the office network.",
            "welcome2": "No data is stored on this PC. Sign in with the same account you use "
                        "on the Host. Browser access is revoked — Weavewise on this PC runs only "
                        "from this app. Later updates arrive via 'Check for updates' in the app.",
        },
    },
}

# PyInstaller staging in temp space: avoids OneDrive sync locks and paths
# with spaces (aapt2-style tooling and some installers dislike spaces).
WORK_DIR = os.path.join(tempfile.gettempdir(), "wwsetup-build")


def short_path(path: str) -> str:
    if os.name != "nt":
        return path
    buf = ctypes.create_unicode_buffer(4096)
    n = ctypes.windll.kernel32.GetShortPathNameW(path, buf, 4096)
    return buf.value if n else path


def build_pyinstaller_app(key: str, cfg: dict, entry: str, app_name: str) -> str:
    """One-dir PyInstaller build into temp; returns the app folder path."""
    base_tmp = short_path(WORK_DIR)
    dist_dir = os.path.join(base_tmp, "dist-" + key + "-" + app_name.lower())
    app_dir = os.path.join(dist_dir, app_name)
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--windowed", "--onedir",
        "--name", app_name,
        "--icon", os.path.join(ROOT, "web", "icon.ico"),
        "--distpath", dist_dir,
        "--workpath", os.path.join(base_tmp, "pywork-" + key + "-" + app_name.lower()),
        os.path.join(ROOT, entry),
    ]
    if cfg["add_data"]:
        cmd[3:3] = ["--add-data", os.path.join(ROOT, "web") + ";web"]
    if key == "client":
        cmd[3:3] = ["--collect-all", "pystray"]
    for hidden in cfg["hidden"]:
        cmd[3:3] = ["--hidden-import", hidden]
    print(f"[{key}] Building app ({app_name} from {entry}) ...")
    subprocess.run(cmd, cwd=ROOT, check=True)
    if not os.path.isfile(os.path.join(app_dir, app_name + ".exe")):
        raise SystemExit(f"PyInstaller output missing: {app_dir}")
    return app_dir


def build_native_shell(work: str, csproj_rel: str, exe_name: str):
    """Publish a C# WebView2 shell (Host or Client). Returns publish dir or
    None if the .NET SDK is unavailable (caller falls back to Tkinter)."""
    tag = exe_name[:-4].lower()
    dotnet = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"
    if not os.path.isfile(dotnet):
        print(f"[{tag}] .NET SDK not found - falling back to Tkinter shell")
        return None
    out_dir = os.path.join(work, "native-publish-" + tag)
    # NOTE: multi-file self-contained (NOT single-file): WebView2Loader.dll
    # must sit beside the exe for WebView2 init to succeed on target machines.
    cmd = [dotnet, "publish", os.path.join(ROOT, csproj_rel),
           "-c", "Release", "-r", "win-x64", "--self-contained", "true",
           "-o", out_dir]
    print(f"[{tag}] Publishing native WebView2 shell (dotnet) ...")
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1")
    r = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800)
    if r.returncode != 0:
        print((r.stdout or "")[-1500:])
        print((r.stderr or "")[-1500:])
        raise SystemExit(f"[{tag}] native shell publish FAILED")
    exe = os.path.join(out_dir, exe_name)
    if not os.path.isfile(exe):
        raise SystemExit(f"Native shell exe missing: {exe}")
    print(f"[{tag}] native shell published: {exe} ({os.path.getsize(exe) / 1e6:.1f} MB)")
    return out_dir


def assemble_payload(key: str, cfg: dict, stage_app: str, native_dir, sidecar_dir):
    """Assemble thefolder that becomes AppDir contents (payload.zip)."""
    if os.path.isdir(stage_app):
        shutil.rmtree(stage_app)
    os.makedirs(stage_app)
    if key == "host" and native_dir:
        for item in os.listdir(native_dir):
            if item.endswith(".pdb"):
                continue
            src = os.path.join(native_dir, item)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(stage_app, item))
            else:
                shutil.copy2(src, os.path.join(stage_app, item))
        shutil.copytree(sidecar_dir, os.path.join(stage_app, "server"))
    else:
        # classic layout: app folder contents at payload root
        app_src = sidecar_dir
        for item in os.listdir(app_src):
            src = os.path.join(app_src, item)
            if os.path.isdir(src):
                shutil.copytree(src, os.path.join(stage_app, item))
            else:
                shutil.copy2(src, os.path.join(stage_app, item))
    for name in cfg["payload_scripts"]:
        shutil.copy2(os.path.join(cfg["src"], name), os.path.join(stage_app, name))
    if key == "host":
        client_setup = os.path.join(OUTPUT_DIR, TARGETS["client"]["setup_name"])
        if os.path.isfile(client_setup):
            upd_dir = os.path.join(stage_app, "client-update")
            os.makedirs(upd_dir, exist_ok=True)
            shutil.copy2(client_setup, os.path.join(upd_dir, "Weavewise-Client-Setup.exe"))
            print(f"[host] bundled client setup for in-app updates ({os.path.getsize(client_setup) / 1e6:.1f} MB)")
        else:
            print("[host] WARNING: no client setup yet - payload lacks bundled client update "
                  "(build client first for in-app updates).")


def zip_payload(stage_app: str, payload_zip: str) -> None:
    print(f"Zipping payload -> {payload_zip}")
    with zipfile.ZipFile(payload_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for base, _dirs, files in os.walk(stage_app):
            for fname in files:
                full = os.path.join(base, fname)
                zf.write(full, os.path.relpath(full, stage_app))
    print(f"Payload zip: {os.path.getsize(payload_zip) / 1e6:.1f} MB")


def build_gui_setup(key: str, cfg: dict, stage: str, native_dir) -> str:
    """Package payload.zip + wizard_config.json into the GUI setup exe."""
    base_tmp = short_path(WORK_DIR)
    dist_dir = os.path.join(base_tmp, "guidist-" + key)
    work_dir = os.path.join(base_tmp, "guiwork-" + key)
    config_path = os.path.join(stage, "wizard_config.json")
    payload_zip = os.path.join(stage, "payload.zip")
    setup_base = cfg["setup_name"][:-4]  # strip .exe
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--windowed", "--onefile",
        "--uac-admin",
        "--name", setup_base,
        "--icon", os.path.join(ROOT, "web", "icon.ico"),
        "--add-data", payload_zip + ";.",
        "--add-data", config_path + ";.",
        "--add-data", os.path.join(ROOT, "web", "icon.ico") + ";.",
        "--distpath", dist_dir,
        "--workpath", work_dir,
        os.path.join(INSTALLER_DIR, "gui_setup.py"),
    ]
    print(f"[{key}] Building GUI installer ({setup_base}) ...")
    subprocess.run(cmd, cwd=ROOT, check=True)
    built = os.path.join(dist_dir, setup_base + ".exe")
    if not os.path.isfile(built):
        raise SystemExit(f"GUI setup output missing: {built}")
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    final = os.path.join(OUTPUT_DIR, cfg["setup_name"])
    shutil.copy2(built, final)
    print(f"[{key}] Built: {final} ({os.path.getsize(final) / 1e6:.1f} MB)")
    return final


def build_target(key: str, cfg: dict, skip_app: bool, skip_native: bool) -> str:
    work = short_path(os.path.join(WORK_DIR, key))
    stage = os.path.join(work, "stage")
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(stage)
    stage_app = os.path.join(stage, "app")

    native_dir = None
    if key == "host":
        if skip_app:
            sidecar_dir = os.path.join(ROOT, "dist", "WeavewiseServer")
            if not os.path.isfile(os.path.join(sidecar_dir, "WeavewiseServer.exe")):
                raise SystemExit("--skip-app given but dist\\WeavewiseServer not found")
        else:
            sidecar_dir = build_pyinstaller_app(key, cfg, cfg["entry"], cfg["app_name"])
        if not skip_native:
            native_dir = build_native_shell(
                work, os.path.join("native-shell", "WeavewiseHost.csproj"), "WeavewiseHost.exe")
        if not native_dir:
            print("[host] fallback: building Tkinter desktop shell instead of native shell")
            if not skip_app:
                sidecar_dir = build_pyinstaller_app(
                    key, cfg, "weavewise_entry.py", "WeavewiseHost")
                # classic layout expects app contents at payload root
                assemble_payload(key, cfg, stage_app, None, sidecar_dir)
            else:
                assemble_payload(key, cfg, stage_app, None, sidecar_dir)
        else:
            assemble_payload(key, cfg, stage_app, native_dir, sidecar_dir)
    else:
        # Client = native WebView2 app window (like the Host), with the
        # Tkinter launcher as fallback when the .NET SDK is unavailable.
        native_dir = None
        if not skip_app and not skip_native:
            native_dir = build_native_shell(
                work, os.path.join("native-client", "WeavewiseClient.csproj"), "WeavewiseClient.exe")
        if native_dir:
            assemble_payload(key, cfg, stage_app, None, native_dir)
        else:
            if skip_app:
                app_dir = os.path.join(ROOT, "dist", cfg["app_name"])
                if not os.path.isfile(os.path.join(app_dir, cfg["app_name"] + ".exe")):
                    raise SystemExit(f"--skip-app given but {app_dir} not found")
            else:
                app_dir = build_pyinstaller_app(key, cfg, cfg["entry"], cfg["app_name"])
            assemble_payload(key, cfg, stage_app, None, app_dir)

    payload_zip = os.path.join(stage, "payload.zip")
    zip_payload(stage_app, payload_zip)
    with open(os.path.join(stage, "wizard_config.json"), "w", encoding="utf-8") as fh:
        json.dump(cfg["wizard"], fh, indent=2)
    final = build_gui_setup(key, cfg, stage, native_dir)
    shutil.rmtree(work, ignore_errors=True)
    base_tmp = short_path(WORK_DIR)
    for d in (os.path.join(base_tmp, "dist-" + key + "-" + cfg["app_name"].lower()),
              os.path.join(base_tmp, "pywork-" + key + "-" + cfg["app_name"].lower()),
              os.path.join(base_tmp, "guidist-" + key),
              os.path.join(base_tmp, "guiwork-" + key)):
        shutil.rmtree(d, ignore_errors=True)
    return final


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    skip_app = "--skip-app" in sys.argv
    skip_native = "--skip-native" in sys.argv
    which = args[0].lower() if args else "both"
    if which == "both":
        keys = ["client", "host"]  # client first so Host payload can bundle its setup
    elif which in TARGETS:
        keys = [which]
    else:
        print("usage: build_installer.py [host|client|both] [--skip-app] [--skip-native]")
        return 2
    built = []
    for key in keys:
        built.append(build_target(key, TARGETS[key], skip_app, skip_native))
    print("\nDone:")
    for path in built:
        print(f"  {path} ({os.path.getsize(path) / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
