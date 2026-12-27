#!/usr/bin/env python3
"""NeuGI MotherShip cross-platform installer (standard library only).

One core for Linux, macOS, and Windows. The thin wrappers
install.sh / install.ps1 / install.bat only find a Python 3.10+
interpreter and call this file, so install, doctor, uninstall,
and rollback behave the same on every operating system.

What install does, in order:
  1. checks the Python version (3.10 or newer, hard requirement);
  2. stages a clean copy of this package under the per-user
     install root, skipping bytecode caches, version-control
     state, failure logs, symlinks, and credential-shaped files;
  3. verifies the staged copy against SHA256SUMS with
     package_check.py when both ship in the package (exact
     coverage), and refuses to continue on a mismatch;
  4. records a rollback checkpoint (previous manifest and
     launcher, byte for byte) before switching anything;
  5. moves the staged copy to app/<version>/, writes a small
     launcher (neugi-mothership, or neugi-mothership.cmd on
     Windows) that runs the installed copy with the same Python
     that ran the installer, and writes manifest.json;
  6. runs the doctor checks and prints the next commands.

No administrator rights, no network, no third-party packages.
User data stays in the organism home (~/.neugi-mothership by
default) and is never touched by install, rollback, or a plain
uninstall. Only uninstall --purge-data removes it, and only
when the user asks for exactly that.

Paths are data, never code: every path reaches the launcher
through quoting for its shell, and reaches subprocesses as an
argument list, so a folder name with quotes or command
substitution installs a launcher that runs the CLI, not the
folder name.

On Linux the installer also ensures one marked PATH line for
the launcher folder in the shell rc files that exist (else
~/.profile), idempotently; --no-path or NEUGI_NO_PATH=1 opts
out, and uninstall removes only that marked line. Windows
uses the per-user registry PATH; macOS profiles are untouched.

After a successful install the desktop shortcut is installed
in the standard per-user OS place (Linux applications menu,
Windows Start Menu, macOS ~/Applications) unless --no-shortcut;
a shortcut failure is a warning, never a failed install.
Uninstall removes the shortcut and icon files the install
recorded in the manifest. The
desktop shell opens detached after install only with --open or
NEUGI_OPEN=1 (the get.sh/get.ps1 one-liners do that themselves
unless NEUGI_NO_OPEN=1, CI, or a non-terminal stdout; see
docs/DESKTOP.md). Everything here is unsigned.

Usage:
  python3 installer.py install [--prefix DIR] [--bin-dir DIR]
                               [--skip-package-check] [--dry-run]
                               [--add-to-path | --no-path]
                               [--no-shortcut] [--open | --no-open]
  python3 installer.py doctor [--prefix DIR] [--quick]
  python3 installer.py status [--prefix DIR]
  python3 installer.py rollback [--prefix DIR]
  python3 installer.py uninstall [--prefix DIR] [--dry-run]
                                 [--purge-data] [--force]

Environment overrides: NEUGI_INSTALL_DIR (install root),
NEUGI_BIN_DIR (launcher folder), NEUGI_MOTHERSHIP_HOME (user
data folder, read for doctor/uninstall reporting only).
"""
import argparse
import contextlib
import datetime
import hashlib
import json
import os
import pathlib
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile

MIN_PYTHON = (3, 10)
APP_NAME = "neugi-mothership"
MANIFEST_NAME = "manifest.json"
CHECKPOINTS_NAME = "checkpoints"

# Files that must never ride into an installed copy. The shipped
# package contains none of these; the list protects a user who
# unpacked the package into a folder that also holds private
# files. A skipped file that SHA256SUMS lists makes the package
# check fail, which is the correct, loud outcome.
_CREDENTIAL_NAMES = {
    "credentials.json", "credential.json", "secrets.json",
    "secret.json", "tokens.json", "token.json", "auth.json",
    ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
    "id_ecdsa", "keyfile",
}
_CREDENTIAL_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keystore")
_SKIP_DIRS = {"__pycache__", ".git", ".venv", "venv", "node_modules"}


def say(message=""):
    print(message, flush=True)


def fail(message, hint=None):
    say(f"error: {message}")
    if hint:
        say(f"  try: {hint}")
    return 1


@contextlib.contextmanager
def installer_lock(install_root):
    """Serialize install / rollback / uninstall per root.

    Race probe 18 Dec 2026: two concurrent fresh installs
    raced the app-dir swap; the loser failed its own doctor
    with 4 items needing attention, and install-vs-rollback
    outcome depended on timing. One flock (msvcrt on
    Windows) on a sibling lock file makes the second command
    wait, then run against the finished state. Sibling, not
    inside the root, so uninstall deleting the root cannot
    unlink the lock out from under a waiter. Inline lock
    code: the installer stays standalone."""
    install_root.parent.mkdir(parents=True, exist_ok=True)
    lock_path = install_root.parent / (
        f".{install_root.name}.mothership-installer.lock")
    if lock_path.is_symlink():
        raise OSError(
            f"installer lock path is a symlink; refusing: "
            f"{lock_path}")
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX)
        except ImportError:
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_LOCK, 1)
        yield
    finally:
        os.close(fd)


def is_windows():
    return sys.platform.startswith("win")


def is_macos():
    return sys.platform == "darwin"


def os_label():
    if is_windows():
        return "Windows"
    if is_macos():
        return "macOS"
    if sys.platform.startswith("linux"):
        return "Linux"
    return platform.system() or sys.platform


def default_install_root():
    override = os.environ.get("NEUGI_INSTALL_DIR", "").strip()
    if override:
        return pathlib.Path(override).expanduser()
    if is_windows():
        base = os.environ.get("LOCALAPPDATA", "").strip()
        root = pathlib.Path(base) if base else \
            pathlib.Path.home() / "AppData" / "Local"
        return root / "NeuGI" / "MotherShip"
    if is_macos():
        return (pathlib.Path.home() / "Library"
                / "Application Support" / "NeuGI MotherShip")
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = pathlib.Path(xdg).expanduser() if xdg else \
        pathlib.Path.home() / ".local" / "share"
    return base / "neugi-mothership"


def default_bin_dir(install_root):
    override = os.environ.get("NEUGI_BIN_DIR", "").strip()
    if override:
        return pathlib.Path(override).expanduser()
    if is_windows():
        return install_root / "bin"
    return pathlib.Path.home() / ".local" / "bin"


def data_home():
    # One home contract everywhere (reaudit P1-2): canonical
    # NEUGI_MOTHERSHIP_HOME, legacy NEUGI_HOME lower priority.
    override = (os.environ.get("NEUGI_MOTHERSHIP_HOME", "")
                or os.environ.get("NEUGI_HOME", "")).strip()
    if override:
        return pathlib.Path(override).expanduser()
    return pathlib.Path.home() / ".neugi-mothership"


def launcher_name():
    return APP_NAME + ".cmd" if is_windows() else APP_NAME


def source_root():
    return pathlib.Path(__file__).resolve().parent


def read_version(root):
    text = (root / "version.py").read_text(encoding="utf-8")
    match = re.search(
        r"^__version__\s*=\s*[\"'](\d+\.\d+\.\d+(?:-beta)?)[\"']",
        text, re.MULTILINE)
    if not match:
        raise ValueError("version.py has no readable __version__")
    return match.group(1)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1_000_000), b""):
            digest.update(chunk)
    return digest.hexdigest()


def now_stamp():
    return datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y%m%dT%H%M%SZ")


def python_ok():
    return sys.version_info >= MIN_PYTHON


def python_hint():
    if is_windows():
        return ("install Python 3.10 or newer from python.org, "
                "tick 'Add python.exe to PATH', then run "
                "install.bat again")
    if is_macos():
        return ("install Python 3.10 or newer from python.org "
                "or with Homebrew (brew install python), then "
                "run bash install.sh again; the python3 that "
                "ships with macOS developer tools can be older "
                "than 3.10")
    return ("install Python 3.10 or newer with your package "
            "manager (for example: sudo apt install python3), "
            "then run bash install.sh again")


