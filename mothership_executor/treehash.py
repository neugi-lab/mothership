"""Content hash of a file tree, for approval digest binding.

P1 (): an approval to run tests must bind
not only the argv but the exact contents that will execute --
hash of the target file tree plus the diff. Swapping test files
after approval (an ordinary write grant) must change the digest.

``tree_sha256(root, targets=None, overlay=None)`` hashes every
regular file under ``targets`` (repo-relative paths; default: the
whole tree) as sorted ``relpath NUL kind NUL sha256`` lines.
Symlinks are recorded by their link target and never followed.
``.git`` and ``__pycache__`` are excluded (bytecode caches are
regenerated from the bound sources; a sourceless legacy ``.pyc``
outside ``__pycache__`` is still hashed). ``overlay`` maps
repo-relative paths to planned text content, so a plan that
creates/edits files binds the post-edit tree before anything is
applied. Fail-closed: missing targets, targets escaping the
root, and trees over the file/byte caps raise ``ValueError`` --
an approval digest that cannot be computed must not be issued.

git_executor.py carries an identical standalone copy (it must
keep working without this package); a regression test asserts
both implementations agree on the same tree.
"""
import hashlib
import os
import pathlib

MAX_TREE_FILES = 20000
MAX_TREE_BYTES = 512 * 1024 * 1024
_EXCLUDE_DIRS = set()  # v0.5.4: __pycache__ is hashed


def _file_sha(path):
    h = hashlib.sha256()
    total = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            total += len(chunk)
            if total > MAX_TREE_BYTES:
                raise ValueError("tree exceeds byte cap for hashing")
            h.update(chunk)
    return h.hexdigest(), total


def _entries(root, targets, overlay):
    root = pathlib.Path(root).resolve()
    overlay = overlay or {}
    entries = {}
    total_bytes = 0

    def add(rel, kind, sha):
        entries[rel] = (kind, sha)
        if len(entries) > MAX_TREE_FILES:
            raise ValueError("tree exceeds file cap for hashing")

    def walk(abs_dir, rel_dir):
        nonlocal total_bytes
        with os.scandir(abs_dir) as it:
            children = sorted(it, key=lambda e: e.name)
        for child in children:
            rel = f"{rel_dir}/{child.name}" if rel_dir else child.name
            if child.is_symlink():
                add(rel, "symlink",
                    hashlib.sha256(os.readlink(child.path)
                                   .encode()).hexdigest())
            elif child.is_dir(follow_symlinks=False):
                if child.name == ".git" and not rel_dir:
                    # Bind git config/hooks/attributes (they decide
                    # what executes) without hashing all objects.
                    for sub in ("config", "hooks",
                                "info/attributes"):
                        target = pathlib.Path(child.path) / sub
                        if target.is_file():
                            sha, size = _file_sha(target)
                            total_bytes += size
                            add(f".git/{sub}", "file", sha)
                        elif target.is_dir():
                            walk(target, f".git/{sub}")
                    continue
                walk(child.path, rel)
            elif child.is_file(follow_symlinks=False):
                sha, size = _file_sha(child.path)
                total_bytes += size
                if total_bytes > MAX_TREE_BYTES:
                    raise ValueError(
                        "tree exceeds byte cap for hashing")
                mode = oct(child.stat(follow_symlinks=False).st_mode & 0o777)
                add(rel, f"file:{mode}", sha)
            else:
                add(rel, "other", hashlib.sha256(b"").hexdigest())

    if targets is None:
        targets = ["."]
    for target in targets:
        if not isinstance(target, str) or not target:
            raise ValueError(f"bad tree target {target!r}")
        rel = target.rstrip("/")
        if rel in ("", "."):
            walk(root, "")
            continue
        parts = pathlib.PurePosixPath(rel).parts
        if pathlib.PurePosixPath(rel).is_absolute() or \
                any(p in ("..", ".", "") for p in parts):
            raise ValueError(f"tree target escapes root: {target!r}")
        abs_target = root.joinpath(*parts)
        # A target the plan itself creates (overlay) need not exist
        # on disk yet; its bound content comes from the overlay.
        overlay_hits = [p for p in overlay
                        if p == rel or p.startswith(rel + "/")]
        if abs_target.is_symlink():
            add(rel, "symlink",
                hashlib.sha256(os.readlink(abs_target)
                               .encode()).hexdigest())
        elif abs_target.is_dir():
            walk(abs_target, rel)
        elif abs_target.is_file():
            sha, size = _file_sha(abs_target)
            total_bytes += size
            add(rel, f"file:{oct(abs_target.stat().st_mode & 0o777)}", sha)
        elif not overlay_hits:
            raise ValueError(f"tree target does not exist: {target!r}")
    for rel, text in overlay.items():
        if targets == ["."] or any(
                rel == t.rstrip("/") or
                rel.startswith(t.rstrip("/") + "/") for t in targets):
            data = text.encode() if isinstance(text, str) else text
            existing = root / rel
            mode = oct(existing.stat().st_mode & 0o777) \
                if existing.is_file() else "0o644"
            add(rel, f"file:{mode}",
                hashlib.sha256(data).hexdigest())
    return entries


