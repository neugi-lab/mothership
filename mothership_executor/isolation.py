"""Linux bubblewrap isolation for executed code (same-uid mitigation).

Without isolation, an allowlisted interpreter or a user-configured
test command runs as the harness uid with the host filesystem
open: it can read same-uid files (including mode-0600
credentials and the human-authority key), write outside the
repo, read the parent process through /proc, and signal same-uid
processes. Environment scrubbing and rlimits are fences, not a
jail.

When bubblewrap (``bwrap``) is available and unprivileged user
namespaces work, executed code instead runs with:

- user + pid + network + ipc + uts + cgroup namespaces
  (``--unshare-all``), uid/gid 65534 (nobody) inside, all
  capabilities dropped, a new session, die-with-parent;
- a private mount namespace where only the sandbox repo, home
  and tmp directories are bind-mounted read-write, ``/usr``
  (and ``/lib``/``/lib64`` when present) read-only, ``/proc``
  an empty tmpfs (no parent cmdline/environ/mem), ``/dev`` the
  minimal bubblewrap device set, and ``/tmp`` a tmpfs;
- a cleared environment rebuilt from an explicit whitelist.

Files outside those binds -- the operator's home, credential
files, the authority key -- do not exist inside the namespace,
so same-uid reads and writes outside the sandbox fail with
ENOENT instead of succeeding. This is measured by regression
tests that try exactly those reads/writes.

Honest bounds: this is namespace isolation, not a VM. The
kernel is shared; a kernel or bubblewrap escape, or code that
the operator explicitly bind-mounts extra paths for, is out of
scope. Where bubblewrap or user namespaces are unavailable the
probe says so and callers must label the run policy-only (the
same-uid residual applies in full) or refuse, per policy --
never silently claim isolation.

This module is the single owner of the per-OS sandbox backends
for executed code (no parallel copies in workspace/git paths;
they reuse it):

- Linux: bubblewrap namespaces (above).
- macOS: ``sandbox-exec`` with a deny-default SBPL profile
  (sandbox dirs read-write, system dirs read-only, network
  denied). Same user, but the kernel refuses file access
  outside the profile. PARTIAL: profile + probe are wired and
  the probe gates use at runtime, but this profile has not
  been proven on physical macOS hardware in this build.
- Windows: a Job Object (kill-on-close, active-process and
  per-process memory limits) via ctypes. This is resource /
  process-tree containment ONLY: it is NOT AppContainer, the
  code still runs as the same Windows user with the host
  filesystem open, and assignment happens just after spawn
  (a child spawned in that window can escape the job).
  PARTIAL: not proven on physical Windows in this build.
- Windows AppContainer (explicit ``isolation="appcontainer"``
  only, never ``auto`` yet): profile + SID + security
  capabilities (no network capability by default) via
  CreateProcessW/STARTUPINFOEX, sandbox dirs ACL-granted to
  the AppContainer SID, plus the Job Object above. The
  selection, struct layout, quoting and call sequence are
  unit-tested on Linux with injected fake DLLs; the real
  launch is PARTIAL until a named physical Windows run
  proves containment, so ``auto`` stays Job Object.
- Egress: ``check_egress_host`` is the fail-closed allowlist
  decision for sandboxed-code egress. It is not a proxy: a
  sandboxed-code caller must still connect to a validated
  address (DNS can rebind between check and connect). The
  Python HTTP legs pin in mothership_http_transport and the
  web-research/connector/MCP legs pin in their own owners;
  this helper adds the allowlist contract they do not take.

A required backend that is unavailable on the host/platform
must refuse to run (fail closed), never downgrade silently;
``auto`` may fall back only to a labelled policy-only run.
"""
from __future__ import annotations

import ctypes
import ipaddress
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from pathlib import Path

ISOLATION_MODES = ("auto", "bwrap", "sandbox-exec",
                   "job-object", "appcontainer", "none")
_PROBE_CACHE = None
_SANDBOX_EXEC_PROBE_CACHE = None
_JOB_PROBE_CACHE = None
_APPCONTAINER_PROBE_CACHE = None


def _base_argv(bwrap):
    argv = [
        bwrap,
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop", "ALL",
        "--uid", "65534",
        "--gid", "65534",
        "--hostname", "mothership-sandbox",
        "--clearenv",
        "--ro-bind", "/usr", "/usr",
    ]
    # /bin, /sbin, /lib and /lib64 are symlinks into /usr on
    # merged-usr systems; recreate those symlinks inside (the
    # ELF interpreter is /lib64/ld-linux-*.so.2, so a missing
    # /lib64 makes every dynamically linked program fail to
    # exec). On non-merged systems bind the real directories.
    for name in ("bin", "sbin", "lib", "lib64"):
        host = Path("/") / name
        if host.is_symlink():
            target = os.readlink(host)
            if target.startswith("usr/"):
                argv += ["--symlink", target, "/" + name]
            else:
                argv += ["--ro-bind", str(host.resolve()),
                         "/" + name]
        elif host.is_dir():
            argv += ["--ro-bind", "/" + name, "/" + name]
    argv += [
        "--tmpfs", "/proc",
        "--dev", "/dev",
        "--tmpfs", "/tmp",
    ]
    return argv


# Fork-bomb fence for sandboxed code. It must be applied
# INSIDE the namespace (prlimit wrapping the command), never
# via preexec_fn before bwrap clones: RLIMIT_NPROC counts
# processes per real uid, so a host uid with more than the
# limit in threads (any normal desktop: a browser alone
# passes 256) made the namespace clone itself fail EAGAIN
# and every code run died (audit lane C, measured). Inside,
# uid is nobody with almost no processes, so 256 is the
# meaningful bound it was always meant to be.
BWRAP_NPROC_LIMIT = 256


