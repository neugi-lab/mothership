"""Confined workspace filesystem for the MotherShip editor stage.

One explicit root directory chosen by the human who starts the
loopback app (``app --workspace <dir>``). Every path the editor
touches is resolved inside that root or refused:

- no absolute paths, no ``..`` escape, no symlink escape
  (the resolved target must stay under the resolved root);
- secret-shaped files are never read or written through the
  editor (``.env*``, keys, credentials, ``.git/`` internals),
  even when they live inside the root;
- Win32 alias spellings are refused on every platform: a
  component ending in a dot or space (``key.pem.``,
  ``vault.key ``, ``.git.``, ``.. ``), an alternate-data-stream
  colon (``key.pem:ads``), or a reserved device stem
  (``CON``, ``NUL.txt``) is one name here and a different
  file/device to Win32, which strips trailing dots/spaces
  before opening. Refusing the spelling (instead of only
  canonicalising the secret check) keeps one path meaning
  one file on POSIX and Windows alike; such names cannot
  exist on Windows at all. Ordinary names with interior
  dots/spaces (``archive.tar.gz``, ``my notes.md``,
  ``dir.with.dots/file.txt``) are unaffected;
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
import errno
import hashlib
import stat as _stat
import os
import pathlib
import re
import secrets
import tempfile
import threading

from mothership_portable_lock import ConfinedDir, is_reparse_point

try:
    import fcntl as _fcntl
except ImportError:  # Windows: thread lock only, see write_file
    _fcntl = None

MAX_FILE_BYTES = 512 * 1024
MAX_TREE_ENTRIES = 2000
MAX_TREE_DEPTH = 8

_SECRET_NAME = re.compile(
    r"(?i)^(\.env(\..*)?|\.envrc|\.htpasswd|auth\.json|"
    r"passwords?\.txt|wallet\.dat|"
    r".*\.(pem|key|p12|pfx|keystore|jks|kdbx|ppk)|"
    r"id_(rsa|ed25519|ecdsa|dsa)(\..*)?|credentials(\..*)?|"
    r"\.netrc|\.npmrc|\.pypirc|.*secret.*|.*token.*)$")
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv",
              "venv", ".mypy_cache", ".pytest_cache"}
# Win32 device names: CON.txt opens the console, not a file.
_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul", "conin$", "conout$"}
    | {f"com{i}" for i in range(0, 10)}
    | {f"lpt{i}" for i in range(0, 10)})


class WorkspaceError(ValueError):
    """Refusal with a human-readable reason (HTTP 400/403/409
    is chosen by the caller from ``status``)."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _canonical_name(name):
    """The name Win32 would actually open for ``name``.

    Trailing dots/spaces are stripped and anything after a
    colon is an alternate data stream of the part before it,
    so ``key.pem.``, ``vault.key `` and ``key.pem:ads`` all
    name the secret file itself. Secret checks judge this
    canonical form, never the raw spelling (audit P0: the
    raw check let ``key.pem.`` through and Win32 opened
    ``key.pem``)."""
    base = (name or "").split(":", 1)[0]
    return base.rstrip(". ")


def is_secret_name(name):
    return bool(_SECRET_NAME.match(_canonical_name(name)))


def canonical_component(part):
    """One owner for path-component alias judgement.

    The name a case-insensitive / Win32 filesystem would
    actually open for ``part``: ADS suffix dropped, trailing
    dots/spaces stripped, casefolded. Every lane (editor,
    firewall, executor, terminal, LSP, repomap, coding)
    judges this form, so ``.GIT``, ``.Git.`` and ``key.pem:ads``
    cannot mean one file here and another there."""
    return _canonical_name(part or "").casefold()


def alias_component(part):
    """True when Win32 would open a different name than
    ``part`` spells (trailing dot/space, ADS colon, reserved
    device stem). Such components are refused outright in
    _resolve; is_secret_name canonicalisation above is the
    second fence for callers that only ask about a name
    (tree listing, LSP index)."""
    if part != part.rstrip(". ") or ":" in part:
        return True
    return canonical_component(part).split(".", 1)[0] \
        in _WIN_RESERVED


def is_git_component(part):
    """True for a ``.git`` component in any case/alias form,
    in any position including the last (a trailing ``.GIT``
    is the repository directory itself on a case-insensitive
    filesystem, not an ordinary folder)."""
    return canonical_component(part) == ".git"


def is_skip_dir_name(part):
    """True for cache/VCS internals in any case/alias form."""
    return canonical_component(part) in _SKIP_DIRS


