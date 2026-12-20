"""Debugger stage: minimal DAP plus a measured snapshot.

Two real surfaces, both confined to the workspace root and
approval-gated because they run workspace code:

- ``dap.py``: a minimal Debug Adapter Protocol server
  (launch, breakpoints, stepping, stack, variables) over
  stdio or the loopback app bridge.
- ``BreakpointSnapshot`` here: a one-shot run to completion
  capturing locals at chosen lines (in the target file or in
  other workspace files it imports), repr-capped and
  secret-redacted, returned with the output.

The editor panel carries stepping controls over the same
DAP bridge, beside the snapshot. What does not exist, and
is not claimed: attach, evaluate / watch expressions,
conditional breakpoints, exception breakpoints, step-back.
``status()`` says exactly that.
"""
import json
import os
import secrets
import signal
import subprocess
import sys
import threading
import time

from .confined_fs import WorkspaceError
from .terminal import redact

TIMEOUT_SECONDS = 10
OUTPUT_CAP = 16 * 1024
MAX_BREAKPOINTS = 20
MAX_HITS = 50

# Config arrives on stdin (first line, JSON); hits leave on
# an inherited pipe fd as JSON lines, one per hit plus a final exit record.
# Program output therefore cannot spoof or corrupt the hits
# the way an in-band stdout marker could, and hits captured
# before a timeout kill are preserved.
_RUNNER = r'''
import json, os, runpy, sys
config = json.loads(sys.stdin.buffer.readline(1048578).decode('utf-8'))
target = config["target"]
root = config["root"]
wanted = {path: set(lines)
          for path, lines in config["breakpoints"].items()}
try:
    hits_fd = os.fdopen(config["hits_fd"], "w")
except (OSError, KeyError, TypeError):
    hits_fd = None  # non-POSIX fallback: nonce lines on stderr
nonce = config.get("nonce", "")
hit_count = [0]
SECRET = ("key", "secret", "token", "password", "passwd",
          "credential")
DUNDERS = {"__name__", "__file__", "__doc__", "__package__",
           "__loader__", "__spec__", "__builtins__",
           "__cached__"}
def emit(payload):
    if hits_fd is not None:
        hits_fd.write(json.dumps(payload) + "\n")
        hits_fd.flush()
    else:
        sys.stderr.write(nonce + json.dumps(payload) + "\n")
        sys.stderr.flush()
def tracer(frame, event, arg):
    if event == "line":
        lines = wanted.get(frame.f_code.co_filename)
        if lines and frame.f_lineno in lines:
            if hit_count[0] >= 50:
                emit({"truncated": True})
                wanted.clear()
                return tracer
            hit_count[0] += 1
            locals_view = {}
            items = [(k, v) for k, v in
                     frame.f_locals.items()
                     if k not in DUNDERS]
            for name, value in items[:40]:
                if any(s in name.lower() for s in SECRET):
                    locals_view[name] = "[redacted]"
                else:
                    try:
                        locals_view[name] = repr(value)[:200]
                    except Exception:
                        locals_view[name] = "<unrepr-able>"
            rel = os.path.relpath(
                frame.f_code.co_filename, root)
            emit({"hit": {
                "path": rel.replace(os.sep, "/"),
                "line": frame.f_lineno,
                "function": frame.f_code.co_name,
                "locals": locals_view,
                "locals_truncated": len(items) > 40}})
    return tracer
sys.argv = [target]
for path in (os.path.dirname(target), root):
    if path not in sys.path:
        sys.path.insert(0, path)
sys.settrace(tracer)
exit_code = 0
try:
    runpy.run_path(target, run_name="__main__")
except SystemExit as exc:
    if exc.code is None:
        exit_code = 0
    elif isinstance(exc.code, int):
        exit_code = int(exc.code)
    else:
        print(exc.code)
        exit_code = 1
except BaseException:
    import traceback; traceback.print_exc(); exit_code = 1
finally:
    sys.settrace(None)
emit({"exit_code": exit_code})
if hits_fd is not None:
    hits_fd.close()
'''


def status():
    return {
        "interactive_debugger": True,
        "dap_server": True,
        "stepping": True,
        "available": "dap+breakpoint-snapshot",
        "detail": (
            "Minimal Python DAP adapter (launch only): "
            "breakpoints, continue/next/stepIn/stepOut/pause, "
            "stack trace, locals/globals variables, "
            "approval-gated and confined to the workspace. "
            "No attach, evaluate/watch, conditional or "
            "exception breakpoints. Stepping controls live in "
            "the editor panel over the DAP bridge, beside "
            "one-shot breakpoint snapshots."),
        "next_stage": (
            "Attach, evaluate/watch, and conditional breakpoints "
            "remain out of scope."),
    }


