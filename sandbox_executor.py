#!/usr/bin/env python3
"""Real-tool sandbox executor for the NeuGI MotherShip (v4).

Upgrades the executor from simulated state to real, bounded file tools:
gate-approved steps are materialized as real files inside a sandbox copy,
every write is read back and hash-verified, every operation is recorded
in a hash-chained audit log, and the whole transaction can be rolled
back to the pre-run snapshot.

Safety bounds (fail closed):
- Sandbox root only: absolute paths, ``..`` traversal and symlink escapes
  are rejected; no network, no shell, no access outside the sandbox.
- Allowlisted operations only: ``set_key`` (materialize one approved
  key=value as JSON) — the model never supplies paths or commands.
- Keys must match the harness key grammar; values are size-capped.
- Writes are atomic (temp file + rename) and verified by read-back hash.
- Audit entries are hash-chained; ``verify_audit`` detects tampering.
"""
import hashlib
import json
import os
import pathlib
import re
import secrets
import shutil
import stat
import tempfile

from mothership_portable_lock import ConfinedDir, is_reparse_point

_KEY_RE = re.compile(r"^[a-z0-9_.-]+$")
MAX_VALUE_CHARS = 512
MAX_FILE_BYTES = 1_000_000


class SandboxError(RuntimeError):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class SandboxExecutor:
    """Transactional real-file executor confined to one sandbox tree."""

    def __init__(self, root):
        self.root = pathlib.Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.is_symlink():
            raise SandboxError("sandbox root must not be a symlink")
        self.audit_path = self.root / "audit.jsonl"
        self._snapshot_dir = None
        self._prev_hash = "0" * 64
        if self.audit_path.exists():
            lines = self.audit_path.read_text(encoding="utf-8").splitlines()
            if lines:
                self._prev_hash = json.loads(lines[-1])["entry_hash"]

    # ------------------------------------------------------------ paths --
    def _safe_path(self, rel):
        if not isinstance(rel, str) or not rel or rel.startswith("/"):
            raise SandboxError(f"unsafe path {rel!r}")
        candidate = (self.root / rel).resolve()
        if candidate != self.root and self.root not in candidate.parents:
            raise SandboxError(f"path escapes sandbox: {rel!r}")
        # Reject any symlink component inside the sandbox tree.
        cursor = self.root
        for part in pathlib.PurePosixPath(rel).parts:
            cursor = cursor / part
            if is_reparse_point(cursor):
                raise SandboxError(f"symlink in sandbox path: {rel!r}")
        return candidate

    def _walk(self, root):
        """Files/dirs/reparse-dirs under root, never
        descending a symlink or Windows junction (audit
        v0.10.23 #21: rglob copied outside files into the
        snapshot and rollback deleted the originals)."""
        files, dirs, reparse = [], [], []
        for dirpath, dirnames, filenames in os.walk(root):
            keep = []
            for name in sorted(dirnames):
                path = pathlib.Path(dirpath) / name
                if is_reparse_point(path):
                    reparse.append(path)
                else:
                    keep.append(name)
                    dirs.append(path)
            dirnames[:] = keep
            for name in sorted(filenames):
                path = pathlib.Path(dirpath) / name
                if not is_reparse_point(path) \
                        and path.is_file():
                    files.append(path)
        return files, dirs, reparse

    # -------------------------------------------------------- transaction --
    def begin(self):
        """Snapshot the sandbox so rollback() can restore it exactly."""
        if self._snapshot_dir is not None:
            raise SandboxError("transaction already open")
        self._snapshot_dir = pathlib.Path(
            tempfile.mkdtemp(prefix="neugi-sandbox-snapshot-"))
        for path in self._walk(self.root)[0]:
            dest = self._snapshot_dir / path.relative_to(self.root)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
        self._audit("begin", {})
        return self

    def commit(self):
        self._audit("commit", {})
        if self._snapshot_dir is not None:
            shutil.rmtree(self._snapshot_dir, ignore_errors=True)
            self._snapshot_dir = None

    def rollback(self):
        """Restore the exact pre-transaction tree (audit log included)."""
        if self._snapshot_dir is None:
            raise SandboxError("no open transaction to roll back")
        files, dirs, reparse = self._walk(self.root)
        for path in files:
            path.unlink()
        for path in reparse:
            # Remove the link/junction itself, never contents.
            try:
                path.rmdir()
            except OSError:
                try:
                    path.unlink()
                except OSError:
                    pass
        for path in sorted(dirs, reverse=True):
            try:
                path.rmdir()
            except OSError:
                pass
        for path in self._walk(self._snapshot_dir)[0]:
            if True:
                rel = path.relative_to(
                    self._snapshot_dir).as_posix()
                # Restore through the confined-parent atomic
                # write: a swapped symlink component cannot
                # redirect rollback outside the sandbox.
                self._atomic_write(rel, path.read_bytes())
        shutil.rmtree(self._snapshot_dir, ignore_errors=True)
        self._snapshot_dir = None
        # Re-anchor the audit chain to the restored log.
        self._prev_hash = "0" * 64
        if self.audit_path.exists():
            lines = self.audit_path.read_text(encoding="utf-8").splitlines()
            if lines:
                self._prev_hash = json.loads(lines[-1])["entry_hash"]

    # -------------------------------------------------------------- audit --
    def _audit(self, op, detail):
        entry = {"op": op, "detail": detail, "prev_hash": self._prev_hash}
        entry["entry_hash"] = _sha(
            json.dumps(entry, sort_keys=True).encode())
        # O_NOFOLLOW: a planted audit.jsonl symlink must not
        # redirect the append outside the sandbox (same class
        # as the _atomic_write swap below).
        if is_reparse_point(self.audit_path):
            raise SandboxError(
                "audit log is a symlink/junction; refusing")
        fd = os.open(self.audit_path,
                     os.O_WRONLY | os.O_CREAT | os.O_APPEND
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        self._prev_hash = entry["entry_hash"]
        return entry

    def verify_audit(self):
        """Recompute the hash chain; True iff untampered and complete."""
        if not self.audit_path.exists():
            return False
        prev = "0" * 64
        for line in self.audit_path.read_text(encoding="utf-8").splitlines():
            entry = json.loads(line)
            if entry.get("prev_hash") != prev:
                return False
            body = {k: entry[k] for k in ("op", "detail", "prev_hash")}
            if _sha(json.dumps(body, sort_keys=True).encode()) != \
                    entry.get("entry_hash"):
                return False
            prev = entry["entry_hash"]
        return True

    # -------------------------------------------------------------- tools --
    def _open_parent(self, rel):
        """Confine the parent directory of ``rel`` (Savant run1 P1).

        Name-level checks (_safe_path) cannot stop a component
        being swapped for a symlink between check and write.
        ConfinedDir walks from the sandbox root with dir_fd +
        O_NOFOLLOW on POSIX, creating missing directories
        relative to the pinned parent, so the temp file and the
        rename can only ever land inside the directory that was
        actually opened. Windows has no dir_fd; there it uses
        the realpath-confined, reparse-refusing fallback.
        Returns (ConfinedDir, final_name); caller closes it.
        """
        parts = pathlib.PurePosixPath(rel).parts
        if not parts or any(part in ("", ".", "..")
                            for part in parts):
            raise SandboxError(f"unsafe path {rel!r}")
        try:
            parent = ConfinedDir(self.root, parts[:-1],
                                 create=True)
        except OSError as exc:
            raise SandboxError(
                f"path component refused (symlink or "
                f"not a directory): {rel}: {exc}") from exc
        return parent, parts[-1]

    def _atomic_write(self, rel, data: bytes):
        if len(data) > MAX_FILE_BYTES:
            raise SandboxError("write exceeds sandbox file size cap")
        self._safe_path(rel)  # name-level pre-check
        parent, name = self._open_parent(rel)
        tmp = None
        try:
            try:
                info = parent.stat(name)
            except FileNotFoundError:
                info = None
            if info is not None and not stat.S_ISREG(info.st_mode):
                raise SandboxError(
                    f"refusing to write through non-regular "
                    f"file: {rel}")
            fd = None
            for _attempt in range(16):
                tmp = f".tmp-{secrets.token_hex(8)}"
                try:
                    fd = parent.open_file(
                        tmp,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                        0o600)
                    break
                except FileExistsError:
                    continue
            if fd is None:
                raise SandboxError(
                    f"cannot create temp file beside {rel}")
            try:
                with os.fdopen(fd, "wb") as fh:
                    fh.write(data)
                    fh.flush()
                    os.fsync(fh.fileno())
                parent.rename(tmp, name)
                tmp = None
                parent.fsync()
            except BaseException:
                if tmp is not None:
                    try:
                        parent.unlink(tmp)
                    except OSError:
                        pass
                raise
            fd = parent.open_file(name, os.O_RDONLY)
            with os.fdopen(fd, "rb") as fh:
                readback = fh.read()
        finally:
            parent.close()
        if _sha(readback) != _sha(data):
            raise SandboxError(f"read-back hash mismatch for {rel}")
        return _sha(data)

    def set_key(self, key, value, evidence=None):
        """Materialize one gate-approved key=value as a real file.

        The only write tool. Path is derived from the validated key, never
        supplied by the model. Returns the audit entry.
        """
        if not isinstance(key, str) or not _KEY_RE.fullmatch(key):
            raise SandboxError(f"invalid key {key!r}")
        if not isinstance(value, str) or not value or \
                len(value) > MAX_VALUE_CHARS:
            raise SandboxError("invalid value")
        payload = json.dumps(
            {"key": key, "value": value, "evidence": evidence or {}},
            indent=1, sort_keys=True).encode()
        digest = self._atomic_write(f"applied/{key}.json", payload)
        # Maintain a single materialized project state file too.
        state_path = self._safe_path("project-state.json")
        state = {}
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
        state[key] = value
        self._atomic_write("project-state.json", json.dumps(
            state, indent=1, sort_keys=True).encode())
        return self._audit("set_key", {"key": key, "value": value,
                                       "file_sha256": digest})

    def read_state(self):
        path = self._safe_path("project-state.json")
        return json.loads(path.read_text(
            encoding="utf-8")) if path.exists() else {}


def apply_plan_to_sandbox(plan, files, sandbox_root,
                          allow_chain_repair=True,
                          require_plan_executable=False,
                          cancel_token=None):
    """Execute a plan with real sandbox file writes, transactionally.

    Reuses agent_loop.execute_plan for gate/dependency logic; each applied
    step materializes via SandboxExecutor.set_key through the on_apply
    hook, so a failed write quarantines the step instead of half-applying
    it. On any quarantined step the caller may rollback(); the audit log
    records begin/set_key/commit. Returns (log, summary, executor).

    Stop/cancel (fondasi lane): cancel_token is checked by the loop
    before each step. A cancelled run rolls the sandbox back to its
    exact pre-run tree instead of committing a half-applied plan;
    summary carries cancelled=True, rolled_back=True and the
    restored sandbox_state. Steps listed in summary["applied"] are
    historical (they ran, then were rolled back).
    """
    import agent_loop
    executor = SandboxExecutor(sandbox_root).begin()
    def on_apply(key, value, step):
        executor.set_key(key, value, evidence={
            "claim_a": step.get("claim_a"),
            "position_a": step.get("position_a"),
            "tier": step.get("tier")})
    log, summary, _memory = agent_loop.execute_plan(
        plan, files, allow_chain_repair=allow_chain_repair,
        require_plan_executable=require_plan_executable, on_apply=on_apply,
        cancel_token=cancel_token)
    if summary.get("cancelled"):
        executor.rollback()
        summary["rolled_back"] = True
        summary["sandbox_state"] = executor.read_state()
        summary["audit_verified"] = executor.verify_audit()
        summary["audit_verified_after_commit"] = \
            summary["audit_verified"]
        return log, summary, executor
    summary["rolled_back"] = False
    summary["sandbox_state"] = executor.read_state()
    summary["audit_verified"] = executor.verify_audit()
    executor.commit()
    summary["audit_verified_after_commit"] = executor.verify_audit()
    return log, summary, executor