def check_python():
    if python_ok():
        return None
    found = ".".join(str(part) for part in sys.version_info[:3])
    return (f"Python {found} is too old; NeuGI MotherShip "
            f"needs Python 3.10 or newer. " + python_hint())


# ----------------------------------------------------------------
# Staging copy
# ----------------------------------------------------------------

def _is_credential_file(name):
    lowered = name.lower()
    if lowered in _CREDENTIAL_NAMES:
        return True
    if lowered.endswith(_CREDENTIAL_SUFFIXES):
        return True
    if lowered.startswith((".env", "credentials.", "secret.")):
        return True
    return False


def stage_copy(source, staging):
    """Copy the package into staging. Returns (files, bytes,
    skipped) where skipped lists relative paths left out on
    purpose. Symlinks are skipped and reported, never followed.
    """
    files = 0
    total = 0
    skipped = []
    for dirpath, dirnames, filenames in os.walk(source):
        base = pathlib.Path(dirpath)
        rel_dir = base.relative_to(source)
        kept = []
        for name in sorted(dirnames):
            entry = base / name
            rel = (rel_dir / name).as_posix()
            if name in _SKIP_DIRS:
                skipped.append(rel + "/")
            elif entry.is_symlink():
                skipped.append(rel + "/ (symlink, not followed)")
            else:
                kept.append(name)
        dirnames[:] = kept
        target_dir = staging / rel_dir
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(filenames):
            entry = base / name
            rel = (rel_dir / name).as_posix()
            if name.endswith(".pyc"):
                skipped.append(rel)
                continue
            if rel_dir == pathlib.Path(".") and re.fullmatch(
                    r"reproduce-failure-.*\.log", name):
                skipped.append(rel)
                continue
            if _is_credential_file(name):
                skipped.append(rel + " (credential-shaped name)")
                continue
            if entry.is_symlink() or not entry.is_file():
                skipped.append(rel + " (not a regular file)")
                continue
            target = target_dir / name
            shutil.copyfile(entry, target)
            try:
                shutil.copymode(entry, target)
            except OSError:
                pass
            files += 1
            total += target.stat().st_size
    return files, total, skipped


def run_package_check(staging):
    """Exact SHA256SUMS verification of the staged copy.

    Returns (status, detail): status is 'ok', 'failed', or
    'absent' when the package ships no sums to check against.
    """
    sums = staging / "SHA256SUMS"
    checker = staging / "package_check.py"
    if not sums.is_file() or not checker.is_file():
        return "absent", "no SHA256SUMS/package_check.py in package"
    proc = subprocess.run(
        [sys.executable, str(checker), str(staging)],
        capture_output=True, text=True, timeout=600,
            encoding="utf-8", errors="replace")
    detail = (proc.stdout + proc.stderr).strip()
    if proc.returncode == 0:
        return "ok", detail.splitlines()[-1] if detail else "ok"
    return "failed", detail


# ----------------------------------------------------------------
# Launcher
# ----------------------------------------------------------------

def _posix_quote(text):
    return "'" + text.replace("'", "'\\''") + "'"


def _windows_cmd_path(value):
    """Path text for a .cmd file. A prefix under a well-known
    per-user folder becomes its environment variable, so the
    bytes of a non-ASCII user name never enter the batch file
    (cmd.exe reads batch files in the OEM code page, and a
    UTF-8 user name would come back mangled). Remaining
    percent signs are doubled so cmd does not expand them."""
    for var in ("LOCALAPPDATA", "USERPROFILE", "APPDATA",
                "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(var, "").strip().rstrip("\\/")
        if base and value.casefold().startswith(
                base.casefold() + "\\"):
            rest = value[len(base):].replace("%", "%%")
            return f"%{var}%{rest}"
    return value.replace("%", "%%")


def launcher_text(python_exe, app_dir):
    cli = str(app_dir / "neugi_cli.py")
    if is_windows():
        # cmd.exe quoting: wrap in double quotes. A double
        # quote cannot appear in a Windows path, so no other
        # escaping is needed once percent signs are handled.
        def cmd_quote(value):
            return '"' + _windows_cmd_path(value) + '"'
        return ("@echo off\r\n"
                "rem NeuGI MotherShip launcher, written by "
                "installer.py. Do not edit; reinstall instead.\r\n"
                "chcp 65001 >nul\r\n"
                "set PYTHONDONTWRITEBYTECODE=1\r\n"
                "set PYTHONUTF8=1\r\n"
                f"{cmd_quote(python_exe)} {cmd_quote(cli)} %*\r\n")
    return ("#!/bin/sh\n"
            "# NeuGI MotherShip launcher, written by installer.py.\n"
            "# Do not edit; reinstall instead. Bytecode writing "
            "is off so\n"
            "# the installed copy stays byte-identical to the "
            "package.\n"
            "PYTHONDONTWRITEBYTECODE=1\n"
            "export PYTHONDONTWRITEBYTECODE\n"
            "PYTHONUTF8=1\n"
            "export PYTHONUTF8\n"
            f"exec {_posix_quote(python_exe)} "
            f"{_posix_quote(cli)} \"$@\"\n")


def write_launcher(bin_dir, python_exe, app_dir):
    bin_dir.mkdir(parents=True, exist_ok=True)
    launcher = bin_dir / launcher_name()
    text = launcher_text(python_exe, app_dir)
    # Atomic replace: a concurrent reader/executor never sees
    # a half-written launcher.
    fd, tmp_name = tempfile.mkstemp(
        dir=str(bin_dir), prefix=".launcher-", suffix=".tmp")
    tmp = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
        if not is_windows():
            tmp.chmod(0o755)
        os.replace(tmp, launcher)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return launcher


# ----------------------------------------------------------------
# Windows user PATH (per-user registry, no administrator rights)
# ----------------------------------------------------------------

def windows_path_contains(bin_dir):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            "Environment") as key:
            current, _kind = winreg.QueryValueEx(key, "Path")
    except (ImportError, OSError):
        current = os.environ.get("PATH", "")
    wanted = str(bin_dir).rstrip("\\/").casefold()
    return any(part.strip().rstrip("\\/").casefold() == wanted
               for part in current.split(";") if part.strip())


def windows_path_add(bin_dir):
    """Add bin_dir to the per-user PATH. Returns True when this
    call added it (so uninstall knows it may remove it)."""
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment",
                        0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            current, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            current, kind = "", winreg.REG_EXPAND_SZ
        wanted = str(bin_dir).rstrip("\\/").casefold()
        parts = [part for part in current.split(";") if part.strip()]
        if any(part.strip().rstrip("\\/").casefold() == wanted
               for part in parts):
            return False
        parts.append(str(bin_dir))
        winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts))
    _broadcast_environment_change()
    return True


def windows_path_remove(bin_dir):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment",
                        0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
        try:
            current, kind = winreg.QueryValueEx(key, "Path")
        except FileNotFoundError:
            return False
        wanted = str(bin_dir).rstrip("\\/").casefold()
        parts = [part for part in current.split(";")
                 if part.strip()
                 and part.strip().rstrip("\\/").casefold() != wanted]
        winreg.SetValueEx(key, "Path", 0, kind, ";".join(parts))
    _broadcast_environment_change()
    return True


def _broadcast_environment_change():
    try:
        import ctypes
        ctypes.windll.user32.SendMessageTimeoutW(
            0xFFFF, 0x001A, 0, "Environment", 0x0002, 5000, None)
    except Exception:
        pass


# ----------------------------------------------------------------
# Linux shell-profile PATH (marked line, idempotent)
#
# Fresh Linux homes often lack ~/.local/bin on PATH, so a
# successful install still ended in "command not found" until
# the user pasted the printed export line by hand. The
# installer now writes one marked line into the shell rc
# files that already exist (falling back to ~/.profile when
# none do). Reinstall replaces that line in place, never
# duplicates it; uninstall removes only lines carrying the
# marker, never a PATH line the user wrote themselves.
# Opt out with --no-path or NEUGI_NO_PATH=1. Windows keeps
# the registry PATH above; macOS profiles are not touched.
# ----------------------------------------------------------------

_PATH_MARKER = "# neugi-mothership-managed-path"


def is_linux():
    return sys.platform.startswith("linux")