def _prlimit_path():
    """prlimit visible inside the namespace, or None.

    Only /usr is bound read-only, so a prlimit outside /usr
    would not exist inside; /usr/bin/prlimit (util-linux) is
    the honest candidate. Absence is not fatal to isolation
    (namespaces still hold) but the NPROC fence is then not
    enforced inside, and backend_label says so."""
    candidate = Path("/usr/bin/prlimit")
    return str(candidate) if candidate.is_file() and \
        os.access(candidate, os.X_OK) else None


def bwrap_nproc_enforced():
    return _prlimit_path() is not None


def _argv0_prefix(argv):
    """Install prefix an absolute argv[0] would widen to, or
    None when no widening is needed (relative name, /usr)."""
    if not argv:
        return None
    exe = Path(str(argv[0]))
    # Windows rooted-but-driveless ("\home\someone\...")
    # is not is_absolute() yet still names a fixed place;
    # judge it too instead of waving it through.
    if not (exe.is_absolute() or exe.root) \
            or exe.parts[1:2] == ("usr",):
        return None
    return exe.parent.parent \
        if exe.parent.name == "bin" else exe.parent


def argv0_prefix_refused(argv, extra_ro_binds=()):
    """Prefix that must not be auto-bound/read-granted, or
    None. ``~/bin/python`` widens to the operator's whole
    home (every credential in it readable by sandboxed
    code); an ancestor of home, ``/``, ``/home`` and
    ``/Users`` widen further. An explicit operator
    extra_ro_bind of exactly that prefix is consent and
    clears the refusal. A venv under home
    (``~/proj/.venv/bin/python`` -> ``~/proj/.venv``) is a
    descendant, not home itself, and stays allowed."""
    prefix = _argv0_prefix(argv)
    if prefix is None:
        return None
    try:
        resolved = prefix.resolve()
    except OSError:
        resolved = prefix
    if any(str(Path(bind).resolve()) == str(resolved)
           for bind in extra_ro_binds):
        return None
    home = Path.home().resolve()
    if resolved in (Path("/"), Path("/home"), Path("/Users"),
                    Path("/root")) \
            or resolved.parent == resolved \
            or resolved == home or resolved in home.parents:
        # resolved.parent == resolved is any filesystem
        # root ("/", "C:\\", "D:\\"): /bin/python on
        # Windows resolves onto the current drive root,
        # which is neither "/" nor an ancestor of a home
        # on another drive, and must still refuse.
        return resolved
    # Another account's home (/home/<user>, /Users/<user>)
    # is a home too, whoever the operator is. Judge the
    # lexical prefix as well as the resolved one: macOS
    # resolves /home/<user> through the firmlink to
    # /System/Volumes/Data/home/<user>, and a Windows
    # rooted prefix resolves onto the current drive, so
    # the resolved shape alone misses both.
    for candidate in (prefix, resolved):
        parts = candidate.parts
        if len(parts) >= 3 and parts[-2] in ("home", "Users") \
                and (len(parts) == 3
                     or parts[-3] in ("Data", "Volumes")):
            return resolved
    return None


def _refuse_prefix(argv, extra_ro_binds):
    refused = argv0_prefix_refused(argv, extra_ro_binds)
    if refused is not None:
        raise ValueError(
            f"interpreter prefix {refused} is the operator "
            "home or an ancestor of it; auto-binding it "
            "would expose the whole home to sandboxed code. "
            "Use a system/venv interpreter, or bind the "
            "prefix explicitly via isolation_ro_binds / "
            "extra_ro_binds if that exposure is intended")
    return refused


def bwrap_available():
    """Probe once: does bubblewrap + userns actually work here?

    A present binary is not proof (user namespaces may be
    disabled, proc mounting restricted, seccomp in the way), so
    the probe runs a real minimal sandbox and checks the uid
    inside is nobody. The probe goes through build_bwrap_argv
    itself -- the exact shape a real run takes, prlimit
    wrapper included -- so a probe pass cannot diverge from
    run behaviour again (the preexec-NPROC bug was exactly
    that divergence: probe green, every run EAGAIN).
    """
    global _PROBE_CACHE
    if _PROBE_CACHE is not None:
        return _PROBE_CACHE
    ok = False
    if shutil.which("bwrap") and os.path.isdir("/usr"):
        try:
            with tempfile.TemporaryDirectory() as td:
                proc = subprocess.run(
                    build_bwrap_argv(
                        ["/usr/bin/id", "-u"], td, td, td,
                        {"PATH": "/usr/bin:/bin"}),
                    capture_output=True, text=True, timeout=10,
                    encoding="utf-8", errors="replace")
            ok = proc.returncode == 0 \
                and proc.stdout.strip() == "65534"
        except Exception:
            ok = False
    _PROBE_CACHE = ok
    return ok


def build_bwrap_argv(argv, repo, home, tmp, env, extra_ro_binds=()):
    """Wrap ``argv`` in bubblewrap bound to the sandbox dirs.

    ``repo``/``home``/``tmp`` are bind-mounted read-write at
    their host paths (so cwd and absolute paths inside the
    sandbox keep working); nothing else from the host
    filesystem is visible except read-only ``/usr`` and any
    explicit ``extra_ro_binds`` the operator opted into.
    ``env`` is the full whitelist environment for the command.
    """
    bwrap = shutil.which("bwrap")
    if not bwrap:
        raise RuntimeError("bubblewrap (bwrap) not found on PATH")
    _refuse_prefix(argv, extra_ro_binds)
    wrapped = _base_argv(bwrap)
    # An absolute argv[0] outside the binds (a CI/toolcache
    # or venv interpreter under /opt or a home prefix) does
    # not exist inside the namespace and every run fails to
    # exec. Bind its install prefix read-only: the parent
    # of a bin/ directory (so lib/ comes along), else the
    # executable's own directory. /usr is already bound.
    # A prefix that is/contains the operator home is
    # refused above, never auto-bound.
    prefix = _argv0_prefix(argv)
    if prefix is not None and prefix != Path("/") \
            and prefix.is_dir():
        wrapped += ["--ro-bind", str(prefix), str(prefix)]
    for bind in extra_ro_binds:
        wrapped += ["--ro-bind", str(bind), str(bind)]
    for directory in (repo, home, tmp):
        path = str(Path(directory).resolve())
        wrapped += ["--bind", path, path]
    for key in sorted(env):
        wrapped += ["--setenv", key, str(env[key])]
    wrapped += ["--chdir", str(Path(repo).resolve()), "--"]
    # RLIMIT_NPROC inside the namespace, after the clone
    # and uid switch (see BWRAP_NPROC_LIMIT). Callers must
    # NOT also set it in preexec_fn before bwrap.
    prlimit = _prlimit_path()
    if prlimit is not None:
        wrapped += [prlimit,
                    f"--nproc={BWRAP_NPROC_LIMIT}", "--"]
    wrapped += list(argv)
    return wrapped


