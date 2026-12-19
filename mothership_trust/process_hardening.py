"""Same-uid process hardening for the harness process (Linux).

A same-uid local process can normally read
``/proc/<harness-pid>/environ`` and ``/proc/<harness-pid>/mem``
and ptrace-attach to the harness, which exposes any authority
key or provider token held in the environment or memory.
``PR_SET_DUMPABLE=0`` makes the kernel treat the process as
non-dumpable: /proc/<pid> becomes owned by root, so same-uid
reads of environ/mem/maps and ptrace attach are denied (root
itself is unaffected, as always). Core dumps are disabled at
the same time so a crash cannot spill keys to disk.

This does not stop a same-uid process from reading mode-0600
key *files* the harness uid owns -- that residual needs the
namespace isolation in mothership_executor.isolation for
executed code, and a separate uid for the harness itself.
It closes the in-memory/environment copy, which is the copy
that exists even when keys are never written to disk.
"""
import os

_PR_SET_DUMPABLE = 4
_PR_GET_DUMPABLE = 3


def _prctl(option, arg=0):
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    result = libc.prctl(option, arg, 0, 0, 0)
    if result < 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno))
    return result


def dumpable():
    """Current PR_GET_DUMPABLE value, or None off Linux."""
    try:
        return _prctl(_PR_GET_DUMPABLE)
    except (OSError, ImportError, AttributeError):
        return None


def harden_process():
    """Make this process non-dumpable; return what was applied.

    Never raises: hardening is best-effort at startup and the
    caller records the result honestly. Set
    ``NEUGI_NO_PROCESS_HARDENING=1`` to skip (debugging).
    """
    applied = {"dumpable": None, "core_dumps": None,
               "skipped": False}
    if os.environ.get("NEUGI_NO_PROCESS_HARDENING") == "1":
        applied["skipped"] = True
        return applied
    try:
        _prctl(_PR_SET_DUMPABLE, 0)
        applied["dumpable"] = dumpable()
    except (OSError, ImportError, AttributeError):
        applied["dumpable"] = None
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        applied["core_dumps"] = resource.getrlimit(
            resource.RLIMIT_CORE)[0]
    except (ImportError, ValueError, OSError):
        applied["core_dumps"] = None
    return applied
