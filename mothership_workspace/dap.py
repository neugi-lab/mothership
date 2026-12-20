"""Minimal, real Debug Adapter Protocol (DAP) server.

Scope, honestly: Python only, stdlib only, launch only (no
attach). Implemented requests: ``initialize``, ``launch``,
``setBreakpoints``, ``setExceptionBreakpoints`` (empty filter
list only), ``configurationDone``, ``threads``,
``stackTrace``, ``scopes``, ``variables``, ``continue``,
``next``, ``stepIn``, ``stepOut``, ``pause``, ``disconnect``.
Events: ``initialized``, ``stopped``, ``output``, ``exited``,
``terminated``. Not implemented and not claimed: evaluate /
watch expressions (arbitrary evaluation is refused on
purpose), conditional or function breakpoints, exception
breakpoints, step-back, restart, attach, multiple threads
(the target's main thread is the one thread reported;
breakpoints in other target threads still stop the process
through the same tracer, labelled thread 1).

Approval gate: launching runs workspace code with the user's
privileges, so it needs consent bound to the exact program
(and arguments). Embedded in the app, the adapter consumes a
single-use approval from the same ``ApprovalStore`` as the
terminal/snapshot; a launch without one returns an
``approval_required`` failure carrying the pending approval
for the UI popup. Standalone over stdio
(``python3 -m mothership_workspace.dap --workspace <dir>
--allow-launch``) the human who starts the adapter must pass
``--allow-launch`` explicitly; without it every launch is
refused. Either way the program must be a ``.py`` file inside
the confined workspace root: absolute paths, ``..`` escapes,
symlink escapes, and secret-shaped names are refused, and
stepping only stops in files under that root.

The target runs in a child process (this module with
``--runner``) under ``sys.settrace``; its stdout/stderr are
captured and forwarded as DAP ``output`` events, never mixed
into the protocol stream. Approval is consent, not a sandbox.
"""
import io
import json
import os
import pathlib
import queue
import signal
import subprocess
import sys
import threading
import traceback

from .confined_fs import WorkspaceError
from .lsp import read_message, write_message
from .terminal import redact

MAX_BREAKPOINTS_PER_FILE = 100
MAX_PROGRAM_ARGS = 20
_SECRET_NAME_PARTS = ("key", "secret", "token", "password",
                      "passwd", "credential")
_MODULE_DUNDERS = {"__name__", "__file__", "__doc__",
                   "__package__", "__loader__", "__spec__",
                   "__builtins__", "__cached__"}
_PACKAGE_PARENT = str(
    pathlib.Path(__file__).resolve().parent.parent)


def _is_secret_name(name):
    lowered = name.lower()
    return any(part in lowered for part in _SECRET_NAME_PARTS)


def _repr_capped(value):
    try:
        text = repr(value)
    except Exception:
        return "<unrepr-able>"
    return redact(text[:200])


def executable_lines(text, filename="<workspace>"):
    """Line numbers that can actually stop, from code objects."""
    try:
        code = compile(text, filename, "exec")
    except (SyntaxError, ValueError):
        return set()
    lines = set()
    stack = [code]
    while stack:
        current = stack.pop()
        for _start, _end, line in current.co_lines():
            if line is not None:
                lines.add(line)
        for const in current.co_consts:
            if hasattr(const, "co_lines"):
                stack.append(const)
    return lines


