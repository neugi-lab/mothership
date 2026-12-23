#!/usr/bin/env python3
"""Real git sandbox executor for NeuGI MotherShip (product path).

Executes a gate-approved workflow plan against a real local git
repository: work happens on a dedicated branch, every edit is an
allowlisted exact replacement, tests run only through user-configured
command templates (the model picks a label, never a command), the full
diff is previewable before anything is applied (approval gate), every
operation lands in a hash-chained audit log, and rollback restores the
base commit and deletes the work branch.

Safety bounds (fail closed):
- Paths: repo-relative only; absolute paths, ``..`` traversal, symlink
  components and anything outside the user-configured allowlist
  prefixes are rejected. Test files are read-only unless the user
  explicitly allowlists them.
- Operations: ``replace_exact`` (old text must occur exactly once),
  ``create_file`` (must not exist), ``run_tests`` (label must exist in
  the user-configured command table). No shell, no free-form commands,
  no network from the executor itself.
- Approval: ``apply`` refuses to run without an explicit approval
  record; ``preview`` computes the exact unified diff without touching
  the repository so a human (or a recorded auto-approve policy) can
  approve precisely what will happen. The approval manifest hash
  additionally binds every step in order -- including each
  ``run_tests`` label and its exact configured argv -- so swapping a
  test label or command after approval invalidates the approval
  (P1). Each run_tests step also binds
  the exact test target file tree (post-edit overlay) and, when
  tests execute, the whole worktree tree: swapping test/source
  contents after approval changes the manifest hash and apply
  refuses (P1, executor).
  A test command whose target tree cannot be resolved exactly
  from argv fails closed unless the caller declares
  ``test_targets={label: [repo-relative paths]}``.
- Size caps on edits; atomic writes with read-back hash verification.
- Test runner hardening (v0.1.2, executor lane): whitelist environment,
  network-namespace deny when available (honestly labelled
  "policy-only" otherwise), rlimits, process-group timeout kill,
  64 KiB retained-output cap. Same-uid fence: ``test_isolation``
  "auto" (default) runs tests inside bubblewrap namespace isolation
  (uid nobody, only the repo plus throwaway home/tmp bind-mounted)
  when a probe proves it works on this host; "bwrap" requires it and
  refuses same-uid execution without it; "none" is the explicit
  same-uid residual (host filesystem open at the harness uid).
  Every result records the mode that actually ran.
- Audit entries are hash-chained; ``verify_audit`` detects tampering.
- v0.5.0 (executor lane, product spec): optional
  confused-deputy firewall + append-only outcome ledger
  (mothership_executor.firewall / .ledger). When a firewall is
  attached, every apply step is authorized (the diff-hash approval
  record counts as the human approval for exactly those steps and
  is audited as such), and commit/rollback -- which have no approval
  record of their own -- are gated as privileged actions. Outcomes
  are recorded in the ledger when one is attached. Both opt-in;
  without them behavior is unchanged.
"""
import contextlib
import difflib
import hashlib
import hmac
import json
import os
import pathlib
import re
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import threading
import time

from mothership_portable_lock import (
    ConfinedDir, O_NOFOLLOW, flock_exclusive,
    is_reparse_point,
    replace_exact_text)

try:
    import resource
except ImportError:  # non-POSIX: rlimits unavailable, reported honestly
    resource = None

MAX_EDIT_CHARS = 20000
MAX_FILE_BYTES = 2_000_000
TEST_TIMEOUT_S = 600
TEST_OUTPUT_CAP_BYTES = 64 * 1024
# Test processes get a whitelist environment only (executor lane,
# integrated v0.1.2): no credentials, no proxy egress hints, no
# loader injection variables. HOME is kept so user tooling config
# still resolves; same-uid filesystem access remains a residual
# (see SECURITY.md), this whitelist is not a jail.
TEST_ENV_WHITELIST = ("PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE",
                      "TERM", "TMPDIR", "TZ", "SYSTEMROOT", "WINDIR")
_LABEL_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


def _cancelled(cancel_token):
    """Cooperative-cancel probe, same duck types as
    agent_loop.CancelToken (is_cancelled / threading.Event /
    zero-arg callable) without importing agent_loop here."""
    if cancel_token is None:
        return False
    is_cancelled = getattr(cancel_token, "is_cancelled", None)
    if isinstance(is_cancelled, bool):
        return is_cancelled
    is_set = getattr(cancel_token, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    if callable(cancel_token):
        return bool(cancel_token())
    return bool(is_cancelled)

# Host-side git hardening (lane A P0): the target repository is
# untrusted input. Its .git/hooks, .git/config (core.fsmonitor,
# filter/merge/diff drivers, credential helpers, ssh/proxy/editor
# commands, ext:: transport) and the caller's environment
# (GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_*, GIT_SSH_COMMAND, ...)
# must never turn a read-only status/rev-parse/checkout -- which
# runs before any human approval -- into host code execution.
# Pattern copied from mothership_executor/executor.py (_env/_git)
# and extended: every git invocation here gets neutralizing -c
# overrides (command-line config beats repo config), a whitelist
# environment with a throwaway HOME and no system/global config,
# and per-repo driver overrides enumerated from the effective
# config, because filter.<name>.smudge & friends cannot be
# wildcard-neutralized. Enumeration failure fails closed.
_GIT_NEUTRAL_CONFIG = (
    "core.hooksPath=/dev/null",
    "core.fsmonitor=",
    "protocol.ext.allow=never",
    "protocol.allow=never",
    "core.pager=cat",
    "core.editor=true",
    "sequence.editor=true",
    "credential.helper=",
    "core.sshCommand=",
    "core.gitProxy=",
    "core.askPass=",
    "core.alternateRefsCommand=",
    "diff.external=",
    "merge.default=",
    "gc.auto=0",
    "maintenance.auto=false",
)
# Driver keys in effective config that name a command git may run
# during checkout/status/diff/merge. Each is overridden to a
# no-op identity command (or emptied) for our invocations.
_GIT_DRIVER_KEY_RE = re.compile(
    r"^(filter|merge|diff)\.(.+)\."
    r"(clean|smudge|process|driver|command|textconv|required)$")
_GIT_DRIVER_NOOP = {
    "clean": "cat", "smudge": "cat", "process": "",
    "driver": "true", "command": "", "textconv": "cat",
    "required": "false",
}
_git_home_lock = threading.Lock()
_git_home = None


def _neutral_git_home():
    """One throwaway HOME for host git: no user gitconfig, no
    credential store, nothing repo-controlled is read from it."""
    global _git_home
    with _git_home_lock:
        if _git_home is None or not pathlib.Path(_git_home).is_dir():
            _git_home = tempfile.mkdtemp(prefix="mothership-git-home-")
        return _git_home


def _git_env():
    """Whitelist environment for host git. Dangerous GIT_* from
    the caller (GIT_DIR, GIT_WORK_TREE, GIT_CONFIG_COUNT/KEY_*,
    GIT_SSH_COMMAND, GIT_EXTERNAL_DIFF, GIT_PAGER, ...) are dropped
    by construction; only PATH/locale/TZ survive."""
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": _neutral_git_home(),
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "LC_ALL": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_COUNT": str(len(_GIT_NEUTRAL_CONFIG)),
    }
    if "TZ" in os.environ:
        env["TZ"] = os.environ["TZ"]
    for i, item in enumerate(_GIT_NEUTRAL_CONFIG):
        key, _, value = item.partition("=")
        env[f"GIT_CONFIG_KEY_{i}"] = key
        env[f"GIT_CONFIG_VALUE_{i}"] = value
    return env