# ------------------------------------------------------------------
# Backend selection (one owner; callers label from this, honestly)
# ------------------------------------------------------------------

_PLATFORM_BACKEND = {"darwin": "sandbox-exec", "win32": "job-object"}


def _real_probes():
    return {"bwrap": bwrap_available,
            "sandbox-exec": sandbox_exec_available,
            "job-object": job_object_available,
            "appcontainer": appcontainer_available}


def select_backend(mode, platform=None, probes=None):
    """Backend that will actually run for ``mode``, or None.

    ``auto`` picks the platform backend only when its real
    probe passes (Windows ``auto`` is Job Object, never
    AppContainer, until physical proof); a specific mode
    returns itself only on its own platform
    with a passing probe. None means: required mode must
    refuse (fail closed), ``auto``/``none`` run labelled
    policy-only. ``probes`` is injectable for tests.
    """
    if mode not in ISOLATION_MODES:
        raise ValueError(f"unknown isolation mode: {mode!r}")
    if mode == "none":
        return None
    platform = sys.platform if platform is None else platform
    probes = _real_probes() if probes is None else probes
    candidate = _PLATFORM_BACKEND.get(platform, "bwrap") \
        if mode == "auto" else mode
    # A backend only exists on its platform: requiring
    # sandbox-exec on Linux (or bwrap on macOS) is
    # unavailable, not a silent substitute.
    if candidate == "sandbox-exec" and platform != "darwin":
        return None
    if candidate == "job-object" and platform != "win32":
        return None
    if candidate == "appcontainer" and platform != "win32":
        return None
    if candidate == "bwrap" and platform in _PLATFORM_BACKEND:
        return None
    probe = probes.get(candidate)
    return candidate if probe is not None and probe() else None


def backend_label(backend):
    """Honest result label for a backend (never overclaims)."""
    if backend == "bwrap" and not bwrap_nproc_enforced():
        return ("bwrap (RLIMIT_NPROC not enforced inside: "
                "/usr/bin/prlimit missing, fork-bomb "
                "residual)")
    return {
        "bwrap": "bwrap",
        "sandbox-exec": "sandbox-exec (deny-default profile, "
                        "no network; same user)",
        "job-object": "job-object (not AppContainer; "
                      "same-user filesystem residual)",
        "appcontainer": "appcontainer (no network "
                        "capability; sandbox dirs "
                        "ACL-granted to the container SID; "
                        "PARTIAL, unproven on physical "
                        "Windows)",
    }[backend]


# ------------------------------------------------------------------
# macOS sandbox-exec (deny-default SBPL profile)
# ------------------------------------------------------------------

def _sbpl_path(path):
    text = str(Path(path).resolve())
    if any(ord(ch) < 0x20 or ord(ch) == 0x7f for ch in text):
        raise ValueError(f"control character in sandbox path: {path!r}")
    return '"' + text.replace("\\", "\\\\").replace(
        '"', '\\"') + '"'


# Read-only system roots a stock interpreter needs to exec at
# all (dyld, frameworks, CLT python). Deliberately NOT the
# operator's home, /private/var (beyond the dyld cache), or
# /Library wholesale.
# Read roots proven necessary on a real macOS runner
# (CI ladder 21 Dec 2026): without /Library + /opt +
# /private/var/folders + /private/tmp reads, even
# /usr/bin/true SIGABRTs under deny-default. Home is
# deliberately NOT a read root.
_SANDBOX_EXEC_RO = ("/usr", "/System", "/bin", "/sbin",
                    "/Library", "/opt", "/Applications",
                    "/private/var/db", "/private/etc",
                    "/private/var/folders", "/private/tmp",
                    "/dev")


def build_sandbox_profile(argv, repo, home, tmp,
                          extra_ro_binds=()):
    """Deny-default SBPL: sandbox dirs RW, system RO, no net."""
    # SBPL subpath matches the resolved path: macOS
    # /var and /tmp are symlinks to /private/..., so a
    # profile naming only the lexical path denies the
    # very dirs it means to allow. Name both spellings.
    def both(paths):
        out = []
        for p in paths:
            for spelling in (str(p),
                             str(Path(p).resolve())):
                if spelling not in out:
                    out.append(spelling)
        return out
    rw = both([repo, home, tmp])
    ro = both(list(_SANDBOX_EXEC_RO)
              + list(extra_ro_binds))
    # An absolute argv[0] outside the RO roots (homebrew/venv
    # interpreter) cannot exec unless its prefix is readable;
    # same widening as the bwrap prefix bind, including the
    # refusal when the prefix is/contains the operator home
    # (~/bin/python would grant file-read* on all of home).
    _refuse_prefix(argv, extra_ro_binds)
    if argv:
        exe = Path(str(argv[0]))
        if exe.is_absolute() and not any(
                str(exe).startswith(root + "/")
                for root in _SANDBOX_EXEC_RO):
            prefix = exe.parent.parent \
                if exe.parent.name == "bin" else exe.parent
            if prefix != Path("/"):
                ro.append(str(prefix))
    lines = [
        "(version 1)",
        "(deny default)",
        "(deny network*)",
        "(allow process-exec*)",
        "(allow process-fork)",
        "(allow process-codesigning*)",
        "(allow signal (target self))",
        "(allow sysctl-read)",
        # dyld/libSystem bootstrap: without mach-lookup
        # and metadata reads even /usr/bin/touch aborts
        # under deny-default on current macOS.
        "(allow mach*)",
        "(allow ipc-posix*)",
        "(allow ipc-sysv*)",
        "(allow process-info* (target self))",
        "(allow file-read-metadata)",
        # dyld maps the shared cache executable; without
        # this even /usr/bin/touch aborts (SIGABRT).
        "(allow file-map-executable "
        + " ".join(f"(subpath {_sbpl_path(p)})" for p in ro)
        + ")", 
        '(allow file-ioctl (subpath "/dev"))',
        "(allow file-read* "
        + " ".join(f"(subpath {_sbpl_path(p)})" for p in ro)
        + ' (literal "/")'
        + ' (literal "/etc/localtime")'
        + ' (literal "/private/etc/localtime"))',
        "(allow file-read* file-write* "
        + " ".join(f"(subpath {_sbpl_path(p)})" for p in rw)
        + ' (literal "/dev/null"))',
    ]
    return "\n".join(lines) + "\n"