def _normalize_breakpoints(workspace, target_rel, breakpoints):
    """Accept [line, ...] (target file), {path: [line, ...]},
    or [{"path": ..., "line": ...}, ...]. Returns
    {rel: [sorted lines]} with every file confined + .py."""
    raw = {}
    if isinstance(breakpoints, dict):
        raw = breakpoints
    elif isinstance(breakpoints, list) and breakpoints and \
            all(isinstance(b, dict) for b in breakpoints):
        for entry in breakpoints:
            raw.setdefault(entry.get("path"), []).append(
                entry.get("line"))
    elif isinstance(breakpoints, list):
        raw = {target_rel: breakpoints}
    else:
        raise WorkspaceError(
            f"breakpoints must be 1..{MAX_BREAKPOINTS} "
            "line numbers")
    normalized = {}
    total = 0
    for rel, lines in raw.items():
        if not isinstance(rel, str) or \
                not isinstance(lines, list) or not lines:
            raise WorkspaceError(
                "breakpoint paths need a non-empty line list")
        opened = workspace.read_file(rel)
        if not opened["path"].endswith(".py"):
            raise WorkspaceError(
                "breakpoint snapshot supports Python files "
                "only; other languages have no debugger here "
                "yet")
        if not all(isinstance(b, int)
                   and not isinstance(b, bool)
                   and 1 <= b <= 100000 for b in lines):
            raise WorkspaceError(
                f"breakpoints must be 1..{MAX_BREAKPOINTS} "
                "line numbers")
        total += len(set(lines))
        normalized[opened["path"]] = sorted(set(lines))
    if not normalized or total > MAX_BREAKPOINTS:
        raise WorkspaceError(
            f"breakpoints must be 1..{MAX_BREAKPOINTS} "
            "line numbers")
    return normalized


class BreakpointSnapshot:
    def __init__(self, workspace, approvals):
        self.workspace = workspace
        self.approvals = approvals

    def run(self, relpath, breakpoints, approval_id=None):
        opened = self.workspace.read_file(relpath)
        if not opened["path"].endswith(".py"):
            raise WorkspaceError(
                "breakpoint snapshot supports Python files "
                "only; other languages have no debugger here "
                "yet")
        by_path = _normalize_breakpoints(
            self.workspace, opened["path"], breakpoints)
        if set(by_path) == {opened["path"]}:
            spec = ",".join(
                str(b) for b in by_path[opened["path"]])
        else:
            spec = ";".join(
                f"{path}:{','.join(str(b) for b in lines)}"
                for path, lines in sorted(by_path.items()))
        argv = ["debug-snapshot", opened["path"], spec]
        if not approval_id:
            from .sandbox import isolation_status
            pending = self.approvals.request(
                argv, ".",
                "runs workspace code to capture breakpoint "
                "locals")
            return {"status": "approval_required", "argv": argv,
                    "approval": pending, "debugger": status(),
                    "isolation": isolation_status()["effective"],
                    "note": "Approving runs this file once to "
                            "completion, fenced as labelled "
                            "in isolation. Not interactive "
                            "debugging."}
        self.approvals.consume(approval_id, argv, ".")
        root = self.workspace.root
        config = {
            "target": str(root / opened["path"]),
            "root": str(root),
            "breakpoints": {
                str(root / path): lines
                for path, lines in by_path.items()},
        }
        env = {k: os.environ[k]
               for k in ("PATH", "LANG", "LC_ALL", "TERM",
                         "TMPDIR") if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        hits, exit_code, truncated = [], None, False
        hits_raw = []
        use_fd = os.name == "posix"
        nonce = "__MS_HITS_" + secrets.token_hex(16) + "__"
        config["nonce"] = nonce
        reader = None
        write_fd = None
        if use_fd:
            read_fd, write_fd = os.pipe()

            def drain_hits():
                with os.fdopen(read_fd, "rb") as handle:
                    for raw_line in handle:
                        hits_raw.append(raw_line)

            reader = threading.Thread(target=drain_hits,
                                      daemon=True)
            reader.start()
            config["hits_fd"] = write_fd
        from .sandbox import cleanup, wrap_code_argv
        exec_argv, isolation, scratch = wrap_code_argv(
            [sys.executable, "-c", _RUNNER], root, env)
        started = time.monotonic()
        proc = subprocess.Popen(
            exec_argv,
            cwd=str(root), env=env, shell=False,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True,
            pass_fds=(write_fd,) if use_fd else (),
            start_new_session=True, encoding="utf-8", errors="replace")
        if use_fd:
            os.close(write_fd)
        timed_out = False
        try:
            stdout, stderr = proc.communicate(
                input=json.dumps(config) + "\n",
                timeout=TIMEOUT_SECONDS)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            stdout, stderr = proc.communicate()
        if reader is not None:
            reader.join(timeout=2)
        else:
            kept = []
            for line in (stderr or "").splitlines(True):
                if line.startswith(nonce):
                    hits_raw.append(
                        line[len(nonce):].encode())
                else:
                    kept.append(line)
            stderr = "".join(kept)
        for raw_line in hits_raw:
            try:
                payload = json.loads(raw_line)
            except ValueError:
                continue
            if "hit" in payload and len(hits) < MAX_HITS:
                hit = payload["hit"]
                hit["locals"] = {
                    name: redact(value)
                    for name, value in
                    hit.get("locals", {}).items()}
                hits.append(hit)
            elif payload.get("truncated"):
                truncated = True
            elif "exit_code" in payload:
                exit_code = payload["exit_code"]
        cleanup(scratch)
        output = (stdout or "") + (stderr or "")
        return {
            "status": "ran", "path": opened["path"],
            "isolation": isolation,
            "breakpoints": by_path[opened["path"]]
            if set(by_path) == {opened["path"]}
            else by_path,
            "hits": hits, "hits_truncated": truncated,
            "exit_code": exit_code,
            "timed_out": timed_out,
            "seconds": round(time.monotonic() - started, 3),
            "output": redact(output[-OUTPUT_CAP:]),
            "debugger": status()}


def _kill_tree(proc):
    try:
        if hasattr(os, "killpg"):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        else:
            proc.kill()
    except (OSError, ProcessLookupError):
        try:
            proc.kill()
        except OSError:
            pass
