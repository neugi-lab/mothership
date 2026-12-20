"""Bubblewrap fence for workspace code execution (same-uid).

The executor/git paths already isolate executed code; the
editor surfaces (terminal approval tier, breakpoint snapshot,
DAP launch) ran approved workspace code as the harness uid
with the host filesystem open. Approval is consent, and now
it is also fenced by default:

- ``auto`` (default): bubblewrap namespace isolation when a
  real probe proves it works on this host -- uid/gid nobody,
  only the workspace root plus a throwaway home/tmp bound
  read-write, ``/usr`` read-only, empty ``/proc``, no network
  namespace route out. Secrets outside the binds (vault,
  authority key, ``~/.env``) do not exist inside.
- ``bwrap``: require it; refuse to run code without it.
- ``none``: explicit same-uid residual, labelled hard.

Operator override: ``NEUGI_WORKSPACE_ISOLATION=auto|bwrap|none``.
Every result records the mode that actually ran; policy-only
is never reported as isolation. Residuals: shared kernel (not
a VM), hosts without bubblewrap/user namespaces fall back to
labelled policy-only under ``auto``, DAP additionally binds
the MotherShip code tree read-only so its runner module is
importable inside, and a same-uid process not executed
through these paths can still read files the harness uid
owns. Full closure needs a separate uid/container for the
harness itself.
"""
import os
import pathlib
import shutil
import sys
import tempfile

from .confined_fs import WorkspaceError

MODES = ("auto", "bwrap", "none")
POLICY_ONLY = "policy-only (same-uid residual: code runs as " \
              "your uid with the host filesystem open)"


def requested_mode():
    mode = os.environ.get(
        "NEUGI_WORKSPACE_ISOLATION", "auto").strip().lower()
    return mode if mode in MODES else "auto"


def _bwrap_ok():
    try:
        from mothership_executor.isolation import bwrap_available
        return bwrap_available()
    except Exception:
        return False


def isolation_status(_os_name=None, _platform=None):
    # _os_name/_platform are injectable so the Windows and
    # macOS branches are testable on a Linux host without
    # patching os.name/sys.platform.
    is_windows = (os.name if _os_name is None
                  else _os_name) == "nt"
    is_macos = (sys.platform if _platform is None
                else _platform) == "darwin"
    mode = requested_mode()
    # Bubblewrap is Linux-only; do not probe for it (or
    # tell a Windows/macOS user to install it) there.
    available = False if (is_windows or is_macos) \
        else _bwrap_ok()
    if mode == "none":
        effective = POLICY_ONLY
    elif available:
        effective = "bwrap (uid nobody, workspace-only binds, " \
                    "no network)"
    elif mode == "bwrap":
        effective = "bwrap-required-unavailable (code refused)"
    else:
        effective = POLICY_ONLY
    if effective.startswith("bwrap ("):
        warning = None
    elif is_macos:
        warning = (
            "WARNING same-user: bubblewrap isolation is "
            "Linux-only and is not available on macOS, "
            "so workspace code execution is policy-only "
            "here; approved code can read files your "
            "macOS user can read and write outside the "
            "workspace. Set "
            "NEUGI_WORKSPACE_ISOLATION=bwrap to refuse "
            "code execution instead.")
    elif is_windows:
        warning = (
            "WARNING same-user: bubblewrap isolation is "
            "Linux-only and is not available on Windows, "
            "so workspace code execution is policy-only "
            "here; approved code can read files your "
            "Windows user can read and write outside the "
            "workspace. Set "
            "NEUGI_WORKSPACE_ISOLATION=bwrap to refuse "
            "code execution instead.")
    else:
        warning = (
            "WARNING same-uid: bubblewrap isolation is "
            "not in force for workspace code execution; "
            "approved code can read same-uid files "
            "(including mode-0600 credentials) and write "
            "outside the workspace. Install bubblewrap "
            "and allow unprivileged user namespaces, or "
            "set NEUGI_WORKSPACE_ISOLATION=bwrap to "
            "refuse code execution until then.")
    return {"requested": mode, "bwrap_available": available,
            "effective": effective, "warning": warning}


def wrap_code_argv(argv, workspace_root, env, extra_ro_binds=()):
    """Return (argv, label, cleanup_dir).

    ``env`` is copied; under bwrap HOME/TMPDIR point at the
    throwaway bind. ``cleanup_dir`` must be removed by the
    caller after the process ends (None when not wrapped).
    Raises WorkspaceError when isolation is required but
    unavailable (fail closed, code does not run).
    """
    mode = requested_mode()
    if mode == "none":
        return list(argv), POLICY_ONLY, None
    if not _bwrap_ok():
        if mode == "bwrap":
            raise WorkspaceError(
                "code isolation required "
                "(NEUGI_WORKSPACE_ISOLATION=bwrap) but "
                "bubblewrap/user namespaces are unavailable "
                "on this host; refusing to run code same-uid "
                "(fail closed)", status=503)
        return list(argv), POLICY_ONLY, None
    from mothership_executor.isolation import (
        backend_label, build_bwrap_argv)
    argv = list(argv)
    # An interpreter outside /usr (e.g. a home venv) does not
    # exist inside the namespace; use the system python3
    # there instead of failing every run.
    exe = pathlib.Path(argv[0])
    if exe.is_absolute() and "/usr" not in exe.parts[:2] \
            and pathlib.Path("/usr/bin/python3").exists() \
            and "python" in exe.name:
        argv[0] = "/usr/bin/python3"
    scratch = tempfile.mkdtemp(prefix="ms-ws-sandbox-")
    wrapped_env = dict(env)
    wrapped_env["HOME"] = scratch
    wrapped_env["TMPDIR"] = scratch
    try:
        wrapped = build_bwrap_argv(
            argv, workspace_root, scratch, scratch,
            wrapped_env, extra_ro_binds=extra_ro_binds)
    except Exception:
        shutil.rmtree(scratch, ignore_errors=True)
        if mode == "bwrap":
            raise
        return list(argv), POLICY_ONLY, None
    return wrapped, backend_label("bwrap"), scratch


def cleanup(scratch):
    if scratch:
        shutil.rmtree(scratch, ignore_errors=True)


def python_executable():
    return sys.executable