def build_sandbox_exec_argv(argv, repo, home, tmp,
                            extra_ro_binds=(), _exe=None):
    exe = _exe or shutil.which("sandbox-exec")
    if not exe:
        raise RuntimeError("sandbox-exec not found on PATH")
    profile = build_sandbox_profile(
        argv, repo, home, tmp, extra_ro_binds=extra_ro_binds)
    return [exe, "-p", profile, *list(argv)]


def sandbox_exec_available():
    """Probe once: profile must allow inside, deny outside.

    A present binary is not proof (profile syntax drift, SIP
    policy), so the probe runs the real builder: touching a
    file inside the sandbox dir must succeed and touching one
    outside it must fail. Non-macOS hosts return False
    without probing. PARTIAL until proven on physical macOS:
    the runtime probe is what gates ``auto`` there.
    """
    global _SANDBOX_EXEC_PROBE_CACHE
    if _SANDBOX_EXEC_PROBE_CACHE is not None:
        return _SANDBOX_EXEC_PROBE_CACHE
    ok = False
    exe = shutil.which("sandbox-exec") \
        if sys.platform == "darwin" else None
    if exe and Path("/usr/bin/touch").exists():
        try:
            with tempfile.TemporaryDirectory() as td:
                inside = Path(td) / "inside"
                inside.mkdir()
                outside = Path(td) / "outside-marker"
                argv = build_sandbox_exec_argv(
                    ["/usr/bin/touch", str(inside / "ok")],
                    inside, inside, inside, _exe=exe)
                good = subprocess.run(
                    argv, capture_output=True, timeout=10)
                argv = build_sandbox_exec_argv(
                    ["/usr/bin/touch", str(outside)],
                    inside, inside, inside, _exe=exe)
                bad = subprocess.run(
                    argv, capture_output=True, timeout=10)
                ok = good.returncode == 0 \
                    and (inside / "ok").exists() \
                    and bad.returncode != 0 \
                    and not outside.exists()
        except Exception:
            ok = False
    _SANDBOX_EXEC_PROBE_CACHE = ok
    return ok


# ------------------------------------------------------------------
# Windows Job Object (resource/process-tree containment only;
# NOT AppContainer, same-user filesystem stays open)
# ------------------------------------------------------------------

JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9
_JOB_TERMINATE_EXIT_CODE = 0xC000013A  # STATUS_CONTROL_C_EXIT


class _IoCounters(ctypes.Structure):
    _fields_ = [(name, ctypes.c_uint64) for name in (
        "ReadOperationCount", "WriteOperationCount",
        "OtherOperationCount", "ReadTransferCount",
        "WriteTransferCount", "OtherTransferCount")]


class _JobBasicLimitInformation(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_uint32),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_uint32),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_uint32),
        ("SchedulingClass", ctypes.c_uint32),
    ]


class _JobExtendedLimitInformation(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JobBasicLimitInformation),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


def _job_limit_struct(max_processes, process_memory_bytes):
    if not (isinstance(max_processes, int)
            and not isinstance(max_processes, bool)
            and max_processes > 0):
        raise ValueError("max_processes must be a positive int")
    if not (isinstance(process_memory_bytes, int)
            and not isinstance(process_memory_bytes, bool)
            and process_memory_bytes > 0):
        raise ValueError(
            "process_memory_bytes must be a positive int")
    info = _JobExtendedLimitInformation()
    info.BasicLimitInformation.LimitFlags = (
        JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        | JOB_OBJECT_LIMIT_ACTIVE_PROCESS
        | JOB_OBJECT_LIMIT_PROCESS_MEMORY)
    info.BasicLimitInformation.ActiveProcessLimit = max_processes
    info.ProcessMemoryLimit = process_memory_bytes
    return info


def _kernel32():
    if os.name != "nt":
        raise RuntimeError(
            "Windows Job Objects are unavailable on this host")
    return ctypes.WinDLL("kernel32", use_last_error=True)


