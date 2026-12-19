"""Precision patch edits, verified by hash (Lane I).

Absorbed patterns: exact-replacement edit tools with uniqueness
checks (Claude Code Edit, SWE-agent ACI guardrails), diff preview
before apply + approval bound to the diff (Cline, Codex /diff),
edit formats that fail loudly instead of fuzzy-matching silently
(Aider diff/udiff lesson). Deliberately NOT absorbed: fuzzy/partial
matching that guesses which occurrence the model meant.

A PatchSet is validated as a whole against current file hashes
before anything is written; apply is all-or-nothing with rollback
to the pre-apply bytes on any failure, atomic per-file writes and
read-back hash verification. Approval is a human stamp bound to
the manifest hash (every op, in order, with before/after hashes),
so approving one patch can never authorize a swapped one.
"""
import difflib
import json
import os
import secrets
import pathlib
import stat

from ._common import (CodingError, MAX_FILE_BYTES, redact_secrets,
                      require_approval, resolve_in_workspace,
                      safe_relpath, sha256_text)

__all__ = ["PatchOp", "PatchSet", "replace_exact", "create_file",
           "delete_file"]


def replace_exact(path, old, new, expected_sha256=None):
    """Replace `old` (must occur exactly once) with `new`."""
    if not isinstance(old, str) or not old:
        raise CodingError("replace_exact needs non-empty old text")
    if not isinstance(new, str):
        raise CodingError("replace_exact needs string new text")
    if old == new:
        raise CodingError("replace_exact with old == new is a no-op; refused")
    return PatchOp("replace_exact", safe_relpath(path), old=old, new=new,
                   expected_sha256=expected_sha256)


def create_file(path, content):
    if not isinstance(content, str):
        raise CodingError("create_file needs string content")
    return PatchOp("create_file", safe_relpath(path), new=content)


def delete_file(path, expected_sha256=None):
    return PatchOp("delete_file", safe_relpath(path),
                   expected_sha256=expected_sha256)


class PatchOp:
    def __init__(self, kind, path, old=None, new=None,
                 expected_sha256=None):
        self.kind, self.path = kind, path
        self.old, self.new = old, new
        self.expected_sha256 = expected_sha256

    def manifest_entry(self, before_sha, after_sha):
        return {"kind": self.kind, "path": self.path,
                "before_sha256": before_sha, "after_sha256": after_sha,
                "old_sha256": sha256_text(self.old) if self.old else None,
                "new_sha256": sha256_text(self.new)
                if self.new is not None else None}


