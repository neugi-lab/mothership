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

What this is NOT: not a native IDE, not signed or notarized. It
adds no dependency beyond the Python standard library and the
browser the user already has. A separate Tauri v2 shell lives in
src-tauri/ and is built unsigned by CI (see docs/DESKTOP.md); this
module is the shell that works today on every OS from the Python
install alone. The honest claim is "desktop shell over the local
workspace", never "native desktop IDE".

Usage:
  python3 mothership_desktop.py                 # open the window
  python3 mothership_desktop.py --workspace .   # with the editor
  python3 mothership_desktop.py --check         # doctor-style probe
  python3 mothership_desktop.py --dry-run       # print the plan, launch nothing
  python3 mothership_desktop.py --detach        # open detached, return at once
  python3 mothership_desktop.py shortcut --out DIR   # OS shortcut files
  python3 mothership_desktop.py install-shortcut     # shortcut, standard OS place

Security posture is inherited, not weakened: the server still binds
loopback only, every API call still needs the per-run token. The launcher
passes a single-use connect code (20 s on this auto-open
path; printed manual links keep 120 s) once in the URL fragment
(#connect=...), which browsers never send to the server or write to
server logs; the UI exchanges it for the token over loopback, moves the
token to tab sessionStorage, and scrubs the fragment immediately. The
token itself never enters the browser command line, is never printed
to this terminal, and is never written to disk by this module.
"""
import argparse
import contextlib
import json
import os
import pathlib
import platform
import shutil
import subprocess
import sys
import threading
import time
import webbrowser

from mothership_http_transport import open_credential

try:
    from version import __version__
except ImportError:  # pragma: no cover - packaged tree has it
    # version.py is the one owner; never lie with a stale
    # hardcoded version when it is missing.
    __version__ = "unknown"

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
    # One home contract everywhere (reaudit P1-2).
    env = (os.environ.get("NEUGI_MOTHERSHIP_HOME")
           or os.environ.get("NEUGI_HOME"))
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
        "token": "per-run; single-use connect-code fragment "
                 "handoff to UI, token never in argv, "
                 "terminal, or on disk",
    }


def _wait_ready(url, timeout=15.0):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            # Loopback probe: proxy env must not reroute it.
            with open_credential(url, timeout=2) as resp:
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
    from mothership_app.app_server import (
        CONNECT_CODE_AUTO_TTL_SECONDS, MotherShipApp,
        make_server)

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
    # SIGTERM stops the server gracefully (finally below
    # closes app state), same as Ctrl-C; shutdown() runs
    # off the serve_forever thread.
    from mothership_process import sigterm_graceful

    def _on_sigterm(signum=None):
        import signal as _signal
        os.write(1, (_signal.Signals(signum).name
                    if signum is not None else "SIGTERM")
                    .encode() + b" received; shutting down "
                    b"gracefully (state is saved).\n")
        threading.Thread(target=server.shutdown,
                         daemon=True).start()

    _sigterm_stack = contextlib.ExitStack()
    _sigterm_stack.enter_context(sigterm_graceful(_on_sigterm))
    try:
        _wait_ready(url)
        ready_s = time.monotonic() - started
        browser, kind = find_browser(system=system)
        profile = home / "desktop-profile"
        # Mint at handoff, not at startup: the code does
        # not exist (so cannot be read from argv or raced)
        # while the server starts and a browser is found,
        # and none of that time eats the 20 s window the
        # browser cold start actually needs.
        open_url = (
            f"{url}#connect="
            f"{app.mint_connect_code(ttl=CONNECT_CODE_AUTO_TTL_SECONDS, purpose='app')}")
        # Handoff is not connection (lane B P2, 21 Dec
        # 2026: this printed "Connected automatically"
        # even with no browser found). The launcher can
        # only prove it handed the single-use code to a
        # window/opener; the exchange happens in the page
        # and is not verified here, so neither the copy
        # nor the report may claim connected.
        handed_off = False
        if browser:
            command = window_command(browser, open_url, profile)
            if opener is not None:
                opener(command, "app-mode")
                handed_off = True
            else:
                profile.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(command,
                                 stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL)
                handed_off = True
            window = "app-mode"
        else:
            if opener is not None:
                opener(open_url, "default-browser-fallback")
                handed_off = True
            else:
                handed_off = bool(webbrowser.open(open_url))
            window = "default-browser-fallback"
        print(f"{APP_NAME} desktop shell: {url}", flush=True)
        print(f"Window: {window}"
              + (f" ({browser})" if browser else
                 " (no Chromium-family browser found)"), flush=True)
        if handed_off:
            print("Connect code handed to the window; the "
                  "page exchanges it over loopback when it "
                  "loads (connection not verified by this "
                  "launcher; the token is never printed).",
                  flush=True)
        else:
            print("No browser window opened, so nothing "
                  "connected. Install a Chromium-family "
                  "browser or run the app command and open "
                  "its printed link instead.", flush=True)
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
                "signed": False, "connected": False,
                "connect_code_handed_off": handed_off}
    except KeyboardInterrupt:
        return {"url": url, "port": bound, "window": "interrupted",
                "browser": None, "ready_s": None,
                "bind": "127.0.0.1", "native_ide": False,
                "signed": False, "connected": False,
                "connect_code_handed_off": False}
    finally:
        server.shutdown()
        server.server_close()
        app.close()
        _sigterm_stack.close()


def check(home=None, system=None, which=shutil.which, exists=None):
    """Doctor-style probe: what a desktop launch can rely on here."""
    here = pathlib.Path(__file__).resolve().parent
    browser, kind = find_browser(system=system, which=which,
                                 exists=exists)
    icons = {name: (here / "assets" / name).is_file() for name in (
        "neugi-mothership-icon-512.png", "favicon.ico")}
    try:
        target = shortcut_target(system=system)
        shortcut = {"path": str(target["path"]),
                    "kind": target["kind"],
                    "installed": target["path"].exists()}
    except ValueError:
        shortcut = None
    return {
        "app": APP_NAME,
        "python": platform.python_version(),
        "python_ok": sys.version_info >= (3, 10),
        "system": system or platform.system(),
        "browser": browser,
        "window": kind or "default-browser-fallback",
        "icons": icons,
        "shortcut": shortcut,
        "tauri_shell": {
            "scaffold": (here / "src-tauri" / "tauri.conf.json")
            .is_file(),
            "built_here": False,
            "note": "native Tauri binaries are built unsigned "
                    "by CI (.github/workflows/desktop.yml); "
                    "signing/notarization deferred",
        },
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
    path.write_text(text, encoding="utf-8", newline="\n")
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
        written.append(_write_new(
            out / "neugi-mothership.desktop",
            _linux_entry(python, shell_py, icon), force))
    elif system == "Windows":
        written.append(_write_new(
            out / "NeuGI MotherShip.bat",
            _windows_bat(python, shell_py), force))
        ps1 = (
            "# Creates a Start Menu shortcut for NeuGI MotherShip.\n"
            "# Unsigned desktop shell; SmartScreen may warn.\n"
            "$shell = New-Object -ComObject WScript.Shell\n"
            "$link = $shell.CreateShortcut("
            "\"$env:APPDATA\\Microsoft\\Windows\\Start Menu\\"
            "Programs\\NeuGI MotherShip.lnk\")\n"
            f"$link.TargetPath = '{python}'\n"
            f"$link.Arguments = '-X utf8 \"{shell_py}\"'\n"
            f"$link.IconLocation = '{package / 'assets' / 'favicon.ico'}'\n"
            "$link.Save()\n")
        written.append(_write_new(
            out / "install-start-menu-shortcut.ps1", ps1, force))
    elif system == "Darwin":
        written.extend(_write_mac_bundle(
            out / "NeuGI MotherShip.app", package, python,
            shell_py, force))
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


def shortcut_target(system=None, home=None, environ=None):
    """Standard per-user shortcut location for this OS.

    Linux: XDG applications folder. Windows: Start Menu Programs
    (a real .lnk when PowerShell COM is available). macOS: the
    per-user ~/Applications bundle folder. ``home``/``environ``
    are test seams; production reads the real home/environment.
    Returns {"path", "kind", "system"}; creates nothing.
    """
    system = system or platform.system()
    environ = os.environ if environ is None else environ
    home = pathlib.Path(home).expanduser() if home \
        else pathlib.Path.home()
    if system == "Linux":
        xdg = environ.get("XDG_DATA_HOME", "").strip()
        base = pathlib.Path(xdg).expanduser() if xdg \
            else home / ".local" / "share"
        return {"path": base / "applications"
                / "neugi-mothership.desktop",
                "kind": "xdg-desktop-entry", "system": system,
                "icon_dir": base / "icons" / "hicolor"
                / "512x512" / "apps"}
    if system == "Windows":
        appdata = environ.get("APPDATA", "").strip()
        base = pathlib.Path(appdata) if appdata \
            else home / "AppData" / "Roaming"
        return {"path": base / "Microsoft" / "Windows"
                / "Start Menu" / "Programs"
                / "NeuGI MotherShip.lnk",
                "kind": "start-menu-lnk", "system": system}
    if system == "Darwin":
        return {"path": home / "Applications"
                / "NeuGI MotherShip.app",
                "kind": "macos-app-bundle", "system": system}
    raise ValueError(f"unsupported system for shortcuts: {system}")


def _linux_entry(python, shell_py, icon):
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "Comment=Local agent workspace desktop shell "
        "(loopback, unsigned)\n"
        f'Exec=env PYTHONUTF8=1 "{python}" "{shell_py}"\n'
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=Development;\n"
        "StartupWMClass=NeuGI MotherShip\n")


def _windows_bat(python, shell_py):
    return (f'@echo off\r\nset PYTHONUTF8=1\r\n'
            f'"{python}" "{shell_py}" %*\r\n')


def _write_mac_bundle(app, package, python, shell_py, force):
    """Unsigned .app bundle: plist, launcher, icon when present."""
    written = []
    # CFBundleIconFile wants an .icns; a PNG there is
    # ignored by Finder. Prefer the Tauri icon set's icns,
    # fall back to the PNG only when no icns ships.
    icns_src = package / "src-tauri" / "icons" / "icon.icns"
    png_src = package / "assets" / "neugi-mothership-icon-512.png"
    if icns_src.is_file():
        icon_src, icon_name = icns_src, "icon.icns"
    elif png_src.is_file():
        icon_src, icon_name = png_src, "icon.png"
    else:
        icon_src, icon_name = png_src, "icon.png"
    icon_key = ""
    if icon_src.is_file():
        icon_key = ("<key>CFBundleIconFile</key>"
                    f"<string>{icon_name}</string>\n")
    plist = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<plist version="1.0"><dict>\n'
        "<key>CFBundleName</key><string>NeuGI MotherShip</string>\n"
        "<key>CFBundleDisplayName</key>"
        "<string>NeuGI MotherShip</string>\n"
        "<key>CFBundleIdentifier</key>"
        "<string>com.neugi.mothership</string>\n"
        "<key>CFBundleExecutable</key><string>launcher</string>\n"
        "<key>CFBundlePackageType</key><string>APPL</string>\n"
        "<key>CFBundleShortVersionString</key>"
        f"<string>{__version__}</string>\n"
        "<key>NSHighResolutionCapable</key><true/>\n"
        f"{icon_key}"
        "</dict></plist>\n")
    launcher = ("#!/bin/sh\n"
                "PYTHONUTF8=1\n"
                "export PYTHONUTF8\n"
                f'exec "{python}" "{shell_py}" "$@"\n')
    written.append(_write_new(
        app / "Contents" / "Info.plist", plist, force))
    path = _write_new(
        app / "Contents" / "MacOS" / "launcher", launcher, force)
    path.chmod(0o755)
    written.append(path)
    if icon_src.is_file():
        icon_dst = app / "Contents" / "Resources" / icon_name
        icon_dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icon_src, icon_dst)
        written.append(icon_dst)
    return written


def _valid_lnk(path):
    """True for a real Windows .lnk (header size + CLSID)."""
    try:
        data = pathlib.Path(path).read_bytes()[:20]
    except OSError:
        return False
    return len(data) == 20 and data[:4] == b"L\x00\x00\x00" \
        and data[4:20] == bytes.fromhex(
            "0114020000000000c000000000000046")


def install_shortcut(package_dir=None, python=None, system=None,
                     home=None, environ=None, which=shutil.which,
                     runner=None):
    """Install the shortcut where the OS expects it, idempotently.

    Overwrites our own previous shortcut (reinstall/upgrade must
    repoint it at the new app folder). Windows prefers a real
    Start Menu .lnk created through PowerShell COM, with the
    paths passed as environment variables so they are data, never
    script text; when PowerShell is missing or the COM call
    fails, it falls back to a .bat in the same Start Menu folder
    and says so in the report. ``runner``/``which`` are test
    seams. Raises OSError/ValueError on real failure; callers
    (the installer) turn that into a warning, never a failed
    install.
    """
    package = pathlib.Path(package_dir).expanduser() \
        if package_dir else pathlib.Path(__file__).resolve().parent
    python = python or sys.executable
    target = shortcut_target(system=system, home=home,
                             environ=environ)
    system = target["system"]
    shell_py = package / "mothership_desktop.py"
    icon = package / "assets" / "neugi-mothership-icon-512.png"
    if system == "Linux":
        icon_value = str(icon)
        written = []
        if icon.is_file():
            icon_dst = target["icon_dir"] / "neugi-mothership.png"
            icon_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(icon, icon_dst)
            written.append(icon_dst)
            icon_value = str(icon_dst)
        entry = _write_new(
            target["path"],
            _linux_entry(python, shell_py, icon_value), force=True)
        entry.chmod(0o755)
        written.append(entry)
        return {"path": str(entry), "kind": target["kind"],
                "system": system, "signed": False,
                "written": [str(p) for p in written]}
    if system == "Darwin":
        written = _write_mac_bundle(
            target["path"], package, python, shell_py, force=True)
        return {"path": str(target["path"]), "kind": target["kind"],
                "system": system, "signed": False,
                "written": [str(p) for p in written]}
    # Windows
    link = target["path"]
    link.parent.mkdir(parents=True, exist_ok=True)
    powershell = which("powershell") or which("pwsh")
    if powershell:
        script = (
            "$shell = New-Object -ComObject WScript.Shell; "
            "$link = $shell.CreateShortcut("
            "$env:NEUGI_SHORTCUT_PATH); "
            "$link.TargetPath = $env:NEUGI_SHORTCUT_PYTHON; "
            "$link.Arguments = '-X utf8 \"' + "
            "$env:NEUGI_SHORTCUT_SCRIPT + '\"'; "
            "$link.IconLocation = $env:NEUGI_SHORTCUT_ICON; "
            "$link.Description = 'NeuGI MotherShip desktop "
            "shell (loopback, unsigned)'; "
            "$link.Save()")
        env = dict(os.environ)
        env.update({
            "NEUGI_SHORTCUT_PATH": str(link),
            "NEUGI_SHORTCUT_PYTHON": str(python),
            "NEUGI_SHORTCUT_SCRIPT": str(shell_py),
            "NEUGI_SHORTCUT_ICON": str(
                package / "assets" / "favicon.ico"),
        })
        run = runner or (lambda argv, env: subprocess.run(
            argv, env=env, capture_output=True, text=True,
            timeout=60, encoding="utf-8", errors="replace"))
        # Auditor flaky: COM access violation once, standalone
        # PASS. One retry in a fresh PowerShell -STA process,
        # partial .lnk removed between attempts, and success
        # requires the real .lnk header (4C 00 00 00 + CLSID),
        # not merely a file existing.
        for _attempt in range(2):
            try:
                proc = run([powershell, "-NoProfile",
                            "-NonInteractive", "-STA",
                            "-Command", script], env)
            except (OSError, subprocess.TimeoutExpired):
                proc = None
            if proc is not None and proc.returncode == 0 \
                    and _valid_lnk(link):
                return {"path": str(link),
                        "kind": "start-menu-lnk",
                        "system": system, "signed": False,
                        "written": [str(link)]}
            try:
                if link.is_file() and not _valid_lnk(link):
                    link.unlink()
            except OSError:
                pass
        # fall through to the .bat fallback below
    bat = _write_new(link.with_suffix(".bat"),
                     _windows_bat(python, shell_py), force=True)
    return {"path": str(bat), "kind": "start-menu-bat-fallback",
            "system": system, "signed": False,
            "written": [str(bat)],
            "note": "PowerShell COM shortcut unavailable; "
                    "Start Menu .bat launcher written instead"}


def open_detached(package_dir=None, python=None, system=None,
                  popen=None, extra_args=()):
    """Open the desktop shell detached; return its pid at once.

    The child keeps the caller's stdout on POSIX (and gets its
    own console on Windows) so launch status stays visible to
    the user; the per-run token is never printed, and nothing
    secret is written to a log file. stdin is closed so a piped one-liner
    (curl | sh) cannot feed the child. The installer/get script
    exits immediately; the shell keeps serving until its window
    process is stopped with Ctrl-C in that terminal/console.
    ``popen`` is a test seam.
    """
    package = pathlib.Path(package_dir).expanduser() \
        if package_dir else pathlib.Path(__file__).resolve().parent
    python = python or sys.executable
    system = system or platform.system()
    command = [str(python),
               str(package / "mothership_desktop.py"),
               *extra_args]
    kwargs = {"stdin": subprocess.DEVNULL, "close_fds": True}
    if system == "Windows":
        kwargs["creationflags"] = getattr(
            subprocess, "CREATE_NEW_CONSOLE", 0x00000010) \
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP",
                      0x00000200)
    else:
        kwargs["start_new_session"] = True
    spawn = popen or subprocess.Popen
    proc = spawn(command, **kwargs)
    return {"pid": proc.pid, "command": command,
            "detached": True, "signed": False}


def _reconfigure_stdio_utf8():
    """UTF-8 stdout/stderr with replace, whatever the
    console code page: printing a Cyrillic filename under
    cp1252 must degrade, never UnicodeEncodeError (audit
    B9; launchers also set PYTHONUTF8, this covers direct
    ``python neugi_cli.py`` runs). Captured/redirected
    streams without reconfigure are left alone."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8",
                               errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main(argv=None):
    _reconfigure_stdio_utf8()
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
    parser.add_argument("--detach", action="store_true",
                        help="open the shell detached and return at once (installer auto-open); the app connects automatically")
    sub = parser.add_subparsers(dest="command")
    sc = sub.add_parser("shortcut",
                        help="write OS shortcut files to a folder")
    sc.add_argument("--out", required=True)
    sc.add_argument("--force", action="store_true")
    sub.add_parser(
        "install-shortcut",
        help="install the shortcut in the standard OS place "
             "(Linux applications menu, Windows Start Menu, "
             "macOS ~/Applications; unsigned)")
    args = parser.parse_args(argv)
    if args.command == "install-shortcut":
        try:
            report = install_shortcut()
        except (OSError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=1))
        return 0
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
    if args.detach:
        extra = []
        if args.home:
            extra += ["--home", args.home]
        if args.workspace:
            extra += ["--workspace", args.workspace]
        if args.port:
            extra += ["--port", str(args.port)]
        report = open_detached(extra_args=extra)
        print(f"{APP_NAME} desktop shell opening detached "
              f"(pid {report['pid']}); the app window connects "
              "automatically. Unsigned shell, loopback only.",
              flush=True)
        return 0
    from mothership_trust._patterns import (
        SealedStoreError, describe_sealed_store_failure)
    try:
        report = launch(home=args.home,
                        workspace=args.workspace,
                        port=args.port, seconds=args.seconds)
    except SealedStoreError as exc:
        # Tampered/corrupt sealed store: human refusal,
        # fail-closed, no traceback (audit v0.10.11).
        print("error: "
              + describe_sealed_store_failure(exc),
              file=sys.stderr)
        return 2
    print(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