def posix_path_line(bin_dir, fish=False):
    if fish:
        return (f"fish_add_path {_posix_quote(str(bin_dir))} "
                f"{_PATH_MARKER}")
    return (f"export PATH={_posix_quote(str(bin_dir))}:\"$PATH\" "
            f"{_PATH_MARKER}")


def _rc_candidates(home):
    """(path, is_fish) for every profile we may manage."""
    home = pathlib.Path(home).expanduser()
    return [
        (home / ".bashrc", False),
        (home / ".zshrc", False),
        (home / ".config" / "fish" / "config.fish", True),
        (home / ".profile", False),
    ]


def posix_path_targets(home=None):
    """Rc files to write: those that exist, else ~/.profile."""
    home = pathlib.Path(home).expanduser() if home \
        else pathlib.Path.home()
    existing = [(path, fish) for path, fish
                in _rc_candidates(home) if path.is_file()]
    if existing:
        return existing
    return [(home / ".profile", False)]


def posix_path_opted_out(args, environ=None):
    environ = os.environ if environ is None else environ
    if _truthy(environ.get("NEUGI_NO_PATH")):
        return True
    return not getattr(args, "add_to_path", True)


def ensure_posix_path(bin_dir, home=None):
    """Idempotently put bin_dir on PATH via marked rc lines.

    Returns (files, created, skipped): files now carrying our
    line, files this call created (so uninstall may delete a
    created file once our line is gone and nothing else is in
    it), and symlinked rc files we refused to write through.
    A stale marked line for a previous bin folder is replaced
    in place, so reinstall never duplicates or strands it.
    """
    files, created, skipped = [], [], []
    for path, fish in posix_path_targets(home):
        if path.is_symlink():
            skipped.append(str(path))
            continue
        line = posix_path_line(bin_dir, fish=fish)
        existed = path.is_file()
        text = path.read_text(encoding="utf-8",
                              errors="replace") if existed else ""
        lines = [old for old in text.splitlines()
                 if _PATH_MARKER not in old]
        lines.append(line)
        new_text = "\n".join(lines) + "\n"
        if new_text != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                dir=str(path.parent), prefix=".rc-",
                suffix=".tmp")
            tmp = pathlib.Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(new_text)
                if existed:
                    shutil.copymode(path, tmp)
                os.replace(tmp, path)
            except BaseException:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
        files.append(str(path))
        if not existed:
            created.append(str(path))
    return files, created, skipped


def remove_posix_path(files, created=()):
    """Remove only our marked lines from the given rc files.

    A file the installer created is deleted when nothing but
    blank lines remains; a pre-existing file keeps every
    other line byte-for-byte apart from the marked line.
    Returns the files actually changed.
    """
    changed = []
    created = {str(path) for path in created}
    for name in files or []:
        path = pathlib.Path(name).expanduser()
        if path.is_symlink() or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lines = [old for old in text.splitlines()
                 if _PATH_MARKER not in old]
        if len(lines) == len(text.splitlines()):
            continue
        if str(path) in created and not any(
                line.strip() for line in lines):
            path.unlink()
        else:
            new_text = "\n".join(lines) + ("\n" if lines else "")
            fd, tmp_name = tempfile.mkstemp(
                dir=str(path.parent), prefix=".rc-",
                suffix=".tmp")
            tmp = pathlib.Path(tmp_name)
            try:
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                    fh.write(new_text)
                shutil.copymode(path, tmp)
                os.replace(tmp, path)
            except BaseException:
                try:
                    tmp.unlink()
                except OSError:
                    pass
                raise
        changed.append(str(path))
    return changed


def posix_path_line_present(bin_dir, home=None):
    """True when a managed rc line for bin_dir already exists."""
    wanted = str(bin_dir)
    for path, _fish in _rc_candidates(
            pathlib.Path(home).expanduser() if home
            else pathlib.Path.home()):
        if not path.is_file() or path.is_symlink():
            continue
        try:
            text = path.read_text(encoding="utf-8",
                                  errors="replace")
        except OSError:
            continue
        if any(_PATH_MARKER in line and wanted in line
               for line in text.splitlines()):
            return True
    return False


# ----------------------------------------------------------------
# Manifest and checkpoints
# ----------------------------------------------------------------

def manifest_path(install_root):
    return install_root / MANIFEST_NAME


def read_manifest(install_root):
    path = manifest_path(install_root)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Unique temp name: a fixed ".tmp" suffix let concurrent
    # writers interleave into one temp file and replace each
    # other's manifest/checkpoint.
    fd, tmp_name = tempfile.mkstemp(
        dir=str(path.parent), prefix=path.name + ".",
        suffix=".tmp")
    tmp = pathlib.Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(data, indent=1) + "\n")
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def make_checkpoint(install_root, bin_dir):
    """Record the pre-install state so rollback can restore it
    byte for byte. Returns the checkpoint folder."""
    stamp = now_stamp()
    # mkdir is the claim: exists()-then-mkdir raced when two
    # installs landed in the same second.
    suffix = 1
    while True:
        folder = install_root / CHECKPOINTS_NAME / (
            stamp if suffix == 1 else f"{stamp}-{suffix}")
        try:
            folder.mkdir(parents=True)
            break
        except FileExistsError:
            suffix += 1
    previous = read_manifest(install_root)
    launcher = bin_dir / launcher_name()
    record = {
        "created_at": stamp,
        "previous_manifest": previous,
        "launcher": str(launcher),
        "launcher_existed": launcher.is_file(),
        "previous_app_dir": (previous or {}).get("app_dir"),
        "moved_app_backup": None,
        "rolled_back": False,
    }
    if launcher.is_file():
        shutil.copyfile(launcher, folder / "launcher.bak")
    write_json(folder / "checkpoint.json", record)
    return folder, record


