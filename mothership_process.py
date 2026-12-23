"""One owner for capped subprocess output capture.

``subprocess.run(capture_output=True)`` buffers a child's
whole stdout+stderr in memory before any output cap the
caller applies afterwards: a command that prints without
bound (``yes``, a runaway test loop) grows the parent until
the timeout, and the cap only ever trimmed the corpse.
``run_capped`` spools each stream through a reader thread
that keeps only the last ``spool_cap`` bytes (the tail is
what terminal surfaces display) and counts the total, so
memory stays bounded no matter how much the child writes.
The child is never blocked on a full pipe: the readers drain
continuously and discard past the cap.
"""
import contextlib
import os
import signal
import subprocess
import threading
import time


@contextlib.contextmanager
def sigterm_graceful(on_sigterm):
    """Run ``on_sigterm`` on SIGTERM instead of dying by it.

    One owner for graceful shutdown (lane B P2, 21 Dec
    2026: the app server/daemon had no SIGTERM handler, so
    a service manager stop killed it mid-state with exit
    -15 and none of the finally-block cleanup ran).
    ``on_sigterm`` runs in the main thread from the signal
    handler: it must be quick and non-blocking (for an
    HTTP server, spawn a thread calling ``shutdown()``;
    calling it inline deadlocks against serve_forever),
    and it must not print() -- the main thread may be
    inside a print and BufferedWriter raises a reentrant
    call error; use os.write(1, ...) for the notice.
    The previous handlers are restored on exit. Yields
    True when at least one handler was installed, False
    when none can be (not the main thread, or no usable
    termination signal on platform).

    Windows note: another process cannot deliver SIGTERM
    to a Python handler there; Popen.send_signal(SIGTERM)
    is TerminateProcess. The graceful console path is
    CTRL_BREAK_EVENT, delivered as SIGBREAK to a process
    group, so install SIGBREAK too when the platform has
    it. ``on_sigterm`` receives the signal number.
    """
    if threading.current_thread() is not \
            threading.main_thread():
        yield False
        return
    signals = [getattr(signal, name) for name in
               ("SIGTERM", "SIGBREAK")
               if hasattr(signal, name)]
    if not signals:
        yield False
        return
    previous = {}

    def _handler(signum, frame):
        on_sigterm(signum)

    for sig in signals:
        try:
            previous[sig] = signal.getsignal(sig)
            signal.signal(sig, _handler)
        except (OSError, ValueError):
            previous.pop(sig, None)
    if not previous:
        yield False
        return
    try:
        yield True
    finally:
        for sig, handler in previous.items():
            try:
                signal.signal(sig, handler)
            except (OSError, ValueError):
                pass


class _TailSpool:
    """Keep the last ``cap`` bytes; count everything."""

    def __init__(self, cap):
        self.cap = max(0, int(cap))
        self.total = 0
        self._chunks = []
        self._kept = 0

    def feed(self, chunk):
        self.total += len(chunk)
        if self.cap == 0:
            return
        self._chunks.append(chunk)
        self._kept += len(chunk)
        while self._kept > self.cap and self._chunks:
            excess = self._kept - self.cap
            head = self._chunks[0]
            if len(head) <= excess:
                self._chunks.pop(0)
                self._kept -= len(head)
            else:
                self._chunks[0] = head[excess:]
                self._kept -= excess

    def bytes(self):
        return b"".join(self._chunks)


def _drain(stream, spool):
    try:
        while True:
            chunk = stream.read1(65536) \
                if hasattr(stream, "read1") \
                else stream.read(65536)
            if not chunk:
                break
            spool.feed(chunk)
    except (OSError, ValueError):
        pass
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _signal_group(proc, sig):
    if hasattr(os, "killpg"):
        try:
            os.killpg(proc.pid, sig)
            return True
        except (ProcessLookupError, PermissionError):
            return False
    try:
        proc.send_signal(sig)
        return True
    except OSError:
        return False


