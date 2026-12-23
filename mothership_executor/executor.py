"""Real-tool executor for NeuGI MotherShip: isolated git sandbox + policy.

Security model (honest bounds):
- Commands are argv lists only. A free-form shell string is rejected, so
  text coming from documents/models can never become shell syntax; the
  caller must translate intent into a structured instruction and the
  policy below decides whether it may run.
- Program allowlist (basename), no shell, scrubbed environment (no
  credentials, HOME/TMPDIR inside the sandbox), cwd confined to the repo.
- Network: when `unshare --map-root-user --net` works, every command runs
  in a fresh network namespace (loopback down, no routes). If unshare is
  unavailable the result says so (`network_isolation="policy-only"`):
  network-capable programs are simply not on the allowlist. That is a
  policy bound, not kernel isolation, and is reported as such.
- Hard timeout (whole process group killed on POSIX; the leader
  only on Windows), output byte cap, rlimits where the platform
  has them (CPU seconds, file size, open files, process count;
  POSIX only, absent on Windows).
- File writes are confined to the repo; `..` escapes and symlink escapes
  are rejected. Git state (status/diff/commit/rollback) is first-class so
  the harness can checkpoint and undo a task's work.

This is process-level sandboxing, not a VM/container boundary, and it is
NOT a security boundary against prompt injection. Code execution is
DENIED by default: `run` of an interpreter and `run_tests` are rejected
unless the caller explicitly sets ExecPolicy(allow_code_execution=True),
a human approval decision per task. When code does run,
ExecPolicy.isolation controls the same-uid fence: "auto" (default)
uses bubblewrap namespace isolation (user/pid/net/mount namespaces,
uid nobody, only the repo, home and tmp bind-mounted; see isolation.py) when a
real probe proves it works on this host, and otherwise falls back to
the labelled policy-only mode; on macOS "auto" uses the
sandbox-exec deny-default profile and on Windows a Job Object
(kill-on-close + process/memory limits, NOT AppContainer:
same-user filesystem residual) when their probes pass (see
isolation.py; both PARTIAL until proven on physical hardware).
A specific mode ("bwrap"/"sandbox-exec"/"job-object"/
"appcontainer") requires that backend on its platform and
refuses to run without it. AppContainer is explicit-only:
"auto" on Windows stays Job Object until a named physical
Windows run proves AppContainer containment (PARTIAL).
(fail closed); "none" is the explicit
residual mode where code runs as the harness uid with the host
filesystem open (write outside the repo, read same-uid files incl.
mode-600 credentials, inspect /proc of the parent). Every result
records which mode actually ran in ExecResult.isolation; policy-only
and none are never reported as isolation.

v0.5.0 (executor lane, product spec): an optional
confused-deputy firewall (firewall.py) can gate every privileged
action -- execute, commit, rollback, sensitive write -- on grants,
principal, and instruction provenance, with per-action human
approval bound to the action digest; an optional outcome ledger
(ledger.py) records decisions and outcomes append-only. The firewall is STRICT BY DEFAULT
(firewall=None installs FirewallPolicy.strict()); a caller that
needs privileged actions attaches an approver or a labelled
opt-out policy (trusted_task()), and running with no gate at
all requires the explicit NO_FIREWALL_OPT_OUT sentinel, which
status() records. The ledger remains opt-in.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

try:
    import resource
except ImportError:  # Windows: no rlimits, no preexec_fn
    # The module must still import and run there; the
    # timeout/output caps still apply, the rlimit fence
    # does not (same pattern as git_executor.py).
    resource = None

from mothership_portable_lock import ConfinedDir

from .isolation import (
    BWRAP_NPROC_LIMIT,
    ISOLATION_MODES,
    AppContainerError,
    WindowsAppContainerRunner,
    WindowsJobObject,
    appcontainer_profile_name,
    backend_label,
    _prlimit_path,
    build_bwrap_argv,
    build_sandbox_exec_argv,
    select_backend,
)
from .treehash import execution_state_sha256, tree_sha256
from .firewall import (
    COMMIT,
    EXECUTE,
    NO_FIREWALL_OPT_OUT,
    ROLLBACK,
    TRUSTED_INSTRUCTION,
    Action,
    classify_argv,
    classify_write,
    default_firewall,
)

_TASK_ID_RE = re.compile(r"[^A-Za-z0-9._-]+")


class SandboxError(RuntimeError):
    pass


class PolicyError(SandboxError):
    """Instruction rejected by policy before anything ran."""


@dataclass(frozen=True)
class ExecPolicy:
    # Python aliases all mean this interpreter (see run()):
    # bare "python3" resolved through PATH is the Microsoft
    # Store stub on many Windows boxes (exit 9009, no output;
    # reaudit v0.10.14), and "python.exe" was not allowed
    # at all, so executor code runs could never work there.
    allowed_programs: frozenset = frozenset(
        {"python", "python3", "python.exe", "python3.exe",
         "git", "ls", "cat", "echo", "node", "pytest"}
    )
    default_timeout_s: float = 30.0
    max_timeout_s: float = 300.0
    max_output_bytes: int = 64 * 1024
    max_write_bytes: int = 1024 * 1024
    cpu_seconds: int = 60
    max_file_bytes: int = 16 * 1024 * 1024
    max_open_files: int = 256
    network: str = "deny"  # only "deny" is supported
    # Human gate (P0): interpreters/test runs execute arbitrary code
    # as the harness uid with host FS open. Default deny; a human caller
    # opts in per task for trusted code / real FS isolation only.
    allow_code_execution: bool = False
    # Same-uid fence for executed code (see isolation.py):
    # "auto" = platform backend (bwrap/sandbox-exec/job-object;
    # never appcontainer until physical Windows proof) when a
    # probe proves it works, else labelled policy-only;
    # a specific backend = require it, refuse without it;
    # "none" = explicit same-uid residual.
    isolation: str = "auto"
    # Extra host paths bind-mounted read-only inside the
    # bubblewrap sandbox (operator opt-in, e.g. a toolchain
    # under /opt). Empty by default: nothing else is visible.
    isolation_ro_binds: tuple = ()

    def __post_init__(self):
        # Validate fields (audit B3): a policy with a string
        # allowlist, NaN timeout or negative cap was accepted
        # and failed (or silently widened) at run time.
        programs = self.allowed_programs
        if isinstance(programs, (str, bytes)) or not isinstance(
                programs, (frozenset, set, list, tuple)):
            raise PolicyError(
                "allowed_programs must be a collection of "
                "program names")
        cleaned = frozenset(programs)
        if not cleaned or not all(
                isinstance(name, str) and name
                and "/" not in name and "\\" not in name
                and "\x00" not in name for name in cleaned):
            raise PolicyError(
                "allowed_programs entries must be bare "
                "program names")
        object.__setattr__(self, "allowed_programs", cleaned)
        for label in ("default_timeout_s", "max_timeout_s"):
            value = getattr(self, label)
            if not (isinstance(value, (int, float))
                    and not isinstance(value, bool)
                    and math.isfinite(value) and value > 0):
                raise PolicyError(
                    f"{label} must be positive finite")
        if self.default_timeout_s > self.max_timeout_s:
            raise PolicyError(
                "default_timeout_s must not exceed "
                "max_timeout_s")
        for label in ("max_output_bytes", "max_write_bytes",
                      "cpu_seconds", "max_file_bytes",
                      "max_open_files"):
            value = getattr(self, label)
            if not (isinstance(value, int)
                    and not isinstance(value, bool)
                    and value > 0):
                raise PolicyError(
                    f"{label} must be a positive int")
        if self.network != "deny":
            raise PolicyError("only network='deny' is supported")
        if not isinstance(self.allow_code_execution, bool):
            raise PolicyError(
                "allow_code_execution must be a bool")
        if self.isolation not in ISOLATION_MODES:
            raise PolicyError(
                f"isolation must be one of {ISOLATION_MODES}")
        binds = self.isolation_ro_binds
        if isinstance(binds, (str, bytes)) or not isinstance(
                binds, (tuple, list)) or not all(
                isinstance(b, str)
                and (b.startswith("/")
                     or re.match(r"^[A-Za-z]:[\\/]", b))
                and "\x00" not in b for b in binds):
            raise PolicyError(
                "isolation_ro_binds must be absolute paths")
        object.__setattr__(
            self, "isolation_ro_binds", tuple(binds))


@dataclass
class ExecResult:
    ok: bool
    argv: list
    exit_code: int | None = None
    stdout: str = ""
    stderr: str = ""
    truncated: bool = False
    timed_out: bool = False
    rejected: str | None = None
    duration_ms: int = 0
    network_isolation: str = "policy-only"
    isolation: str = "none"

    def to_dict(self) -> dict:
        return asdict(self)


def _unshare_net_available() -> bool:
    exe = shutil.which("unshare")
    if not exe:
        return False
    try:
        p = subprocess.run(
            [exe, "--map-root-user", "--net", "true"],
            capture_output=True, timeout=5,
        )
        return p.returncode == 0
    except Exception:
        return False


class GitSandbox:
    """One isolated git workspace per task.

    Usage:
        with GitSandbox(task_id="fix-1") as sb:          # fresh repo
            sb.write_file("hello.py", "print('hi')\n")
            r = sb.run(["python3", "hello.py"])
            print(r.to_dict(), sb.diff())
            sha = sb.commit("add hello")
    Or seed from an existing local repo: GitSandbox(task_id=..., source=path)
    clones it (local, --no-hardlinks) and checks out branch mothership/<task>.
    """

    def __init__(self, task_id: str, source: str | Path | None = None,
                 policy: ExecPolicy | None = None, root: str | Path | None = None,
                 firewall=None, ledger=None, principal: str = "system",
                 provenance: str = TRUSTED_INSTRUCTION):
        self.policy = policy or ExecPolicy()
        if self.policy.network != "deny":
            raise PolicyError("only network='deny' is supported")
        self.task_id = _TASK_ID_RE.sub("-", task_id).strip("-.") or "task"
        # Confused-deputy firewall: STRICT BY DEFAULT (lane B).
        # firewall=None installs the strict library-default gate
        # (read/write granted; execute/commit/rollback/sensitive
        # write need digest-bound human approval). Running with
        # no gate is an explicit, labelled opt-out:
        # firewall=NO_FIREWALL_OPT_OUT. principal/provenance
        # describe who authored the instructions this sandbox
        # will execute; the harness sets them, plan content
        # never can (see execute_plan).
        if firewall is NO_FIREWALL_OPT_OUT:
            self.firewall = None
            self.firewall_label = NO_FIREWALL_OPT_OUT.label
        elif firewall is None:
            # ExecPolicy.allow_code_execution=True is the
            # documented explicit human opt-in per task; the
            # strict default gate honours exactly that opt-in
            # as its approver, scoped to execute/commit/
            # rollback from a trusted principal with trusted
            # provenance. Sensitive writes and network are
            # never approved by it, and untrusted-content plans
            # still need a real human approver.
            def _opt_in_approver(action):
                if not self.policy.allow_code_execution:
                    return False
                if action.action_class not in (
                        EXECUTE, COMMIT, ROLLBACK):
                    return False
                if action.principal not in ("user", "system") \
                        or action.provenance != \
                        TRUSTED_INSTRUCTION:
                    return False
                return {"approved_by":
                        "ExecPolicy.allow_code_execution opt-in",
                        "action_digest": action.digest()}

            self.firewall = default_firewall(
                approver=_opt_in_approver, ledger=ledger,
                task_id=self.task_id)
            self.firewall_label = (
                self.firewall.policy.label
                + "; approver=allow_code_execution opt-in"
                if self.policy.allow_code_execution
                else self.firewall.policy.label)
        else:
            self.firewall = firewall
            self.firewall_label = getattr(
                getattr(firewall, "policy", None), "label",
                "custom firewall (caller-supplied)")
        self.ledger = ledger if ledger is not None else (
            self.firewall.ledger
            if self.firewall is not None else None)
        if self.firewall is not None:
            self.firewall.task_id = self.task_id
        self.principal = principal
        self.provenance = provenance
        self._plan_principal = None
        self._plan_provenance = None
        self._own_root = root is None
        self.root = Path(root) if root else Path(
            tempfile.mkdtemp(prefix=f"mothership-{self.task_id}-"))
        self.repo = self.root / "repo"
        self.home = self.root / "home"
        self.tmp = self.root / "tmp"
        for d in (self.home, self.tmp):
            d.mkdir(parents=True, exist_ok=True)
        self._netns = _unshare_net_available()
        self.network_isolation = "netns" if self._netns else "policy-only"
        backend = select_backend(self.policy.isolation)
        if self.policy.isolation == "none":
            self.isolation_label = "none (same-uid residual)"
        elif backend is not None:
            self.isolation_label = backend_label(backend)
        elif self.policy.isolation != "auto":
            self.isolation_label = (
                f"{self.policy.isolation}-required-unavailable")
        else:
            self.isolation_label = "policy-only (same-uid residual)"
        self._setup_repo(source)

    # -- lifecycle ------------------------------------------------------
    def _env(self) -> dict:
        # Whitelist only: no credentials, no proxies, HOME inside sandbox.
        return {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(self.home),
            "TMPDIR": str(self.tmp),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_TERMINAL_PROMPT": "0",
            # Neutralize command-executing config even if a seeded
            # repo's .git/config carries it (env config beats repo
            # config; executor v0.1.1 hardening, kept in v0.5.0).
            "GIT_CONFIG_COUNT": "6",
            "GIT_CONFIG_KEY_0": "protocol.ext.allow",
            "GIT_CONFIG_VALUE_0": "never",
            "GIT_CONFIG_KEY_1": "core.fsmonitor",
            "GIT_CONFIG_VALUE_1": "",
            "GIT_CONFIG_KEY_2": "core.hooksPath",
            "GIT_CONFIG_VALUE_2": str(self.home / "no-hooks"),
            "GIT_CONFIG_KEY_3": "core.pager",
            "GIT_CONFIG_VALUE_3": "cat",
            "GIT_CONFIG_KEY_4": "core.editor",
            "GIT_CONFIG_VALUE_4": "true",
            "GIT_CONFIG_KEY_5": "credential.helper",
            "GIT_CONFIG_VALUE_5": "",
            "GIT_AUTHOR_NAME": "MotherShip Executor",
            "GIT_AUTHOR_EMAIL": "executor@mothership.local",
            "GIT_COMMITTER_NAME": "MotherShip Executor",
            "GIT_COMMITTER_EMAIL": "executor@mothership.local",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
        }

    def _git(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        # Host-side git must never run repo hooks or ext:: transports,
        # whatever a plan wrote into the tree (P1).
        p = subprocess.run(
            ["git", "-c", "core.hooksPath=/dev/null",
             "-c", "protocol.ext.allow=never", *args],
            cwd=self.repo, env=self._env(),
                           capture_output=True, text=True, timeout=60,
                               encoding="utf-8", errors="replace")
        if check and p.returncode != 0:
            raise SandboxError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
        return p

    def _setup_repo(self, source) -> None:
        if source is not None:
            src = Path(source).expanduser().resolve()
            if not (src / ".git").exists():
                raise SandboxError(f"source is not a git repo: {src}")
            p = subprocess.run(
                ["git", "clone", "--no-hardlinks", "--quiet", str(src), str(self.repo)],
                env=self._env(), capture_output=True, text=True, timeout=120,
                    encoding="utf-8", errors="replace")
            if p.returncode != 0:
                raise SandboxError(f"clone failed: {p.stderr.strip()}")
        else:
            self.repo.mkdir(parents=True, exist_ok=True)
            self._git("init", "--quiet", "-b", "main")
            (self.repo / "README.md").write_text("# MotherShip sandbox\n",
                encoding="utf-8", newline="\n")
            self._git("add", "-A")
            self._git("commit", "--quiet", "-m", "sandbox init")
        branch = f"mothership/{self.task_id}"
        self._git("checkout", "--quiet", "-B", branch)
        self.branch = branch

    def cleanup(self) -> None:
        if self._own_root and self.root.exists():
            shutil.rmtree(self.root, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.cleanup()
        return False

    # -- firewall + ledger (v0.5.0) ---------------------------------------
    def _authorize(self, action_class: str, op: str, detail: dict) -> None:
        """Gate one action through the firewall; raise PolicyError if
        denied. The strict gate is attached by default; only the
        explicit NO_FIREWALL_OPT_OUT sentinel removes it."""
        if self.firewall is None:
            return
        action = Action(
            action_class=action_class, op=op,
            principal=self._plan_principal or self.principal,
            provenance=self._plan_provenance or self.provenance,
            detail=detail)
        decision = self.firewall.authorize(action)
        if not decision.allowed:
            raise PolicyError(f"firewall denied {op}: {decision.reason}")

    def _record(self, op: str, action_class: str, status: str,
                detail: dict, evidence: bytes | None = None) -> None:
        if self.ledger is None:
            return
        self.ledger.record(
            task_id=self.task_id, op=op, action_class=action_class,
            status=status,
            principal=self._plan_principal or self.principal,
            provenance=self._plan_provenance or self.provenance,
            detail=detail,
            evidence_sha256=(hashlib.sha256(evidence).hexdigest()
                             if evidence is not None else None))

    # -- path confinement -------------------------------------------------
    def _confined(self, rel: str) -> Path:
        if not isinstance(rel, str) or not rel or "\x00" in rel:
            raise PolicyError(f"bad path: {rel!r}")
        p = Path(rel.replace("\\", "/"))
        from mothership_workspace.confined_fs import (
            alias_component, is_git_component)
        if any(is_git_component(part) for part in p.parts):
            raise PolicyError(f".git path rejected: {rel}")
        if any(alias_component(part) for part in p.parts
               if part not in (".", "..")):
            raise PolicyError(
                f"path alias spelling rejected: {rel}")
        if p.is_absolute():
            raise PolicyError(f"absolute path rejected: {rel}")
        target = (self.repo / p).resolve()
        if target != self.repo.resolve() and self.repo.resolve() not in target.parents:
            raise PolicyError(f"path escapes sandbox: {rel}")
        # Reject symlink components inside the repo pointing out.
        cur = self.repo
        for part in p.parts:
            cur = cur / part
            if cur.is_symlink():
                raise PolicyError(f"symlink path rejected: {rel}")
        return target

    def _open_confined(self, rel: str, write: bool = False,
                       create_parents: bool = False) -> int:
        """Open ``rel`` inside the repo, symlink-race-proof.

        _confined() checks the path, but a check-then-open by name
        can be raced: a component swapped for a symlink between the
        check and the open would redirect the read/write outside
        the workspace. ConfinedDir walks component by component
        with dir_fd + O_NOFOLLOW on POSIX, closing that: every
        directory and the final file are opened relative to an
        already-verified parent fd, and any symlink component
        fails with ELOOP. Windows has no dir_fd, so it uses the
        realpath-confined, reparse-refusing fallback there (see
        mothership_portable_lock.ConfinedDir for the residual).
        Hardlinked files (st_nlink > 1) are refused too: a hardlink
        inside the repo can name an inode outside it.
        """
        self._confined(rel)
        parts = [p for p in Path(rel).parts if p not in (".", "")]
        if not parts:
            raise PolicyError(f"path is the sandbox root: {rel!r}")
        if write:
            # No O_TRUNC yet: truncating before the hardlink
            # check below would already destroy the outside
            # inode a hardlink names.
            final_flags = os.O_WRONLY | os.O_CREAT
        else:
            final_flags = os.O_RDONLY
        try:
            with ConfinedDir(self.repo, parts[:-1],
                             create=create_parents) as parent:
                file_fd = parent.open_file(parts[-1], final_flags,
                                           0o644)
        except OSError as exc:
            raise PolicyError(
                f"path not confined/openable in sandbox: {rel} "
                f"({exc.strerror or exc})") from exc
        try:
            info = os.fstat(file_fd)
        except OSError as exc:
            os.close(file_fd)
            raise PolicyError(
                f"cannot stat sandbox path: {rel}") from exc
        if not stat.S_ISREG(info.st_mode):
            os.close(file_fd)
            raise PolicyError(f"not a regular file: {rel}")
        if info.st_nlink > 1:
            os.close(file_fd)
            raise PolicyError(
                f"hardlinked file rejected (may name an inode "
                f"outside the sandbox): {rel}")
        if write:
            os.ftruncate(file_fd, 0)
        return file_fd

    def write_file(self, rel: str, content: str) -> dict:
        if not isinstance(content, str):
            raise PolicyError("write content must be a string")
        data = content.encode("utf-8")
        if len(data) > self.policy.max_write_bytes:
            raise PolicyError(f"write too large: {len(data)} > {self.policy.max_write_bytes}")
        self._confined(rel)  # reject escapes before asking approval
        self._authorize(classify_write(rel), "write",
                        {"path": rel, "bytes": len(data)})
        fd = self._open_confined(rel, write=True, create_parents=True)
        try:
            view = memoryview(data)
            while view:
                view = view[os.write(fd, view):]
        finally:
            os.close(fd)
        self._record("write", classify_write(rel), "ok",
                     {"path": rel, "bytes": len(data)}, evidence=data)
        return {"path": rel, "bytes": len(data)}

    def read_file(self, rel: str, max_bytes: int | None = None) -> str:
        if max_bytes is not None and (not isinstance(max_bytes, int)
                                      or isinstance(max_bytes, bool)
                                      or max_bytes <= 0):
            raise PolicyError("max_bytes must be a positive int")
        cap = min(max_bytes or self.policy.max_output_bytes,
                  self.policy.max_output_bytes)
        fd = self._open_confined(rel)
        try:
            chunks, remaining = [], cap
            while remaining > 0:
                chunk = os.read(fd, remaining)
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            return b"".join(chunks).decode("utf-8", "replace")
        finally:
            os.close(fd)

    # -- execution ---------------------------------------------------------
    # Inverted classification (audit B3): only a known
    # non-code set may run without the human code-execution
    # opt-in. The old denylist {python3, node, pytest} let
    # perl/python3.12/ruby/bash/env/awk aliases in an extended
    # allowlist run code with allow_code_execution=False.
    # git here means the read-only subcommand/flag allowlist
    # below; cat/ls paths are confined; echo prints.
    _NON_CODE_PROGRAMS = frozenset({"git", "ls", "cat", "echo"})
    _CODE_PROGRAMS = frozenset(
        {"python", "python3", "python.exe", "python3.exe",
         "node", "pytest"})
    _PYTHON_ALIASES = frozenset(
        {"python", "python3", "python.exe", "python3.exe"})
    _GIT_READONLY = frozenset(
        {"status", "diff", "log", "show", "rev-parse", "ls-files"})
    _GIT_SAFE_FLAGS = frozenset(
        {"--porcelain", "--stat", "--oneline", "--name-only", "--short",
         "-s", "--", "--others", "--exclude-standard"})

    def _validate_argv(self, argv) -> list:
        if isinstance(argv, str) or not isinstance(argv, (list, tuple)) or not argv:
            raise PolicyError("command must be a non-empty argv list, not a shell string")
        if not all(isinstance(a, str) for a in argv):
            raise PolicyError("argv elements must be strings")
        argv = list(argv)
        prog = Path(argv[0]).name
        if prog not in self.policy.allowed_programs or argv[0] != prog:
            raise PolicyError(f"program not allowed: {argv[0]}")
        if prog not in self._NON_CODE_PROGRAMS \
                and not self.policy.allow_code_execution:
            raise PolicyError(
                f"code execution denied by default ({prog}): host FS is "
                "open at harness uid; requires human opt-in "
                "ExecPolicy(allow_code_execution=True) (P0)")
        for arg in argv[1:]:
            if "\x00" in arg:
                raise PolicyError("NUL byte in argument")
            # key=value forms hide paths from a plain parts check.
            value = arg.split("=", 1)[1] if "=" in arg else arg
            if value.startswith("/") and not value.startswith("/dev/null"):
                raise PolicyError(f"absolute path argument rejected: {arg}")
            if ".." in Path(value).parts:
                resolved = (self.repo / value).resolve()
                if self.repo.resolve() not in resolved.parents \
                        and resolved != self.repo.resolve():
                    raise PolicyError(f"argument escapes sandbox: {arg}")
        if prog == "git":
            self._validate_git_argv(argv)
        elif prog in ("cat", "ls"):
            paths_only = False
            for arg in argv[1:]:
                if arg == "--" and not paths_only:
                    paths_only = True
                    continue
                if arg.startswith("-") and not paths_only:
                    continue
                if arg == "-":
                    continue  # stdin, which run() sets to DEVNULL
                self._confined(arg)  # rejects .git, symlinks, escapes
        return argv

    def _validate_git_argv(self, argv) -> None:
        # git is a shell in disguise (-c core.fsmonitor=..., ext:: clone);
        # only read-only subcommands with safe flags may run (P1).
        args = argv[1:]
        # Global options come BEFORE the subcommand and redirect
        # the repo/config/helpers: git -C /elsewhere status,
        # git -c core.pager=<cmd> log, git --git-dir=<path> log.
        # None may run here, benign-looking or not (fail closed);
        # classify_argv floors them at EXECUTE/NETWORK likewise.
        if args and args[0].startswith("-"):
            raise PolicyError(
                f"git global option rejected: {args[0]}")
        if not args or args[0] not in self._GIT_READONLY:
            raise PolicyError(
                f"git subcommand not allowlisted: {args[0] if args else None!r}")
        pathspec_only = False
        for arg in args[1:]:
            if arg == "--":
                pathspec_only = True
                continue
            if pathspec_only:
                # Everything after -- is a pathspec: confine it
                # (symlink/.. /absolute/.git all rejected).
                self._confined(arg)
                continue
            # adversarial re-audit P1 (, patch internal-ref):
            # short-attached and --opt=<path> forms hide commands/paths
            # from a plain flag check. Reject explicitly, before the
            # allowlist, so these stay closed even if the allowlists
            # ever widen:
            #   git grep -O<cmd> / -O <cmd>  (open-files-in-pager)
            #   git log --output=<path>     (write outside sandbox)
            #   git blame --contents=<path>, commit -F<path> (host read)
            #   git --git-dir=<path> / -c core.fsmonitor=... (escape)
            if arg == "-O" or arg.startswith("-O"):
                raise PolicyError(f"git pager command flag rejected: {arg}")
            if arg.startswith("--output"):
                raise PolicyError(f"git output redirect rejected: {arg}")
            if arg.startswith("--contents") or arg.startswith("-F"):
                raise PolicyError(f"git host-file read flag rejected: {arg}")
            if arg in ("-c", "-C") or (
                    arg.startswith(("-c", "-C")) and len(arg) > 2
                    and not arg.startswith("--")):
                raise PolicyError(f"git global option rejected: {arg}")
            if arg.lower().startswith(
                    ("--git-dir", "--work-tree", "--namespace",
                     "--exec-path", "--config-env", "--ext-diff",
                     "--textconv", "--upload-pack", "--receive-pack",
                     "--exec")):
                raise PolicyError(f"git global option rejected: {arg}")
            if arg.startswith("-") and "=" in arg:
                raise PolicyError(
                    f"git --opt=value form not allowlisted: {arg}")
            if arg.startswith("-") and arg not in self._GIT_SAFE_FLAGS:
                raise PolicyError(f"git flag not allowlisted: {arg}")
            if "::" in arg:
                raise PolicyError(f"git transport syntax rejected: {arg}")
            if arg.startswith("!"):
                raise PolicyError(f"git shell alias rejected: {arg}")
            if not arg.startswith("-"):
                # Read confinement for rev:path / pathspec forms:
                # git show HEAD:.git/config and git log -- link/x
                # must not read outside the workspace. Plain revs
                # (HEAD, main, HEAD~1) confine trivially inside.
                if re.search(r"(?i)(^|[/:\\])\.git\.?([/\\]|$)",
                             arg):
                    raise PolicyError(
                        f".git path rejected: {arg}")
                candidate = arg.split(":", 1)[1] if ":" in arg \
                    else arg
                if candidate.startswith("(") and ")" in candidate:
                    candidate = candidate.split(")", 1)[1]
                if candidate:
                    self._confined(candidate)

    def run(self, argv, timeout_s: float | None = None) -> ExecResult:
        start = time.monotonic()
        try:
            argv = self._validate_argv(argv)
        except PolicyError as e:
            return ExecResult(ok=False, argv=list(argv) if isinstance(argv, (list, tuple)) else [str(argv)],
                              rejected=str(e), network_isolation=self.network_isolation,
                              duration_ms=int((time.monotonic() - start) * 1000))
        if timeout_s is not None and (not isinstance(timeout_s, (int, float))
                                      or isinstance(timeout_s, bool)
                                      or timeout_s <= 0):
            return ExecResult(ok=False, argv=argv,
                              rejected="timeout_s must be a positive number",
                              network_isolation=self.network_isolation,
                              duration_ms=int((time.monotonic() - start) * 1000))
        # P1: the approval digest for a run
        # binds the exact workspace contents that will execute, not
        # argv alone -- swapping test/source files after approval
        # changes the digest (and consumed approvals cannot replay
        # onto a changed tree).
        detail = {"argv": argv}
        if self.firewall is not None:
            try:
                detail["workspace_tree_sha256"] = tree_sha256(self.repo)
                detail["workspace_execution_state_sha256"] = \
                    execution_state_sha256(self.repo)
            except ValueError as e:
                return ExecResult(
                    ok=False, argv=argv,
                    rejected=f"workspace tree cannot be bound: {e}",
                    network_isolation=self.network_isolation,
                    duration_ms=int((time.monotonic() - start) * 1000))
        try:
            self._authorize(classify_argv(argv), "run", detail)
        except PolicyError as e:
            self._record("run", classify_argv(argv), "denied",
                         {"argv": argv, "reason": str(e)})
            return ExecResult(ok=False, argv=argv, rejected=str(e),
                              network_isolation=self.network_isolation,
                              duration_ms=int((time.monotonic() - start) * 1000))
        timeout = min(max(timeout_s or self.policy.default_timeout_s, 0.1),
                      self.policy.max_timeout_s)
        # Resolve a python alias to this interpreter, never
        # through PATH: the Store stub above. Validation and
        # the approval digest keep the caller's exact argv;
        # only the spawned command is resolved, and the
        # isolation builders bind/grant its real prefix.
        exec_argv = ([sys.executable, *argv[1:]]
                     if argv[0] in self._PYTHON_ALIASES
                     else argv)
        cmd = exec_argv
        run_env = self._env()
        isolation = "none"
        network_isolation = self.network_isolation
        # Isolation wraps code execution. Non-code programs
        # (read-only git subcommands, confined cat/ls, echo)
        # are already argv/path-confined and some host git
        # wrappers need /dev/fd, which the empty-/proc sandbox
        # deliberately does not provide.
        is_code = Path(argv[0]).name not in self._NON_CODE_PROGRAMS
        backend = select_backend(self.policy.isolation) \
            if is_code else None
        if backend == "bwrap":
            try:
                cmd = build_bwrap_argv(
                    exec_argv, self.repo, self.home, self.tmp,
                    run_env,
                    extra_ro_binds=self.policy.isolation_ro_binds)
            except (RuntimeError, ValueError) as e:
                return ExecResult(
                    ok=False, argv=argv,
                    rejected=f"isolation unavailable: {e}",
                    network_isolation=self.network_isolation,
                    isolation="bwrap-required-unavailable",
                    duration_ms=int(
                        (time.monotonic() - start) * 1000))
            isolation = backend_label("bwrap")
            network_isolation = "bwrap-netns"
            # Environment is rebuilt inside the namespace from
            # the whitelist; the outer process needs only PATH
            # to find bwrap itself.
            run_env = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
        elif backend == "sandbox-exec":
            # sandbox-exec execs argv[0] itself; resolve a bare
            # name against PATH first so the profile's
            # interpreter-prefix read rule sees the real path.
            resolved = exec_argv[0] if "/" in exec_argv[0] \
                else shutil.which(exec_argv[0]) or exec_argv[0]
            try:
                cmd = build_sandbox_exec_argv(
                    [resolved, *exec_argv[1:]], self.repo,
                    self.home,
                    self.tmp,
                    extra_ro_binds=self.policy.isolation_ro_binds)
            except (RuntimeError, ValueError) as e:
                return ExecResult(
                    ok=False, argv=argv,
                    rejected=f"isolation unavailable: {e}",
                    network_isolation=self.network_isolation,
                    isolation="sandbox-exec-required-unavailable",
                    duration_ms=int(
                        (time.monotonic() - start) * 1000))
            isolation = backend_label("sandbox-exec")
            network_isolation = "sandbox-exec-deny"
        elif backend == "job-object":
            # Containment is applied to the spawned process
            # below; filesystem/network stay same-user and the
            # labels say so.
            isolation = backend_label("job-object")
        elif backend == "appcontainer":
            # Explicit mode only (auto never picks it yet):
            # container token + ACL-granted sandbox dirs +
            # Job Object, no network capability. Launched
            # through the isolation owner below, not Popen.
            isolation = backend_label("appcontainer")
            network_isolation = "appcontainer-no-capability"
        elif is_code and self.policy.isolation not in ("auto", "none"):
            return ExecResult(
                ok=False, argv=argv,
                rejected="code isolation required "
                         f"(ExecPolicy.isolation="
                         f"{self.policy.isolation!r}) but that "
                         "backend is unavailable on this "
                         "host/platform; refusing to run "
                         "same-uid (fail closed)",
                network_isolation=self.network_isolation,
                isolation=f"{self.policy.isolation}"
                          "-required-unavailable",
                duration_ms=int((time.monotonic() - start) * 1000))
        elif not is_code:
            isolation = "not-applicable (non-code, confined)"
        elif self._netns:
            # Same clone-order rule as bwrap: NPROC goes
            # inside the namespace via prlimit, never in
            # preexec before unshare clones.
            prlimit = _prlimit_path()
            inner = ([prlimit,
                      f"--nproc={BWRAP_NPROC_LIMIT}", "--"]
                     if prlimit else []) + list(exec_argv)
            cmd = ["unshare", "--map-root-user", "--net",
                   "--", *inner]
            isolation = "netns-only (same-uid residual)" \
                if prlimit else \
                "netns-only (same-uid residual; " \
                "RLIMIT_NPROC not enforced: prlimit missing)"
        else:
            isolation = ("policy-only (same-uid residual; "
                         "RLIMIT_NPROC not enforced outside "
                         "a namespace)")
        out_path = self.tmp / "stdout.bin"
        err_path = self.tmp / "stderr.bin"
        policy = self.policy
        if backend == "appcontainer":
            return self._run_appcontainer(
                argv, exec_argv, run_env, timeout, start,
                isolation, network_isolation, classify_argv)

        # NPROC in preexec would run before bwrap/unshare
        # clones its namespace; RLIMIT_NPROC counts per real
        # uid, so a busy host uid (>256 threads) made the
        # clone fail EAGAIN and every isolated run died.
        # Those backends apply it inside via prlimit
        # (build_bwrap_argv / netns wrap above).
        nproc_inside = backend == "bwrap" or (
            backend is None and is_code and self._netns
            and self.policy.isolation in ("auto", "none"))

        def limits():
            if resource is None:
                return
            resource.setrlimit(resource.RLIMIT_CPU, (policy.cpu_seconds, policy.cpu_seconds + 5))
            resource.setrlimit(resource.RLIMIT_FSIZE, (policy.max_file_bytes, policy.max_file_bytes))
            resource.setrlimit(resource.RLIMIT_NOFILE, (policy.max_open_files, policy.max_open_files))
            # Audit v0.10.23 #23: no RLIMIT_NPROC here. It
            # counts per real uid, so outside a namespace it
            # is a false fence that breaks legitimate forks
            # on a busy uid; namespace backends apply it
            # inside via prlimit.

        timed_out = False
        output_capped = False
        job = None
        job_rejected = None
        with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            proc = subprocess.Popen(
                cmd, cwd=self.repo, env=run_env, stdin=subprocess.DEVNULL,
                stdout=out_f, stderr=err_f, start_new_session=True,
                # preexec_fn is POSIX-only (ValueError on
                # Windows); without resource there are no
                # rlimits to install anyway.
                preexec_fn=limits if resource is not None else None)
            if backend == "job-object":
                try:
                    job = WindowsJobObject()
                    job.assign(proc)
                except Exception as e:
                    if job is not None:
                        job.close()
                        job = None
                    if self.policy.isolation == "job-object":
                        # Required containment could not be
                        # applied: kill, do not run uncontained.
                        proc.kill()
                        proc.wait()
                        job_rejected = (
                            "job-object containment required "
                            f"but could not be applied: {e}")
                    else:
                        isolation = \
                            "policy-only (same-uid residual)"
            if job_rejected is not None:
                exit_code = proc.returncode
            else:
                # Poll instead of one wait: stdout/stderr land
                # in files, and on Windows there is no
                # RLIMIT_FSIZE to stop a flooding child filling
                # the disk before the timeout. Past the file
                # cap the tree is killed (best effort: job
                # object on Windows, process group on POSIX,
                # leader-only otherwise, labelled residual).
                # POSIX keeps RLIMIT_FSIZE as the hard fence;
                # this poll is the cross-platform backstop and
                # bounds overshoot to one poll interval.
                file_cap = max(policy.max_file_bytes,
                               policy.max_output_bytes)
                deadline = time.monotonic() + timeout
                exit_code = None
                while True:
                    exit_code = proc.poll()
                    if exit_code is not None:
                        break
                    over = False
                    for path in (out_path, err_path):
                        try:
                            if path.stat().st_size > file_cap:
                                over = True
                        except OSError:
                            pass
                    if over or time.monotonic() >= deadline:
                        timed_out = not over
                        output_capped = over
                        if job is not None:
                            job.terminate()
                        elif hasattr(os, "killpg") and hasattr(
                                signal, "SIGKILL"):
                            try:
                                os.killpg(proc.pid,
                                          signal.SIGKILL)
                            except (ProcessLookupError,
                                    PermissionError):
                                proc.kill()
                        else:
                            proc.kill()
                        exit_code = proc.wait()
                        break
                    # 2 ms: a flooding writer on Windows
                    # overshot the cap by 12 MB inside one
                    # 20 ms poll plus kill latency.
                    time.sleep(0.002)
            if job is not None:
                # Kill-on-close reaps any children the command
                # left behind; the leader has already exited.
                job.close()
        if job_rejected is not None:
            return ExecResult(
                ok=False, argv=argv, rejected=job_rejected,
                network_isolation=network_isolation,
                isolation="job-object-required-unavailable",
                duration_ms=int((time.monotonic() - start) * 1000))
        cap = self.policy.max_output_bytes
        # Read capped, never whole-file: the file may be at
        # the file cap, far above the output cap.
        with open(out_path, "rb") as handle:
            stdout_b = handle.read(cap)
        with open(err_path, "rb") as handle:
            stderr_b = handle.read(cap)
        truncated = (output_capped
                     or out_path.stat().st_size > cap
                     or err_path.stat().st_size > cap)
        if output_capped:
            stderr_b = (stderr_b + b"\n[output file cap "
                        b"exceeded; process killed]")[:cap]
        result = ExecResult(
            ok=(exit_code == 0 and not timed_out
                and not output_capped),
            argv=argv, exit_code=exit_code,
            stdout=stdout_b.decode("utf-8", "replace"),
            stderr=stderr_b.decode("utf-8", "replace"),
            truncated=truncated, timed_out=timed_out,
            network_isolation=network_isolation,
            isolation=isolation,
            duration_ms=int((time.monotonic() - start) * 1000))
        self._record("run", classify_argv(argv),
                     "ok" if result.ok else "failed",
                     {"argv": argv, "exit_code": exit_code,
                      "timed_out": timed_out,
                      "network_isolation": network_isolation,
                      "isolation": isolation},
                     evidence=stdout_b + b"\x00" + stderr_b)
        return result


    def _run_appcontainer(self, argv, exec_argv, run_env,
                          timeout, start, isolation,
                          network_isolation, classify):
        """One explicit-AppContainer run (Windows, PARTIAL).

        Same output caps and receipt shape as the Popen path;
        any container/grant/launch failure is a refusal,
        never a same-user fallback."""
        resolved = exec_argv[0] if ("/" in exec_argv[0]
                                    or "\\" in exec_argv[0]) \
            else shutil.which(exec_argv[0]) or exec_argv[0]
        exe_dir = str(Path(resolved).resolve().parent)
        grant_rx = [exe_dir, *self.policy.isolation_ro_binds]
        runner = WindowsAppContainerRunner(
            appcontainer_profile_name(str(self.root)))
        out_path = self.tmp / "stdout.bin"
        err_path = self.tmp / "stderr.bin"
        try:
            outcome = runner.run(
                [resolved, *exec_argv[1:]], cwd=self.repo,
                env=run_env, timeout_s=timeout,
                stdout_path=out_path, stderr_path=err_path,
                grant_rw=[self.repo, self.home, self.tmp],
                grant_rx=grant_rx)
        except (AppContainerError, RuntimeError,
                ValueError) as e:
            return ExecResult(
                ok=False, argv=argv,
                rejected=f"appcontainer isolation "
                         f"unavailable: {e}",
                network_isolation=network_isolation,
                isolation="appcontainer-required-unavailable",
                duration_ms=int(
                    (time.monotonic() - start) * 1000))
        cap = self.policy.max_output_bytes
        file_cap = max(self.policy.max_file_bytes, cap)
        stdout_b = err_b = b""
        output_capped = False
        for path, slot in ((out_path, "out"), (err_path, "err")):
            size = path.stat().st_size if path.exists() else 0
            output_capped = output_capped or size > file_cap
            data = path.read_bytes()[:cap] if path.exists() \
                else b""
            if slot == "out":
                stdout_b = data
            else:
                err_b = data
        truncated = output_capped or (
            out_path.exists()
            and out_path.stat().st_size > cap) or (
            err_path.exists()
            and err_path.stat().st_size > cap)
        if output_capped:
            err_b = (err_b + b"\n[output file cap exceeded]"
                     )[:cap]
        result = ExecResult(
            ok=(outcome["exit_code"] == 0
                and not outcome["timed_out"]
                and not output_capped),
            argv=argv, exit_code=outcome["exit_code"],
            stdout=stdout_b.decode("utf-8", "replace"),
            stderr=err_b.decode("utf-8", "replace"),
            truncated=truncated,
            timed_out=outcome["timed_out"],
            network_isolation=network_isolation,
            isolation=isolation,
            duration_ms=int(
                (time.monotonic() - start) * 1000))
        self._record("run", classify(argv),
                     "ok" if result.ok else "failed",
                     {"argv": argv,
                      "exit_code": outcome["exit_code"],
                      "timed_out": outcome["timed_out"],
                      "network_isolation":
                          network_isolation,
                      "isolation": isolation,
                      "appcontainer_profile":
                          outcome["profile"],
                      "appcontainer_capabilities":
                          outcome["capabilities"]},
                     evidence=stdout_b + b"\x00" + err_b)
        return result

    def run_tests(self, framework: str = "unittest", target: str = "tests",
                  timeout_s: float | None = None) -> ExecResult:
        self._confined(target)
        if framework == "unittest":
            argv = ["python3", "-m", "unittest", "discover", "-s", target, "-v"]
        elif framework == "pytest":
            argv = ["python3", "-m", "pytest", "-q", target]
        else:
            raise PolicyError(f"unknown test framework: {framework}")
        return self.run(argv, timeout_s=timeout_s)

    # -- git state -----------------------------------------------------------
    def status(self) -> dict:
        p = self._git("status", "--porcelain")
        changed = [line[3:] for line in p.stdout.splitlines() if line.strip()]
        return {"branch": self.branch, "changed_files": changed,
                "firewall": self.firewall_label,
                "isolation": self.isolation_label,
                "head": self._git("rev-parse", "HEAD").stdout.strip()}

    def diff(self, max_bytes: int | None = None) -> str:
        if max_bytes is not None and (not isinstance(max_bytes, int)
                                      or isinstance(max_bytes, bool)
                                      or max_bytes <= 0):
            raise PolicyError("max_bytes must be a positive int")
        cap = min(max_bytes or self.policy.max_output_bytes,
                  self.policy.max_output_bytes)
        tracked = self._git("diff", "HEAD").stdout
        untracked = self._git("ls-files", "--others", "--exclude-standard").stdout
        text = tracked
        if untracked.strip():
            text += "\n# untracked:\n" + untracked
        return text[:cap]

    def commit(self, message: str) -> str:
        if not isinstance(message, str):
            raise PolicyError("commit message must be a string")
        self._authorize(COMMIT, "commit", {"message": message[:200]})
        self._git("add", "-A")
        if not self._git("status", "--porcelain").stdout.strip():
            sha = self._git("rev-parse", "HEAD").stdout.strip()
            self._record("commit", COMMIT, "ok",
                         {"message": message[:200], "sha": sha,
                          "noop": True})
            return sha
        self._git("commit", "--quiet", "-m", message[:200])
        sha = self._git("rev-parse", "HEAD").stdout.strip()
        self._record("commit", COMMIT, "ok",
                     {"message": message[:200], "sha": sha})
        return sha

    def rollback(self) -> dict:
        self._authorize(ROLLBACK, "rollback", {})
        self._git("reset", "--hard", "--quiet", "HEAD")
        self._git("clean", "-fdq")
        status = self.status()
        self._record("rollback", ROLLBACK, "ok", {"head": status["head"]})
        return status

    # -- structured plan (the harness-facing entry point) --------------------
    def execute_plan(self, steps, principal: str | None = None,
                     provenance: str | None = None) -> list:
        """Run structured steps: {"op": "write"|"run"|"test"|"commit"|"rollback", ...}.

        Unknown ops and shell strings are rejected per-step; a rejected or
        failed step is reported, later steps still run unless stop_on_error.
        Malformed plans (non-list, non-object step, wrong-typed fields)
        yield structured per-step errors, never a crash (fail-closed).

        principal/provenance are harness-supplied identity for the
        firewall. Any "principal"/"provenance" fields inside a step
        are IGNORED: plan content cannot assert its own trust
        (confused-deputy guard).
        """
        if not isinstance(steps, list):
            return [{"ok": False,
                     "rejected": "plan must be a list of step objects"}]
        prev_principal, prev_provenance = (
            self._plan_principal, self._plan_provenance)
        if principal is not None:
            self._plan_principal = principal
        if provenance is not None:
            self._plan_provenance = provenance
        try:
            results = []
            for step in steps:
                if not isinstance(step, dict):
                    results.append({"ok": False,
                                    "rejected": "step must be an object with 'op'"})
                    continue
                op = step.get("op")
                if not isinstance(op, str):
                    results.append({"ok": False,
                                    "rejected": "step 'op' must be a string"})
                    continue
                try:
                    if op == "write":
                        if not isinstance(step.get("path"), str) \
                                or not isinstance(step.get("content"), str):
                            raise PolicyError(
                                "write needs string 'path' and 'content'")
                        results.append({"op": op, "ok": True,
                                        **self.write_file(step["path"], step["content"])})
                    elif op == "run":
                        if not isinstance(step.get("argv"), (list, tuple)):
                            raise PolicyError(
                                "run needs 'argv' as a list of strings")
                        results.append({"op": op, **self.run(step["argv"],
                                        timeout_s=step.get("timeout_s")).to_dict()})
                    elif op == "test":
                        framework = step.get("framework", "unittest")
                        target = step.get("target", "tests")
                        if not isinstance(framework, str) \
                                or not isinstance(target, str):
                            raise PolicyError(
                                "test 'framework'/'target' must be strings")
                        results.append({"op": op, **self.run_tests(
                            framework, target,
                            timeout_s=step.get("timeout_s")).to_dict()})
                    elif op == "commit":
                        message = step.get("message", "mothership task")
                        if not isinstance(message, str):
                            raise PolicyError(
                                "commit 'message' must be a string")
                        results.append({"op": op, "ok": True,
                                        "sha": self.commit(message)})
                    elif op == "rollback":
                        results.append({"op": op, "ok": True,
                                        **self.rollback()})
                    else:
                        results.append({"op": op, "ok": False,
                                        "rejected": f"unknown op: {op}"})
                except Exception as e:  # plan input is untrusted: never crash
                    results.append({"op": op, "ok": False,
                                    "rejected": f"{type(e).__name__}: {e}"})
                if step.get("stop_on_error") and not results[-1].get("ok"):
                    break
            return results
        finally:
            self._plan_principal = prev_principal
            self._plan_provenance = prev_provenance


def plan_to_json(results: list) -> str:
    return json.dumps(results, ensure_ascii=False, indent=2)
