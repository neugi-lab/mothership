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
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

ISOLATION_MODES = ("auto", "bwrap", "none")
_PROBE_CACHE = None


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


def bwrap_available():
    """Probe once: does bubblewrap + userns actually work here?

    A present binary is not proof (user namespaces may be
    disabled, proc mounting restricted, seccomp in the way), so
    the probe runs a real minimal sandbox and checks the uid
    inside is nobody.
    """
    global _PROBE_CACHE
    if _PROBE_CACHE is not None:
        return _PROBE_CACHE
    bwrap = shutil.which("bwrap")
    ok = False
    if bwrap and os.path.isdir("/usr"):
        try:
            proc = subprocess.run(
                _base_argv(bwrap) + [
                    "--setenv", "PATH", "/usr/bin:/bin",
                    "/usr/bin/id", "-u"],
                capture_output=True, text=True, timeout=10)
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
    wrapped = _base_argv(bwrap)
    # An absolute argv[0] outside the binds (a CI/toolcache
    # or venv interpreter under /opt or a home prefix) does
    # not exist inside the namespace and every run fails to
    # exec. Bind its install prefix read-only: the parent
    # of a bin/ directory (so lib/ comes along), else the
    # executable's own directory. /usr is already bound.
    if argv:
        exe = Path(str(argv[0]))
        if exe.is_absolute() and exe.parts[1:2] != ("usr",):
            prefix = exe.parent.parent \
                if exe.parent.name == "bin" else exe.parent
            if prefix != Path("/") and prefix.is_dir():
                wrapped += ["--ro-bind", str(prefix),
                            str(prefix)]
    for bind in extra_ro_binds:
        wrapped += ["--ro-bind", str(bind), str(bind)]
    for directory in (repo, home, tmp):
        path = str(Path(directory).resolve())
        wrapped += ["--bind", path, path]
    for key in sorted(env):
        wrapped += ["--setenv", key, str(env[key])]
    wrapped += ["--chdir", str(Path(repo).resolve()), "--"]
    wrapped += list(argv)
    return wrapped