def _kill_group(proc):
    if not _signal_group(proc, signal.SIGKILL):
        try:
            proc.kill()
        except OSError:
            pass


def terminate_tree(proc, grace=2.0):
    """SIGTERM the process group, grace, then SIGKILL it.

    One owner for terminal cancel and dev-server stop.
    Windows has no killpg here, so this degrades to the
    leader only there; callers must label that residual
    instead of claiming a tree kill. A child that called
    setsid itself (same-uid policy-only) also escapes.
    Returns True once the leader is reaped.
    """
    if proc.poll() is not None:
        return True
    _signal_group(proc, signal.SIGTERM)
    try:
        proc.wait(timeout=max(0.0, grace))
        return True
    except subprocess.TimeoutExpired:
        pass
    _kill_group(proc)
    try:
        proc.wait(timeout=3.0)
        return True
    except subprocess.TimeoutExpired:
        return proc.poll() is not None


def run_capped(argv, cwd=None, env=None, timeout=None,
               spool_cap=256 * 1024, cancel_event=None):
    """Run ``argv`` (shell=False), spooling output tail-capped.

    Returns a dict: exit_code (None on timeout/spawn error),
    output (stdout tail + stderr tail, UTF-8 replace, the
    same concatenation shape capture_output callers used),
    timed_out, total_bytes (everything the child wrote,
    before spool trimming), spool_truncated, spawn_error.
    On timeout the whole process group is killed (audit
    v0.10.23 #22: leader-only kill orphaned grandchildren)
    and the partial spool is returned.
    """
    result = {"exit_code": None, "output": "",
              "timed_out": False, "cancelled": False,
              "total_bytes": 0,
              "spool_truncated": False, "spawn_error": None}
    if cancel_event is not None and cancel_event.is_set():
        result["cancelled"] = True
        return result
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=env, shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            start_new_session=True)
    except OSError as exc:
        result["spawn_error"] = str(exc)
        return result
    out_spool = _TailSpool(spool_cap)
    err_spool = _TailSpool(spool_cap)
    readers = [
        threading.Thread(target=_drain,
                         args=(proc.stdout, out_spool),
                         daemon=True),
        threading.Thread(target=_drain,
                         args=(proc.stderr, err_spool),
                         daemon=True),
    ]
    for reader in readers:
        reader.start()
    deadline = None if timeout is None \
        else time.monotonic() + timeout
    # Poll so a cancel event set by another thread (the
    # terminal cancel endpoint only sets the event) is
    # acted on here, by the owning thread, which alone
    # signals the process group. That keeps PID-reuse and
    # double-wait races out of the cancel path.
    while True:
        wait_for = 0.05
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                result["timed_out"] = True
                _kill_group(proc)
                proc.wait()
                result["exit_code"] = None
                break
            wait_for = min(wait_for, remaining)
        try:
            result["exit_code"] = proc.wait(timeout=wait_for)
            break
        except subprocess.TimeoutExpired:
            pass
        if cancel_event is not None \
                and cancel_event.is_set():
            result["cancelled"] = True
            terminate_tree(proc)
            result["exit_code"] = None
            break
    # Readers end at EOF once the child (and any pipe-holding
    # grandchild) closes; bound the join by the same deadline
    # plus a grace so a leaked grandchild cannot pin us.
    grace_end = time.monotonic() + 2.0
    for reader in readers:
        reader.join(timeout=max(
            0.0, grace_end - time.monotonic()))
    if any(reader.is_alive() for reader in readers):
        # Pipe-holding grandchild outlived the leader.
        _kill_group(proc)
        for reader in readers:
            reader.join(timeout=1.0)
    result["total_bytes"] = out_spool.total + err_spool.total
    result["spool_truncated"] = (
        out_spool.total > spool_cap
        or err_spool.total > spool_cap)
    result["output"] = (
        out_spool.bytes().decode("utf-8", "replace")
        + err_spool.bytes().decode("utf-8", "replace"))
    return result
