#!/usr/bin/env python3
"""NeuGI MotherShip desktop shell (stdlib only, honest scope).

What this is: a native-window launcher for the existing loopback
workspace. It starts the same token-gated MotherShip app server on
127.0.0.1 (ephemeral port by default), waits until it answers, then
opens it in a chromeless app-mode window of a Chromium-family
browser already installed on the machine (Chrome, Edge, Brave,
Chromium), with an isolated browser profile so MotherShip behaves
like its own desktop app instead of a tab in the user's browser.
When no Chromium-family browser is found it falls back to the
default browser and says so.

What this is NOT: not Electron, not Tauri, not a native IDE, not
signed or notarized. It adds no dependency beyond the Python
standard library and the browser the user already has. The honest
claim for the submission package is "desktop shell over the local
workspace", never "native desktop IDE". See DESKTOP.md.

Usage:
  python3 mothership_desktop.py                 # open the window
  python3 mothership_desktop.py --workspace .   # with the editor
  python3 mothership_desktop.py --check         # doctor-style probe
  python3 mothership_desktop.py --dry-run       # print the plan, launch nothing
  python3 mothership_desktop.py shortcut --out DIR   # OS shortcut files

Security posture is inherited, not weakened: the server still binds
loopback only, every API call still needs the per-run token printed
once here, and the isolated browser profile lives under the
MotherShip home folder. The token is never written to disk by this
module and never put in the window URL.
"""
import argparse
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser

APP_NAME = "NeuGI MotherShip"
WINDOW_SIZE = "1440,920"

# Chromium-family browsers that support --app=<url> chromeless
# windows. Order is preference, not a claim any of them exists.
_BROWSER_COMMANDS = (
    "google-chrome", "google-chrome-stable", "chromium",
    "chromium-browser", "microsoft-edge", "microsoft-edge-stable",
    "brave-browser", "brave", "chrome", "msedge",
)
_BROWSER_PATHS = {
    "Darwin": (
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ),
    "Windows": (
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe",
    ),
}


def default_home():
    env = os.environ.get("NEUGI_MOTHERSHIP_HOME")
    if env:
        return pathlib.Path(env).expanduser()
    return pathlib.Path.home() / ".neugi-mothership"


def find_browser(system=None, which=shutil.which, exists=None):
    """Return (path, kind) for an app-mode browser, or (None, None)."""
    system = system or platform.system()
    exists = exists or (lambda p: pathlib.Path(p).is_file())
    for command in _BROWSER_COMMANDS:
        found = which(command)
        if found:
            return found, "app-mode"
    for candidate in _BROWSER_PATHS.get(system, ()):
        if exists(candidate):
            return candidate, "app-mode"
    return None, None


def window_command(browser, url, profile_dir):
    """Chromeless app-mode window command for a Chromium browser."""
    return [
        browser,
        f"--app={url}",
        f"--window-size={WINDOW_SIZE}",
        f"--user-data-dir={profile_dir}",
        "--no-first-run",
        "--no-default-browser-check",
        "--disable-features=Translate",
    ]


def plan(home=None, workspace=None, port=0, system=None,
         which=shutil.which, exists=None):
    """Describe exactly what a launch would do, launching nothing."""
    home = pathlib.Path(home).expanduser() if home else default_home()
    browser, kind = find_browser(system=system, which=which,
                                 exists=exists)
    url = f"http://127.0.0.1:{port or '<ephemeral>'}/app.html"
    profile = home / "desktop-profile"
    return {
        "app": APP_NAME,
        "kind": "desktop shell over loopback workspace",
        "native_ide": False,
        "signed": False,
        "bind": "127.0.0.1",
        "port": port or "ephemeral",
        "url": url,
        "workspace": str(workspace) if workspace else None,
        "browser": browser,
        "window": kind or "default-browser-fallback",
        "command": (window_command(browser, url, profile)
                    if browser else None),
        "profile_dir": str(profile),
        "token": "per-run, printed once, never in URL or on disk",
    }


