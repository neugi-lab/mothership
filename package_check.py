#!/usr/bin/env python3
"""Verify a packaged tree against its SHA256SUMS (v0.6.9).

The audit package ships a SHA256SUMS generated from the
packaged file set. ``sha256sum -c`` alone proves only that
listed files match; it does not prove coverage -- an extra
unlisted file, a duplicate line, a traversal path, or a
symlink whose target hash is listed all pass it. This check
is exact:

* every regular file in the tree except SHA256SUMS itself
  is listed exactly once, and every listed path exists;
* hashes match, lowercase hex, GNU ``hash  path`` or
  ``hash *path`` format (``./`` prefixes normalised);
* no absolute, traversal, backslash, or duplicate paths;
* no symlinks, FIFOs, or other non-regular files anywhere
  in the tree (a package must be plain files);
* unreadable files/directories fail closed;
* POSIX file-mode hazards (setuid/setgid/world-writable)
  fail closed on POSIX; on Windows (``os.name == "nt"``)
  the mode check is skipped, because Windows synthesises
  ``st_mode`` (a writable file reports 0o666, so every
  normal file would look world-writable) and the real
  access control is the NTFS ACL, which ``st_mode``
  does not describe;
* bytecode caches (``__pycache__/*.pyc``) left by running the
  CLI/tests in the tree are ignored, labelled in the ok line
  count; any other file inside ``__pycache__`` still fails.

Usage: python3 package_check.py [tree]   (default ".")
Exit 0 clean, 1 mismatch, 2 usage/missing SHA256SUMS.
"""
import fnmatch
import hashlib
import os
import pathlib
import re
import stat
import sys
import unicodedata

_LINE = re.compile(r"^([0-9a-f]{64}) ([ *])(.+)$")


_RESERVED = {"con", "prn", "aux", "nul"} | {
    f"com{i}" for i in range(1, 10)} | {
    f"lpt{i}" for i in range(1, 10)}


def _name_failures(rel):
    """Identity hazards exact coverage missed (v0.7.1 P2-3):
    Windows reserved names and trailing dot/space segments
    collide or vanish on other filesystems."""
    failures = []
    for segment in rel.split("/"):
        if segment != segment.rstrip(". ") or not segment:
            failures.append(
                f"package: trailing dot/space in name {rel}")
        stem = segment.split(".")[0].casefold()
        if stem in _RESERVED:
            failures.append(
                f"package: reserved device name {rel}")
    return failures


def _mode_is_unsafe(mode, os_name=None):
    """POSIX mode hazard check; skipped on Windows.

    Windows has no POSIX permission bits: CPython synthesises
    ``st_mode`` from the read-only attribute alone (writable
    files report 0o666), so S_IWOTH is set on every normal
    file and flagging it would fail every Windows install.
    NTFS ACLs are the real control there and st_mode says
    nothing about them, so the honest check is no check.
    ``os_name`` is injectable so the nt branch is testable
    on a POSIX host without patching ``os.name`` globally
    (which would also flip pathlib to WindowsPath).
    """
    if (os.name if os_name is None else os_name) == "nt":
        return False
    return bool(mode & (stat.S_ISUID | stat.S_ISGID
                        | stat.S_IWOTH))