def latest_checkpoint(install_root):
    base = install_root / CHECKPOINTS_NAME
    if not base.is_dir():
        return None, None
    for folder in sorted(base.iterdir(), reverse=True):
        record_file = folder / "checkpoint.json"
        if not record_file.is_file():
            continue
        try:
            record = json.loads(
                record_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not record.get("rolled_back"):
            return folder, record
    return None, None


def guard_install_root(install_root):
    """Refuse install roots whose deletion would be a disaster.
    Uninstall deletes inside this root, so it must be a folder
    that clearly belongs to this product."""
    resolved = install_root.expanduser().resolve()
    home = pathlib.Path.home().resolve()
    if resolved == home or resolved.parent == resolved:
        return (f"refusing to use {resolved} as the install "
                "root; pick a dedicated folder")
    if len(resolved.parts) < 3:
        return (f"refusing to use {resolved} as the install "
                "root; pick a dedicated folder")
    return None


# ----------------------------------------------------------------
# Commands
# ----------------------------------------------------------------

def _install_dry_run(args, source, version, install_root,
                     bin_dir, app_dir):
    """Print the install plan and verify the package, writing
    nothing outside a throwaway staging folder.

    The staged copy and its exact SHA256SUMS check run for
    real, in a temp folder that is deleted afterwards, so a
    dry run proves the package would pass the integrity gate
    and names every file the real install would skip. It does
    not create the install root, launcher, manifest,
    checkpoint, or PATH entry, and it does not touch user
    data. It also does not prove a clean install on this
    machine; only the real install plus doctor proves that.
    """
    say("  dry run : nothing will be installed")
    say("  signing : this package is not code-signed and "
        "not notarized; the SHA256SUMS check below proves "
        "the files match the package, not who made them. "
        "Verify the archive hash before unpacking (see "
        "INSTALL.md), and do not disable SmartScreen or "
        "Gatekeeper system-wide for this install")
    with tempfile.TemporaryDirectory(
            prefix="neugi-mothership-dry-run-") as tmp:
        staging = pathlib.Path(tmp) / "staging"
        files, total, skipped = stage_copy(source, staging)
        say(f"  staged  : {files} files, "
            f"{total / 1_000_000:.1f} MB (temp copy, deleted)")
        for rel in skipped:
            say(f"  skipped : {rel}")
        if args.skip_package_check:
            say("  package check: skipped at your request; "
                "file integrity is not proven")
        else:
            status, detail = run_package_check(staging)
            if status == "failed":
                say(detail)
                return fail(
                    "package check failed; a real install "
                    "would install nothing",
                    "unpack a fresh copy of the package and "
                    "run the installer again")
            say("  package check: "
                + ("ok: " + detail if status == "ok"
                   else "not proven: " + detail))
    # Preflight the real install's landing spots without
    # creating anything: the nearest existing ancestor of the
    # install root and launcher folder must be writable, and
    # the disk must fit the staged copy plus the installed
    # copy that briefly coexist during the switch.
    for label, target in (("install root", install_root),
                          ("launcher folder", bin_dir)):
        ancestor = target
        while not ancestor.exists() \
                and ancestor.parent != ancestor:
            ancestor = ancestor.parent
        if not os.access(ancestor, os.W_OK):
            return fail(
                f"the {label} folder {target} cannot be "
                f"created: {ancestor} is not writable by "
                "this user; a real install would fail there",
                "pick a per-user folder with --prefix / "
                "--bin-dir; administrator rights are never "
                "required")
        say(f"  writable: {label} ancestor {ancestor}")
    try:
        free = shutil.disk_usage(
            install_root if install_root.exists()
            else pathlib.Path.home()).free
    except OSError:
        free = None
    if free is not None:
        say(f"  disk    : {free / 1_000_000_000:.1f} GB free, "
            f"install needs about "
            f"{2 * total / 1_000_000:.0f} MB while switching")
        if free < 2 * total:
            return fail(
                "not enough free disk for the install "
                "switch (staged copy plus installed copy)",
                "free some space, then run the dry run again")
    launcher = bin_dir / launcher_name()
    if launcher.is_file():
        previous_manifest = read_manifest(install_root)
        expected = (previous_manifest or {}).get(
            "launcher_sha256")
        if expected and sha256_file(launcher) != expected:
            say("  warning : the existing launcher was "
                "changed after install; a real install "
                "overwrites it, and the checkpoint keeps "
                "the changed copy for rollback")
        else:
            say("  launcher: an existing launcher will be "
                "checkpointed, then replaced")
    previous = read_manifest(install_root)
    say("Install plan:")
    say(f"  - copy the staged package to {app_dir}")
    if app_dir.exists():
        say("  - move the existing app folder of this "
            "version into the rollback checkpoint first")
    say(f"  - write launcher {bin_dir / launcher_name()}")
    say(f"  - write manifest {manifest_path(install_root)}")
    say("  - record a rollback checkpoint under "
        f"{install_root / CHECKPOINTS_NAME} "
        + ("(previous install: version "
           f"{previous.get('version')})" if previous
           else "(no previous install recorded)"))
    if is_windows():
        say("  - "
            + ("add the launcher folder to your user PATH"
               if args.add_to_path
               else "leave your user PATH untouched "
                    "(--no-path)"))
    elif is_linux():
        if posix_path_opted_out(args):
            say("  - leave your shell profiles untouched "
                "(--no-path / NEUGI_NO_PATH=1); the short "
                "name then needs the line printed after a "
                "real install")
        else:
            targets = ", ".join(
                str(path) for path, _fish
                in posix_path_targets())
            say("  - ensure one marked PATH line for the "
                f"launcher folder in {targets} "
                "(idempotent on reinstall; uninstall "
                "removes only that line; opt out with "
                "--no-path or NEUGI_NO_PATH=1)")
    elif _bin_on_path(bin_dir):
        say("  - launcher folder is already on your PATH")
    else:
        say("  - launcher folder is not on your PATH; "
            "the installer does not edit macOS shell "
            "profiles, so the short name needs the one "
            "line printed after a real install")
    if getattr(args, "no_shortcut", False):
        say("  - skip the desktop shortcut (--no-shortcut)")
    else:
        try:
            say("  - install the desktop shortcut at "
                f"{desktop_shortcut_target()} (unsigned; "
                "failure would be a warning, not a failed "
                "install)")
        except ValueError as exc:
            say(f"  - desktop shortcut unavailable: {exc}")
    say("  - "
        + ("open the desktop shell detached after install "
           "(--open / NEUGI_OPEN=1)"
           if should_open_after_install(args)
           else "not auto-open the desktop shell (opt in with "
                "--open; the get.sh/get.ps1 one-liners open it "
                "unless NEUGI_NO_OPEN=1, CI, or non-terminal)"))
    say(f"  - keep user data folder {data_home()} untouched")
    say("  - finish with the doctor health check; only "
        "'doctor: all required checks passed' on the real "
        "install proves this machine")
    say("Undo paths after a real install: rollback restores "
        "the checkpoint above; uninstall removes the app "
        "copy and launcher and keeps user data unless "
        "--purge-data is given.")
    say("dry run: nothing was installed.")
    return 0


def _with_installer_lock(args, fn):
    if getattr(args, "dry_run", False):
        return fn(args)
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if getattr(args, "prefix", None)
                    else default_install_root())
    if guard_install_root(install_root):
        return fn(args)  # body reports the refusal
    with installer_lock(install_root):
        return fn(args)