class WindowsJobObject:
    """Kill-on-close job with process/memory limits.

    ``assign(proc)`` takes a ``subprocess.Popen`` (its Windows
    process handle). Assignment is immediately after spawn, so
    a child spawned in that window can escape the job; that
    race is part of the honest label, not hidden. Closing the
    job (or the harness dying) terminates everything still in
    it, which is the process-tree fence Windows lacked.
    """

    def __init__(self, max_processes=64,
                 process_memory_bytes=1 << 30):
        kernel32 = _kernel32()
        info = _job_limit_struct(max_processes,
                                 process_memory_bytes)
        handle = kernel32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(),
                          "CreateJobObjectW failed")
        self._kernel32 = kernel32
        self._handle = handle
        if not kernel32.SetInformationJobObject(
                handle, _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION,
                ctypes.byref(info), ctypes.sizeof(info)):
            error = ctypes.get_last_error()
            self.close()
            raise OSError(error, "SetInformationJobObject failed")

    def assign(self, proc):
        handle = getattr(proc, "_handle", None)
        if handle is None:
            raise RuntimeError(
                "process has no Windows handle to assign")
        if not self._kernel32.AssignProcessToJobObject(
                self._handle, int(handle)):
            raise OSError(ctypes.get_last_error(),
                          "AssignProcessToJobObject failed")

    def terminate(self):
        if self._handle:
            self._kernel32.TerminateJobObject(
                self._handle, _JOB_TERMINATE_EXIT_CODE)

    def close(self):
        if getattr(self, "_handle", None):
            self._kernel32.CloseHandle(self._handle)
            self._handle = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def job_object_available():
    """Probe once: create + limit + close a real job.

    Never assigns the harness process (kill-on-close would
    then kill the harness). Non-Windows returns False.
    PARTIAL until proven on physical Windows.
    """
    global _JOB_PROBE_CACHE
    if _JOB_PROBE_CACHE is not None:
        return _JOB_PROBE_CACHE
    ok = False
    if os.name == "nt":
        try:
            with WindowsJobObject(max_processes=1,
                                  process_memory_bytes=1 << 28):
                ok = True
        except Exception:
            ok = False
    _JOB_PROBE_CACHE = ok
    return ok


# ------------------------------------------------------------------
# Windows AppContainer (explicit mode only; PARTIAL until a
# named physical Windows run proves containment)
#
# Shape: CreateAppContainerProfile (userenv.dll) mints the
# container SID for a stable per-sandbox profile name;
# SECURITY_CAPABILITIES with NO capability SIDs by default
# (no internetClient, so no network) rides
# PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES into
# CreateProcessW with STARTUPINFOEX. Sandbox dirs are
# ACL-granted to the container SID with icacls (argv only)
# or the launch refuses: an AppContainer process that cannot
# read its own sandbox is a broken run, and one that can read
# the operator home would be a lie, so grants are explicit
# and bounded to the dirs the caller names. The Job Object
# above is assigned too (kill-on-close tree fence). Stdout/
# stderr go to files, stdin to NUL, environment is the
# caller's scrubbed block. ``auto`` never selects this yet.
# ------------------------------------------------------------------

import hashlib as _hashlib

_APPCONTAINER_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES = 0x00020009
EXTENDED_STARTUPINFO_PRESENT = 0x00080000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
STARTF_USESTDHANDLES = 0x00000100
_GENERIC_READ = 0x80000000
_GENERIC_WRITE = 0x40000000
_FILE_SHARE_READ_WRITE = 0x00000003
_CREATE_ALWAYS = 2
_OPEN_EXISTING = 3
_FILE_ATTRIBUTE_NORMAL = 0x80
_HANDLE_FLAG_INHERIT = 0x00000001
_WAIT_OBJECT_0 = 0x00000000
_WAIT_TIMEOUT = 0x00000102
_HRESULT_ALREADY_EXISTS = 0x800700B7
# Well-known capability SIDs (only granted on explicit ask;
# the executor never asks, network stays denied).
APPCONTAINER_CAPABILITIES = {
    "internetClient": "S-1-15-3-1",
    "internetClientServer": "S-1-15-3-2",
    "privateNetworkClientServer": "S-1-15-3-3",
}


def appcontainer_profile_name(seed):
    """Stable profile name for one sandbox seed (path/task).

    Deterministic so the container SID (and its ACL grants)
    is stable across runs of the same sandbox; hashed so a
    hostile seed cannot shape the name."""
    digest = _hashlib.sha256(
        str(seed).encode("utf-8", "surrogatepass")).hexdigest()
    return "mothership.sandbox." + digest[:32]


def validate_appcontainer_name(name):
    if not isinstance(name, str) \
            or not _APPCONTAINER_NAME_RE.fullmatch(name):
        raise ValueError(
            "AppContainer profile name must match "
            "[A-Za-z0-9._-]{1,64}")
    return name


def windows_command_line(argv):
    """Quote argv as one CreateProcessW command line.

    Implements the CommandLineToArgvW rules (backslash runs
    before a quote double, trailing backslashes double) so
    an argument with spaces/quotes cannot split into extra
    arguments inside the container."""
    if not argv or not all(isinstance(a, str) and "\x00" not in a
                           for a in argv):
        raise ValueError("argv must be non-empty strings")
    parts = []
    for arg in argv:
        if arg and not any(ch in arg for ch in ' \t"'):
            parts.append(arg)
            continue
        out = ['"']
        backslashes = 0
        for ch in arg:
            if ch == "\\":
                backslashes += 1
                continue
            if ch == '"':
                out.append("\\" * (backslashes * 2 + 1) + '"')
            else:
                out.append("\\" * backslashes + ch)
            backslashes = 0
        out.append("\\" * (backslashes * 2) + '"')
        parts.append("".join(out))
    return " ".join(parts)


def windows_env_block(env):
    """CREATE_UNICODE_ENVIRONMENT block: sorted NAME=value
    pairs, double-NUL terminated. Names/values with NUL or
    '=' in the name are refused, never silently mangled."""
    if not isinstance(env, dict):
        raise ValueError("env must be a dict")
    pairs = []
    for name in sorted(env, key=str.upper):
        value = env[name]
        if not isinstance(name, str) or not name \
                or "=" in name or "\x00" in name \
                or not isinstance(value, str) \
                or "\x00" in value:
            raise ValueError(f"bad environment entry {name!r}")
        pairs.append(f"{name}={value}")
    return "\x00".join(pairs) + "\x00\x00" if pairs else "\x00"


class _SidAndAttributes(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p),
                ("Attributes", ctypes.c_uint32)]


