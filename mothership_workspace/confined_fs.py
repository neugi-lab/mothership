"""Confined workspace filesystem for the MotherShip editor stage.

One explicit root directory chosen by the human who starts the
loopback app (``app --workspace <dir>``). Every path the editor
touches is resolved inside that root or refused:

- no absolute paths, no ``..`` escape, no symlink escape
  (the resolved target must stay under the resolved root);
- secret-shaped files are never read or written through the
  editor (``.env*``, keys, credentials, ``.git/`` internals),
  even when they live inside the root;
- text only: binary content and files over the size cap are
  refused with a plain reason, never truncated silently;
- writes are atomic (temp file in the same directory +
  ``os.replace``) and carry an optimistic-concurrency check:
  the caller passes the SHA-256 it opened, and a file that
  changed on disk since then is refused, not overwritten.

This is a local editor surface, not a sandbox against the
user's own machine: code the user approves in the terminal
runs with the user's privileges (see terminal.py).
"""
import contextlib
import hashlib
import os
import pathlib
import re
import secrets
import tempfile
import threading

try:
    import fcntl as _fcntl
except ImportError:  # Windows: thread lock only, see write_file
    _fcntl = None

MAX_FILE_BYTES = 512 * 1024
MAX_TREE_ENTRIES = 2000
MAX_TREE_DEPTH = 8

_SECRET_NAME = re.compile(
    r"(?i)^(\.env(\..*)?|.*\.(pem|key|p12|pfx|keystore)|"
    r"id_(rsa|ed25519|ecdsa|dsa)(\..*)?|credentials(\..*)?|"
    r"\.netrc|\.npmrc|\.pypirc|.*secret.*|.*token.*)$")
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv",
              "venv", ".mypy_cache", ".pytest_cache"}