def _load_desktop_module(app_dir):
    """Load mothership_desktop.py from the installed app folder.

    The installer stays standalone (no package import at module
    level); the desktop logic ships inside the installed copy
    and is loaded from there, so the shortcut always points at
    the version that was just installed.
    """
    import importlib.util
    path = pathlib.Path(app_dir) / "mothership_desktop.py"
    if not path.is_file():
        raise OSError(f"desktop shell not in installed copy: {path}")
    spec = importlib.util.spec_from_file_location(
        "neugi_mothership_desktop_installed", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def desktop_shortcut_target(system=None, home=None, environ=None):
    """Standard shortcut location (unit-testable path logic).

    Mirrors mothership_desktop.shortcut_target without importing
    the package, so the plan can be shown before install.
    """
    system = system or os_label()
    environ = os.environ if environ is None else environ
    home = pathlib.Path(home).expanduser() if home \
        else pathlib.Path.home()
    if system == "Linux":
        xdg = environ.get("XDG_DATA_HOME", "").strip()
        base = pathlib.Path(xdg).expanduser() if xdg \
            else home / ".local" / "share"
        return base / "applications" / "neugi-mothership.desktop"
    if system == "Windows":
        appdata = environ.get("APPDATA", "").strip()
        base = pathlib.Path(appdata) if appdata \
            else home / "AppData" / "Roaming"
        return (base / "Microsoft" / "Windows" / "Start Menu"
                / "Programs" / "NeuGI MotherShip.lnk")
    if system == "macOS" or system == "Darwin":
        return home / "Applications" / "NeuGI MotherShip.app"
    raise ValueError(f"unsupported system for shortcuts: {system}")


def install_desktop_shortcut(app_dir, python_exe, system=None,
                             home=None, environ=None):
    """Install the OS shortcut via the installed desktop module.

    ``system`` uses installer labels (Linux/Windows/macOS) or
    platform names; ``home``/``environ`` are test seams. Raises
    on failure; the install flow downgrades that to a warning.
    """
    module = _load_desktop_module(app_dir)
    plat = {"macOS": "Darwin"}.get(system, system)
    return module.install_shortcut(
        package_dir=app_dir, python=python_exe, system=plat,
        home=home, environ=environ)


def open_desktop_detached(app_dir, python_exe, popen=None):
    """Open the desktop shell detached (installer returns)."""
    module = _load_desktop_module(app_dir)
    return module.open_detached(
        package_dir=app_dir, python=python_exe, popen=popen)


def _truthy(value):
    return str(value or "").strip().lower() in ("1", "true", "yes")


def should_open_after_install(args, environ=None, is_tty=None):
    """Auto-open decision for a direct installer run.

    Default is NO: a plain `installer.py install` (and every
    automation/smoke path) never pops a window. --open or
    NEUGI_OPEN=1 opts in; --no-open, NEUGI_NO_OPEN=1, CI, or a
    non-terminal stdout always win over the opt-in, so judges
    running the one-liner see the app while CI never hangs.
    The get.sh/get.ps1 one-liners apply the same guards and
    then open detached themselves after the smoke test.
    """
    environ = os.environ if environ is None else environ
    if getattr(args, "no_open", False):
        return False
    if _truthy(environ.get("NEUGI_NO_OPEN")):
        return False
    if _truthy(environ.get("CI")):
        return False
    if is_tty is None:
        is_tty = bool(getattr(sys.stdout, "isatty", None)
                      and sys.stdout.isatty())
    if not is_tty:
        return False
    if getattr(args, "open", False):
        return True
    return _truthy(environ.get("NEUGI_OPEN"))


def cmd_install(args):
    return _with_installer_lock(args, _cmd_install_locked)


def _cmd_install_locked(args):
    problem = check_python()
    if problem:
        return fail(problem)
    source = source_root()
    try:
        version = read_version(source)
    except (OSError, ValueError) as exc:
        return fail(f"cannot read the package version ({exc})",
                    "run the installer from the unpacked package "
                    "folder")
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if args.prefix else default_install_root())
    problem = guard_install_root(install_root)
    if problem:
        return fail(problem)
    bin_dir = (pathlib.Path(args.bin_dir).expanduser()
               if args.bin_dir else default_bin_dir(install_root))
    app_dir = install_root / "app" / version
    python_exe = sys.executable

    say(f"NeuGI MotherShip v{version} install ({os_label()})")
    say(f"  package : {source}")
    say(f"  installs: {app_dir}")
    say(f"  launcher: {bin_dir / launcher_name()}")
    say(f"  python  : {python_exe} "
        f"({'.'.join(str(p) for p in sys.version_info[:3])})")
    if shutil.which("git") is None:
        say("  note    : git was not found. Install still works; "
            "the fix command needs git later.")

    if getattr(args, "dry_run", False):
        return _install_dry_run(
            args, source, version, install_root, bin_dir,
            app_dir)

    install_root.mkdir(parents=True, exist_ok=True)
    staging = install_root / f".staging-{now_stamp()}-{os.getpid()}"
    try:
        files, total, skipped = stage_copy(source, staging)
        say(f"  staged  : {files} files, "
            f"{total / 1_000_000:.1f} MB")
        for rel in skipped:
            say(f"  skipped : {rel}")
        if args.skip_package_check:
            check_status = "skipped by --skip-package-check"
            say("  package check: skipped at your request; "
                "file integrity is not proven for this install")
        else:
            status, detail = run_package_check(staging)
            if status == "failed":
                say(detail)
                return fail(
                    "package check failed; nothing was installed",
                    "unpack a fresh copy of the package and run "
                    "the installer again, or pass "
                    "--skip-package-check if you changed files "
                    "on purpose")
            check_status = ("ok: " + detail if status == "ok"
                            else "not proven: " + detail)
            say(f"  package check: {check_status}")

        checkpoint_folder, record = make_checkpoint(
            install_root, bin_dir)
        say(f"  checkpoint: {checkpoint_folder} "
            "(rollback restores the previous state)")

        app_dir.parent.mkdir(parents=True, exist_ok=True)
        if app_dir.exists():
            backup = (checkpoint_folder
                      / f"app-{version}-previous")
            os.replace(app_dir, backup)
            record["moved_app_backup"] = str(backup)
            write_json(checkpoint_folder / "checkpoint.json",
                       record)
        os.replace(staging, app_dir)
        staging = None

        launcher = write_launcher(bin_dir, python_exe, app_dir)

        path_added = False
        if is_windows() and args.add_to_path:
            try:
                path_added = windows_path_add(bin_dir)
                if path_added:
                    say("  PATH    : launcher folder added to "
                        "your user PATH; open a new terminal "
                        "window to use it")
            except OSError as exc:
                say(f"  note    : could not update your user "
                    f"PATH ({exc}); call the launcher by its "
                    "full path")

        rc_files, rc_created = [], []
        if is_linux() and not posix_path_opted_out(args):
            try:
                rc_files, rc_created, rc_skipped = \
                    ensure_posix_path(bin_dir)
                for skipped in rc_skipped:
                    say(f"  note    : {skipped} is a symlink; "
                        "not writing the PATH line through "
                        "it")
                if rc_files:
                    say("  PATH    : marked launcher-folder "
                        "line ensured in "
                        + ", ".join(rc_files)
                        + "; open a new terminal to use the "
                        "short name")
            except OSError as exc:
                say(f"  note    : could not update your shell "
                    f"profile ({exc}); call the launcher by "
                    "its full path")
                rc_files, rc_created = [], []
            # Carry forward rc files from the previous install
            # that this run did not target (e.g. a profile
            # deleted since), so uninstall still cleans our
            # line everywhere it was written. A changed bin
            # folder strands the old line: remove it instead.
            previous = record.get("previous_manifest") or {}
            prev_files = previous.get("posix_path_rc_files") \
                or []
            prev_created = previous.get(
                "posix_path_rc_created") or []
            if prev_files and previous.get("bin_dir") == \
                    str(bin_dir):
                for name in prev_files:
                    if name not in rc_files:
                        rc_files.append(name)
                for name in prev_created:
                    if name not in rc_created:
                        rc_created.append(name)
            elif prev_files:
                remove_posix_path(prev_files, prev_created)

        manifest = {
            "schema": "neugi-mothership-install/1",
            "version": version,
            "installed_at": now_stamp(),
            "os": os_label(),
            "python": python_exe,
            "python_version": ".".join(
                str(part) for part in sys.version_info[:3]),
            "source": str(source),
            "install_root": str(install_root),
            "app_dir": str(app_dir),
            "bin_dir": str(bin_dir),
            "launcher": str(launcher),
            "launcher_sha256": sha256_file(launcher),
            "files": files,
            "bytes": total,
            "skipped": skipped,
            "package_check": check_status,
            "path_added_by_installer": path_added,
            "posix_path_rc_files": rc_files,
            "posix_path_rc_created": rc_created,
            "checkpoint": str(checkpoint_folder),
        }
        write_json(manifest_path(install_root), manifest)
    finally:
        if staging is not None and staging.exists():
            shutil.rmtree(staging, ignore_errors=True)

    say("")
    say(f"Installed NeuGI MotherShip v{version}.")
    on_path = _bin_on_path(bin_dir)
    if on_path:
        say("Next: neugi-mothership desktop  # desktop shell window")
        say("      neugi-mothership doctor")
        say("      neugi-mothership demo")
        say("      neugi-mothership app")
    elif manifest.get("posix_path_rc_files"):
        say("The launcher folder was added to your shell "
            "profile; open a new terminal, then:")
        say("Next: neugi-mothership desktop  # desktop shell window")
        say("      neugi-mothership doctor")
        say(f"In this terminal, run it by full path: "
            f"{launcher} desktop")
    else:
        say("The launcher folder is not on your PATH yet.")
        say(f"Run it by full path: {launcher} desktop")
        say(_path_hint(bin_dir))
    say("")
    # Install itself succeeded (staged, switched, launcher and
    # manifest written): desktop shortcut now (opt out with
    # --no-shortcut), before doctor, so an unrelated doctor
    # finding cannot silently eat the shortcut. A shortcut
    # failure is a warning, never a failed install.
    if getattr(args, "no_shortcut", False):
        say("Desktop shortcut: skipped (--no-shortcut). Add it "
            "later with: neugi-mothership desktop "
            "install-shortcut")
    else:
        try:
            report = install_desktop_shortcut(app_dir, python_exe)
            say(f"Desktop shortcut: {report['path']} "
                f"({report['kind']}, unsigned)")
            if report.get("note"):
                say(f"  note: {report['note']}")
            manifest["desktop_shortcut"] = report["path"]
            manifest["desktop_shortcut_kind"] = report["kind"]
            # Every file the shortcut install wrote (entry +
            # icon, .app bundle files, .lnk/.bat), so
            # uninstall removes exactly those, nothing else.
            manifest["desktop_shortcut_files"] = \
                report.get("written") or [report["path"]]
            write_json(manifest_path(install_root), manifest)
        except Exception as exc:  # warning, not a failed install
            say(f"warning: desktop shortcut was not installed "
                f"({exc}); the install itself is fine. Retry "
                "with: neugi-mothership desktop install-shortcut")
    say("Install health check:")
    doctor_rc = cmd_doctor(args, after_install=True)
    if doctor_rc != 0:
        return doctor_rc
    # Auto-open only on explicit opt-in (--open / NEUGI_OPEN=1)
    # and a passing doctor, never in CI or a non-terminal;
    # detached so this installer exits while the shell serves.
    if should_open_after_install(args):
        try:
            opened = open_desktop_detached(app_dir, python_exe)
            say(f"Opening the desktop shell detached "
                f"(pid {opened['pid']}); its URL and one-time "
                "local token print here next.")
        except Exception as exc:
            say(f"warning: desktop shell did not auto-open "
                f"({exc}); run: neugi-mothership desktop")
    return 0