def _wait_ready(url, timeout=15.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except Exception as exc:  # server still starting
            last = exc
        time.sleep(0.1)
    raise RuntimeError(f"desktop shell: {url} never answered: {last}")


def launch(home=None, workspace=None, port=0, seconds=None,
           opener=None, system=None):
    """Start the loopback app and open its desktop window.

    ``opener`` is a test seam: callable(command_or_url, kind).
    Returns a measured report dict. With ``seconds`` set the server
    stops after that long (testing); otherwise it serves until
    Ctrl-C, like ``neugi-mothership app``.
    """
    from mothership_v065.app_server import MotherShipApp, make_server

    home = pathlib.Path(home).expanduser() if home else default_home()
    started = time.monotonic()
    app = MotherShipApp(home, workspace_root=workspace)
    server = make_server(app, port=port)
    bound = server.server_address[1]
    url = f"http://127.0.0.1:{bound}/app.html"
    thread = threading.Thread(target=server.serve_forever,
                              kwargs={"poll_interval": 0.1},
                              daemon=True)
    thread.start()
    try:
        _wait_ready(url)
        ready_s = time.monotonic() - started
        browser, kind = find_browser(system=system)
        profile = home / "desktop-profile"
        if browser:
            command = window_command(browser, url, profile)
            if opener is not None:
                opener(command, "app-mode")
            else:
                profile.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(command,
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
            window = "app-mode"
        else:
            if opener is not None:
                opener(url, "default-browser-fallback")
            else:
                webbrowser.open(url)
            window = "default-browser-fallback"
        print(f"{APP_NAME} desktop shell: {url}", flush=True)
        print(f"Window: {window}"
              + (f" ({browser})" if browser else
                 " (no Chromium-family browser found)"), flush=True)
        print(f"Local token (paste once in Settings): {app.token}",
              flush=True)
        print("Loopback only, unsigned desktop shell, not a native "
              "IDE. Ctrl-C stops.", flush=True)
        if seconds:
            time.sleep(seconds)
        else:
            while thread.is_alive():
                thread.join(0.5)
        return {"url": url, "port": bound, "window": window,
                "browser": browser, "ready_s": round(ready_s, 3),
                "bind": "127.0.0.1", "native_ide": False,
                "signed": False}
    except KeyboardInterrupt:
        return {"url": url, "port": bound, "window": "interrupted",
                "browser": None, "ready_s": None,
                "bind": "127.0.0.1", "native_ide": False,
                "signed": False}
    finally:
        server.shutdown()
        server.server_close()


def check(home=None, system=None, which=shutil.which, exists=None):
    """Doctor-style probe: what a desktop launch can rely on here."""
    here = pathlib.Path(__file__).resolve().parent
    browser, kind = find_browser(system=system, which=which,
                                 exists=exists)
    icons = {name: (here / "assets" / name).is_file() for name in (
        "neugi-mothership-icon-512.png", "favicon.ico")}
    return {
        "app": APP_NAME,
        "python": platform.python_version(),
        "python_ok": sys.version_info >= (3, 10),
        "system": system or platform.system(),
        "browser": browser,
        "window": kind or "default-browser-fallback",
        "icons": icons,
        "home": str(pathlib.Path(home).expanduser()
                    if home else default_home()),
        "native_ide": False,
        "signed": False,
        "dependencies": "python standard library only",
    }


def _write_new(path, text, force=False):
    if path.exists() and not force:
        raise FileExistsError(
            f"{path} already exists; pass --force to replace it")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def shortcut_files(out_dir, package_dir=None, python=None,
                   system=None, force=False):
    """Write OS shortcut files that launch the desktop shell.

    Linux: a .desktop entry. Windows: a .bat launcher plus a
    PowerShell snippet that creates a Start Menu shortcut (the
    stdlib cannot write .lnk files, and this module does not
    pretend otherwise). macOS: an unsigned .app bundle skeleton
    (Info.plist + launcher script); Gatekeeper will warn because
    signing is deferred, and the generated README says so.
    Returns the list of written paths.
    """
    out = pathlib.Path(out_dir).expanduser()
    package = pathlib.Path(package_dir).expanduser() if package_dir \
        else pathlib.Path(__file__).resolve().parent
    python = python or sys.executable
    system = system or platform.system()
    shell_py = package / "mothership_desktop.py"
    icon = package / "assets" / "neugi-mothership-icon-512.png"
    written = []
    if system == "Linux":
        entry = (
            "[Desktop Entry]\n"
            "Type=Application\n"
            f"Name={APP_NAME}\n"
            "Comment=Local agent workspace desktop shell "
            "(loopback, unsigned)\n"
            f'Exec="{python}" "{shell_py}"\n'
            f"Icon={icon}\n"
            "Terminal=false\n"
            "Categories=Development;\n"
            "StartupWMClass=NeuGI MotherShip\n")
        written.append(_write_new(
            out / "neugi-mothership.desktop", entry, force))
    elif system == "Windows":
        bat = ("@echo off\r\n"
               f'"{python}" "{shell_py}" %*\r\n')
        written.append(_write_new(
            out / "NeuGI MotherShip.bat", bat, force))
        ps1 = (
            "# Creates a Start Menu shortcut for NeuGI MotherShip.\n"
            "# Unsigned desktop shell; SmartScreen may warn.\n"
            "$shell = New-Object -ComObject WScript.Shell\n"
            "$link = $shell.CreateShortcut("
            "\"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\"
            "Programs\\NeuGI MotherShip.lnk\")\n"
            f"$link.TargetPath = '{python}'\n"
            f"$link.Arguments = '\"{shell_py}\"'\n"
            f"$link.IconLocation = '{package / 'assets' / 'favicon.ico'}'\n"
            "$link.Save()\n")
        written.append(_write_new(
            out / "install-start-menu-shortcut.ps1", ps1, force))
    elif system == "Darwin":
        app = out / "NeuGI MotherShip.app"
        plist = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<plist version="1.0"><dict>\n'
            "<key>CFBundleName</key><string>NeuGI MotherShip</string>\n"
            "<key>CFBundleIdentifier</key>"
            "<string>com.neugi.mothership</string>\n"
            "<key>CFBundleExecutable</key><string>launcher</string>\n"
            "<key>CFBundlePackageType</key><string>APPL</string>\n"
            "</dict></plist>\n")
        launcher = ("#!/bin/sh\n"
                    f'exec "{python}" "{shell_py}" "$@"\n')
        written.append(_write_new(
            app / "Contents" / "Info.plist", plist, force))
        path = _write_new(
            app / "Contents" / "MacOS" / "launcher", launcher, force)
        path.chmod(0o755)
        written.append(path)
    else:
        raise ValueError(f"unsupported system for shortcuts: {system}")
    note = (
        f"{APP_NAME} desktop shell shortcut.\n"
        "Unsigned: Windows SmartScreen and macOS Gatekeeper may "
        "warn; signing is deferred and not claimed.\n"
        "The shell opens the loopback workspace in a chromeless "
        "app-mode window. It is not a native IDE.\n")
    written.append(_write_new(out / "DESKTOP-SHORTCUT.txt", note,
                              force))
    return written


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="NeuGI MotherShip desktop shell: chromeless "
                    "app-mode window over the loopback workspace "
                    "(unsigned, not a native IDE).")
    parser.add_argument("--home", default=None)
    parser.add_argument("--workspace", default=None,
                        help="open this folder in the confined "
                             "editor")
    parser.add_argument("--port", type=int, default=0,
                        help="loopback port (0 = ephemeral)")
    parser.add_argument("--seconds", type=float, default=None,
                        help="stop after N seconds (testing)")
    parser.add_argument("--check", action="store_true",
                        help="probe browser/icons/python, launch "
                             "nothing")
    parser.add_argument("--dry-run", action="store_true",
                        help="print the launch plan as JSON")
    sub = parser.add_subparsers(dest="command")
    sc = sub.add_parser("shortcut",
                        help="write OS shortcut files")
    sc.add_argument("--out", required=True)
    sc.add_argument("--force", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "shortcut":
        try:
            written = shortcut_files(args.out, force=args.force)
        except (FileExistsError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        for path in written:
            print(path)
        return 0
    if args.check:
        print(json.dumps(check(home=args.home), indent=1))
        return 0
    if args.dry_run:
        print(json.dumps(plan(home=args.home,
                              workspace=args.workspace,
                              port=args.port), indent=1))
        return 0
    report = launch(home=args.home, workspace=args.workspace,
                    port=args.port, seconds=args.seconds)
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