def refused_component(part):
    """True when a path component may never be opened,
    listed or written through any confined surface: a Win32
    alias spelling, a ``.git`` component, or a skip-dir."""
    return alias_component(part) or is_skip_dir_name(part)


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
        if "\x00" in relpath:
            raise WorkspaceError("path contains refused characters")
        # Absolute paths are refused, never stripped into a
        # workspace-relative lookalike (lane B P2, 21 Dec
        # 2026: read /etc/passwd answered a stripped 404 and
        # write /tmp/x created ws/tmp/x with a 200, so the
        # caller could not tell refusal from success).
        # Backslash spellings (C:\..., UNC, a\b) are the same
        # escape class on Windows: one 403 for every
        # absolute/traversal/symlink refusal.
        if relpath.startswith(("/", "\\")) or "\\" in relpath:
            raise WorkspaceError(
                "absolute paths are refused; use a path "
                "relative to the workspace root", status=403)
        # No strip(): "notes.md " is an alias spelling and
        # must be refused below, not silently trimmed into
        # notes.md.
        parts = [p for p in relpath.split("/")
                 if p not in ("", ".")]
        if not parts or any(p == ".." for p in parts):
            raise WorkspaceError(
                "path escapes the workspace root", status=403)
        if any(alias_component(p) for p in parts):
            raise WorkspaceError(
                "path component ends in a dot or space, "
                "contains a colon, or is a reserved device "
                "name; Windows would open a different file "
                "than the name spells, so the spelling is "
                "refused", status=403)
        if any(is_skip_dir_name(p) for p in parts):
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
        if resolved_probe != self.root:
            resolved_parts = resolved_probe.relative_to(
                self.root).parts
            if any(is_skip_dir_name(p)
                   for p in resolved_parts) or \
                    is_secret_name(resolved_parts[-1]):
                raise WorkspaceError(
                    "path resolves into version-control "
                    "internals or a secret-shaped file "
                    "(symlink alias refused)", status=403)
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
        # "/" is an absolute path like any other: 403 via
        # _resolve, not a silent alias for the root. The
        # root itself is "" or ".".
        if relpath in ("", "."):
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
                if is_skip_dir_name(child.name):
                    continue
                if is_reparse_point(child):
                    entries.append({
                        "path": child_rel, "name": child.name,
                        "kind": "symlink", "editable": False})
                    continue
                if child.is_dir():
                    # Alias-spelled dirs (.git. on POSIX) are
                    # refused by _resolve, so listing/walking
                    # them here would only advertise a path
                    # the editor then rejects -- and .git.
                    # contents must never be enumerated.
                    if is_skip_dir_name(child.name) or \
                            alias_component(child.name):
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
        _target, rel = self._resolve(relpath)
        parts = rel.split("/")
        # Audit v0.10.23 #17: open through the pinned parent
        # (ConfinedDir), never by name after a check; a parent
        # swapped for a symlink/junction is refused, and the
        # size cap is judged on the opened fd.
        try:
            with ConfinedDir(self.root, parts[:-1]) as parent:
                fd = parent.open_file(parts[-1], os.O_RDONLY)
                try:
                    info = os.fstat(fd)
                    if not _stat.S_ISREG(info.st_mode):
                        raise WorkspaceError(
                            f"no such file: {rel}", status=404)
                    size = info.st_size
                    if size > MAX_FILE_BYTES:
                        raise WorkspaceError(
                            f"file is {size} bytes; the editor "
                            f"cap is {MAX_FILE_BYTES} bytes",
                            status=413)
                    chunks, remaining = [], MAX_FILE_BYTES + 1
                    while remaining > 0:
                        chunk = os.read(
                            fd, min(65536, remaining))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        remaining -= len(chunk)
                    raw = b"".join(chunks)
                finally:
                    os.close(fd)
        except FileNotFoundError:
            raise WorkspaceError(f"no such file: {rel}",
                                 status=404) from None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise WorkspaceError(
                    "path resolves outside the workspace root "
                    "(symlink escape refused)",
                    status=403) from None
            raise
        if len(raw) > MAX_FILE_BYTES:
            raise WorkspaceError(
                f"file is over {MAX_FILE_BYTES} bytes; the "
                "editor cap is "
                f"{MAX_FILE_BYTES} bytes", status=413)
        size = len(raw)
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
        _target, rel = self._resolve(relpath, for_write=True)
        parts = rel.split("/")
        # Audit v0.10.23 #17: hash, temp, rename all through
        # the pinned parent; a swapped ancestor symlink or
        # junction cannot redirect the write outside.
        try:
            parent = ConfinedDir(
                self.root, parts[:-1], create=create_parents)
        except FileNotFoundError:
            raise WorkspaceError(
                "parent directory does not exist",
                status=404) from None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise WorkspaceError(
                    "path resolves outside the workspace root "
                    "(symlink escape refused)",
                    status=403) from None
            raise
        with parent:
            try:
                info = parent.stat(parts[-1])
            except FileNotFoundError:
                info = None
            if info is not None and _stat.S_ISDIR(info.st_mode):
                raise WorkspaceError("path is a directory")
            if info is not None:
                fd = parent.open_file(parts[-1], os.O_RDONLY)
                try:
                    digest = hashlib.sha256()
                    while True:
                        chunk = os.read(fd, 65536)
                        if not chunk:
                            break
                        digest.update(chunk)
                    current = digest.hexdigest()
                finally:
                    os.close(fd)
                if base_sha256 is not None and \
                        not secrets.compare_digest(
                            str(base_sha256), current):
                    raise WorkspaceError(
                        "file changed on disk since it was "
                        "opened; reopen before saving so "
                        "nothing is overwritten blindly",
                        status=409)
                created = False
            else:
                if base_sha256:
                    raise WorkspaceError(
                        "file no longer exists on disk",
                        status=409)
                created = True
            tmp = ".ms-edit-" + secrets.token_hex(8)
            fd = parent.open_file(
                tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL,
                0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw)
                    handle.flush()
                    os.fsync(handle.fileno())
                parent.rename(tmp, parts[-1])
                parent.fsync()
            except BaseException:
                try:
                    parent.unlink(tmp)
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