def _bin_on_path(bin_dir):
    if is_windows():
        return windows_path_contains(bin_dir)
    wanted = str(bin_dir.expanduser()).rstrip("/")
    return any(part.rstrip("/") == wanted
               for part in os.environ.get("PATH", "").split(
                   os.pathsep) if part)


def _path_hint(bin_dir):
    if is_windows():
        return ("To use the short name, rerun the installer "
                "without --no-path, or add this folder to your "
                f"user PATH: {bin_dir}")
    if is_linux():
        return ("To use the short name, rerun the installer "
                "without --no-path / NEUGI_NO_PATH=1 so it "
                "writes the marked PATH line into your shell "
                "profile, or add this line yourself and open "
                f"a new terminal: export PATH=\"{bin_dir}:$PATH\"")
    shell = os.environ.get("SHELL", "")
    if shell.endswith("zsh") or is_macos():
        rc = "~/.zshrc"
    elif shell.endswith("fish"):
        return (f"To use the short name in fish, run: "
                f"fish_add_path {bin_dir}")
    else:
        rc = "~/.bashrc"
    return (f"To use the short name, add this line to {rc} and "
            f"open a new terminal: export PATH=\"{bin_dir}:$PATH\"")


def launcher_probe_command(launcher):
    """Command that asks the launcher for its version. On
    Windows the launcher is a .cmd file, which CreateProcess
    cannot execute directly (WinError 193); cmd.exe has to
    interpret it."""
    if is_windows():
        return [os.environ.get("COMSPEC", "cmd.exe"),
                "/c", str(launcher), "--version"]
    return [str(launcher), "--version"]


def _isolation_doctor_line(app_dir=None):
    """(label, state) for workspace code isolation.

    One semantics with `neugi-mothership doctor`: bubblewrap
    is optional but recommended, so its absence is a warning
    (doctor still exits 0) with the remediation and the
    same-uid consequence spelled out. It is a failure only
    when the operator explicitly required it with
    NEUGI_WORKSPACE_ISOLATION=bwrap, in which case code
    execution is refused until the fence works. The status
    itself comes from the installed copy's own probe
    (mothership_workspace.sandbox.isolation_status), never
    from the mere presence of a bwrap binary, so installer
    health and standalone doctor cannot disagree.
    """
    iso = None
    roots = [pathlib.Path(app_dir)] if app_dir else []
    roots.append(source_root())
    for root in roots:
        if not (root / "mothership_workspace"
                / "sandbox.py").is_file():
            continue
        added = str(root) not in sys.path
        if added:
            sys.path.insert(0, str(root))
        try:
            from mothership_workspace.sandbox import (
                isolation_status)
            iso = isolation_status()
            break
        except Exception:
            iso = None
        finally:
            if added:
                try:
                    sys.path.remove(str(root))
                except ValueError:
                    pass
    if iso is None:
        mode = os.environ.get(
            "NEUGI_WORKSPACE_ISOLATION", "auto").strip().lower()
        required = mode == "bwrap"
        return ("code execution isolation could not be probed "
                "from the installed copy; treat workspace "
                "code execution as policy-only (same-uid) "
                "until `neugi-mothership doctor` proves the "
                "bubblewrap fence"
                + ("; NEUGI_WORKSPACE_ISOLATION=bwrap "
                   "requires it, so code execution is refused"
                   if required else ""),
                "fail" if required else "warn")
    if not iso.get("warning"):
        return ("code execution isolation: "
                + iso.get("effective", "unknown"), "ok")
    if iso.get("requested") == "bwrap":
        return (iso["warning"] + " Required by "
                "NEUGI_WORKSPACE_ISOLATION=bwrap, so this is "
                "a doctor failure and code execution is "
                "refused until the fence works.", "fail")
    return (iso["warning"] + " Optional but recommended: "
            "this is a warning, not a failed install; set "
            "NEUGI_WORKSPACE_ISOLATION=bwrap to refuse code "
            "execution instead of running it policy-only.",
            "warn")


def cmd_doctor(args, after_install=False):
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if getattr(args, "prefix", None)
                    else default_install_root())
    checks = []  # (label, state) state: ok, warn, fail

    def add(label, state):
        checks.append((label, state))

    add(f"operating system: {os_label()} "
        f"({platform.machine() or 'unknown arch'})", "ok")
    version_text = ".".join(str(p) for p in sys.version_info[:3])
    if python_ok():
        add(f"Python {version_text} at {sys.executable} "
            "(3.10 or newer)", "ok")
    else:
        add(f"Python {version_text} is too old; 3.10 or newer "
            f"is required. {python_hint()}", "fail")
    git = shutil.which("git")
    if git:
        add(f"git found at {git} (needed for the fix command)",
            "ok")
    else:
        add("git not found; demo, doctor, ingest, and the local "
            "app still work, the fix command needs git", "warn")

    manifest = read_manifest(install_root)
    if manifest is None:
        add(f"no install manifest at "
            f"{manifest_path(install_root)}; run the installer "
            "first", "fail")
        app_dir = None
        launcher = None
    else:
        add(f"installed version {manifest.get('version')} "
            f"(installed {manifest.get('installed_at')})", "ok")
        app_dir = pathlib.Path(manifest.get("app_dir", ""))
        launcher = pathlib.Path(manifest.get("launcher", ""))
        for rel in ("neugi_cli.py", "version.py",
                    "ui/index.html", "installer.py"):
            present = (app_dir / rel).is_file()
            add(f"installed file {rel} "
                + ("present" if present else "MISSING"),
                "ok" if present else "fail")
        if launcher.is_file():
            add(f"launcher present at {launcher}", "ok")
            if not is_windows() and not os.access(
                    launcher, os.X_OK):
                add("launcher is not executable; rerun the "
                    "installer", "fail")
            expected = manifest.get("launcher_sha256")
            if expected and sha256_file(launcher) != expected:
                add("launcher was changed after install; "
                    "reinstall to restore it, or expect "
                    "uninstall to ask before removing it", "warn")
            bin_dir = pathlib.Path(manifest.get("bin_dir", ""))
            if _bin_on_path(bin_dir):
                add("launcher folder is on your PATH, so "
                    "neugi-mothership works by name", "ok")
            elif is_linux() and posix_path_line_present(bin_dir):
                add("launcher folder is not on PATH in this "
                    "shell yet, but the marked profile line "
                    "is installed; open a new terminal and "
                    "neugi-mothership works by name", "warn")
            else:
                add("launcher folder is not on your PATH yet; "
                    f"call {launcher} by full path. "
                    + _path_hint(bin_dir), "warn")
        else:
            add(f"launcher MISSING at {launcher}; rerun the "
                "installer", "fail")
        recorded_python = manifest.get("python", "")
        if recorded_python and not pathlib.Path(
                recorded_python).exists():
            add(f"the Python used at install time is gone "
                f"({recorded_python}); reinstall so the "
                "launcher points at a Python that exists",
                "fail")

    # Same isolation semantics as `neugi-mothership doctor`:
    # missing bubblewrap warns (rc0) unless explicitly
    # required, so install health and standalone doctor agree.
    add(*_isolation_doctor_line(app_dir))

    # The local app binds loopback only; prove that is allowed.
    try:
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        probe.close()
        add("loopback networking works (the local app binds "
            "127.0.0.1 only)", "ok")
    except OSError as exc:
        add(f"loopback bind failed ({exc}); the local app "
            "cannot start until this is allowed", "fail")

    home = data_home()
    if home.exists():
        writable = os.access(home, os.W_OK)
        add(f"user data folder {home} exists"
            + ("" if writable else " but is not writable"),
            "ok" if writable else "fail")
    else:
        add(f"user data folder {home} will be created on "
            "first use", "ok")

    try:
        free = shutil.disk_usage(
            install_root if install_root.exists()
            else pathlib.Path.home()).free
        add(f"free disk space: {free / 1_000_000_000:.1f} GB",
            "ok" if free > 500_000_000 else "warn")
    except OSError:
        add("free disk space could not be read", "warn")

    if manifest is not None and app_dir is not None \
            and not getattr(args, "quick", False):
        status, detail = run_package_check(app_dir)
        if status == "ok":
            add("installed files match SHA256SUMS exactly", "ok")
        elif status == "absent":
            add("installed package carries no SHA256SUMS; "
                "integrity is not proven", "warn")
        else:
            # Bytecode caches are the one harmless difference:
            # running the CLI by hand (not through the launcher)
            # can leave __pycache__ behind. Everything else is
            # a real mismatch.
            real = [line for line in detail.splitlines()
                    if line.startswith("package: ")
                    and "__pycache__" not in line]
            if not real:
                add("installed files match SHA256SUMS exactly "
                    "(bytecode cache files ignored)", "ok")
            else:
                add("installed files do NOT match SHA256SUMS; "
                    "reinstall from a fresh package. First "
                    "differences: "
                    + "; ".join(real[:3]), "fail")

    if manifest is not None and launcher is not None \
            and launcher.is_file():
        try:
            proc = subprocess.run(
                launcher_probe_command(launcher),
                capture_output=True, text=True, timeout=60,
                    encoding="utf-8", errors="replace")
            out = (proc.stdout + proc.stderr).strip()
            if proc.returncode == 0 and out:
                add(f"launcher runs: {out.splitlines()[0]}", "ok")
            else:
                add("launcher did not answer --version; "
                    "reinstall, then run doctor again", "fail")
        except (OSError, subprocess.TimeoutExpired) as exc:
            add(f"launcher could not run ({exc})", "fail")

    marks = {"ok": "[ok]", "warn": "[..]", "fail": "[!!]"}
    for label, state in checks:
        say(f"  {marks[state]} {label}")
    failed = sum(1 for _label, state in checks if state == "fail")
    warned = sum(1 for _label, state in checks if state == "warn")
    if failed:
        say(f"doctor: {failed} item(s) need attention, "
            f"{warned} optional note(s). Fix the [!!] lines, "
            "then run doctor again.")
        return 1
    say(f"doctor: all required checks passed"
        + (f", {warned} optional note(s) above." if warned
           else "."))
    if not after_install:
        say("Product health check: neugi-mothership doctor")
    return 0