def tree_sha256(root, targets=None, overlay=None):
    """sha256 binding the exact contents under ``targets``."""
    entries = _entries(root, targets, overlay)
    h = hashlib.sha256()
    for rel in sorted(entries):
        kind, sha = entries[rel]
        h.update(f"{rel}\0{kind}\0{sha}\n".encode())
    return h.hexdigest()


def execution_state_sha256(root, targets=None, overlay=None):
    """Hash binding execution state tree_sha256 does not see.

    ``tree_sha256`` binds file contents/modes and symlink
    targets, but an approval to *run* code also depends on
    state it skips: empty directories (namespace packages,
    plugin discovery), directory modes, non-regular files
    (FIFO/device/socket type + mode + rdev), and git HEAD/refs
    (which commit/branch the tree claims to be). This hash
    binds all of that on top of the tree entries. It is a
    separate function on purpose: git_executor.py carries a
    standalone copy of tree_sha256 (lane A) and the two must
    keep agreeing, so tree_sha256 itself is unchanged.
    """
    root_path = pathlib.Path(root).resolve()
    entries = _entries(root_path, targets, overlay)
    extra = {}

    def walk(abs_dir, rel_dir):
        with os.scandir(abs_dir) as it:
            children = sorted(it, key=lambda e: e.name)
        if rel_dir:
            mode = oct(os.lstat(abs_dir).st_mode & 0o7777)
            extra[rel_dir] = f"dir:{mode}"
        for child in children:
            rel = f"{rel_dir}/{child.name}" if rel_dir \
                else child.name
            info = child.stat(follow_symlinks=False)
            if child.is_symlink():
                continue  # target already bound by tree entries
            if child.is_dir(follow_symlinks=False):
                if child.name == ".git" and not rel_dir:
                    for sub in ("HEAD", "packed-refs",
                                "config", "FETCH_HEAD",
                                "MERGE_HEAD"):
                        target = pathlib.Path(child.path) / sub
                        if target.is_file() \
                                and not target.is_symlink():
                            sha, _size = _file_sha(target)
                            extra[f".git/{sub}"] = f"file:{sha}"
                    refs = pathlib.Path(child.path) / "refs"
                    if refs.is_dir():
                        walk(refs, ".git/refs")
                    continue
                walk(child.path, rel)
            elif not child.is_file(follow_symlinks=False):
                extra[rel] = (
                    f"other:{oct(info.st_mode & 0o7777)}:"
                    f"{info.st_rdev}")

    walk(root_path, "")
    h = hashlib.sha256()
    for rel in sorted(entries):
        kind, sha = entries[rel]
        h.update(f"{rel}\0{kind}\0{sha}\n".encode())
    for rel in sorted(extra):
        h.update(f"{rel}\0{extra[rel]}\n".encode())
    return h.hexdigest()