class _SecurityCapabilities(ctypes.Structure):
    _fields_ = [("AppContainerSid", ctypes.c_void_p),
                ("Capabilities", ctypes.POINTER(
                    _SidAndAttributes)),
                ("CapabilityCount", ctypes.c_uint32),
                ("Reserved", ctypes.c_uint32)]


class _StartupInfoW(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", ctypes.c_uint32), ("dwY", ctypes.c_uint32),
        ("dwXSize", ctypes.c_uint32),
        ("dwYSize", ctypes.c_uint32),
        ("dwXCountChars", ctypes.c_uint32),
        ("dwYCountChars", ctypes.c_uint32),
        ("dwFillAttribute", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p),
        ("hStdError", ctypes.c_void_p),
    ]


class _StartupInfoExW(ctypes.Structure):
    _fields_ = [("StartupInfo", _StartupInfoW),
                ("lpAttributeList", ctypes.c_void_p)]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [("hProcess", ctypes.c_void_p),
                ("hThread", ctypes.c_void_p),
                ("dwProcessId", ctypes.c_uint32),
                ("dwThreadId", ctypes.c_uint32)]


def _security_capabilities(sid_ptr, capability_ptrs=()):
    """SECURITY_CAPABILITIES for ``sid_ptr``; capability
    array kept alive on the returned object (``_keepalive``)
    because the struct only borrows the pointer."""
    caps = _SecurityCapabilities()
    caps.AppContainerSid = sid_ptr
    caps.CapabilityCount = len(capability_ptrs)
    caps.Reserved = 0
    if capability_ptrs:
        array = (_SidAndAttributes * len(capability_ptrs))()
        for index, ptr in enumerate(capability_ptrs):
            array[index].Sid = ptr
            # SE_GROUP_ENABLED
            array[index].Attributes = 0x00000004
        caps.Capabilities = array
        caps._keepalive = array
    else:
        caps.Capabilities = None
        caps._keepalive = None
    return caps


def _win_dlls():
    if os.name != "nt":
        raise RuntimeError(
            "Windows AppContainer is unavailable on this host")
    return {
        "kernel32": ctypes.WinDLL(
            "kernel32", use_last_error=True),
        "userenv": ctypes.WinDLL(
            "userenv", use_last_error=True),
        "advapi32": ctypes.WinDLL(
            "advapi32", use_last_error=True),
    }


class AppContainerError(RuntimeError):
    pass