def cmd_status(args):
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if args.prefix else default_install_root())
    manifest = read_manifest(install_root)
    if manifest is None:
        return fail(f"not installed (no manifest at "
                    f"{manifest_path(install_root)})",
                    "run the installer for your operating system")
    for key in ("version", "installed_at", "os", "python",
                "app_dir", "launcher", "package_check",
                "checkpoint"):
        say(f"{key}: {manifest.get(key)}")
    folder, record = latest_checkpoint(install_root)
    say("rollback checkpoint: "
        + (str(folder) if folder else "none available"))
    return 0


def cmd_rollback(args):
    return _with_installer_lock(args, _cmd_rollback_locked)


def _cmd_rollback_locked(args):
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if args.prefix else default_install_root())
    problem = guard_install_root(install_root)
    if problem:
        return fail(problem)
    folder, record = latest_checkpoint(install_root)
    if folder is None:
        return fail("no rollback checkpoint is available",
                    "checkpoints are created by each install")
    current = read_manifest(install_root)
    launcher = pathlib.Path(record.get("launcher", ""))
    previous = record.get("previous_manifest")

    # Restore a same-version app folder that install moved aside.
    moved = record.get("moved_app_backup")
    if moved and pathlib.Path(moved).exists() and current:
        current_app = pathlib.Path(current.get("app_dir", ""))
        if current_app.exists():
            aside = folder / "app-rolled-back-from"
            if aside.exists():
                shutil.rmtree(aside)
            os.replace(current_app, aside)
        current_app.parent.mkdir(parents=True, exist_ok=True)
        os.replace(moved, current_app)
        say(f"restored previous app folder: {current_app}")

    if record.get("launcher_existed"):
        backup = folder / "launcher.bak"
        if backup.is_file():
            launcher.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(backup, launcher)
            if not is_windows():
                launcher.chmod(0o755)
            say(f"restored previous launcher: {launcher}")
    elif launcher.is_file():
        launcher.unlink()
        say(f"removed launcher (none existed before): {launcher}")

    if previous:
        write_json(manifest_path(install_root), previous)
        say("restored previous install manifest "
            f"(version {previous.get('version')})")
    else:
        path = manifest_path(install_root)
        if path.exists():
            path.unlink()
        say("removed install manifest (nothing was installed "
            "before the checkpoint)")

    if is_windows() and current \
            and current.get("path_added_by_installer") \
            and not (previous or {}).get(
                "path_added_by_installer"):
        bin_dir = pathlib.Path(current.get("bin_dir", ""))
        try:
            if windows_path_remove(bin_dir):
                say(f"removed {bin_dir} from your user PATH "
                    "(the rolled-back install had added it)")
        except OSError as exc:
            say(f"note: could not update your user PATH "
                f"({exc}); remove {bin_dir} from it by hand "
                "if present")
    if current and current.get("posix_path_rc_files") \
            and not (previous or {}).get(
                "posix_path_rc_files"):
        for name in remove_posix_path(
                current["posix_path_rc_files"],
                current.get("posix_path_rc_created") or []):
            say(f"removed marked PATH line from {name} "
                "(the rolled-back install had added it)")
    if not previous:
        say("the app copy and checkpoints stay under "
            f"{install_root} so a reinstall is fast; "
            "uninstall removes them")
    record["rolled_back"] = True
    record["rolled_back_at"] = now_stamp()
    write_json(folder / "checkpoint.json", record)
    say("rollback complete. User data was not touched.")
    say("Check with: python3 installer.py doctor")
    return 0


def _inside(child, parent):
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


_SHORTCUT_BASENAMES = {
    "neugi-mothership.desktop", "neugi-mothership.png",
    "NeuGI MotherShip.lnk", "NeuGI MotherShip.bat",
    "NeuGI MotherShip.app",
}
# Files inside a macOS .app bundle the shortcut install wrote.
_BUNDLE_BASENAMES = {"Info.plist", "launcher", "icon.icns",
                     "icon.png"}


def _shortcut_files(manifest):
    """Shortcut files this install recorded, oldest first.

    New manifests list every written file (entry + icon).
    Older manifests recorded only the entry path, so the
    Linux icon and the Windows .lnk/.bat sibling are derived
    from it. Only known shortcut file names are ever
    returned: a tampered manifest cannot turn uninstall into
    a general file deleter.
    """
    recorded = manifest.get("desktop_shortcut_files") or []
    entry = manifest.get("desktop_shortcut")
    candidates = [pathlib.Path(name).expanduser()
                  for name in recorded if name]
    if entry:
        entry_path = pathlib.Path(entry).expanduser()
        if entry_path not in candidates:
            candidates.insert(0, entry_path)
        if entry_path.name == "neugi-mothership.desktop":
            icon = (entry_path.parent.parent / "icons"
                    / "hicolor" / "512x512" / "apps"
                    / "neugi-mothership.png")
            if icon not in candidates:
                candidates.append(icon)
        if entry_path.suffix in (".lnk", ".bat"):
            sibling = entry_path.with_suffix(
                ".bat" if entry_path.suffix == ".lnk" else ".lnk")
            if sibling not in candidates:
                candidates.append(sibling)
    files = []
    for path in candidates:
        if path.name in _SHORTCUT_BASENAMES or (
                path.name in _BUNDLE_BASENAMES
                and "NeuGI MotherShip.app" in path.parts):
            if path not in files:
                files.append(path)
    return files


