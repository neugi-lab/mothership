"""Portable file primitives (Turn 5.2 P0 Windows, P0-3 dir_fd).

POSIX uses fcntl.flock; Windows uses msvcrt.locking on the first
byte. Neither present is an unsupported platform and fails
closed instead of silently running unlocked. O_NOFOLLOW and
os.fchmod do not exist on Windows; the constants/helpers here
degrade to no-ops there while keeping POSIX behaviour exact.
ConfinedDir is the shared confined-directory handle: POSIX
pins the parent with dir_fd + O_NOFOLLOW exactly as before;
Windows has no dir_fd (os.open/mkdir/rename/unlink/stat with
dir_fd raise NotImplementedError and directories cannot be
opened at all), so it falls back to a realpath-confined walk
that refuses symlink/junction (reparse-point) components and
re-verifies confinement before every operation. That fallback
narrows but cannot fully close the check-then-open TOCTOU a
pinned fd closes on POSIX; it is a labelled residual, not
claimed equivalent. Clean-install on a real Windows machine
is still unproven.
"""
import errno
import os
import time
import stat as _stat

try:
    import fcntl as _fcntl
except ImportError:  # Windows
    _fcntl = None
try:
    import msvcrt as _msvcrt
except ImportError:  # POSIX
    _msvcrt = None

O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)


def flock_exclusive(file_or_fd):
    """Block until the exclusive lock is held. The lock is
    released when the file/fd is closed by the caller."""
    fd = file_or_fd if isinstance(file_or_fd, int) \
        else file_or_fd.fileno()
    if _fcntl is not None:
        _fcntl.flock(fd, _fcntl.LOCK_EX)
        return
    if _msvcrt is not None:
        while True:
            os.lseek(fd, 0, os.SEEK_SET)
            try:
                _msvcrt.locking(fd, _msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                time.sleep(0.05)
    raise RuntimeError(
        "no file-lock implementation on this platform "
        "(need fcntl or msvcrt); refusing to run unlocked")


def fchmod_if_available(fd, mode):
    if hasattr(os, "fchmod"):
        os.fchmod(fd, mode)


def _to_line_ending(text, ending):
    return text.replace("\r\n", "\n").replace("\n", ending)


def replace_exact_text(text, old, new):
    """(count, result) for a unique exact replacement.

    Exact bytes win. When they do not occur, retry once with
    old/new converted to the file's own dominant line ending:
    a plan authored with LF must still edit a CRLF checkout
    (and vice versa), and the replacement keeps the file's
    ending style instead of mixing endings into it. Uniqueness
    is enforced on whichever form matched; count != 1 returns
    (count, None) and the caller refuses, never guesses.
    """
    count = text.count(old)
    if count == 1:
        return 1, text.replace(old, new, 1)
    if count > 1 or "\n" not in old:
        return count, None
    crlf = text.count("\r\n")
    bare_lf = text.count("\n") - crlf
    ending = "\r\n" if crlf > bare_lf else "\n"
    old_conv = _to_line_ending(old, ending)
    if old_conv == old:
        return 0, None
    count = text.count(old_conv)
    if count != 1:
        return count, None
    return 1, text.replace(
        old_conv, _to_line_ending(new, ending), 1)


def _dir_fd_supported():
    """True only where the full dir_fd operation set exists.

    Read dynamically (never cached at import) so tests can
    simulate the Windows fallback on POSIX by patching this
    predicate; on real Windows os.name is "nt" and none of
    these functions accept dir_fd."""
    return (os.name != "nt"
            and os.open in os.supports_dir_fd
            and os.mkdir in os.supports_dir_fd
            and os.stat in os.supports_dir_fd
            and os.unlink in os.supports_dir_fd
            and os.rename in os.supports_dir_fd)


# FILE_ATTRIBUTE_REPARSE_POINT: symlinks and junctions alike.
_REPARSE_POINT = 0x400
_WIN_RESERVED = frozenset(
    {"con", "prn", "aux", "nul"}
    | {f"com{i}" for i in range(1, 10)}
    | {f"lpt{i}" for i in range(1, 10)})


def _validate_segment(seg, windows):
    if not isinstance(seg, str) or seg in ("", ".", "..") \
            or "/" in seg or "\x00" in seg:
        raise OSError(errno.EINVAL,
                      f"unsafe path component: {seg!r}")
    if windows:
        # A component that is one name to PurePosixPath can be
        # several to Win32 (backslash), an alternate data
        # stream (colon), a device (CON/NUL/...), or silently
        # alias another name (trailing dot/space stripped).
        if any(c in seg for c in '\\:<>\"|?*') \
                or seg != seg.rstrip(". ") \
                or seg.split(".")[0].lower() in _WIN_RESERVED:
            raise OSError(errno.EINVAL,
                          f"unsafe Windows path component: {seg!r}")


def _is_reparse(info):
    return _stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & _REPARSE_POINT)