def verify(root, ignore_missing=(), _depth=0):
    """Return a list of failure strings; empty means exact."""
    root = pathlib.Path(root)
    verify.last_ignored_count = 0
    verify.ignored_bytecode = 0
    if root.is_symlink():
        return ["package: root tree is a symlink"]
    sums = root / "SHA256SUMS"
    if not sums.is_file() or sums.is_symlink():
        return ["package: SHA256SUMS missing or a symlink"]
    failures = []
    listed = {}
    try:
        raw_sums = sums.read_bytes()
        lines = raw_sums.decode("utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return ["package: SHA256SUMS unreadable"]
    if b"\r" in raw_sums:
        failures.append("package: SHA256SUMS has CRLF line "
                        "endings (not GNU sha256sum format)")
    if not lines:
        failures.append("package: SHA256SUMS is empty")
    for number, line in enumerate(lines, 1):
        if not line.strip():
            failures.append(f"package: blank line {number}")
            continue
        match = _LINE.match(line)
        if not match:
            failures.append(
                f"package: malformed line {number}")
            continue
        digest, _marker, raw_path = match.groups()
        path = raw_path[2:] if raw_path.startswith("./") \
            else raw_path
        if (not path or path.startswith(("/", "\\"))
                or "\\" in path
                or ".." in pathlib.PurePosixPath(path).parts
                or re.match(r"^[A-Za-z]:", path)):
            failures.append(
                f"package: unsafe path on line {number}")
            continue
        if path in listed:
            failures.append(f"package: duplicate entry {path}")
            continue
        if path == "SHA256SUMS":
            failures.append(
                "package: SHA256SUMS lists itself")
            continue
        listed[path] = digest
    for path in listed:
        failures.extend(_name_failures(path))
        if "." in pathlib.PurePosixPath(path).parts:
            failures.append(
                f"package: dot segment in listed path {path}")
    for label, keyfn in (
            ("case-insensitive", str.casefold),
            ("unicode-normalisation",
             lambda p: unicodedata.normalize("NFC", p))):
        seen = {}
        for path in listed:
            folded = keyfn(path)
            if folded in seen and seen[folded] != path:
                failures.append(
                    f"package: {label} name collision "
                    f"{seen[folded]} vs {path}")
            seen.setdefault(folded, path)
    on_disk = {}
    walk_errors = []

    def _on_error(exc):
        walk_errors.append(str(exc.filename or root))

    for dirpath, dirnames, filenames in os.walk(
            root, topdown=True, onerror=_on_error,
            followlinks=False):
        dirnames.sort()
        filenames.sort()
        base = pathlib.Path(dirpath)
        # Empty extra directories are unlisted content too
        # (v0.7.0 lane C); caller-ignored prefixes exempt.
        if base != root and not dirnames and not filenames \
                and base.name != "__pycache__":
            rel = base.relative_to(root).as_posix()
            if not any(rel == prefix
                       or rel.startswith(
                           prefix.rstrip("/") + "/")
                       for prefix in ignore_missing
                       if not any(c in prefix
                                  for c in "*?[")):
                failures.append(
                    f"package: unlisted empty directory {rel}")
        for name in dirnames:
            entry = base / name
            rel_dir = entry.relative_to(root).as_posix()
            failures.extend(_name_failures(rel_dir))
            if entry.is_symlink():
                rel = entry.relative_to(root).as_posix()
                failures.append(
                    f"package: symlinked directory {rel}")
        for name in filenames:
            entry = base / name
            rel = entry.relative_to(root).as_posix()
            if entry.is_symlink() or not entry.is_file():
                failures.append(
                    f"package: non-regular file {rel}")
                continue
            failures.extend(_name_failures(rel))
            try:
                mode = entry.stat().st_mode
            except OSError:
                failures.append(
                    f"package: unreadable file {rel}")
                continue
            if _mode_is_unsafe(mode):
                failures.append(
                    f"package: unsafe file mode "
                    f"{oct(stat.S_IMODE(mode))} {rel}")
            if "__pycache__" in rel.split("/") \
                    and rel.endswith(".pyc"):
                # Bytecode from normal use; not package content.
                verify.ignored_bytecode = getattr(
                    verify, "ignored_bytecode", 0) + 1
                continue
            if rel != "SHA256SUMS":
                on_disk[rel] = entry
    for bad in walk_errors:
        failures.append(f"package: unreadable directory {bad}")
    inodes = {}
    for rel, entry in sorted(on_disk.items()):
        try:
            info = entry.stat()
        except OSError:
            continue
        identity = (info.st_dev, info.st_ino)
        if identity in inodes:
            failures.append(
                f"package: hardlinked files {inodes[identity]} "
                f"and {rel} share one inode")
        inodes.setdefault(identity, rel)
    for label, keyfn in (
            ("case-insensitive", str.casefold),
            ("unicode-normalisation",
             lambda p: unicodedata.normalize("NFC", p))):
        seen = {}
        for rel in on_disk:
            folded = keyfn(rel)
            if folded in seen and seen[folded] != rel:
                failures.append(
                    f"package: {label} name collision "
                    f"{seen[folded]} vs {rel}")
            seen.setdefault(folded, rel)
    # Nested SHA256SUMS must itself verify exact coverage of
    # its subtree; registered-but-garbage nested sums passed
    # before because only the root file was ever read.
    if _depth < 4:
        for rel in sorted(on_disk):
            if pathlib.PurePosixPath(rel).name == "SHA256SUMS":
                nested_root = (root / rel).parent
                for failure in verify(nested_root,
                                      _depth=_depth + 1):
                    failures.append(
                        f"package: nested {rel}: {failure}")
    for path in sorted(set(on_disk) - set(listed)):
        failures.append(f"package: unlisted file {path}")
    for path in sorted(set(listed) - set(on_disk)):
        # reproduce.sh clean copy excludes __pycache__/.git/
        # failure logs; listed paths under those exclusions
        # are the caller's labelled allowance, everything
        # else missing still fails.
        def _ignored(path, prefix):
            if prefix == "__pycache__":
                # Copy exclusion covers bytecode only; a listed
                # __pycache__/evil.py absent from the clean
                # copy is missing content, not an allowance.
                return "__pycache__" in path.split("/") \
                    and path.endswith(".pyc")
            if path == prefix or path.startswith(
                    prefix.rstrip("/") + "/"):
                return True
            # Glob ignore is segment-wise: * must not cross /
            # (reproduce-failure-*.log must not ignore
            # reproduce-failure-a/b.log).
            p_parts = path.split("/")
            g_parts = prefix.split("/")
            return len(p_parts) == len(g_parts) and all(
                fnmatch.fnmatchcase(seg, pat)
                for seg, pat in zip(p_parts, g_parts))

        if any(_ignored(path, prefix)
               for prefix in ignore_missing):
            verify.last_ignored_count += 1
            continue
        failures.append(f"package: listed but missing {path}")
    for path in sorted(set(listed) & set(on_disk)):
        try:
            hasher = hashlib.sha256()
            with on_disk[path].open("rb") as handle:
                for chunk in iter(
                        lambda: handle.read(1_000_000), b""):
                    hasher.update(chunk)
            digest = hasher.hexdigest()
        except OSError:
            failures.append(f"package: unreadable file {path}")
            continue
        if digest != listed[path]:
            failures.append(f"package: hash mismatch {path}")
    return failures


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ignore_missing = []
    while "--ignore-missing" in argv:
        index = argv.index("--ignore-missing")
        if index + 1 >= len(argv):
            print("usage: package_check.py [tree] "
                  "[--ignore-missing PREFIX ...]",
                  file=sys.stderr)
            return 2
        ignore_missing.append(argv[index + 1])
        del argv[index:index + 2]
    if len(argv) > 1:
        print("usage: package_check.py [tree] "
              "[--ignore-missing PREFIX ...]",
              file=sys.stderr)
        return 2
    root = argv[0] if argv else "."
    if not pathlib.Path(root).is_dir():
        print(f"package: not a directory: {root}",
              file=sys.stderr)
        return 2
    failures = verify(root, ignore_missing)
    if failures:
        for failure in failures:
            print(failure)
        print(f"package-check: FAILED ({len(failures)} "
              "failure(s))")
        return 1
    count = sum(1 for _ in
                (pathlib.Path(root) / "SHA256SUMS")
                .read_text(encoding="utf-8").splitlines())
    ignored = getattr(verify, "last_ignored_count", 0)
    label = ("exact SHA256SUMS coverage"
             if not ignore_missing else
             "SHA256SUMS coverage with ignore-missing "
             f"allowance {ignore_missing} "
             f"({ignored} listed path(s) ignored)")
    bytecode = getattr(verify, "ignored_bytecode", 0)
    if bytecode:
        label += f"; {bytecode} __pycache__ .pyc ignored"
    print(f"package-check: ok ({count} files, {label})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
