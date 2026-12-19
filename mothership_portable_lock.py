"""Portable exclusive file lock (Turn 5.2 P0 Windows).

POSIX uses fcntl.flock; Windows uses msvcrt.locking on the first
byte. Neither present is an unsupported platform and fails
closed instead of silently running unlocked. O_NOFOLLOW and
os.fchmod do not exist on Windows; the constants/helpers here
degrade to no-ops there while keeping POSIX behaviour exact.
Clean-install on a real Windows machine is still unproven;
this module removes the import-time crash and gives the lock
paths a real Windows implementation.
"""
import os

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
        os.lseek(fd, 0, os.SEEK_SET)
        _msvcrt.locking(fd, _msvcrt.LK_LOCK, 1)
        return
    raise RuntimeError(
        "no file-lock implementation on this platform "
        "(need fcntl or msvcrt); refusing to run unlocked")


def fchmod_if_available(fd, mode):
    if hasattr(os, "fchmod"):
        os.fchmod(fd, mode)