def _remove_shortcut_files(files):
    """Delete recorded shortcut files; returns removed paths.

    The macOS .app bundle is removed as a whole only when it
    is a real directory (never a symlink) holding our
    Contents/Info.plist; bundle member files recorded
    individually are then already gone and skipped.
    """
    removed = []
    for path in files:
        try:
            if path.name == "NeuGI MotherShip.app":
                if path.is_symlink():
                    path.unlink()
                    removed.append(path)
                elif path.is_dir() and (
                        path / "Contents" / "Info.plist"
                        ).is_file():
                    shutil.rmtree(path)
                    removed.append(path)
            elif path.is_symlink() or path.is_file():
                path.unlink()
                removed.append(path)
        except OSError as exc:
            say(f"note: could not remove desktop shortcut "
                f"file {path} ({exc}); remove it by hand")
    return removed


def cmd_uninstall(args):
    return _with_installer_lock(args, _cmd_uninstall_locked)


def _cmd_uninstall_locked(args):
    install_root = (pathlib.Path(args.prefix).expanduser()
                    if args.prefix else default_install_root())
    problem = guard_install_root(install_root)
    if problem:
        return fail(problem)
    manifest = read_manifest(install_root)
    if manifest is None:
        return fail(f"nothing to uninstall (no manifest at "
                    f"{manifest_path(install_root)})",
                    "if you installed with --prefix, pass the "
                    "same --prefix here")
    launcher = pathlib.Path(manifest.get("launcher", ""))
    app_dir = pathlib.Path(manifest.get("app_dir", ""))
    bin_dir = pathlib.Path(manifest.get("bin_dir", ""))
    home = data_home()

    if launcher.is_file():
        expected = manifest.get("launcher_sha256")
        if expected and sha256_file(launcher) != expected \
                and not args.force:
            return fail(
                f"the launcher at {launcher} was changed after "
                "install, so uninstall will not delete it "
                "blindly",
                "inspect it, then rerun with --force if it is "
                "safe to remove")
    if app_dir.exists() and not _inside(app_dir, install_root):
        return fail(
            f"the recorded app folder {app_dir} is outside the "
            f"install root {install_root}; refusing to delete "
            "outside the install root")

    shortcut_files = [path for path in _shortcut_files(manifest)
                      if path.is_symlink() or path.exists()]
    rc_files = manifest.get("posix_path_rc_files") or []

    plan = []
    if launcher.is_file():
        plan.append(f"remove launcher {launcher}")
    for path in shortcut_files:
        if any(other.name == "NeuGI MotherShip.app"
               and other in path.parents
               for other in shortcut_files):
            continue  # bundle members ride with the .app
        plan.append(f"remove desktop shortcut file {path} "
                    "(installed by the installer)")
    if install_root.exists():
        plan.append(f"remove install folder {install_root} "
                    "(app copy, manifest, checkpoints)")
    if is_windows() and manifest.get("path_added_by_installer"):
        plan.append(f"remove {bin_dir} from your user PATH "
                    "(the installer added it)")
    for name in rc_files:
        plan.append(f"remove the marked PATH line from {name} "
                    "(only the installer's line; your own "
                    "lines stay)")
    if args.purge_data:
        plan.append(f"remove user data folder {home} "
                    "(--purge-data was given)")
    else:
        plan.append(f"keep user data folder {home} "
                    "(add --purge-data to remove it too)")
    plan.append("keep the folder you unpacked the package into; "
                "delete it yourself if you want it gone")

    say("Uninstall plan:")
    for item in plan:
        say(f"  - {item}")
    if args.dry_run:
        say("dry run: nothing was removed.")
        return 0

    if launcher.is_file():
        launcher.unlink()
        say(f"removed launcher {launcher}")
    for path in _remove_shortcut_files(shortcut_files):
        say(f"removed desktop shortcut file {path}")
    if rc_files:
        for name in remove_posix_path(
                rc_files,
                manifest.get("posix_path_rc_created") or []):
            say(f"removed marked PATH line from {name}")
    if is_windows() and manifest.get("path_added_by_installer"):
        try:
            if windows_path_remove(bin_dir):
                say(f"removed {bin_dir} from your user PATH")
        except OSError as exc:
            say(f"note: could not update your user PATH ({exc}); "
                f"remove {bin_dir} from it by hand if present")
    if install_root.exists():
        shutil.rmtree(install_root)
        say(f"removed install folder {install_root}")
    if args.purge_data and home.exists():
        if home.resolve() == pathlib.Path.home().resolve():
            return fail("refusing to purge the home folder itself")
        shutil.rmtree(home)
        say(f"removed user data folder {home}")
    say("uninstall complete.")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="installer.py",
        description="Install, check, roll back, or uninstall "
                    "NeuGI MotherShip for this user. No "
                    "administrator rights, no network.")
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser(
        "install", help="install for the current user")
    install.add_argument("--prefix", default=None,
                         help="install root folder")
    install.add_argument("--bin-dir", default=None,
                         help="folder for the neugi-mothership "
                              "launcher")
    install.add_argument("--skip-package-check",
                         action="store_true",
                         help="install even if the package "
                              "files do not match SHA256SUMS")
    install.add_argument("--dry-run", action="store_true",
                         help="verify the package and print "
                              "the install plan, install "
                              "nothing")
    path_group = install.add_mutually_exclusive_group()
    path_group.add_argument(
        "--add-to-path", dest="add_to_path",
        action="store_true", default=True,
        help="add the launcher folder to your PATH "
             "(Windows user PATH; Linux one marked line in "
             "your shell profile) (default)")
    path_group.add_argument(
        "--no-path", dest="add_to_path", action="store_false",
        help="do not touch your PATH or shell profiles "
             "(same as NEUGI_NO_PATH=1 on Linux)")
    install.add_argument(
        "--no-shortcut", action="store_true",
        help="do not install the desktop shortcut (Linux "
             "applications menu / Windows Start Menu / macOS "
             "~/Applications; unsigned)")
    open_group = install.add_mutually_exclusive_group()
    open_group.add_argument(
        "--open", action="store_true",
        help="open the desktop shell detached after a "
             "successful install (same as NEUGI_OPEN=1; "
             "suppressed by CI or a non-terminal stdout)")
    open_group.add_argument(
        "--no-open", action="store_true",
        help="never auto-open after install (same as "
             "NEUGI_NO_OPEN=1)")
    install.set_defaults(func=cmd_install)

    doctor = sub.add_parser(
        "doctor", help="check this install on this machine")
    doctor.add_argument("--prefix", default=None)
    doctor.add_argument("--quick", action="store_true",
                        help="skip the full SHA256SUMS check of "
                             "the installed files")
    doctor.set_defaults(func=cmd_doctor)

    status = sub.add_parser(
        "status", help="show what is installed")
    status.add_argument("--prefix", default=None)
    status.set_defaults(func=cmd_status)

    rollback = sub.add_parser(
        "rollback",
        help="restore the state before the last install")
    rollback.add_argument("--prefix", default=None)
    rollback.set_defaults(func=cmd_rollback)

    uninstall = sub.add_parser(
        "uninstall", help="remove the install for this user")
    uninstall.add_argument("--prefix", default=None)
    uninstall.add_argument("--dry-run", action="store_true",
                           help="print the plan, remove nothing")
    uninstall.add_argument("--purge-data", action="store_true",
                           help="also remove the user data "
                                "folder (~/.neugi-mothership)")
    uninstall.add_argument("--force", action="store_true",
                           help="remove the launcher even if it "
                                "was changed after install")
    uninstall.set_defaults(func=cmd_uninstall)
    return parser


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
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except KeyboardInterrupt:
        say("interrupted; nothing was switched over unless the "
            "output above says the install finished. Run "
            "doctor to check the current state.")
        return 130
    except OSError as exc:
        return fail(f"{exc.strerror or exc} ({exc.filename or ''})",
                    "check the folder exists and is writable, "
                    "then run the installer again; a checkpoint "
                    "was recorded before anything was switched")


if __name__ == "__main__":
    sys.exit(main())