class PatchSet:
    """An ordered set of ops against one workspace root."""

    def __init__(self, root, ops, allowlist_prefixes=None):
        self.root = pathlib.Path(root).resolve()
        if not self.root.is_dir():
            raise CodingError(f"workspace root is not a directory: {root}")
        if not ops:
            raise CodingError("empty patch set refused")
        self.ops = list(ops)
        paths = [op.path for op in self.ops]
        if len(set(paths)) != len(paths):
            raise CodingError("one op per file per patch set; split "
                              "multi-edit files into sequential sets")
        self.allowlist = None
        if allowlist_prefixes is not None:
            self.allowlist = [safe_relpath(p) for p in allowlist_prefixes]
            for p in paths:
                if not any(p == a or p.startswith(a + "/")
                           for a in self.allowlist):
                    raise CodingError(f"path outside allowlist: {p}")
        self._planned = None  # path -> (before_text|None, after_text|None)

    # -- dir_fd confinement (Savant P1 #6) ---------------------------
    # Name-based confinement + path-based write is a symlink-swap
    # TOCTOU: a directory component checked as real can be swapped
    # for a symlink before mkstemp/replace, redirecting the write
    # outside the workspace. All IO below therefore walks from
    # the workspace root one component at a time with
    # O_NOFOLLOW|O_DIRECTORY dir_fds and creates/renames/unlinks
    # relative to the pinned parent fd, so a swapped component
    # is either refused (ELOOP) or simply not the directory the
    # pinned fd names.
    def _open_parent(self, rel, create=False):
        """(parent_fd, basename) for rel; caller closes the fd.

        Returns (None, basename) when a parent component does
        not exist and ``create`` is False.
        """
        parts = rel.split("/")
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) \
            | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.root, flags)
        except OSError as exc:
            raise CodingError(
                f"workspace root cannot be opened safely: {exc}")
        try:
            for seg in parts[:-1]:
                try:
                    nxt = os.open(seg, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        os.close(fd)
                        return None, parts[-1]
                    try:
                        os.mkdir(seg, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass  # raced creation; open below judges it
                    nxt = os.open(seg, flags, dir_fd=fd)
                except OSError as exc:
                    raise CodingError(
                        f"path component refused (symlink or not "
                        f"a directory): {rel}: {exc}")
                os.close(fd)
                fd = nxt
        except BaseException:
            try:
                os.close(fd)
            except OSError:
                pass
            raise
        return fd, parts[-1]

    # -- planning ----------------------------------------------------
    def _read(self, rel):
        resolve_in_workspace(self.root, rel)  # name-level pre-check
        parent_fd, name = self._open_parent(rel)
        if parent_fd is None:
            return None
        try:
            try:
                fd = os.open(name, os.O_RDONLY
                             | getattr(os, "O_NOFOLLOW", 0),
                             dir_fd=parent_fd)
            except FileNotFoundError:
                return None
            except OSError as exc:
                raise CodingError(
                    f"not a regular file (or symlink): {rel}: {exc}")
            with os.fdopen(fd, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    raise CodingError(f"not a regular file: {rel}")
                data = handle.read(MAX_FILE_BYTES + 1)
        finally:
            os.close(parent_fd)
        if len(data) > MAX_FILE_BYTES:
            raise CodingError(f"file too large to patch safely: {rel}")
        if b"\x00" in data:
            raise CodingError(f"binary file refused: {rel}")
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            raise CodingError(f"non-UTF-8 file refused: {rel}")

    def plan(self):
        """Validate every op against current bytes; return manifest.
        Writes nothing. Any mismatch refuses the whole set."""
        planned, entries = {}, []
        for op in self.ops:
            before = self._read(op.path)
            before_sha = sha256_text(before) if before is not None else None
            if op.expected_sha256 is not None \
                    and op.expected_sha256 != before_sha:
                raise CodingError(
                    f"hash mismatch for {op.path}: file changed since "
                    "the patch was planned (stale patch refused)")
            if op.kind == "create_file":
                if before is not None:
                    raise CodingError(f"create_file target exists: {op.path}")
                after = op.new
            elif op.kind == "delete_file":
                if before is None:
                    raise CodingError(f"delete_file target missing: {op.path}")
                after = None
            elif op.kind == "replace_exact":
                if before is None:
                    raise CodingError(f"replace_exact target missing: {op.path}")
                count = before.count(op.old)
                if count == 0:
                    raise CodingError(
                        f"old text not found in {op.path}; refusing to "
                        "guess (re-read the file and re-plan)")
                if count > 1:
                    raise CodingError(
                        f"old text occurs {count}x in {op.path}; add "
                        "context until it is unique")
                after = before.replace(op.old, op.new, 1)
            else:  # pragma: no cover - constructors gate kinds
                raise CodingError(f"unknown op kind: {op.kind}")
            if after is not None and len(after.encode()) > MAX_FILE_BYTES:
                raise CodingError(f"result too large: {op.path}")
            planned[op.path] = (before, after)
            entries.append(op.manifest_entry(
                before_sha,
                sha256_text(after) if after is not None else None))
        self._planned = planned
        manifest = {"ops": entries}
        manifest["manifest_sha256"] = sha256_text(json.dumps(
            entries, sort_keys=True, ensure_ascii=False))
        return manifest

    def preview_diff(self):
        """Unified diff of exactly what apply() would do. Secret-looking
        added lines are redacted in the preview shown to humans/logs;
        the manifest hash still binds the true bytes."""
        if self._planned is None:
            self.plan()
        chunks = []
        for op in self.ops:
            before, after = self._planned[op.path]
            diff = difflib.unified_diff(
                (before or "").splitlines(keepends=True),
                (after or "").splitlines(keepends=True),
                fromfile=f"a/{op.path}", tofile=f"b/{op.path}")
            # Mark every redacted line explicitly (P2-2): the
            # human must see that part of the diff is hidden and
            # how many bytes, instead of approving a preview that
            # silently differs from the manifest-bound bytes.
            marked = []
            for line in "".join(diff).splitlines(keepends=True):
                redacted = redact_secrets(line)
                if redacted != line:
                    ending = "\n" if line.endswith("\n") else ""
                    marked.append(
                        redacted.rstrip("\n")
                        + f"  [REDACTED IN PREVIEW: "
                          f"{len(line.encode())} byte line hidden; "
                          f"manifest binds the true bytes]{ending}")
                else:
                    marked.append(line)
            chunks.append("".join(marked))
        return "".join(chunks)

    # -- apply ---------------------------------------------------------
    def _atomic_write(self, rel, text):
        parent_fd, name = self._open_parent(rel, create=True)
        tmp = None
        try:
            # Preserve the existing file mode (P2-3): a fresh
            # temp file is 0600, which silently strips the
            # executable bit. A symlinked target is refused,
            # never followed or replaced through.
            mode = 0o644
            try:
                info = os.stat(name, dir_fd=parent_fd,
                               follow_symlinks=False)
            except FileNotFoundError:
                info = None
            if info is not None:
                if not stat.S_ISREG(info.st_mode):
                    raise CodingError(
                        f"refusing to write through non-regular "
                        f"file: {rel}")
                mode = stat.S_IMODE(info.st_mode)
            fd = None
            for _attempt in range(16):
                tmp = f".mothership-patch-{secrets.token_hex(8)}"
                try:
                    fd = os.open(
                        tmp,
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL
                        | getattr(os, "O_NOFOLLOW", 0),
                        0o600, dir_fd=parent_fd)
                    break
                except FileExistsError:
                    continue
            if fd is None:
                raise CodingError(
                    f"cannot create temp file beside {rel}")
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(text.encode("utf-8"))
                    handle.flush()
                    os.fchmod(handle.fileno(), mode)
                    os.fsync(handle.fileno())
                os.rename(tmp, name, src_dir_fd=parent_fd,
                          dst_dir_fd=parent_fd)
                tmp = None
                os.fsync(parent_fd)
            except BaseException:
                if tmp is not None:
                    try:
                        os.unlink(tmp, dir_fd=parent_fd)
                    except OSError:
                        pass
                raise
            # Read back through the same pinned parent, nofollow.
            fd = os.open(name, os.O_RDONLY
                         | getattr(os, "O_NOFOLLOW", 0),
                         dir_fd=parent_fd)
            with os.fdopen(fd, "rb") as handle:
                data = handle.read()
            if sha256_text(data.decode("utf-8")) != sha256_text(text):
                raise CodingError(f"read-back hash mismatch: {rel}")
        finally:
            os.close(parent_fd)

    def _delete(self, rel, missing_ok=False):
        parent_fd, name = self._open_parent(rel)
        if parent_fd is None:
            if missing_ok:
                return
            raise CodingError(f"delete_file target missing: {rel}")
        try:
            try:
                info = os.stat(name, dir_fd=parent_fd,
                               follow_symlinks=False)
            except FileNotFoundError:
                if missing_ok:
                    return
                raise CodingError(
                    f"delete_file target missing: {rel}")
            if not stat.S_ISREG(info.st_mode):
                raise CodingError(
                    f"refusing to delete non-regular file: {rel}")
            os.unlink(name, dir_fd=parent_fd)
            os.fsync(parent_fd)
        finally:
            os.close(parent_fd)

    def apply(self, provenance):
        """Apply all ops or none. `provenance` must be a human stamp
        bound to scope coding:apply, target=manifest hash, payload=
        manifest. Re-plans first: if files moved since preview, the
        manifest changes and the old approval no longer matches."""
        manifest = self.plan()
        require_approval(provenance, "coding:apply",
                         manifest["manifest_sha256"], manifest,
                         "apply this patch set")
        done = []
        try:
            for op in self.ops:
                before, after = self._planned[op.path]
                resolve_in_workspace(self.root, op.path)
                if after is None:
                    self._delete(op.path)
                else:
                    self._atomic_write(op.path, after)
                done.append((op.path, before))
        except BaseException:
            for rel, before in reversed(done):  # rollback, best effort
                try:
                    if before is None:
                        self._delete(rel, missing_ok=True)
                    else:
                        self._atomic_write(rel, before)
                except Exception:
                    pass
            raise
        return {"applied": [op.path for op in self.ops],
                "manifest_sha256": manifest["manifest_sha256"]}