class WorkspaceError(ValueError):
    """Refusal with a human-readable reason (HTTP 400/403/409
    is chosen by the caller from ``status``)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def is_secret_name(name):
    return bool(_SECRET_NAME.match(name or ""))


class ConfinedWorkspace:
    def __init__(self, root):
        resolved = pathlib.Path(root).expanduser().resolve()
        if not resolved.is_dir():
            raise WorkspaceError(
                f"workspace root is not a directory: {root}")
        self.root = resolved
        self._write_lock = threading.Lock()

    # -- path confinement ------------------------------------
    def _resolve(self, relpath, *, for_write=False):
        if not isinstance(relpath, str) or not relpath.strip():
            raise WorkspaceError("path must be non-empty text")
        if "\x00" in relpath or "\\" in relpath:
            raise WorkspaceError("path contains refused characters")
        rel = relpath.strip().lstrip("/")
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if not parts or any(p == ".." for p in parts):
            raise WorkspaceError(
                "path escapes the workspace root", status=403)
        if any(p in _SKIP_DIRS for p in parts[:-1]) or \
                parts[0] == ".git":
            raise WorkspaceError(
                "version-control and cache internals are not "
                "editable here", status=403)
        if is_secret_name(parts[-1]):
            raise WorkspaceError(
                "secret-shaped files are never opened or "
                "written through the editor", status=403)
        candidate = self.root.joinpath(*parts)
        # Symlink escape: resolve the deepest existing ancestor
        # (the file itself when present) and require it to stay
        # under the root. A dangling symlink is refused outright.
        probe = candidate
        while not probe.exists() and not probe.is_symlink():
            if probe == self.root:
                break
            probe = probe.parent
        if probe.is_symlink() and not probe.exists():
            raise WorkspaceError("dangling symlink refused",
                                 status=403)
        resolved_probe = probe.resolve()
        if resolved_probe != self.root and \
                self.root not in resolved_probe.parents:
            raise WorkspaceError(
                "path resolves outside the workspace root "
                "(symlink escape refused)", status=403)
        if candidate.is_symlink():
            raise WorkspaceError(
                "symlinked files are not edited here; open the "
                "real file inside the workspace", status=403)
        return candidate, "/".join(parts)

    def validate_path(self, relpath):
        """Confined relative path, or WorkspaceError.

        Public door for callers that must check a proposed
        path (chat file-write approval cards) before any
        write is attempted; same resolver as read/write, so
        a path that validates here is confined there too.
        """
        _target, rel = self._resolve(relpath, for_write=True)
        return rel

    # -- tree -------------------------------------------------
    def tree(self, relpath=""):
        if relpath in ("", ".", "/"):
            base, base_rel = self.root, ""
        else:
            base, base_rel = self._resolve(relpath)
            if not base.is_dir():
                raise WorkspaceError("not a directory")
        entries = []
        truncated = False

        def walk(directory, rel, depth):
            nonlocal truncated
            if depth > MAX_TREE_DEPTH or truncated:
                truncated = truncated or depth > MAX_TREE_DEPTH
                return
            try:
                children = sorted(
                    directory.iterdir(),
                    key=lambda p: (not p.is_dir(), p.name.lower()))
            except OSError:
                return
            for child in children:
                if len(entries) >= MAX_TREE_ENTRIES:
                    truncated = True
                    return
                child_rel = f"{rel}/{child.name}" if rel \
                    else child.name
                if child.is_symlink():
                    entries.append({
                        "path": child_rel, "name": child.name,
                        "kind": "symlink", "editable": False})
                    continue
                if child.is_dir():
                    if child.name in _SKIP_DIRS:
                        continue
                    entries.append({
                        "path": child_rel, "name": child.name,
                        "kind": "dir", "editable": False})
                    walk(child, child_rel, depth + 1)
                elif child.is_file():
                    secret = is_secret_name(child.name)
                    entries.append({
                        "path": child_rel, "name": child.name,
                        "kind": "file",
                        "size": child.stat().st_size,
                        "editable": not secret,
                        **({"reason": "secret-shaped name"}
                           if secret else {})})

        walk(base, base_rel, 0)
        return {"root_name": self.root.name, "entries": entries,
                "truncated": truncated,
                "limits": {"max_file_bytes": MAX_FILE_BYTES,
                           "max_entries": MAX_TREE_ENTRIES}}

    # -- read / write -----------------------------------------
    def read_file(self, relpath):
        target, rel = self._resolve(relpath)
        if not target.is_file():
            raise WorkspaceError(f"no such file: {rel}",
                                 status=404)
        size = target.stat().st_size
        if size > MAX_FILE_BYTES:
            raise WorkspaceError(
                f"file is {size} bytes; the editor cap is "
                f"{MAX_FILE_BYTES} bytes", status=413)
        raw = target.read_bytes()
        if b"\x00" in raw:
            raise WorkspaceError(
                "binary file; the editor opens text only",
                status=415)
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise WorkspaceError(
                "file is not valid UTF-8 text", status=415)
        # A UTF-8 BOM is an encoding marker, not content:
        # strip it from the text the editor shows (audit:
        # BOM sat in the textarea) and report it so a save
        # can restore it byte-for-byte via bom=True.
        # size/sha256 still describe the raw file on disk.
        bom = text.startswith("\ufeff")
        if bom:
            text = text[1:]
        return {"path": rel, "text": text, "size": size,
                "bom": bom,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "language": language_of(rel)}

    @contextlib.contextmanager
    def _serialized_write(self, relpath):
        """Hold the write lock across check + replace.

        Race probe 18 Dec 2026: 12 of 16 concurrent writers
        with the same base_sha256 succeeded, silently losing
        11 updates, because the SHA check and os.replace were
        not atomic. A thread lock serializes this process; on
        POSIX an flock on the parent directory also serializes
        other processes writing the same folder (no lock file
        is left behind). Windows has no directory flock, so
        cross-process writers there keep the old window; the
        in-process guarantee holds everywhere."""
        with self._write_lock:
            dir_fd = None
            if _fcntl is not None:
                try:
                    target, _ = self._resolve(
                        relpath, for_write=True)
                    dir_fd = os.open(
                        str(target.parent), os.O_RDONLY)
                    _fcntl.flock(dir_fd, _fcntl.LOCK_EX)
                except (OSError, WorkspaceError):
                    # The inner write re-resolves and reports
                    # the real refusal; locking is best-effort
                    # only when the parent cannot be opened.
                    if dir_fd is not None:
                        os.close(dir_fd)
                        dir_fd = None
            try:
                yield
            finally:
                if dir_fd is not None:
                    os.close(dir_fd)

    def write_file(self, relpath, text, base_sha256=None,
                   bom=False, create_parents=False):
        with self._serialized_write(relpath):
            return self._write_file_locked(
                relpath, text, base_sha256=base_sha256,
                bom=bom, create_parents=create_parents)

    def _write_file_locked(self, relpath, text,
                           base_sha256=None, bom=False,
                           create_parents=False):
        if not isinstance(text, str):
            raise WorkspaceError("text must be a string")
        if bom and not text.startswith("\ufeff"):
            text = "\ufeff" + text
        raw = text.encode("utf-8")
        if len(raw) > MAX_FILE_BYTES:
            raise WorkspaceError(
                f"content is {len(raw)} bytes; the editor cap "
                f"is {MAX_FILE_BYTES} bytes", status=413)
        if "\x00" in text:
            raise WorkspaceError("binary content refused",
                                 status=415)
        target, rel = self._resolve(relpath, for_write=True)
        if target.is_dir():
            raise WorkspaceError("path is a directory")
        if target.exists():
            current = hashlib.sha256(
                target.read_bytes()).hexdigest()
            if base_sha256 is not None and \
                    not secrets.compare_digest(
                        str(base_sha256), current):
                raise WorkspaceError(
                    "file changed on disk since it was opened; "
                    "reopen before saving so nothing is "
                    "overwritten blindly", status=409)
            created = False
        else:
            if base_sha256:
                raise WorkspaceError(
                    "file no longer exists on disk", status=409)
            if not target.parent.is_dir():
                if not create_parents:
                    raise WorkspaceError(
                        "parent directory does not exist; "
                        "create folders outside the editor "
                        "for now",
                        status=404)
                # Chat file-write cards choose paths like
                # portfolio/index.html in a fresh workspace;
                # parents are created inside the confined
                # root only, then the path is re-resolved so
                # a symlink swapped in meanwhile is refused
                # by the same check as any other write.
                target.parent.mkdir(parents=True,
                                    exist_ok=True)
                target, rel = self._resolve(
                    relpath, for_write=True)
                if target.is_dir():
                    raise WorkspaceError("path is a directory")
            created = True
        fd, tmp = tempfile.mkstemp(
            dir=str(target.parent), prefix=".ms-edit-")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(raw)
            os.replace(tmp, target)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        return {"path": rel, "size": len(raw),
                "sha256": hashlib.sha256(raw).hexdigest(),
                "created": created, "saved": True}


_LANGUAGES = {
    ".py": "python", ".js": "javascript", ".mjs": "javascript",
    ".ts": "typescript", ".html": "html", ".css": "css",
    ".json": "json", ".md": "markdown", ".toml": "toml",
    ".yaml": "yaml", ".yml": "yaml", ".sh": "shell",
    ".txt": "text", ".rs": "rust", ".go": "go", ".c": "c",
    ".cpp": "cpp", ".java": "java",
}


def language_of(relpath):
    suffix = pathlib.PurePosixPath(relpath).suffix.lower()
    return _LANGUAGES.get(suffix, "text")