class DebugAdapter:
    """Transport-independent DAP handler. ``handle`` returns
    the messages to send now; asynchronous events (stopped,
    output, terminated) are drained with ``poll_events``."""

    def __init__(self, workspace, approvals=None,
                 allow_launch=False):
        self.workspace = workspace
        self.approvals = approvals
        self.allow_launch = allow_launch
        self._seq = 0
        self._lock = threading.Lock()
        self._events = queue.Queue()
        self._child = None
        self._child_lock = threading.Lock()
        self._breakpoints = {}   # rel -> [lines]
        self._program_rel = None
        self._configured = False
        self._launched = False
        self._terminated = False
        self._stack = []         # snapshot from last stop
        self._stopped = False
        self._sandbox_scratch = None
        self.isolation = None

    # -- message helpers --------------------------------------
    def _next_seq(self):
        with self._lock:
            self._seq += 1
            return self._seq

    def _response(self, request, success=True, message=None,
                  body=None):
        out = {"seq": self._next_seq(), "type": "response",
               "request_seq": request.get("seq", 0),
               "command": request.get("command", ""),
               "success": success}
        if message:
            out["message"] = message
        if body is not None:
            out["body"] = body
        return out

    def _event(self, name, body=None):
        out = {"seq": self._next_seq(), "type": "event",
               "event": name}
        if body is not None:
            out["body"] = body
        return out

    def poll_events(self, timeout=0):
        events = []
        try:
            events.append(self._events.get(timeout=timeout))
        except queue.Empty:
            return events
        while True:
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                return events

    # -- dispatch ---------------------------------------------
    def handle(self, message):
        if not isinstance(message, dict) or \
                message.get("type") != "request":
            return []
        command = message.get("command")
        args = message.get("arguments") or {}
        if not isinstance(args, dict):
            args = {}
        handler = {
            "initialize": self._initialize,
            "launch": self._launch,
            "setBreakpoints": self._set_breakpoints,
            "setExceptionBreakpoints":
                self._set_exception_breakpoints,
            "configurationDone": self._configuration_done,
            "threads": self._threads,
            "stackTrace": self._stack_trace,
            "scopes": self._scopes,
            "variables": self._variables,
            "continue": lambda m, a: self._resume(m, "continue"),
            "next": lambda m, a: self._resume(m, "next"),
            "stepIn": lambda m, a: self._resume(m, "stepIn"),
            "stepOut": lambda m, a: self._resume(m, "stepOut"),
            "pause": self._pause,
            "disconnect": self._disconnect,
            "evaluate": self._evaluate,
        }.get(command)
        if handler is None:
            return [self._response(
                message, success=False,
                message=f"request not implemented by "
                        f"neugi-mothership-dap: {command}")]
        try:
            out = handler(message, args)
        except WorkspaceError as exc:
            out = [self._response(message, success=False,
                                  message=str(exc))]
        except Exception as exc:
            out = [self._response(
                message, success=False,
                message=f"internal error: "
                        f"{type(exc).__name__}: {exc}"[:300])]
        return self.poll_events() + out

    def _initialize(self, message, args):
        return [self._response(message, body={
            "supportsConfigurationDoneRequest": True,
            "supportsStepBack": False,
            "supportsEvaluateForHovers": False,
            "supportsRestartRequest": False,
            "supportsTerminateRequest": True,
            "supportTerminateDebuggee": True,
            "supportsFunctionBreakpoints": False,
            "supportsConditionalBreakpoints": False,
            "supportsHitConditionalBreakpoints": False,
            "supportsLogPoints": False,
            "supportsExceptionInfoRequest": False,
            "exceptionBreakpointFilters": [],
            "neugiHonestScope": (
                "Python launch-only DAP: breakpoints, "
                "stepping, stack, locals/globals variables. "
                "No attach, evaluate/watch, conditional or "
                "exception breakpoints."),
        })]

    # -- launch (approval-gated, confined) --------------------
    def _launch(self, message, args):
        if self._launched and not self._terminated:
            return [self._response(
                message, success=False,
                message="a debug session is already running; "
                        "disconnect first")]
        program = args.get("program")
        if not isinstance(program, str) or not program:
            raise WorkspaceError(
                "launch requires a workspace-relative "
                "'program' path")
        if pathlib.PurePosixPath(program).is_absolute() or \
                os.path.isabs(program):
            raise WorkspaceError(
                "program must be relative to the confined "
                "workspace root", status=403)
        opened = self.workspace.read_file(program)
        rel = opened["path"]
        if not rel.endswith(".py"):
            raise WorkspaceError(
                "DAP launch supports Python files only")
        prog_args = args.get("args") or []
        if not isinstance(prog_args, list) or \
                len(prog_args) > MAX_PROGRAM_ARGS or \
                not all(isinstance(a, str) and len(a) <= 500
                        and "\x00" not in a for a in prog_args):
            raise WorkspaceError(
                f"args must be at most {MAX_PROGRAM_ARGS} "
                "short strings")
        if args.get("env"):
            raise WorkspaceError(
                "env injection is refused; the target runs "
                "with a scrubbed environment")
        cwd = args.get("cwd")
        if cwd not in (None, "", "."):
            raise WorkspaceError(
                "cwd must be the workspace root")
        argv = ["dap-launch", rel] + list(prog_args)
        if self.approvals is not None:
            approval_id = args.get("approvalId")
            if not approval_id:
                from .sandbox import isolation_status
                pending = self.approvals.request(
                    argv, ".",
                    "runs workspace code under the debugger")
                return [self._response(
                    message, success=False,
                    message="approval_required",
                    body={"approval": pending, "argv": argv,
                          "isolation": isolation_status()
                          ["effective"],
                          "note": "Approving launches this "
                                  "file under the debugger, "
                                  "fenced as labelled in "
                                  "isolation."})]
            self.approvals.consume(approval_id, argv, ".")
        elif not self.allow_launch:
            return [self._response(
                message, success=False,
                message="launch refused: this adapter was "
                        "started without --allow-launch and "
                        "has no approval store")]
        stop_on_entry = bool(args.get("stopOnEntry"))
        self._spawn(rel, prog_args, stop_on_entry)
        self._launched = True
        self._terminated = False
        self._configured = False
        self._program_rel = rel
        return [self._response(message),
                self._event("initialized")]

    def _spawn(self, rel, prog_args, stop_on_entry):
        env = {k: os.environ[k]
               for k in ("PATH", "LANG", "LC_ALL", "TERM",
                         "TMPDIR") if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        env["PYTHONPATH"] = _PACKAGE_PARENT
        from .sandbox import wrap_code_argv
        # The runner module lives in the MotherShip tree, so
        # that tree is bound read-only inside bwrap (code
        # only; the workspace bind stays read-write on top).
        exec_argv, self.isolation, self._sandbox_scratch = \
            wrap_code_argv(
                [sys.executable, "-c",
                 "from mothership_workspace.dap import "
                 "_runner_main; "
                 "raise SystemExit(_runner_main())"],
                self.workspace.root, env,
                extra_ro_binds=(_PACKAGE_PARENT,))
        child = subprocess.Popen(
            exec_argv,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, bufsize=1,
            cwd=str(self.workspace.root), env=env,
            shell=False, start_new_session=True,
                encoding="utf-8", errors="replace")
        self._child = child
        threading.Thread(target=self._child_reader,
                         args=(child,), daemon=True).start()
        threading.Thread(target=self._child_stderr,
                         args=(child,), daemon=True).start()
        self._send_child({
            "cmd": "launch",
            "root": str(self.workspace.root),
            "program": str(self.workspace.root / rel),
            "args": list(prog_args),
            "stopOnEntry": stop_on_entry,
            "breakpoints": {
                str(self.workspace.root / bp_rel): lines
                for bp_rel, lines in
                self._breakpoints.items()},
        })

    def _send_child(self, payload):
        child = self._child
        if child is None or child.poll() is not None:
            return False
        with self._child_lock:
            try:
                child.stdin.write(json.dumps(payload) + "\n")
                child.stdin.flush()
                return True
            except (OSError, ValueError):
                return False

    def _child_reader(self, child):
        try:
            for line in child.stdout:
                line = line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                except ValueError:
                    continue
                self._on_child_event(payload)
        except (OSError, ValueError):
            pass
        if self._child is child and not self._terminated:
            self._terminated = True
            self._stopped = False
            self._events.put(self._event("terminated"))

    def _child_stderr(self, child):
        try:
            for line in child.stderr:
                if line.strip():
                    self._events.put(self._event("output", {
                        "category": "stderr",
                        "output": redact(line[:2000])}))
        except (OSError, ValueError):
            pass

    def _on_child_event(self, payload):
        name = payload.get("event")
        if name == "stopped":
            self._stack = payload.get("_stack") or []
            self._stopped = True
            self._events.put(self._event("stopped", {
                "reason": payload.get("reason", "breakpoint"),
                "threadId": 1,
                "allThreadsStopped": True,
                "preserveFocusHint": False}))
        elif name == "output":
            self._events.put(self._event("output", {
                "category": payload.get("category", "stdout"),
                "output": redact(
                    str(payload.get("output", ""))[:8192])}))
        elif name == "exited":
            self._events.put(self._event("exited", {
                "exitCode": payload.get("exitCode", 0)}))
        elif name == "terminated":
            if not self._terminated:
                self._terminated = True
                self._stopped = False
                self._events.put(self._event("terminated"))

    # -- breakpoints ------------------------------------------
    def _set_breakpoints(self, message, args):
        source = args.get("source") or {}
        path = source.get("path") if isinstance(source, dict) \
            else None
        if not isinstance(path, str) or not path:
            raise WorkspaceError(
                "setBreakpoints requires source.path "
                "(workspace-relative)")
        if os.path.isabs(path):
            # Real DAP clients send absolute paths; accept
            # only ones that resolve inside the root.
            try:
                rel = pathlib.Path(path).resolve().relative_to(
                    self.workspace.root).as_posix()
            except ValueError:
                raise WorkspaceError(
                    "breakpoint source is outside the "
                    "confined workspace root", status=403)
        else:
            rel = path
        opened = self.workspace.read_file(rel)
        rel = opened["path"]
        if not rel.endswith(".py"):
            raise WorkspaceError(
                "breakpoints support Python files only")
        requested = args.get("breakpoints") or []
        if not isinstance(requested, list) or \
                len(requested) > MAX_BREAKPOINTS_PER_FILE:
            raise WorkspaceError(
                f"at most {MAX_BREAKPOINTS_PER_FILE} "
                "breakpoints per file")
        executable = executable_lines(opened["text"], rel)
        lines, results = [], []
        for bp in requested:
            line = bp.get("line") if isinstance(bp, dict) \
                else None
            if isinstance(line, bool) or \
                    not isinstance(line, int) or line < 1:
                results.append({
                    "verified": False,
                    "message": "breakpoint line must be a "
                               "positive integer"})
                continue
            if bp.get("condition") or bp.get("hitCondition") \
                    or bp.get("logMessage"):
                results.append({
                    "verified": False, "line": line,
                    "message": "conditional/log breakpoints "
                               "are not supported"})
                continue
            verified = line in executable
            results.append({
                "verified": verified, "line": line,
                **({} if verified else {
                    "message": "no executable code on this "
                               "line"})})
            if verified:
                lines.append(line)
        self._breakpoints[rel] = sorted(set(lines))
        if self._launched and not self._terminated:
            self._send_child({
                "cmd": "setBreakpoints",
                "path": str(self.workspace.root / rel),
                "lines": self._breakpoints[rel]})
        return [self._response(message,
                               body={"breakpoints": results})]

    def _set_exception_breakpoints(self, message, args):
        filters = args.get("filters") or []
        if filters:
            return [self._response(
                message, success=False,
                message="exception breakpoints are not "
                        "supported by this adapter")]
        return [self._response(message,
                               body={"breakpoints": []})]

    def _configuration_done(self, message, args):
        if not self._launched:
            return [self._response(
                message, success=False,
                message="configurationDone before launch")]
        self._configured = True
        self._send_child({"cmd": "configurationDone"})
        return [self._response(message)]

    # -- inspection -------------------------------------------
    def _threads(self, message, args):
        return [self._response(message, body={"threads": [
            {"id": 1, "name": "main"}]})]

    def _stack_trace(self, message, args):
        frames = []
        for index, frame in enumerate(self._stack):
            frames.append({
                "id": index + 1,
                "name": frame.get("name", "?"),
                "source": {
                    "name": frame.get("rel", ""),
                    "path": frame.get("path", "")},
                "line": frame.get("line", 0),
                "column": 1})
        total = len(frames)
        start = args.get("startFrame") or 0
        levels = args.get("levels") or 0
        if isinstance(start, int) and start > 0:
            frames = frames[start:]
        if isinstance(levels, int) and levels > 0:
            frames = frames[:levels]
        return [self._response(message, body={
            "stackFrames": frames, "totalFrames": total})]

    def _frame(self, frame_id):
        if isinstance(frame_id, int) and \
                1 <= frame_id <= len(self._stack):
            return self._stack[frame_id - 1]
        return None

    def _scopes(self, message, args):
        frame = self._frame(args.get("frameId"))
        if frame is None:
            return [self._response(
                message, success=False,
                message="unknown frameId (not stopped, or "
                        "stale snapshot)")]
        base = args["frameId"] * 10
        return [self._response(message, body={"scopes": [
            {"name": "Locals", "variablesReference": base + 1,
             "expensive": False},
            {"name": "Globals", "variablesReference": base + 2,
             "expensive": False}]})]

    def _variables(self, message, args):
        ref = args.get("variablesReference")
        if not isinstance(ref, int) or ref < 10:
            return [self._response(
                message, success=False,
                message="unknown variablesReference")]
        frame = self._frame(ref // 10)
        if frame is None:
            return [self._response(
                message, success=False,
                message="stale variablesReference")]
        scope = "locals" if ref % 10 == 1 else "globals"
        variables = [{
            "name": name, "value": value,
            "type": frame.get(scope + "_types", {}).get(
                name, ""),
            "variablesReference": 0}
            for name, value in
            frame.get(scope, {}).items()]
        return [self._response(
            message, body={"variables": variables})]

    # -- execution control ------------------------------------
    def _resume(self, message, mode):
        if not self._launched or self._terminated:
            return [self._response(
                message, success=False,
                message="no running debug session")]
        if not self._configured:
            return [self._response(
                message, success=False,
                message="send configurationDone first")]
        self._stopped = False
        self._send_child({"cmd": mode})
        body = {"allThreadsContinued": True} \
            if mode == "continue" else {}
        return [self._response(message, body=body)]

    def _pause(self, message, args):
        if not self._launched or self._terminated:
            return [self._response(
                message, success=False,
                message="no running debug session")]
        self._send_child({"cmd": "pause"})
        return [self._response(message)]

    def _evaluate(self, message, args):
        return [self._response(
            message, success=False,
            message="evaluate is not supported: this adapter "
                    "never evaluates arbitrary expressions")]

    def _disconnect(self, message, args):
        self.shutdown()
        return [self._response(message)]

    def shutdown(self):
        child = self._child
        self._child = None
        if child is None:
            from .sandbox import cleanup
            cleanup(self._sandbox_scratch)
            self._sandbox_scratch = None
            return
        self._terminated = True
        try:
            if child.poll() is None:
                try:
                    child.stdin.write(json.dumps(
                        {"cmd": "disconnect"}) + "\n")
                    child.stdin.flush()
                except (OSError, ValueError):
                    pass
                try:
                    child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    _kill_tree(child)
        except (OSError, ValueError):
            pass
        for stream in (child.stdin, child.stdout,
                       child.stderr):
            try:
                if stream is not None:
                    stream.close()
            except (OSError, ValueError):
                pass
        from .sandbox import cleanup
        cleanup(self._sandbox_scratch)
        self._sandbox_scratch = None


def _kill_tree(child):
    try:
        if hasattr(os, "killpg"):
            os.killpg(os.getpgid(child.pid), signal.SIGKILL)
        else:
            child.kill()
    except (OSError, ProcessLookupError):
        try:
            child.kill()
        except OSError:
            pass
    try:
        child.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass


# -- child runner ---------------------------------------------------

class _Capture(io.TextIOBase):
    """Target stdout/stderr -> DAP output events via parent."""

    def __init__(self, send, category):
        self._send = send
        self._category = category
        self._buffer = ""

    def write(self, text):
        if not isinstance(text, str):
            text = str(text)
        self._buffer += text
        while "\n" in self._buffer:
            line, self._buffer = self._buffer.split("\n", 1)
            self._send({"event": "output",
                        "category": self._category,
                        "output": line + "\n"})
        if len(self._buffer) > 8192:
            self._send({"event": "output",
                        "category": self._category,
                        "output": self._buffer})
            self._buffer = ""
        return len(text)

    def flush(self):
        if self._buffer:
            self._send({"event": "output",
                        "category": self._category,
                        "output": self._buffer})
            self._buffer = ""

    def writable(self):
        return not self.closed


class _Runner:
    def __init__(self, launch):
        self.root = pathlib.Path(launch["root"]).resolve()
        self.program = pathlib.Path(
            launch["program"]).resolve()
        self.args = launch.get("args") or []
        self.stop_on_entry = bool(launch.get("stopOnEntry"))
        self.breakpoints = {
            str(pathlib.Path(p).resolve()): set(lines)
            for p, lines in
            (launch.get("breakpoints") or {}).items()}
        self._send_lock = threading.Lock()
        # Protocol streams are bytes/UTF-8 explicit: locale
        # encoding (cp1252 on Windows) must not corrupt paths
        # or locals on the wire.
        self._real_stdout = sys.stdout.buffer
        # Capture the protocol stdin now: run() later swaps
        # sys.stdin for the target, and the command loop
        # thread must never iterate that replacement.
        self._real_stdin = sys.stdin.buffer
        self._resume = threading.Event()
        self._configured = threading.Event()
        self.mode = "entry" if self.stop_on_entry else "continue"
        self.stop_depth = 0
        self.pause_requested = False
        self.abort = False
        self._rel_cache = {}
        self._entry_done = False

    def send(self, payload):
        with self._send_lock:
            self._real_stdout.write((json.dumps(
                payload, ensure_ascii=False) + "\n"
            ).encode("utf-8"))
            self._real_stdout.flush()

    def rel_of(self, filename):
        if filename in self._rel_cache:
            return self._rel_cache[filename]
        rel = None
        try:
            # Frozen/builtin frames carry names like
            # "<frozen importlib._bootstrap>"; resolving those
            # relative to cwd (the root) would fake them as
            # workspace files. Only real absolute .py paths
            # inside the root count.
            if not filename.endswith(".py") or \
                    not os.path.isabs(filename):
                raise ValueError("not a workspace file")
            resolved = pathlib.Path(filename).resolve()
            if resolved != pathlib.Path(__file__).resolve():
                rel = resolved.relative_to(
                    self.root).as_posix()
        except (ValueError, OSError):
            rel = None
        self._rel_cache[filename] = rel
        return rel

    def command_loop(self):
        while True:
            raw = self._real_stdin.readline(1024 * 1024 + 2)
            if not raw:
                return
            if len(raw) > 1024 * 1024 \
                    and not raw.endswith(b"\n"):
                while True:
                    chunk = self._real_stdin.readline(65536)
                    if not chunk or chunk.endswith(b"\n"):
                        break
                continue
            line = raw.strip()
            if not line:
                continue
            try:
                command = json.loads(line)
            except ValueError:
                continue
            cmd = command.get("cmd")
            if cmd == "configurationDone":
                self._configured.set()
            elif cmd == "setBreakpoints":
                path = str(pathlib.Path(
                    command.get("path", "")).resolve())
                self.breakpoints[path] = set(
                    command.get("lines") or [])
            elif cmd in ("continue", "next", "stepIn",
                         "stepOut"):
                self.mode = cmd
                self.pause_requested = False
                self._resume.set()
            elif cmd == "pause":
                self.pause_requested = True
            elif cmd == "disconnect":
                self.abort = True
                self._configured.set()
                self._resume.set()
                return

    def _depth(self, frame):
        depth, current = 0, frame
        while current is not None:
            if self.rel_of(current.f_code.co_filename):
                depth += 1
            current = current.f_back
        return depth

    def _snapshot(self, frame):
        frames, current = [], frame
        while current is not None and len(frames) < 50:
            rel = self.rel_of(current.f_code.co_filename)
            if rel:
                frames.append({
                    "name": current.f_code.co_name,
                    "rel": rel,
                    "path": str(self.root / rel),
                    "line": current.f_lineno,
                    "locals": _variables_view(
                        current.f_locals),
                    "locals_types": _types_view(
                        current.f_locals),
                    "globals": _variables_view(
                        current.f_globals, skip_dunders=True),
                    "globals_types": _types_view(
                        current.f_globals, skip_dunders=True),
                })
            current = current.f_back
        return frames

    def tracer(self, frame, event, arg):
        rel = self.rel_of(frame.f_code.co_filename)
        if event == "call":
            return self.tracer if rel else None
        if event != "line" or not rel:
            return self.tracer
        if self.abort:
            raise SystemExit(130)
        line = frame.f_lineno
        path = str(self.root / rel)
        reason = None
        if line in self.breakpoints.get(path, ()):
            reason = "breakpoint"
        elif self.pause_requested:
            reason = "pause"
        elif self.mode == "entry" and not self._entry_done:
            reason = "entry"
        elif self.mode == "stepIn":
            reason = "step"
        elif self.mode == "next" and \
                self._depth(frame) <= self.stop_depth:
            reason = "step"
        elif self.mode == "stepOut" and \
                self._depth(frame) < self.stop_depth:
            reason = "step"
        if reason is None:
            return self.tracer
        self._entry_done = True
        self.pause_requested = False
        self.stop_depth = self._depth(frame)
        self.mode = "continue"
        sys.stdout.flush()
        sys.stderr.flush()
        self._resume.clear()
        self.send({"event": "stopped", "reason": reason,
                   "_stack": self._snapshot(frame)})
        self._resume.wait()
        if self.abort:
            raise SystemExit(130)
        return self.tracer

    def run(self):
        threading.Thread(target=self.command_loop,
                         daemon=True).start()
        self._configured.wait()
        if self.abort:
            self.send({"event": "exited", "exitCode": 130})
            self.send({"event": "terminated"})
            return 130
        import runpy
        sys.stdout = _Capture(self.send, "stdout")
        sys.stderr = _Capture(self.send, "stderr")
        sys.stdin = io.StringIO("")
        sys.argv = [str(self.program)] + list(self.args)
        program_dir = str(self.program.parent)
        if program_dir not in sys.path:
            sys.path.insert(0, program_dir)
        if str(self.root) not in sys.path:
            sys.path.insert(1, str(self.root))
        exit_code = 0
        threading.settrace(self.tracer)
        sys.settrace(self.tracer)
        try:
            runpy.run_path(str(self.program),
                           run_name="__main__")
        except SystemExit as exc:
            if exc.code is None:
                exit_code = 0
            elif isinstance(exc.code, int) and \
                    not isinstance(exc.code, bool):
                exit_code = exc.code
            else:
                print(exc.code, file=sys.stderr)
                exit_code = 1
        except BaseException:
            traceback.print_exc()
            exit_code = 1
        finally:
            sys.settrace(None)
            threading.settrace(None)
            sys.stdout.flush()
            sys.stderr.flush()
        self.send({"event": "exited", "exitCode": exit_code})
        self.send({"event": "terminated"})
        return exit_code


def _variables_view(values, skip_dunders=False):
    view = {}
    for name, value in list(values.items())[:60]:
        if name in _MODULE_DUNDERS:
            continue
        if skip_dunders and name.startswith("__"):
            continue
        if _is_secret_name(name):
            view[name] = "[redacted]"
        else:
            view[name] = _repr_capped(value)
    return view


def _types_view(values, skip_dunders=False):
    view = {}
    for name, value in list(values.items())[:60]:
        if name in _MODULE_DUNDERS:
            continue
        if skip_dunders and name.startswith("__"):
            continue
        view[name] = type(value).__name__
    return view


def _runner_main():
    first = sys.stdin.buffer.readline(1024 * 1024 + 2)
    if not first:
        return 2
    try:
        launch = json.loads(first)
    except ValueError:
        return 2
    if launch.get("cmd") != "launch":
        return 2
    return _Runner(launch).run()


# -- stdio transport --------------------------------------------------

def serve_stdio(stdin=None, stdout=None, workspace=None,
                allow_launch=False):
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    adapter = DebugAdapter(workspace,
                           allow_launch=allow_launch)
    incoming = queue.Queue()

    def reader():
        while True:
            message = read_message(stdin)
            if message is None:
                incoming.put(None)
                return
            incoming.put(message)

    threading.Thread(target=reader, daemon=True).start()
    try:
        while True:
            try:
                message = incoming.get(timeout=0.05)
            except queue.Empty:
                message = ...
            if message is None:
                break
            if message is not ...:
                if isinstance(message, dict):
                    for outgoing in adapter.handle(message):
                        write_message(stdout, outgoing)
                    if message.get("command") == "disconnect":
                        break
            for event in adapter.poll_events():
                write_message(stdout, event)
    finally:
        adapter.shutdown()
    return 0


if __name__ == "__main__":
    _argv = sys.argv[1:]
    if "--runner" in _argv:
        raise SystemExit(_runner_main())
    if "--workspace" not in _argv:
        print("usage: python3 -m mothership_workspace.dap "
              "--workspace <dir> [--allow-launch]",
              file=sys.stderr)
        raise SystemExit(2)
    from .confined_fs import ConfinedWorkspace
    _pos = _argv.index("--workspace")
    if _pos + 1 >= len(_argv):
        print("usage: python3 -m mothership_workspace.dap "
              "--workspace <dir> [--allow-launch]",
              file=sys.stderr)
        raise SystemExit(2)
    _code = serve_stdio(
        workspace=ConfinedWorkspace(_argv[_pos + 1]),
        allow_launch="--allow-launch" in _argv)
    sys.stdout.flush()
    # The stdin reader thread may still be blocked in a
    # buffered read after disconnect; a normal interpreter
    # shutdown then aborts (_enter_buffered_busy). The child
    # is already shut down by serve_stdio, so exit directly.
    os._exit(_code)