def is_reparse_point(path):
    """True for symlink or Windows junction/reparse point."""
    try:
        return _is_reparse(os.lstat(path))
    except OSError:
        return False


def _win_norm(path):
    norm = os.path.normcase(os.path.normpath(path))
    if norm.startswith("\\\\?\\unc\\"):
        norm = "\\\\" + norm[8:]
    elif norm.startswith("\\\\?\\"):
        norm = norm[4:]
    return norm


class ConfinedDir:
    """A directory confined under ``root``/``parts``.

    POSIX: the directory is pinned by an O_NOFOLLOW|O_DIRECTORY
    dir_fd walked component by component (creating missing
    components relative to the pinned parent when ``create``);
    every operation is relative to that fd, so a component
    swapped for a symlink is refused (ELOOP) or simply is not
    the directory the fd names. This is the pre-existing
    behaviour, unchanged.

    Windows (no dir_fd): the walk is by name but each existing
    component must lstat as a real directory (never a symlink
    or junction/reparse point) whose realpath stays inside
    realpath(root); confinement is re-verified immediately
    before open/stat/rename/unlink, the final component is
    refused if it is a reparse point, opens use O_BINARY (no
    CRLF translation), rename uses os.replace (os.rename
    refuses to overwrite on Windows), and directory fsync is
    a no-op (no such API; callers still fsync the file).
    Residual: a swap between the last verify and the syscall
    is detected after open by a realpath re-check before the
    caller can read/write/truncate, but an O_CREAT in a
    just-swapped junction could create an empty file outside
    before detection. Fail closed everywhere else.

    Missing component (or root, unless ``create_root``) raises
    FileNotFoundError when ``create`` is False; symlink,
    non-directory and escape raise OSError. Caller closes.
    """

    def __init__(self, root, parts=(), create=False,
                 create_root=False):
        self._root = os.fspath(root)
        self._parts = tuple(parts)
        self._posix = _dir_fd_supported()
        for seg in self._parts:
            _validate_segment(seg, windows=not self._posix)
        self._fd = None
        self._path = None
        if self._posix:
            self._open_posix(create, create_root)
        else:
            self._path = self._verify_windows(create, create_root)

    # -- construction -------------------------------------------
    def _open_posix(self, create, create_root):
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) \
            | O_NOFOLLOW
        try:
            fd = os.open(self._root, flags)
        except FileNotFoundError:
            if not create_root:
                raise
            os.makedirs(self._root, exist_ok=True)
            fd = os.open(self._root, flags)
        try:
            for seg in self._parts:
                try:
                    nxt = os.open(seg, flags, dir_fd=fd)
                except FileNotFoundError:
                    if not create:
                        raise
                    try:
                        os.mkdir(seg, 0o755, dir_fd=fd)
                    except FileExistsError:
                        pass  # raced creation; open judges it
                    nxt = os.open(seg, flags, dir_fd=fd)
                os.close(fd)
                fd = nxt
        except BaseException:
            os.close(fd)
            raise
        self._fd = fd

    def _verify_windows(self, create, create_root):
        try:
            info = os.lstat(self._root)
        except FileNotFoundError:
            if not create_root:
                raise
            os.makedirs(self._root, exist_ok=True)
            info = os.lstat(self._root)
        if _is_reparse(info):
            raise OSError(errno.ELOOP,
                          f"confined root is a symlink/junction: "
                          f"{self._root!r}")
        if not _stat.S_ISDIR(info.st_mode):
            raise NotADirectoryError(
                errno.ENOTDIR,
                f"confined root is not a directory: {self._root!r}")
        root_real = os.path.realpath(self._root)
        cur = root_real
        for seg in self._parts:
            cand = os.path.join(cur, seg)
            try:
                info = os.lstat(cand)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(cand, 0o755)
                except FileExistsError:
                    pass  # raced creation; checks below judge it
                info = os.lstat(cand)
            if _is_reparse(info):
                raise OSError(
                    errno.ELOOP,
                    f"path component is a symlink/junction: {seg!r}")
            if not _stat.S_ISDIR(info.st_mode):
                raise NotADirectoryError(
                    errno.ENOTDIR,
                    f"path component is not a directory: {seg!r}")
            real = os.path.realpath(cand)
            try:
                inside = os.path.commonpath(
                    [_win_norm(root_real), _win_norm(real)]) \
                    == _win_norm(root_real)
            except ValueError:  # different drives
                inside = False
            if not inside or _win_norm(real) != _win_norm(cand):
                raise OSError(
                    errno.ELOOP,
                    f"path component escapes confined root: {seg!r}")
            cur = real
        return cur

    def _parent_windows(self):
        # Re-verify from the root before every operation so a
        # component swapped since construction is caught here,
        # not followed.
        self._path = self._verify_windows(create=False,
                                          create_root=False)
        return self._path

    # -- operations ----------------------------------------------
    def open_file(self, name, flags, mode=0o644):
        """Open one plain component inside this directory.

        O_NOFOLLOW is always added on POSIX; on Windows a
        reparse-point final component is refused before open
        and confinement re-checked after. ``flags`` must not
        carry O_TRUNC: callers truncate only after their own
        fstat checks, which is what makes the Windows
        post-open check able to refuse before any damage."""
        _validate_segment(name, windows=not self._posix)
        if self._posix:
            return os.open(name, flags | O_NOFOLLOW, mode,
                           dir_fd=self._fd)
        if flags & getattr(os, "O_TRUNC", 0):
            raise OSError(errno.EINVAL,
                          "O_TRUNC refused in confined open; "
                          "truncate after fstat checks")
        path = os.path.join(self._parent_windows(), name)
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            info = None
        if info is not None and _is_reparse(info):
            raise OSError(errno.ELOOP,
                          f"final component is a symlink/junction: "
                          f"{name!r}")
        fd = os.open(path, flags | getattr(os, "O_BINARY", 0), mode)
        try:
            real = os.path.realpath(path)
            if _win_norm(real) != _win_norm(path):
                raise OSError(
                    errno.ELOOP,
                    f"opened path escapes confined root: {name!r}")
        except BaseException:
            os.close(fd)
            raise
        return fd

    def stat(self, name):
        """lstat one component (never follows a final symlink)."""
        _validate_segment(name, windows=not self._posix)
        if self._posix:
            return os.stat(name, dir_fd=self._fd,
                           follow_symlinks=False)
        return os.lstat(os.path.join(self._parent_windows(), name))

    def rename(self, src, dst):
        """Atomically replace ``dst`` with ``src`` in this dir.

        POSIX rename replaces a final symlink itself, never its
        target. Windows os.rename cannot overwrite, so this
        uses os.replace and refuses a reparse-point or
        directory destination outright (fail closed)."""
        _validate_segment(src, windows=not self._posix)
        _validate_segment(dst, windows=not self._posix)
        if self._posix:
            os.rename(src, dst, src_dir_fd=self._fd,
                      dst_dir_fd=self._fd)
            return
        parent = self._parent_windows()
        src_path = os.path.join(parent, src)
        dst_path = os.path.join(parent, dst)
        if _is_reparse(os.lstat(src_path)):
            raise OSError(errno.ELOOP,
                          f"rename source is a symlink/junction: "
                          f"{src!r}")
        try:
            dst_info = os.lstat(dst_path)
        except FileNotFoundError:
            dst_info = None
        if dst_info is not None and (_is_reparse(dst_info)
                                     or _stat.S_ISDIR(
                                         dst_info.st_mode)):
            raise OSError(errno.ELOOP,
                          f"rename destination refused: {dst!r}")
        os.replace(src_path, dst_path)

    def unlink(self, name):
        _validate_segment(name, windows=not self._posix)
        if self._posix:
            os.unlink(name, dir_fd=self._fd)
            return
        path = os.path.join(self._parent_windows(), name)
        info = os.lstat(path)
        if _is_reparse(info) or _stat.S_ISDIR(info.st_mode):
            raise OSError(errno.ELOOP,
                          f"unlink target refused: {name!r}")
        os.unlink(path)

    def fsync(self):
        """Durability barrier for the directory entry.

        Real on POSIX; a no-op on Windows, which has no
        directory-fsync API (callers fsync the file itself)."""
        if self._posix:
            os.fsync(self._fd)

    def close(self):
        if self._fd is not None:
            os.close(self._fd)
            self._fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False
