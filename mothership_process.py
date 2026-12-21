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


def run_capped(argv, cwd=None, env=None, timeout=None,
               spool_cap=256 * 1024):
    """Run ``argv`` (shell=False), spooling output tail-capped.

    Returns a dict: exit_code (None on timeout/spawn error),
    output (stdout tail + stderr tail, UTF-8 replace, the
    same concatenation shape capture_output callers used),
    timed_out, total_bytes (everything the child wrote,
    before spool trimming), spool_truncated, spawn_error.
    On timeout the leader is killed (parity with
    subprocess.run) and the partial spool is returned.
    """
    result = {"exit_code": None, "output": "",
              "timed_out": False, "total_bytes": 0,
              "spool_truncated": False, "spawn_error": None}
    try:
        proc = subprocess.Popen(
            argv, cwd=cwd, env=env, shell=False,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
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
    try:
        result["exit_code"] = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        result["timed_out"] = True
        proc.kill()
        result["exit_code"] = proc.wait()
        result["exit_code"] = None
    # Readers end at EOF once the child (and any pipe-holding
    # grandchild) closes; bound the join by the same deadline
    # plus a grace so a leaked grandchild cannot pin us.
    grace_end = time.monotonic() + 2.0
    for reader in readers:
        reader.join(timeout=max(
            0.0, grace_end - time.monotonic()))
    result["total_bytes"] = out_spool.total + err_spool.total
    result["spool_truncated"] = (
        out_spool.total > spool_cap
        or err_spool.total > spool_cap)
    result["output"] = (
        out_spool.bytes().decode("utf-8", "replace")
        + err_spool.bytes().decode("utf-8", "replace"))
    return result