class WindowsAppContainerRunner:
    """Launch one argv inside an AppContainer + Job Object.

    ``dlls``/``grant_runner``/``job_factory`` are injectable
    so the call sequence is unit-testable on Linux with fake
    DLLs (logic proof only, never containment evidence).
    Production passes nothing and uses real Win32. Any step
    failing refuses the launch (fail closed); a launched
    process that times out is terminated via the job/process
    handle and reported timed_out, never left running.
    """

    def __init__(self, profile_name, dlls=None,
                 grant_runner=None, job_factory=None):
        self.profile_name = validate_appcontainer_name(
            profile_name)
        self._dlls = dlls
        self._grant_runner = grant_runner
        self._job_factory = job_factory

    def _load(self):
        if self._dlls is None:
            self._dlls = _win_dlls()
        return self._dlls

    def _profile_sid(self, dlls):
        userenv = dlls["userenv"]
        sid = ctypes.c_void_p()
        hr = userenv.CreateAppContainerProfile(
            self.profile_name, "NeuGI MotherShip sandbox",
            "MotherShip executed-code sandbox (no network "
            "capability)", None, 0, ctypes.byref(sid))
        if hr == _HRESULT_ALREADY_EXISTS or (
                isinstance(hr, int)
                and (hr & 0xFFFFFFFF)
                == _HRESULT_ALREADY_EXISTS):
            hr = userenv.DeriveAppContainerSidFromAppContainerName(
                self.profile_name, ctypes.byref(sid))
        if hr != 0 or not sid.value:
            raise AppContainerError(
                "CreateAppContainerProfile failed "
                f"(HRESULT {hr:#x}); refusing to run "
                "uncontained")
        return sid

    def _sid_string(self, dlls, sid):
        advapi32 = dlls["advapi32"]
        text = ctypes.c_wchar_p()
        if not advapi32.ConvertSidToStringSidW(
                sid, ctypes.byref(text)) or not text.value:
            raise AppContainerError(
                "ConvertSidToStringSidW failed; cannot "
                "grant sandbox dirs to the container")
        value = text.value
        dlls["kernel32"].LocalFree(text)
        if not re.fullmatch(r"S-1-15-2-[0-9-]+", value):
            raise AppContainerError(
                f"unexpected AppContainer SID shape {value!r}")
        return value

    def _grant(self, sid_string, dirs, rights):
        runner = self._grant_runner or (
            lambda argv: subprocess.run(
                argv, capture_output=True, timeout=30))
        for path in dirs:
            argv = ["icacls.exe", str(path), "/grant",
                    f"*{sid_string}:(OI)(CI){rights}", "/Q"]
            result = runner(argv)
            if getattr(result, "returncode", 1) != 0:
                raise AppContainerError(
                    f"icacls grant failed for {path} "
                    f"(exit {result.returncode}); refusing "
                    "to launch a container that cannot "
                    "reach its sandbox")

    def _open_handle(self, kernel32, path, access,
                     disposition):
        handle = kernel32.CreateFileW(
            str(path), access, _FILE_SHARE_READ_WRITE, None,
            disposition, _FILE_ATTRIBUTE_NORMAL, None)
        if not handle or handle == -1:
            raise AppContainerError(
                f"CreateFileW failed for {path} "
                f"(error "
                f"{getattr(ctypes, 'get_last_error', lambda: 0)()})")
        if not kernel32.SetHandleInformation(
                handle, _HANDLE_FLAG_INHERIT,
                _HANDLE_FLAG_INHERIT):
            kernel32.CloseHandle(handle)
            raise AppContainerError(
                "SetHandleInformation failed for std handle")
        return handle

    def run(self, argv, cwd, env, timeout_s, stdout_path,
            stderr_path, grant_rw=(), grant_rx=(),
            max_processes=64,
            process_memory_bytes=1 << 30):
        dlls = self._load()
        kernel32 = dlls["kernel32"]
        command_line = windows_command_line(argv)
        env_block = windows_env_block(env)
        sid = self._profile_sid(dlls)
        handles = []
        attr_list = None
        job = None
        try:
            sid_string = self._sid_string(dlls, sid)
            self._grant(sid_string, grant_rw, "F")
            self._grant(sid_string, grant_rx, "RX")
            caps = _security_capabilities(sid.value)
            size = ctypes.c_size_t(0)
            kernel32.InitializeProcThreadAttributeList(
                None, 1, 0, ctypes.byref(size))
            if not size.value:
                raise AppContainerError(
                    "InitializeProcThreadAttributeList "
                    "reported no size")
            attr_list = ctypes.create_string_buffer(size.value)
            if not kernel32.InitializeProcThreadAttributeList(
                    attr_list, 1, 0, ctypes.byref(size)):
                raise AppContainerError(
                    "InitializeProcThreadAttributeList failed")
            if not kernel32.UpdateProcThreadAttribute(
                    attr_list, 0,
                    PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES,
                    ctypes.byref(caps), ctypes.sizeof(caps),
                    None, None):
                raise AppContainerError(
                    "UpdateProcThreadAttribute "
                    "(SECURITY_CAPABILITIES) failed; "
                    "refusing to launch without the "
                    "container token")
            # Append as opened (audit #27): a failure on the
            # second/third handle must still close the first.
            handles.append(self._open_handle(
                kernel32, "NUL", _GENERIC_READ, _OPEN_EXISTING))
            stdin_h = handles[-1]
            handles.append(self._open_handle(
                kernel32, stdout_path, _GENERIC_WRITE,
                _CREATE_ALWAYS))
            stdout_h = handles[-1]
            handles.append(self._open_handle(
                kernel32, stderr_path, _GENERIC_WRITE,
                _CREATE_ALWAYS))
            stderr_h = handles[-1]
            startup = _StartupInfoExW()
            startup.StartupInfo.cb = ctypes.sizeof(startup)
            startup.StartupInfo.dwFlags = STARTF_USESTDHANDLES
            startup.StartupInfo.hStdInput = stdin_h
            startup.StartupInfo.hStdOutput = stdout_h
            startup.StartupInfo.hStdError = stderr_h
            startup.lpAttributeList = ctypes.cast(
                attr_list, ctypes.c_void_p)
            proc_info = _ProcessInformation()
            cmd_buffer = ctypes.create_unicode_buffer(
                command_line)
            env_buffer = ctypes.create_unicode_buffer(
                env_block)
            created = kernel32.CreateProcessW(
                None, cmd_buffer, None, None, True,
                EXTENDED_STARTUPINFO_PRESENT
                | CREATE_UNICODE_ENVIRONMENT,
                env_buffer, str(cwd),
                ctypes.byref(startup),
                ctypes.byref(proc_info))
            if not created:
                raise AppContainerError(
                    "CreateProcessW failed "
                    f"(error {ctypes.get_last_error()}); "
                    "nothing ran")
            handles += [proc_info.hProcess, proc_info.hThread]
            # Job Object tree fence on top of the container.
            # Assignment is just after spawn (same labelled
            # race as job-object mode); failure terminates
            # the child rather than running unfenced.
            try:
                factory = self._job_factory or (
                    lambda: WindowsJobObject(
                        max_processes=max_processes,
                        process_memory_bytes=
                        process_memory_bytes))
                job = factory()
                holder = type("P", (), {})()
                holder._handle = proc_info.hProcess
                job.assign(holder)
            except Exception as exc:
                kernel32.TerminateProcess(
                    proc_info.hProcess, 1)
                kernel32.WaitForSingleObject(
                    proc_info.hProcess, 5000)
                raise AppContainerError(
                    "Job Object fence could not be applied "
                    f"inside AppContainer ({exc}); child "
                    "terminated, nothing left running"
                ) from exc
            wait_ms = max(1, int(timeout_s * 1000))
            outcome = kernel32.WaitForSingleObject(
                proc_info.hProcess, wait_ms)
            timed_out = outcome == _WAIT_TIMEOUT
            if timed_out:
                if job is not None:
                    job.terminate()
                kernel32.TerminateProcess(
                    proc_info.hProcess, 1)
                kernel32.WaitForSingleObject(
                    proc_info.hProcess, 5000)
            elif outcome != _WAIT_OBJECT_0:
                raise AppContainerError(
                    f"WaitForSingleObject returned "
                    f"{outcome:#x}; outcome uncertain")
            exit_code = ctypes.c_uint32()
            if not kernel32.GetExitCodeProcess(
                    proc_info.hProcess,
                    ctypes.byref(exit_code)):
                raise AppContainerError(
                    "GetExitCodeProcess failed; outcome "
                    "uncertain")
            return {"exit_code": int(exit_code.value),
                    "timed_out": timed_out,
                    "pid": int(proc_info.dwProcessId),
                    "profile": self.profile_name,
                    "sid": sid_string,
                    "capabilities": []}
        finally:
            if job is not None:
                job.close()
            if attr_list is not None:
                try:
                    kernel32.DeleteProcThreadAttributeList(
                        attr_list)
                except Exception:
                    pass
            for handle in handles:
                if handle:
                    kernel32.CloseHandle(handle)
            dlls["advapi32"].FreeSid(sid)