class GitExecutorError(RuntimeError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- approval tree binding (P1) -------------
# Identical algorithm to mothership_executor/treehash.py; duplicated
# so this module stays standalone. A regression test asserts both
# implementations agree on the same tree.
MAX_TREE_FILES = 20000
MAX_TREE_BYTES = 512 * 1024 * 1024
_TREE_EXCLUDE_DIRS = set()  # v0.5.4: __pycache__ is hashed


def _tree_file_sha(path):
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            total += len(chunk)
            if total > MAX_TREE_BYTES:
                raise GitExecutorError(
                    "tree exceeds byte cap for approval hashing")
            h.update(chunk)
    return h.hexdigest(), total


def tree_sha256(root, targets=None, overlay=None):
    """sha256 binding exact contents under ``targets`` (default:
    whole tree). Symlinks recorded, never followed; .git and
    __pycache__ excluded; ``overlay`` {rel: planned text} binds
    post-edit contents. Missing/escaping targets and oversized
    trees raise -- fail closed, no approval digest."""
    root = pathlib.Path(root).resolve()
    overlay = overlay or {}
    entries = {}
    total_bytes = 0

    def add(rel, kind, sha):
        entries[rel] = (kind, sha)
        if len(entries) > MAX_TREE_FILES:
            raise GitExecutorError(
                "tree exceeds file cap for approval hashing")

    def walk(abs_dir, rel_dir):
        nonlocal total_bytes
        with os.scandir(abs_dir) as it:
            children = sorted(it, key=lambda e: e.name)
        for child in children:
            rel = f"{rel_dir}/{child.name}" if rel_dir else child.name
            if child.is_symlink():
                add(rel, "symlink",
                    _sha(os.readlink(child.path).encode()))
            elif child.is_dir(follow_symlinks=False):
                if child.name == ".git" and not rel_dir:
                    for sub in ("config", "hooks",
                                "info/attributes"):
                        target = pathlib.Path(child.path) / sub
                        if target.is_file():
                            sha, size = _tree_file_sha(target)
                            total_bytes += size
                            add(f".git/{sub}", "file", sha)
                        elif target.is_dir():
                            walk(target, f".git/{sub}")
                    continue
                walk(child.path, rel)
            elif child.is_file(follow_symlinks=False):
                sha, size = _tree_file_sha(child.path)
                total_bytes += size
                if total_bytes > MAX_TREE_BYTES:
                    raise GitExecutorError(
                        "tree exceeds byte cap for approval hashing")
                mode = oct(child.stat(follow_symlinks=False).st_mode & 0o777)
                add(rel, f"file:{mode}", sha)
            else:
                add(rel, "other", _sha(b""))

    if targets is None:
        targets = ["."]
    for target in targets:
        if not isinstance(target, str) or not target:
            raise GitExecutorError(f"bad tree target {target!r}")
        rel = target.rstrip("/")
        if rel in ("", "."):
            walk(root, "")
            continue
        parts = pathlib.PurePosixPath(rel).parts
        if pathlib.PurePosixPath(rel).is_absolute() or \
                any(p in ("..", ".", "") for p in parts):
            raise GitExecutorError(
                f"tree target escapes repository: {target!r}")
        abs_target = root.joinpath(*parts)
        overlay_hits = [p for p in overlay
                        if p == rel or p.startswith(rel + "/")]
        if abs_target.is_symlink():
            add(rel, "symlink", _sha(os.readlink(abs_target).encode()))
        elif abs_target.is_dir():
            walk(abs_target, rel)
        elif abs_target.is_file():
            sha, size = _tree_file_sha(abs_target)
            total_bytes += size
            add(rel, f"file:{oct(abs_target.stat().st_mode & 0o777)}", sha)
        elif not overlay_hits:
            raise GitExecutorError(
                f"test target does not exist: {target!r}")
    for rel, text in overlay.items():
        if targets == ["."] or any(
                rel == t.rstrip("/") or
                rel.startswith(t.rstrip("/") + "/") for t in targets):
            data = text.encode() if isinstance(text, str) else text
            existing = root / rel
            mode = oct(existing.stat().st_mode & 0o777) \
                if existing.is_file() else "0o644"
            add(rel, f"file:{mode}", _sha(data))
    h = hashlib.sha256()
    for rel in sorted(entries):
        kind, sha = entries[rel]
        h.update(f"{rel}\0{kind}\0{sha}\n".encode())
    return h.hexdigest()



class GitSandboxExecutor:
    """Transactional plan executor confined to one git repository."""

    def __init__(self, repo, branch, allow_prefixes, test_commands=None,
                 state_dir=None, base_ref="HEAD", test_network="deny",
                 test_timeout_s=TEST_TIMEOUT_S, firewall=None, ledger=None,
                 principal="system", provenance="trusted_instruction",
                 task_id=None, test_targets=None,
                 test_isolation="auto"):
        if test_network not in ("deny", "allow"):
            raise GitExecutorError(
                f"test_network must be 'deny' or 'allow': {test_network!r}")
        if not isinstance(test_timeout_s, (int, float)) or \
                isinstance(test_timeout_s, bool) or test_timeout_s <= 0:
            raise GitExecutorError("test_timeout_s must be positive")
        if test_isolation not in ("auto", "bwrap", "none"):
            raise GitExecutorError(
                f"test_isolation must be auto/bwrap/none: "
                f"{test_isolation!r}")
        if test_isolation == "bwrap" and test_network == "allow":
            raise GitExecutorError(
                "test_isolation='bwrap' denies network by "
                "namespace; it cannot combine with "
                "test_network='allow'")
        self.test_network = test_network
        self.test_timeout_s = test_timeout_s
        self.test_isolation = test_isolation
        self.repo = pathlib.Path(repo).resolve()
        if not (self.repo / ".git").exists():
            raise GitExecutorError(f"not a git repository: {repo}")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9/_.-]*", branch or ""):
            raise GitExecutorError(f"invalid branch name {branch!r}")
        self.branch = branch
        self.allow_prefixes = tuple(
            p if p.endswith("/") else p + "/" for p in allow_prefixes)
        if not self.allow_prefixes:
            raise GitExecutorError("allowlist is empty; refusing to run")
        self.test_commands = dict(test_commands or {})
        for label, argv in self.test_commands.items():
            if not _LABEL_RE.fullmatch(label):
                raise GitExecutorError(f"invalid test label {label!r}")
            if not isinstance(argv, (list, tuple)) or not argv or \
                    not all(isinstance(a, str) for a in argv):
                raise GitExecutorError(
                    f"test command for {label!r} must be an argv list")
        # Explicit target trees per label, for commands whose test
        # files cannot be resolved from argv exactly (make, npm...).
        # Without a declaration such labels fail closed at approval
        # time (P1).
        self.test_targets = dict(test_targets or {})
        for label, targets in self.test_targets.items():
            if label not in self.test_commands:
                raise GitExecutorError(
                    f"test_targets for unknown label {label!r}")
            if not isinstance(targets, (list, tuple)) or not targets \
                    or not all(isinstance(t, str) and t
                               for t in targets):
                raise GitExecutorError(
                    f"test_targets for {label!r} must be a non-empty "
                    "list of repo-relative paths")
        self.state_dir = pathlib.Path(state_dir).resolve() \
            if state_dir else self.repo.parent / ".neugi-state"
        self.state_dir.mkdir(parents=True, exist_ok=True)
        if self.state_dir == self.repo or \
                self.repo in self.state_dir.parents:
            raise GitExecutorError(
                "state_dir must live outside the repository")
        self.audit_path = self.state_dir / "audit.jsonl"
        self._prev_hash = "0" * 64
        if self.audit_path.exists():
            lines = self.audit_path.read_text(encoding="utf-8").splitlines()
            if lines:
                self._prev_hash = json.loads(lines[-1])["entry_hash"]
        self.base_ref = base_ref
        self.base_sha = None
        self._prepared = False
        self._consumed_approvals = set()
        self._state_lock_local = threading.local()
        # v0.5.0 firewall + outcome ledger (opt-in, duck-typed so this
        # module keeps working without the mothership_executor package).
        self.firewall = firewall
        self.ledger = ledger if ledger is not None else (
            getattr(firewall, "ledger", None) if firewall else None)
        self.principal = principal
        self.provenance = provenance
        self.task_id = task_id or branch
        if self.firewall is not None:
            self.firewall.task_id = self.task_id

    # ------------------------------------------- firewall + ledger --
    def _authorize(self, action_class, op, detail,
                   approved_by=None):
        if self.firewall is None:
            return
        from mothership_executor.firewall import Action
        action = Action(action_class=action_class, op=op,
                        principal=self.principal,
                        provenance=self.provenance, detail=detail)
        token = None
        if approved_by:
            # Root of trust is the HMAC-signed plan approval verified
            # in apply(); the per-step token is minted from it and
            # bound to this exact action digest (P0-3).
            token = self.firewall.mint_approval_token(
                action, approved_by)
        decision = self.firewall.authorize(
            action, approval_token=token)
        if not decision.allowed:
            raise GitExecutorError(
                f"firewall denied {op}: {decision.reason}")

    def _record(self, op, action_class, status, detail):
        if self.ledger is None:
            return
        self.ledger.record(
            task_id=self.task_id, op=op, action_class=action_class,
            status=status, principal=self.principal,
            provenance=self.provenance, detail=detail)

    @staticmethod
    def _classify_write(rel):
        try:
            from mothership_executor.firewall import classify_write
            return classify_write(rel)
        except ImportError:
            return "write_sensitive" if (
                ".git" in pathlib.PurePosixPath(rel).parts
                or pathlib.PurePosixPath(rel).name.startswith(".env")
            ) else "write"

    @staticmethod
    def _is_noise(rel):
        return "__pycache__" in rel.split("/") or rel.endswith(".pyc")

    def _dirty_files(self):
        # -z: rename/quoted paths parse exactly (audit #25).
        out = self._git(
            "status", "--porcelain=v1", "-z").stdout
        entries = out.split("\x00")
        files, i = [], 0
        while i < len(entries):
            entry = entries[i]
            i += 1
            if len(entry) < 4:
                continue
            status, rel = entry[:2], entry[3:]
            if "R" in status or "C" in status:
                i += 1  # original path follows in -z form
            if not self._is_noise(rel):
                files.append(rel)
        return files

    # -------------------------------------------------------------- git --
    def _git_driver_overrides(self):
        """Neutralize repo-configured filter/merge/diff drivers.

        Enumerated fresh on every call (approved test code could
        have rewritten .git/config since the last one) from the
        effective config, includes resolved. Reading config runs
        no hooks/drivers; failure to enumerate fails closed.
        """
        proc = subprocess.run(
            ["git", "--no-optional-locks", "-C", str(self.repo)]
            + [item for cfg in _GIT_NEUTRAL_CONFIG
               for item in ("-c", cfg)]
            + ["config", "--list", "--null"],
            env=_git_env(), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=30,
                encoding="utf-8", errors="replace")
        if proc.returncode != 0:
            raise GitExecutorError(
                "cannot enumerate repo git config to neutralize "
                f"drivers; refusing to run git: "
                f"{proc.stderr.strip()[:200]}")
        overrides = []
        for entry in proc.stdout.split("\0"):
            key = entry.split("\n", 1)[0].strip()
            match = _GIT_DRIVER_KEY_RE.match(key)
            if match:
                overrides.append(
                    f"{key}={_GIT_DRIVER_NOOP[match.group(3)]}")
        return overrides

    def _git(self, *args, check=True):
        # Caller-supplied leading options must not re-arm what the
        # neutral config disarmed (later -c wins in git). Only
        # commit identity -c pairs are allowed through.
        i = 0
        while i < len(args) and isinstance(args[i], str) \
                and args[i].startswith("-"):
            if args[i] == "-c" and i + 1 < len(args) and \
                    args[i + 1].split("=", 1)[0] in (
                        "user.name", "user.email"):
                i += 2
                continue
            raise GitExecutorError(
                f"git option not allowed through executor: "
                f"{args[i]!r}")
        argv = ["git", "--no-optional-locks", "-C", str(self.repo)]
        for cfg in _GIT_NEUTRAL_CONFIG:
            argv += ["-c", cfg]
        for cfg in self._git_driver_overrides():
            argv += ["-c", cfg]
        argv += list(args)
        proc = subprocess.run(
            argv, env=_git_env(), stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=120,
                encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise GitExecutorError(
                f"git {' '.join(args)} failed: {proc.stderr.strip()[:400]}")
        return proc

    def prepare(self):
        """Record base commit and create the work branch (clean tree)."""
        # Pre-existing modifications (e.g. an applied test patch) are the
        # caller's responsibility; we record them and never touch them.
        self.preexisting_dirty = self._dirty_files()
        self.base_sha = self._git("rev-parse", self.base_ref).stdout.strip()
        exists = self._git("rev-parse", "--verify", "--quiet",
                           f"refs/heads/{self.branch}",
                           check=False).returncode == 0
        if exists:
            raise GitExecutorError(
                f"branch {self.branch} already exists; refusing to reuse")
        self._git("checkout", "-b", self.branch)
        self._prepared = True
        self._audit("prepare", {"branch": self.branch,
                                "base_sha": self.base_sha,
                                "preexisting_dirty": self.preexisting_dirty})
        return self

    # ------------------------------------------------------------ paths --
    def _safe_path(self, rel):
        if not isinstance(rel, str) or not rel or rel.startswith("/") \
                or "\\" in rel:
            raise GitExecutorError(f"unsafe path {rel!r}")
        parts = pathlib.PurePosixPath(rel).parts
        if any(part in ("..", ".", "") for part in parts):
            raise GitExecutorError(f"unsafe path {rel!r}")
        if not any(rel.startswith(prefix)
                   for prefix in self.allow_prefixes):
            raise GitExecutorError(
                f"path outside allowlist {self.allow_prefixes}: {rel!r}")
        candidate = (self.repo / rel).resolve()
        if self.repo not in candidate.parents:
            raise GitExecutorError(f"path escapes repository: {rel!r}")
        cursor = self.repo
        for part in parts:
            cursor = cursor / part
            if is_reparse_point(cursor):
                raise GitExecutorError(f"symlink in path: {rel!r}")
        return candidate

    def _open_confined(self, rel, write=False, create_parents=False):
        """Open an allowlisted repo file, symlink-race-proof.

        _safe_path() checks by name; a component swapped for a
        symlink between check and open would redirect the read or
        write outside the repository. ConfinedDir walks with
        dir_fd + O_NOFOLLOW on POSIX (realpath-confined,
        reparse-refusing fallback on Windows, which has no
        dir_fd) verifying each component as it is opened.
        Hardlinked files (st_nlink > 1) are refused: the inode
        may live outside the repo. Returns an fd.
        """
        self._safe_path(rel)
        parts = pathlib.PurePosixPath(rel).parts
        final_flags = (os.O_WRONLY | os.O_CREAT  # truncate after checks
                       if write else os.O_RDONLY)
        try:
            with ConfinedDir(self.repo, parts[:-1],
                             create=create_parents) as parent:
                file_fd = parent.open_file(parts[-1], final_flags,
                                           0o644)
        except OSError as exc:
            raise GitExecutorError(
                f"path not confined/openable in repository: "
                f"{rel!r} ({exc.strerror or exc})") from exc
        info = os.fstat(file_fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            os.close(file_fd)
            raise GitExecutorError(
                f"not a plain in-repo file (directory, device, or "
                f"hardlink): {rel!r}")
        if write:
            os.ftruncate(file_fd, 0)
        return file_fd

    @staticmethod
    def _open_under(root, parts, write=False, create_parents=False):
        """Confined open of ``parts`` under ``root``.

        POSIX fd-walk with O_NOFOLLOW; Windows realpath-confined
        fallback (no dir_fd). OSError propagates to the caller.
        """
        final_flags = (os.O_WRONLY | os.O_CREAT
                       if write else os.O_RDONLY)
        with ConfinedDir(root, parts[:-1],
                         create=create_parents) as parent:
            file_fd = parent.open_file(parts[-1], final_flags, 0o644)
        info = os.fstat(file_fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink > 1:
            os.close(file_fd)
            raise GitExecutorError(
                "not a plain file (directory, device, or "
                "hardlink) under confined root")
        if write:
            os.ftruncate(file_fd, 0)
        return file_fd

    def _read_confined(self, rel):
        fd = self._open_confined(rel)
        try:
            chunks = []
            while True:
                chunk = os.read(fd, 65536)
                if not chunk:
                    return b"".join(chunks)
                chunks.append(chunk)
        finally:
            os.close(fd)

    # ------------------------------------------------- state lock (R2/R3) --
    @contextlib.contextmanager
    def _state_lock(self):
        """One portable exclusive lock over state_dir mutations
        that must not interleave across processes: approval-nonce
        check+append and audit prev_hash+append (R2 double-spend,
        R3 audit fork). Reentrant for the holding thread/instance
        so apply() can hold it across nonce+audit while _audit()
        locks itself; other instances/processes contend on the
        flock. A symlinked lock file fails closed and is never
        unlinked (unlinking would split mutual exclusion)."""
        local = getattr(self, "_state_lock_local", None)
        if local is None:
            local = self._state_lock_local = threading.local()
        if getattr(local, "depth", 0) > 0:
            local.depth += 1
            try:
                yield
            finally:
                local.depth -= 1
            return
        lock_path = self.state_dir / "executor-state.lock"
        if lock_path.is_symlink():
            raise GitExecutorError(
                f"executor state lock is a symlink; refusing: "
                f"{lock_path}")
        try:
            fd = os.open(lock_path,
                         os.O_RDWR | os.O_CREAT | O_NOFOLLOW, 0o600)
        except OSError as exc:
            raise GitExecutorError(
                f"executor state lock cannot be opened safely: "
                f"{exc}") from exc
        try:
            flock_exclusive(fd)
            local.depth = 1
            try:
                yield
            finally:
                local.depth = 0
        finally:
            os.close(fd)

    def _audit_tail_prev(self):
        """prev_hash from the audit file tail on disk, not the
        per-instance cache. Caller holds _state_lock. A corrupt
        tail fails closed instead of forking the chain."""
        try:
            with self.audit_path.open("rb") as fh:
                fh.seek(0, os.SEEK_END)
                size = fh.tell()
                if size == 0:
                    return "0" * 64
                fh.seek(max(0, size - 262144))
                chunk = fh.read()
        except FileNotFoundError:
            return "0" * 64
        lines = [line for line in chunk.splitlines() if line.strip()]
        if not lines:
            return "0" * 64
        try:
            return json.loads(lines[-1])["entry_hash"]
        except (ValueError, KeyError, TypeError):
            if size <= 262144:
                raise GitExecutorError(
                    "audit log tail corrupt; refusing to append "
                    "(appending would fork the chain)") from None
            # Last entry larger than the tail window: full read.
            lines = [line for line in
                     self.audit_path.read_text(encoding="utf-8").splitlines()
                     if line.strip()]
            try:
                return json.loads(lines[-1])["entry_hash"]
            except (ValueError, KeyError, TypeError, IndexError):
                raise GitExecutorError(
                    "audit log tail corrupt; refusing to append "
                    "(appending would fork the chain)") from None

    # ------------------------------------------------------------- audit --
    def _audit(self, op, detail):
        with self._state_lock():
            self._prev_hash = self._audit_tail_prev()
            entry = {"op": op, "detail": detail,
                     "prev_hash": self._prev_hash,
                     "ts": round(time.time(), 3)}
            entry["entry_hash"] = _sha(json.dumps(
                {k: entry[k]
                 for k in ("op", "detail", "prev_hash", "ts")},
                sort_keys=True).encode())
            with self.audit_path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(json.dumps(entry, sort_keys=True) + "\n")
                fh.flush()
                os.fsync(fh.fileno())
            self._prev_hash = entry["entry_hash"]
            return entry

    def verify_audit(self):
        if not self.audit_path.exists():
            return False
        prev = "0" * 64
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if entry.get("prev_hash") != prev:
                return False
            body = {k: entry[k] for k in ("op", "detail", "prev_hash", "ts")}
            if _sha(json.dumps(body, sort_keys=True).encode()) != \
                    entry.get("entry_hash"):
                return False
            prev = entry["entry_hash"]
        return True

    # -------------------------------------------------------- validation --
    def _validate_step(self, step, virtual):
        """Validate one step against a virtual {path: text} overlay."""
        op = step.get("op")
        if op == "run_tests":
            label = step.get("test_label")
            if label not in self.test_commands:
                raise GitExecutorError(
                    f"test label not allowlisted: {label!r}")
            return
        if op not in ("replace_exact", "create_file"):
            raise GitExecutorError(f"operation not allowlisted: {op!r}")
        rel = step.get("path")
        path = self._safe_path(rel)
        if op == "replace_exact":
            old, new = step.get("old"), step.get("new")
            if not isinstance(old, str) or not old or \
                    not isinstance(new, str) or old == new:
                raise GitExecutorError("replace_exact needs old != new")
            if len(old) > MAX_EDIT_CHARS or len(new) > MAX_EDIT_CHARS:
                raise GitExecutorError("edit exceeds size cap")
            if rel in virtual:
                text = virtual[rel]
            elif path.is_file() and not path.is_symlink():
                text = self._read_confined(rel).decode("utf-8")
            else:
                raise GitExecutorError(f"file does not exist: {rel}")
            count, replaced = replace_exact_text(text, old, new)
            if count != 1:
                raise GitExecutorError(
                    f"old text occurs {count} times in {rel} (need 1)")
            virtual[rel] = replaced
        else:  # create_file
            content = step.get("content")
            if not isinstance(content, str) or \
                    len(content) > MAX_EDIT_CHARS:
                raise GitExecutorError("create_file content invalid")
            if rel in virtual or path.exists() or path.is_symlink():
                raise GitExecutorError(f"file already exists: {rel}")
            virtual[rel] = content

    def validate_plan(self, plan):
        """Return list of per-step errors (empty = plan is executable)."""
        virtual, errors = {}, []
        for i, step in enumerate(plan, 1):
            try:
                self._validate_step(step, virtual)
            except (GitExecutorError, UnicodeDecodeError) as exc:
                errors.append({"step": i, "op": step.get("op"),
                               "error": str(exc)})
        return errors

    # ----------------------------------------------------------- preview --
    def _overlay(self, plan):
        """Virtual {path: planned text} of the plan's edit steps."""
        virtual = {}
        for step in plan:
            if isinstance(step, dict) and \
                    step.get("op") in ("replace_exact", "create_file"):
                self._validate_step(step, virtual)
        return virtual

    def preview(self, plan):
        """Exact unified diff of the edit steps, repo untouched."""
        virtual, order = {}, []
        for step in plan:
            if step.get("op") == "run_tests":
                continue
            rel = step["path"]
            if rel not in virtual and rel not in order:
                order.append(rel)
            self._validate_step(step, virtual)
        chunks = []
        for rel in order:
            try:
                before = self._read_confined(rel).decode(
                    "utf-8", "replace")
            except GitExecutorError:
                # create_file target (or a path validation already
                # rejected above): no confined before-image.
                if (self.repo / rel).exists() or \
                        (self.repo / rel).is_symlink():
                    raise
                before = ""
            after = virtual[rel]
            chunks.extend(difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                fromfile=f"a/{rel}", tofile=f"b/{rel}"))
        return "".join(chunks)

    def _resolve_test_targets(self, label, argv, overlay):
        """Resolve the exact file tree a test command will execute.

        Returns (targets, inline_sha256): targets is a list of
        repo-relative paths, or None for inline code (``-c``/``-e``,
        whose content is bound by the argv itself). Anything that
        cannot be resolved exactly raises -- fail closed; declare
        ``test_targets`` for such labels (P1)."""
        if label in self.test_targets:
            return list(self.test_targets[label]), None
        prog = pathlib.PurePath(
            str(argv[0]).replace("\\", "/")).name.lower()
        if prog.endswith(".exe"):  # Windows python.exe etc.
            prog = prog[:-4]
        args = list(argv[1:])

        def unresolvable(why):
            raise GitExecutorError(
                f"test target for label {label!r} cannot be resolved "
                f"exactly ({why}); declare test_targets for this "
                "label -- approval fails closed")

        def module_path(dotted):
            rel = dotted.replace(".", "/")
            if (self.repo / (rel + ".py")).is_file() or \
                    any(p == rel + ".py" for p in overlay):
                return rel + ".py"
            if (self.repo / rel).is_dir():
                return rel
            return rel + ".py"  # missing -> tree hash fails closed

        def inside_repo(value, flag):
            """Path-valued flag must resolve inside the repo and
            joins the bound target tree (P1-6)."""
            path = pathlib.Path(value)
            if path.is_absolute():
                try:
                    rel = path.resolve().relative_to(
                        self.repo.resolve())
                except ValueError:
                    unresolvable(
                        f"{flag} path outside repository: {value!r}")
                return str(rel)
            if ".." in path.parts:
                unresolvable(f"{flag} path escapes repository")
            return value

        def pytest_targets(rest):
            # Safe value flags (no code/config loading).
            value_flags = {"-k", "-m", "--maxfail", "--durations",
                           "--tb", "-W", "--capture", "--log-level"}
            # Path flags: value must be in-repo and is bound.
            path_flags = {"-c", "--rootdir", "--confcutdir",
                          "--ignore", "--deselect", "--basetemp",
                          "--junitxml"}
            bool_flags = {"-x", "-q", "-v", "-s", "-l", "--strict",
                          "--strict-markers", "--strict-config",
                          "--lf", "--ff", "--nf", "--collect-only",
                          "--disable-warnings", "-ra", "-rx", "-rA"}
            eq_flags = {"--maxfail", "--durations", "--tb",
                        "--capture", "--log-level", "-k", "-m"}
            targets, i = [], 0
            while i < len(rest):
                a = rest[i]
                if a == "--":
                    targets.extend(rest[i + 1:])
                    break
                if a in value_flags:
                    i += 2
                    continue
                if a in path_flags:
                    if i + 1 >= len(rest):
                        unresolvable(f"{a} without value")
                    targets.append(inside_repo(rest[i + 1], a))
                    i += 2
                    continue
                if a == "-p":
                    # Plugin loading executes code: only an in-repo
                    # plugin module, bound as a target.
                    if i + 1 >= len(rest):
                        unresolvable("-p without value")
                    plugin = rest[i + 1]
                    if "/" in plugin or plugin.startswith("."):
                        targets.append(inside_repo(plugin, "-p"))
                    else:
                        targets.append(module_path(plugin))
                    i += 2
                    continue
                if a in ("-o", "--override-ini"):
                    unresolvable(
                        "-o/--override-ini can inject addopts; "
                        "declare test_targets")
                if a.startswith("--") and "=" in a:
                    name, _, value = a.partition("=")
                    if name in eq_flags:
                        i += 1
                        continue
                    if name in path_flags:
                        targets.append(inside_repo(value, name))
                        i += 1
                        continue
                    unresolvable(f"unknown pytest flag {name!r}")
                if a in bool_flags:
                    i += 1
                    continue
                if a.startswith("-") and a != "-":
                    unresolvable(f"unknown pytest flag {a!r}")
                targets.append(a.split("::")[0])
                i += 1
            targets = [t for t in targets if t]
            if not targets:
                if (self.repo / "tests").is_dir() or any(
                        p.startswith("tests/") for p in overlay):
                    return ["tests"]
                return ["."]
            return targets

        def unittest_targets(rest):
            if rest and rest[0] == "discover":
                start, i = None, 1
                while i < len(rest):
                    a = rest[i]
                    if a in ("-s", "--start-directory"):
                        start = rest[i + 1] if i + 1 < len(rest) \
                            else unresolvable("-s without value")
                        i += 2
                    elif a.startswith("--start-directory="):
                        start = a.split("=", 1)[1]
                        i += 1
                    elif a in ("-t", "--top-level-directory"):
                        if i + 1 >= len(rest):
                            unresolvable("-t without value")
                        inside_repo(rest[i + 1], a)
                        i += 2
                    elif a in ("-p", "--pattern", "--durations"):
                        i += 2
                    elif a.startswith("--top-level-directory="):
                        inside_repo(a.split("=", 1)[1], a)
                        i += 1
                    elif a.startswith("--pattern="):
                        i += 1
                    elif a in ("-v", "-q", "-b", "-f", "-c",
                               "--verbose", "--quiet", "--buffer",
                               "--failfast", "--catch", "--locals"):
                        i += 1
                    elif a.startswith("-"):
                        unresolvable(f"unknown discover flag {a!r}")
                    elif start is None:
                        start = a
                        i += 1
                    else:
                        unresolvable("extra discover argument")
                return [start or "."]
            names, i = [], 0
            while i < len(rest):
                a = rest[i]
                if a in ("-v", "-q", "-b", "-f", "-c", "--verbose",
                         "--quiet", "--buffer", "--failfast",
                         "--catch", "--locals"):
                    i += 1
                elif a == "--durations":
                    i += 2
                elif a.startswith("-"):
                    unresolvable(f"unknown unittest flag {a!r}")
                else:
                    names.append(a)
                    i += 1
            if not names:
                return ["."]  # bare unittest = discovery in .
            return [n if n.endswith(".py") else module_path(n)
                    for n in names]

        if prog in ("pytest", "py.test"):
            return pytest_targets(args), None
        if prog == "node":
            i = 0
            while i < len(args):
                a = args[i]
                if a in ("-e", "--eval"):
                    if i + 1 >= len(args):
                        unresolvable("-e without code")
                    return None, _sha(args[i + 1].encode())
                if a.startswith("-"):
                    unresolvable(f"unknown node flag {a!r}")
                return [a], None
            unresolvable("node without script")
        if prog in ("python", "python3", "py") or \
                re.fullmatch(r"python3\.\d+", prog):
            i = 0
            while i < len(args):
                a = args[i]
                if a == "-c":
                    if i + 1 >= len(args):
                        unresolvable("-c without code")
                    return None, _sha(args[i + 1].encode())
                if a == "-m":
                    if i + 1 >= len(args):
                        unresolvable("-m without module")
                    module, rest = args[i + 1], args[i + 2:]
                    if module == "unittest":
                        return unittest_targets(rest), None
                    if module == "pytest":
                        return pytest_targets(rest), None
                    return [module_path(module)], None
                if a in ("-u", "-B", "-E", "-s", "-I", "-O", "-OO",
                         "-q", "-v", "-b", "-d", "-i", "-R"):
                    i += 1
                    continue
                if a in ("-W", "-X", "--check-hash-based-pycs"):
                    i += 2
                    continue
                if a.startswith("-"):
                    unresolvable(f"unknown python flag {a!r}")
                return [a], None  # script path
            unresolvable("python without script/module/code")
        unresolvable(f"program {prog!r} target tree unknown")

    def approval_manifest(self, plan):
        """Canonical manifest of exactly what an approval authorizes.

        The unified diff alone cannot bind execution steps: preview
        skips ``run_tests``, so a diff-only hash would let a plan swap
        its test label (or the configured argv behind a label) after
        approval and still apply. This manifest binds, in order, every
        step, each edit's content hashes, each test label with its
        exact argv, plus branch/base and test execution settings.
        Validation runs first, so an unallowlisted label can never be
        manifested (fail closed).
        """
        virtual, steps = {}, []
        for step in plan:
            self._validate_step(step, virtual)
            op = step.get("op")
            if op == "run_tests":
                label = step["test_label"]
                argv = list(self.test_commands[label])
                targets, inline_sha = self._resolve_test_targets(
                    label, argv, virtual)
                steps.append({
                    "op": op, "test_label": label, "argv": argv,
                    "targets": targets or ["<inline>"],
                    "target_tree_sha256": inline_sha
                    if targets is None else tree_sha256(
                        self.repo, targets, virtual)})
            elif op == "replace_exact":
                steps.append({
                    "op": op, "path": step["path"],
                    "old_sha256": _sha(step["old"].encode()),
                    "new_sha256": _sha(step["new"].encode())})
            elif op == "create_file":
                steps.append({
                    "op": op, "path": step["path"],
                    "content_sha256": _sha(step["content"].encode())})
            else:  # _validate_step already raised; defensive
                raise GitExecutorError(
                    f"operation not allowlisted: {op!r}")
        manifest = {
            "version": 2,
            "branch": self.branch,
            "base_ref": self.base_ref,
            "base_sha": self.base_sha,
            "diff_sha256": _sha(self.preview(plan).encode()),
            "test_network": self.test_network,
            "test_timeout_s": self.test_timeout_s,
            "test_isolation": self.test_isolation,
            "steps": steps,
        }
        if any(step["op"] == "run_tests" for step in steps):
            # Imports/fixtures outside the target tree execute too:
            # bind the whole worktree (post-edit overlay).
            manifest["worktree_tree_sha256"] = tree_sha256(
                self.repo, None, virtual)
        return manifest

    def approval_manifest_sha256(self, plan):
        canonical = json.dumps(self.approval_manifest(plan),
                               sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False)
        return _sha(canonical.encode())

    def preview_tests(self, plan, overlay=None):
        """Exact test execution in order: label, resolved argv,
        target paths and target_tree_sha256 (post-edit contents
        that will execute) -- what the human approves."""
        return [{"test_label": step["test_label"],
                 "command": step["argv"],
                 "targets": step["targets"],
                 "target_tree_sha256": step["target_tree_sha256"]}
                for step in self.approval_manifest(plan)["steps"]
                if step["op"] == "run_tests"]

    def plan_approval_sha256(self, plan):
        """Legacy API name for the approval manifest hash."""
        return self.approval_manifest_sha256(plan)

    def _approval_key(self, create=False):
        try:
            from mothership_trust.authority import _resolve_key
            return _resolve_key(create=create)
        except Exception as exc:
            raise GitExecutorError(
                f"harness approval key unavailable: {exc}") from exc

    def _sign_approval(self, record):
        key = self._approval_key(create=True)
        blob = json.dumps({"domain": "git-plan-approval",
                           "body": record}, sort_keys=True,
                          separators=(",", ":"),
                          ensure_ascii=False).encode()
        return hmac.new(key, blob, hashlib.sha256).hexdigest()

    def approval_for(self, plan, approved_by, nonce=None):
        """Signed approval record binding diff + execution manifest.

        v0.5.4 P0-3: HMAC-signed with the harness key, expiring,
        nonce single-use persisted in state_dir. A hand-built dict
        with the public hashes verifies nothing.
        """
        if not approved_by:
            raise GitExecutorError("approved_by is required")
        manifest = self.approval_manifest(plan)
        canonical = json.dumps(manifest, sort_keys=True,
                               separators=(",", ":"),
                               ensure_ascii=False)
        digest = _sha(canonical.encode())
        record = {"approved_by": approved_by,
                  "diff_sha256": manifest["diff_sha256"],
                  "manifest_sha256": digest,
                  "plan_sha256": digest,
                  "nonce": nonce or secrets.token_hex(16),
                  "expires_at": time.time() + 3600}
        record["signature"] = self._sign_approval(record)
        return record

    def make_approval(self, plan, approved_by, nonce=None):
        return self.approval_for(plan, approved_by, nonce=nonce)

    def approval_preview(self, plan):
        """Human-readable diff + execution steps for the approver."""
        lines = [self.preview(plan) or "(no file changes)",
                 "--- Execution steps covered by this approval ---"]
        for i, step in enumerate(self.approval_manifest(plan)["steps"], 1):
            if step["op"] == "run_tests":
                lines.append(
                    f"{i}. run_tests label={step['test_label']!r} "
                    f"argv={step['argv']!r} "
                    f"targets={step['targets']!r} "
                    f"target_tree_sha256="
                    f"{step['target_tree_sha256'][:12]}...")
            else:
                lines.append(f"{i}. {step['op']} {step['path']}")
        return "\n".join(lines)

    # ------------------------------------------------------------- apply --
    def _atomic_write(self, rel, text):
        """Atomic confined write: temp file + rename inside a
        ConfinedDir (dir_fd + O_NOFOLLOW on POSIX, realpath-
        confined fallback on Windows), so a parent component
        swapped for a symlink cannot redirect the write outside
        the repository (rename replaces a final symlink itself,
        never its target; the Windows fallback refuses one)."""
        data = text.encode()
        if len(data) > MAX_FILE_BYTES:
            raise GitExecutorError("write exceeds file size cap")
        self._safe_path(rel)
        parts = pathlib.PurePosixPath(rel).parts
        tmp_name = None
        try:
            with ConfinedDir(self.repo, parts[:-1],
                             create=True) as parent:
                try:
                    for _ in range(100):
                        tmp_name = ".neugi-tmp-" + os.urandom(8).hex()
                        try:
                            fd = parent.open_file(
                                tmp_name,
                                os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                                0o644)
                            break
                        except FileExistsError:
                            continue
                    else:
                        raise GitExecutorError(
                            "cannot create temp file")
                    try:
                        view = memoryview(data)
                        while view:
                            view = view[os.write(fd, view):]
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                    parent.rename(tmp_name, parts[-1])
                    tmp_name = None
                finally:
                    if tmp_name is not None:
                        try:
                            parent.unlink(tmp_name)
                        except OSError:
                            pass
        except OSError as exc:
            raise GitExecutorError(
                f"confined write failed for {rel!r}: "
                f"{exc.strerror or exc}") from exc
        if _sha(self._read_confined(rel)) != _sha(data):
            raise GitExecutorError(f"read-back hash mismatch for {rel}")
        return _sha(data)

    _netns_cache = None

    @classmethod
    def _netns_available(cls):
        """Probe once: can we deny test-process network via netns?"""
        if cls._netns_cache is None:
            exe = shutil.which("unshare")
            ok = False
            if exe:
                try:
                    ok = subprocess.run(
                        [exe, "--map-root-user", "--net", "true"],
                        capture_output=True, timeout=5).returncode == 0
                except Exception:
                    ok = False
            cls._netns_cache = ok
        return cls._netns_cache

    @staticmethod
    def _argv0_prefix_refused(argv):
        # ~/bin/<tool> would auto-bind the operator home
        # into the sandbox; that backend is unavailable for
        # this argv (required mode then refuses below, auto
        # falls to labelled netns/policy-only).
        try:
            from mothership_executor.isolation import \
                argv0_prefix_refused
        except ImportError:
            return False
        return argv0_prefix_refused(argv) is not None

    @staticmethod
    def _bwrap_available():
        try:
            from mothership_executor.isolation import \
                bwrap_available
        except ImportError:
            return False
        return bwrap_available()

    def _test_env(self):
        env = {k: os.environ[k] for k in TEST_ENV_WHITELIST
               if k in os.environ}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        env["NEUGI_SANDBOX"] = "workspace-write,network-deny-requested"
        return env

    def run_tests(self, label, _approved_by=None):
        """Run one user-configured test command by label. Never a shell.

        Hardening adopted from the executor lane (v0.1.2),
        behind the same approval gate and label-only contract (the
        model still never supplies a command): whitelist
        environment, network-namespace deny when the kernel allows
        it (otherwise reported as "policy-only", never claimed),
        rlimits (CPU/file-size/open-files/core), process-group
        timeout kill, and a 64 KiB retained-output cap (the tail is
        kept; excess is counted and flagged truncated).
        """
        if label not in self.test_commands:
            raise GitExecutorError(f"test label not allowlisted: {label!r}")
        argv = list(self.test_commands[label])
        if self.firewall is not None and _approved_by is None:
            # Direct call (not via apply): authorize as a privileged
            # execute whose digest binds label + exact command +
            # test target tree + whole worktree (P1
            #). Via apply, the verified plan
            # approval already binds all of that.
            targets, inline_sha = self._resolve_test_targets(
                label, argv, {})
            self._authorize("execute", "run_tests", {
                "test_label": label, "command": argv,
                "targets": targets or ["<inline>"],
                "target_tree_sha256": inline_sha if targets is None
                else tree_sha256(self.repo, targets),
                "worktree_tree_sha256": tree_sha256(self.repo)})
        if self.test_network == "deny":
            # Classify the configured argv (git global options
            # parsed before the subcommand, so
            # ["git", "-C", x, "fetch"] is NETWORK, not a test):
            # a network command never runs under network-deny,
            # label and approval notwithstanding.
            try:
                from mothership_executor.firewall import classify_argv
                action_class = classify_argv(argv)
            except ImportError:
                action_class = "execute"
            if action_class == "network":
                raise GitExecutorError(
                    f"test command for {label!r} classifies as "
                    "network and test_network='deny'; refusing")
        started = time.monotonic()
        run_env = self._test_env()
        sandbox_dirs = None
        if self.test_network == "allow":
            cmd, isolation = argv, "user-allowed-network"
            fs_isolation = "none (same-uid residual)"
        elif self.test_isolation != "none" and \
                self._bwrap_available() and \
                not self._argv0_prefix_refused(argv):
            from mothership_executor.isolation import \
                backend_label, build_bwrap_argv
            sandbox_dirs = pathlib.Path(tempfile.mkdtemp(
                prefix="mothership-test-sandbox-"))
            home = sandbox_dirs / "home"
            tmp = sandbox_dirs / "tmp"
            home.mkdir()
            tmp.mkdir()
            # Inside the namespace HOME/TMPDIR are the throwaway
            # binds, never the operator's real home.
            run_env["HOME"] = str(home)
            run_env["TMPDIR"] = str(tmp)
            run_env.setdefault(
                "PATH", "/usr/local/bin:/usr/bin:/bin")
            cmd = build_bwrap_argv(
                argv, self.repo, home, tmp, run_env)
            isolation = "bwrap-netns"
            fs_isolation = backend_label("bwrap")
            run_env = {"PATH": "/usr/local/bin:/usr/bin:/bin"}
        elif self.test_isolation == "bwrap":
            raise GitExecutorError(
                "test isolation required "
                "(test_isolation='bwrap') but bubblewrap/user "
                "namespaces are unavailable on this host; "
                "refusing to run tests same-uid (fail closed)")
        elif self._netns_available():
            cmd = ["unshare", "--map-root-user", "--net", "--", *argv]
            isolation = "netns"
            fs_isolation = "netns-only (same-uid residual)"
        else:
            cmd, isolation = argv, "policy-only"
            fs_isolation = "policy-only (same-uid residual)"
        timeout = self.test_timeout_s

        def limits():
            if resource is None:
                return
            cpu = int(timeout) + 5
            resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 5))
            resource.setrlimit(resource.RLIMIT_FSIZE,
                               (64 * 1024 * 1024, 64 * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        try:
            proc = subprocess.Popen(
                cmd, cwd=self.repo, env=run_env,
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, start_new_session=True,
                preexec_fn=limits if resource is not None else None)
        except OSError as exc:
            # Missing executable (WinError 2 on Windows) is a
            # configuration error with a human fix, never a raw
            # traceback (reaudit P1-1).
            raise GitExecutorError(
                f"test command for {label!r} could not start: "
                f"{cmd[0]!r} not runnable ({exc.strerror or exc}); "
                "check the --test-cmd path (quote paths with "
                "spaces; backslash paths are accepted)") from None
        kept = bytearray()
        total = [0]

        def drain():
            while True:
                chunk = proc.stdout.read1(65536)
                if not chunk:
                    return
                total[0] += len(chunk)
                kept.extend(chunk)
                if len(kept) > TEST_OUTPUT_CAP_BYTES:
                    del kept[:len(kept) - TEST_OUTPUT_CAP_BYTES]

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        timed_out = False
        try:
            returncode = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            # os.killpg/signal.SIGKILL do not exist on
            # Windows; proc.kill() ends the leader there.
            if hasattr(os, "killpg") and hasattr(
                    signal, "SIGKILL"):
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
            else:
                proc.kill()
            returncode = -1
            proc.wait()
        reader.join(timeout=5)
        proc.stdout.close()
        out = bytes(kept).decode(errors="replace")
        if timed_out:
            out += f"\nTIMEOUT after {timeout}s"
        if sandbox_dirs is not None:
            shutil.rmtree(sandbox_dirs, ignore_errors=True)
        result = {"label": label, "argv": argv, "returncode": returncode,
                  "passed": returncode == 0 and not timed_out,
                  "duration_s": round(time.monotonic() - started, 2),
                  "network_isolation": isolation,
                  "isolation": fs_isolation,
                  "output_bytes": total[0],
                  "output_truncated": total[0] > TEST_OUTPUT_CAP_BYTES,
                  "output_tail": out[-4000:]}
        self._audit("run_tests", {k: result[k] for k in
                                  ("label", "returncode", "passed",
                                   "duration_s", "network_isolation",
                                   "output_truncated")})
        return result

    def apply(self, plan, approval, cancel_token=None):
        """Execute plan steps in order. Approval record is mandatory.

        ``approval``: record from ``make_approval`` -- approved_by,
        diff_sha256 and manifest_sha256. Both hashes must match this
        exact plan, so what was approved (edits AND test labels/argv)
        is exactly what runs. A legacy diff-only record is refused.
        Returns per-step results; stops at first failure.

        ``cancel_token`` (default None = legacy behaviour): checked
        before the approval nonce is consumed (a pre-cancelled
        apply raises and burns nothing) and before every step,
        mirroring agent_loop. A step already running finishes; no
        later step starts. Cancellation between steps returns the
        results so far plus a ``cancelled`` marker entry and is
        audited; already-applied steps are NOT auto-rolled-back
        (shadow checkpoint / rollback stay explicit caller calls).
        """
        if not self._prepared:
            raise GitExecutorError("call prepare() first")
        if _cancelled(cancel_token):
            raise GitExecutorError(
                "apply cancelled before start; approval nonce "
                "not consumed")
        if not approval or not approval.get("approved_by"):
            raise GitExecutorError(
                "approval gate: no approval record; nothing applied")
        manifest = self.approval_manifest(plan)
        if approval.get("diff_sha256") != manifest["diff_sha256"]:
            raise GitExecutorError(
                "approval gate: approved diff does not match plan diff")
        canonical = json.dumps(manifest, sort_keys=True,
                               separators=(",", ":"), ensure_ascii=False)
        manifest_digest = _sha(canonical.encode())
        if approval.get("manifest_sha256") != manifest_digest and \
                approval.get("plan_sha256") != manifest_digest:
            raise GitExecutorError(
                "approval gate: plan hash does not match approved "
                "manifest (steps/test label/argv or test/worktree "
                "file contents changed after approval)")
        # Signature + expiry + persistent single-use nonce (P0-3).
        signed = {k: approval.get(k) for k in
                  ("approved_by", "diff_sha256", "manifest_sha256",
                   "plan_sha256", "nonce", "expires_at")}
        if not approval.get("signature") or not signed["nonce"]:
            raise GitExecutorError(
                "approval gate: unsigned approval record refused "
                "(public hashes are not approval)")
        expires = signed["expires_at"]
        if not isinstance(expires, (int, float)) \
                or expires <= time.time():
            raise GitExecutorError("approval gate: approval expired")
        key = self._approval_key(create=False)
        if key is None:
            raise GitExecutorError(
                "approval gate: no harness key to verify approval")
        blob = json.dumps({"domain": "git-plan-approval",
                           "body": signed}, sort_keys=True,
                          separators=(",", ":"),
                          ensure_ascii=False).encode()
        expected = hmac.new(key, blob, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(str(approval["signature"]),
                                   expected):
            raise GitExecutorError(
                "approval gate: approval signature invalid")
        approval_key = (manifest_digest, signed["nonce"],
                        approval["approved_by"])
        spent_path = self.state_dir / "consumed-approvals.jsonl"
        # R2+R3: nonce check + append + audit append are one
        # locked unit across processes; without it two concurrent
        # applies could both pass the spent check (double-spend)
        # and fork the audit chain on a stale prev_hash.
        with self._state_lock():
            spent = set()
            if spent_path.exists():
                for line in spent_path.read_text(
                    encoding="utf-8").splitlines():
                    if line.strip():
                        spent.add(json.loads(line)["nonce"])
            if signed["nonce"] in spent \
                    or approval_key in self._consumed_approvals:
                raise GitExecutorError(
                    "approval gate: approval already consumed "
                    "(single-use; re-approve with a fresh nonce)")
            self._consumed_approvals.add(approval_key)
            with open(spent_path, "a", encoding="utf-8", newline="\n") as handle:
                handle.write(json.dumps(
                    {"nonce": signed["nonce"],
                     "manifest_sha256": manifest_digest}) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
            self._audit(
                "approval",
                {"approved_by": approval["approved_by"],
                 "diff_sha256": approval["diff_sha256"],
                 "manifest_sha256": manifest_digest,
                 "steps": len(plan)})
        self._shadow_checkpoint(plan)
        results = []
        for i, step in enumerate(plan, 1):
            if _cancelled(cancel_token):
                self._audit("cancelled",
                            {"step": i, "completed": len(results)})
                results.append(
                    {"step": i, "op": step.get("op"), "ok": False,
                     "cancelled": True,
                     "error": "cancelled before step; remaining "
                              "steps not run"})
                break
            op = step.get("op")
            try:
                # v0.5.0: authorize each step. The diff-hash approval
                # verified above is a human approval bound to exactly
                # this plan, so it satisfies the firewall approval
                # requirement via a signed per-step token.
                if op == "run_tests":
                    argv = list(self.test_commands.get(
                        step.get("test_label"), []))
                    try:
                        from mothership_executor.firewall import (
                            classify_argv)
                        classified = classify_argv(argv)
                    except ImportError:
                        classified = "execute"
                    # Network-class argv (incl. git global-option
                    # transport) stays NETWORK so the firewall
                    # denies it even with plan preapproval;
                    # everything else is EXECUTE.
                    action_class = "network" \
                        if classified == "network" else "execute"
                    manifest_step = manifest["steps"][i - 1] \
                        if i - 1 < len(manifest["steps"]) else {}
                    detail = {
                        "test_label": step.get("test_label"),
                        "argv": argv,
                        "targets": manifest_step.get("targets"),
                        "target_tree_sha256": manifest_step.get(
                            "target_tree_sha256"),
                        "worktree_tree_sha256": manifest.get(
                            "worktree_tree_sha256")}
                elif op in ("replace_exact", "create_file"):
                    action_class = self._classify_write(step.get("path", ""))
                    detail = {"path": step.get("path")}
                else:
                    action_class = "execute"
                    detail = {"op": op}
                self._authorize(action_class, op, detail,
                                approved_by=approval["approved_by"])
                if op == "run_tests":
                    outcome = self.run_tests(
                        step["test_label"],
                        _approved_by=approval["approved_by"])
                    results.append({"step": i, "op": op, "ok": True,
                                    "test": outcome})
                elif op == "replace_exact":
                    rel = step["path"]
                    text = self._read_confined(rel).decode("utf-8")
                    count, replaced = replace_exact_text(
                        text, step["old"], step["new"])
                    if count != 1:
                        raise GitExecutorError(
                            f"old text no longer unique in {rel}")
                    digest = self._atomic_write(rel, replaced)
                    self._audit("replace_exact",
                                {"path": rel, "file_sha256": digest})
                    results.append({"step": i, "op": op, "ok": True,
                                    "path": rel})
                elif op == "create_file":
                    digest = self._atomic_write(step["path"],
                                                step["content"])
                    self._audit("create_file",
                                {"path": step["path"],
                                 "file_sha256": digest})
                    results.append({"step": i, "op": op, "ok": True,
                                    "path": step["path"]})
                else:
                    raise GitExecutorError(
                        f"operation not allowlisted: {op!r}")
                self._record(op, action_class, "ok", detail)
            except GitExecutorError as exc:
                self._audit("step_failed", {"step": i, "op": op,
                                            "error": str(exc)})
                self._record(op or "unknown", "execute", "failed",
                             {"step": i, "error": str(exc)})
                results.append({"step": i, "op": op, "ok": False,
                                "error": str(exc)})
                break
        return results

    def _shadow_checkpoint(self, plan):
        """Snapshot every file the plan will touch (shadow checkpoint).

        Independent of git history: restore_checkpoint() puts these exact
        bytes back even if the branch was committed or moved.
        """
        snap = self.state_dir / "shadow-checkpoint"
        snap.mkdir(parents=True, exist_ok=True)
        manifest = {}
        for step in plan:
            if step.get("op") not in ("replace_exact", "create_file"):
                continue
            rel = step.get("path")
            if not rel or rel in manifest:
                continue
            path = self.repo / rel
            if path.is_file() and not path.is_symlink():
                # Confined read (allowlist + fd-walk): a symlinked
                # or escaping plan path never snapshots host files.
                data = self._read_confined(rel)
                fd = self._open_under(
                    snap, pathlib.PurePosixPath(rel).parts,
                    write=True, create_parents=True)
                try:
                    view = memoryview(data)
                    while view:
                        view = view[os.write(fd, view):]
                finally:
                    os.close(fd)
                manifest[rel] = _sha(data)
            else:
                manifest[rel] = None  # did not exist before
        (snap / "manifest.json").write_text(json.dumps(manifest, indent=1),
            encoding="utf-8", newline="\n")
        self._audit("shadow_checkpoint", {"files": sorted(manifest)})
        return manifest

    def restore_checkpoint(self):
        snap = self.state_dir / "shadow-checkpoint"
        manifest = json.loads((snap / "manifest.json").read_text(
            encoding="utf-8"))
        for rel, digest in manifest.items():
            dest = self._safe_path(rel)
            if digest is None:
                if dest.is_symlink() or dest.is_file():
                    dest.unlink()
            else:
                # Confined snapshot read: a tampered manifest or a
                # symlinked snapshot entry cannot pull host files
                # into the repo.
                try:
                    fd = self._open_under(
                        snap, pathlib.PurePosixPath(rel).parts)
                except OSError as exc:
                    raise GitExecutorError(
                        f"snapshot entry not confined: {rel!r}") \
                        from exc
                try:
                    chunks = []
                    while True:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        chunks.append(chunk)
                    data = b"".join(chunks)
                finally:
                    os.close(fd)
                if _sha(data) != digest:
                    raise GitExecutorError(
                        f"snapshot hash mismatch for {rel!r}")
                self._atomic_write(rel, data.decode("utf-8"))
        self._audit("restore_checkpoint", {"files": sorted(manifest)})
        return sorted(manifest)

    def commit(self, message):
        """Commit allowlisted changes on the work branch."""
        self._authorize("commit", "commit", {"message": str(message)[:200]})
        changed = [p for p in self._dirty_files()
                   if p not in getattr(self, "preexisting_dirty", [])]
        for rel in changed:
            self._safe_path(rel)  # re-check allowlist before staging
        if not changed:
            raise GitExecutorError("nothing to commit")
        self._git("add", "--", *changed)
        self._git("-c", "user.name=NeuGI MotherShip",
                  "-c", "user.email=neugi-mothership@localhost",
                  "commit", "-m", message)
        sha = self._git("rev-parse", "HEAD").stdout.strip()
        self._audit("commit", {"sha": sha, "files": changed})
        self._record("commit", "commit", "ok",
                     {"sha": sha, "files": changed})
        return sha

    def diff(self):
        """Diff of work branch vs base, excluding pre-existing dirt."""
        exclude = [f":(exclude){p}"
                   for p in getattr(self, "preexisting_dirty", [])]
        # --no-ext-diff/--no-textconv: repo-configured diff
        # drivers/textconv are host commands; the approval diff
        # is always git's own (lane A item 1).
        return self._git("diff", "--no-ext-diff", "--no-textconv",
                         self.base_sha, "--", ".",
                         *exclude).stdout

    def rollback(self):
        """Restore base commit, delete work branch, verify clean tree.

        Pre-existing dirty files (recorded at prepare) are preserved:
        they were never ours to touch.
        """
        if not self._prepared:
            raise GitExecutorError("nothing to roll back")
        self._authorize("rollback", "rollback", {"branch": self.branch})
        dirty = self._dirty_files()
        ours = [p for p in dirty
                if p not in getattr(self, "preexisting_dirty", [])]
        # Audit v0.10.23 #25: rollback touches only
        # allowlisted, reparse-free paths. Dirt outside the
        # allowlist may be the user's concurrent work; it
        # stays, and clean=False reports it honestly.
        safe = []
        for rel in ours:
            try:
                self._safe_path(rel)
            except GitExecutorError:
                continue
            parts = pathlib.PurePosixPath(rel).parts
            if any(is_reparse_point(
                    self.repo.joinpath(*parts[:i]))
                   for i in range(1, len(parts))):
                continue
            safe.append(rel)
        if safe:
            self._git("checkout", "--", *safe, check=False)
            for rel in safe:  # untracked files we created
                if self._git(
                        "ls-files", "--error-unmatch", rel,
                        check=False).returncode == 0:
                    continue
                parts = pathlib.PurePosixPath(rel).parts
                try:
                    with ConfinedDir(
                            self.repo, parts[:-1]) as parent:
                        parent.unlink(parts[-1])
                except OSError:
                    pass
        self._git("checkout", self.base_sha)
        self._git("branch", "-D", self.branch)
        status = self._dirty_files()
        unexpected = [p for p in status
                      if p not in getattr(self, "preexisting_dirty", [])]
        head = self._git("rev-parse", "HEAD").stdout.strip()
        clean = head == self.base_sha and not unexpected
        self._audit("rollback", {"base_sha": self.base_sha,
                                 "head": head, "clean": clean,
                                 "unexpected_dirty": unexpected})
        self._record("rollback", "rollback", "ok" if clean else "failed",
                     {"base_sha": self.base_sha, "head": head,
                      "clean": clean})
        self._prepared = False
        return {"clean": clean, "head": head, "base_sha": self.base_sha,
                "unexpected_dirty": unexpected}