def appcontainer_available():
    """Probe once: real profile create + derive + delete.

    Non-Windows returns False without probing. The probe
    profile is unique and deleted again; a probe that
    cannot clean up still reports only what it proved.
    PARTIAL until proven on physical Windows: this gates
    the explicit mode, ``auto`` never picks it yet.
    """
    global _APPCONTAINER_PROBE_CACHE
    if _APPCONTAINER_PROBE_CACHE is not None:
        return _APPCONTAINER_PROBE_CACHE
    ok = False
    if os.name == "nt":
        name = appcontainer_profile_name(
            f"probe-{os.getpid()}")
        try:
            dlls = _win_dlls()
            runner = WindowsAppContainerRunner(
                name, dlls=dlls)
            sid = runner._profile_sid(dlls)
            try:
                ok = bool(runner._sid_string(dlls, sid))
            finally:
                dlls["advapi32"].FreeSid(sid)
                dlls["userenv"].DeleteAppContainerProfile(name)
        except Exception:
            ok = False
    _APPCONTAINER_PROBE_CACHE = ok
    return ok


# ------------------------------------------------------------------
# Egress allowlist decision for sandboxed code (fail closed;
# a decision helper, not a proxy -- caller pins the address)
# ------------------------------------------------------------------

_HOST_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")


def _normalise_host(host):
    if not isinstance(host, str) or not host \
            or len(host) > 253:
        return None
    host = host.strip().lower().rstrip(".")
    if not host or any(ch in host for ch in
                       " \t\r\n\x00/@:%_[]*?#\\"):
        return None
    try:
        return host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return None


def normalise_egress_host(host):
    """Public host normalisation for other egress-policy
    owners (browser M4): lowercased, trailing dot stripped,
    IDNA-encoded, or None when malformed. One owner for the
    spelling rules so policies cannot drift apart."""
    return _normalise_host(host)


_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def check_egress_host(host, allowlist, allow_private=False,
                      resolver=None, allow_fake_ip=False):
    """Return ``(allowed, reason)``; deny is the default.

    ``allowlist`` entries are exact hosts or ``*.domain``
    (subdomains only). Empty/malformed allowlist denies
    everything. Literal IPs and every DNS answer must be
    global addresses unless ``allow_private`` is explicitly
    True AND the host is allowlisted (loopback/private/
    link-local/reserved/metadata answers are refused, so a
    rebinding answer poisons the whole lookup). Numeric
    address spellings (``2130706433``, ``0x7f000001``) are
    refused. ``allow_fake_ip`` (default False, fail closed)
    mirrors web_research: only an allowlisted hostname whose
    answers fall in the 198.18.0.0/15 fake-IP TUN range is
    accepted, and only with that explicit consent; a literal
    fake-IP host stays refused, and loopback/metadata/other
    private answers stay refused in both modes (only the
    separate ``allow_private`` consent widens those).
    ``resolver(host) -> iterable of IP strings`` is
    injectable; the default is ``getaddrinfo``. Residual:
    check-then-connect can still rebind -- connect to a
    validated address with SNI/Host pinned, as the existing
    web/gateway egress paths do.
    """
    normalised = _normalise_host(host)
    if normalised is None:
        return False, f"malformed egress host: {host!r}"
    if isinstance(allowlist, (str, bytes)) or not allowlist:
        return False, "egress allowlist is empty (deny all)"
    matched = False
    for entry in allowlist:
        if not isinstance(entry, str):
            continue
        wildcard = entry.startswith("*.")
        bare = _normalise_host(entry[2:] if wildcard else entry)
        if bare is None:
            continue
        if wildcard:
            matched = normalised != bare and \
                normalised.endswith("." + bare)
        else:
            matched = normalised == bare
        if matched:
            break
    if not matched:
        return False, f"host {normalised!r} not in egress allowlist"
    labels = normalised.split(".")
    if all(re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", label)
           for label in labels):
        try:
            literal = ipaddress.ip_address(normalised)
        except ValueError:
            return False, ("numeric address spelling refused: "
                           f"{normalised!r}")
        addresses = [literal]
        literal_host = True
    else:
        literal_host = False
        if any(not _HOST_LABEL_RE.match(label)
               for label in labels):
            return False, f"malformed egress host: {host!r}"
        try:
            if resolver is not None:
                answers = list(resolver(normalised))
            else:
                answers = [info[4][0] for info in
                           socket.getaddrinfo(
                               normalised, 443,
                               type=socket.SOCK_STREAM)]
            addresses = [ipaddress.ip_address(str(a))
                         for a in answers]
        except Exception as exc:
            return False, f"egress host does not resolve: {exc}"
        if not addresses:
            return False, "egress host does not resolve"
    fake_ip = False
    for ip in addresses:
        embedded = None
        if isinstance(ip, ipaddress.IPv6Address):
            embedded = ip.ipv4_mapped or ip.teredo \
                or ip.sixtofour
            if isinstance(embedded, tuple):
                embedded = embedded[1]
        for candidate in (ip, embedded):
            if candidate is None:
                continue
            if candidate.is_global:
                continue
            if isinstance(candidate, ipaddress.IPv4Address) \
                    and candidate in _FAKE_IP_NET:
                if literal_host:
                    return False, (
                        f"literal fake-IP host {normalised!r} "
                        "refused; fake-IP consent covers "
                        "allowlisted hostnames only")
                if not allow_fake_ip:
                    return False, (
                        f"egress host {normalised!r} resolves "
                        f"to fake-IP address {candidate} "
                        "(198.18.0.0/15 TUN range); refused "
                        "without explicit allow_fake_ip consent")
                fake_ip = True
                continue
            if not allow_private:
                return False, (
                    f"egress host {normalised!r} resolves to "
                    f"non-public address {candidate}; refused")
    if fake_ip:
        return True, (
            f"host {normalised!r} allowlisted, dns_mode="
            "fake_ip_tun (explicit allow_fake_ip consent)")
    return True, f"host {normalised!r} allowlisted, addresses public" \
        if not allow_private else \
        f"host {normalised!r} allowlisted (private explicitly allowed)"
