"""Allowlisted terminal for the MotherShip editor stage.

There is deliberately no free-form shell. A command line is
parsed with ``shlex`` (shell metacharacters are refused, never
interpreted) and classified:

- ``safe``: read-only inspection from a fixed allowlist
  (``pwd``, ``ls``, ``wc``, ``head``, ``tail``, ``git status`` /
  ``diff`` / ``log`` with confined paths). Runs immediately.
- ``approval``: anything that executes workspace code or can
  mutate state (``python3 <file>``, ``python3 -m unittest``,
  ``python3 -m py_compile``). Runs only after the human
  approves a single-use card bound to the exact argv + cwd;
  the approval is consumed by one run and expires.
- everything else is refused with the allowlist named.

Execution shape: argv list, ``shell=False``, cwd confined to
the workspace root, scrubbed environment (no inherited
secrets), timeout, capped output with secret-shaped values
redacted. Approved code runs inside bubblewrap namespace
isolation by default when the host proves it (uid nobody,
workspace-only binds, no network; see sandbox.py); where
that is unavailable it is labelled policy-only, the same-uid
residual in full, never claimed as isolation.
"""
import os
import pathlib
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time

from .confined_fs import WorkspaceError, is_secret_name

TIMEOUT_SECONDS = 20
OUTPUT_CAP = 32 * 1024
APPROVAL_TTL_SECONDS = 300
MAX_PENDING_APPROVALS = 20

_METACHARS = re.compile(r"[;&|<>$`\\\n\r\x00]|\$\(|&&|\|\|")
_SECRET_VALUE = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b"
    r"\s*[:=]\s*\S+")
_ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR")
_READONLY = {"pwd", "ls", "wc", "head", "tail"}
_GIT_READONLY = {"status", "diff", "log", "branch"}
_FLAG = re.compile(r"^-[A-Za-z0-9][A-Za-z0-9_-]*(=[^ ]*)?$")


def redact(text):
    return _SECRET_VALUE.sub(r"\1=[redacted]", text)


class ApprovalStore:
    """Single-use approvals bound to one exact argv + cwd."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = {}

    def request(self, argv, cwd_rel, reason):
        now = int(time.time())
        with self._lock:
            self._pending = {
                k: v for k, v in self._pending.items()
                if v["expires_at"] > now}
            if len(self._pending) >= MAX_PENDING_APPROVALS:
                raise WorkspaceError(
                    "too many pending terminal approvals; "
                    "approve, reject, or let one expire first")
            approval_id = "tap_" + secrets.token_hex(8)
            self._pending[approval_id] = {
                "id": approval_id, "argv": list(argv),
                "cwd": cwd_rel, "reason": reason,
                "created_at": now,
                "expires_at": now + APPROVAL_TTL_SECONDS}
            return dict(self._pending[approval_id])

    def consume(self, approval_id, argv, cwd_rel):
        with self._lock:
            record = self._pending.pop(approval_id, None)
        if record is None:
            raise WorkspaceError(
                "unknown or already-used approval; request a "
                "fresh one", status=409)
        if record["expires_at"] <= int(time.time()):
            raise WorkspaceError("approval expired; request a "
                                 "fresh one", status=409)
        if record["argv"] != list(argv) or \
                record["cwd"] != cwd_rel:
            raise WorkspaceError(
                "approval was for a different command; "
                "refusing to reuse it", status=409)
        return record

    def reject(self, approval_id):
        with self._lock:
            return self._pending.pop(approval_id, None) is not None


class WorkspaceTerminal:
    def __init__(self, workspace):
        self.workspace = workspace
        self.approvals = ApprovalStore()
        self.history = []

    # -- classification ---------------------------------------
    def parse(self, command_line):
        if not isinstance(command_line, str) or \
                not command_line.strip():
            raise WorkspaceError("command must be non-empty text")
        if len(command_line) > 1000:
            raise WorkspaceError("command is too long")
        if _METACHARS.search(command_line):
            raise WorkspaceError(
                "shell metacharacters are refused; this "
                "terminal runs one allowlisted command at a "
                "time, never a shell line")
        try:
            argv = shlex.split(command_line)
        except ValueError as exc:
            raise WorkspaceError(f"cannot parse command: {exc}")
        if not argv:
            raise WorkspaceError("command must be non-empty text")
        return argv

    def _confined_arg(self, arg):
        """Path arguments must stay inside the root and must
        not name secret-shaped files."""
        if arg.startswith("-"):
            if not _FLAG.match(arg):
                raise WorkspaceError(f"refused flag shape: {arg}")
            return
        if is_secret_name(pathlib.PurePosixPath(arg).name):
            raise WorkspaceError(
                "secret-shaped files are not readable through "
                "the terminal either", status=403)
        target = (self.workspace.root / arg).resolve() \
            if not os.path.isabs(arg) else \
            pathlib.Path(arg).resolve()
        if target != self.workspace.root and \
                self.workspace.root not in target.parents:
            raise WorkspaceError(
                f"path outside the workspace root: {arg}",
                status=403)

    def classify(self, argv):
        """Return (tier, reason, exec_argv)."""
        program = argv[0]
        if program in _READONLY:
            for arg in argv[1:]:
                self._confined_arg(arg)
            return "safe", "read-only allowlisted command", argv
        if program == "git":
            if len(argv) < 2 or argv[1] not in _GIT_READONLY:
                raise WorkspaceError(
                    "only read-only git is allowlisted: "
                    "git status, git diff, git log, git branch")
            for arg in argv[2:]:
                if arg.startswith("-c") or arg == "--exec-path":
                    raise WorkspaceError("refused git flag")
                self._confined_arg(arg)
            return "safe", "read-only git", argv
        if program in ("python3", "python"):
            rest = argv[1:]
            if rest[:2] == ["-m", "py_compile"] and len(rest) > 2:
                for arg in rest[2:]:
                    self._confined_arg(arg)
                return ("approval",
                        "byte-compiles workspace files",
                        [sys.executable, "-m", "py_compile"]
                        + rest[2:])
            if rest[:2] == ["-m", "unittest"]:
                for arg in rest[2:]:
                    self._confined_arg(arg)
                return ("approval",
                        "runs workspace test code with your "
                        "privileges",
                        [sys.executable, "-m", "unittest"]
                        + rest[2:])
            if rest and not rest[0].startswith("-") \
                    and rest[0].endswith(".py"):
                self._confined_arg(rest[0])
                return ("approval",
                        "runs workspace code with your "
                        "privileges",
                        [sys.executable] + rest)
            raise WorkspaceError(
                "python is allowlisted as: python3 <file.py>, "
                "python3 -m unittest ..., or "
                "python3 -m py_compile <file.py> "
                "(each needs approval)")
        raise WorkspaceError(
            f"{program!r} is not on the terminal allowlist. "
            "Allowed: pwd, ls, wc, head, tail, git "
            "status/diff/log/branch, and approved python3 "
            "runs. There is no free-form shell here.")

    # -- execution --------------------------------------------
    def run(self, command_line, approval_id=None):
        argv = self.parse(command_line)
        tier, reason, exec_argv = self.classify(argv)
        cwd_rel = "."
        if tier == "approval" and not approval_id:
            from .sandbox import isolation_status
            pending = self.approvals.request(argv, cwd_rel, reason)
            return {"status": "approval_required", "tier": tier,
                    "argv": argv, "reason": reason,
                    "approval": pending,
                    "isolation": isolation_status()["effective"],
                    "note": "Approving runs this exact command "
                            "once in the workspace root, fenced "
                            "as labelled in isolation. Consent "
                            "plus fence; policy-only means the "
                            "same-uid residual applies in full."}
        if tier == "approval":
            self.approvals.consume(approval_id, argv, cwd_rel)
        env = {k: os.environ[k] for k in _ENV_ALLOW
               if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["NO_COLOR"] = "1"
        isolation = "not-applicable (non-code, confined)"
        scratch = None
        if tier == "approval":
            from .sandbox import cleanup, wrap_code_argv
            exec_argv, isolation, scratch = wrap_code_argv(
                exec_argv, self.workspace.root, env)
        started = time.monotonic()
        try:
            proc = subprocess.run(
                exec_argv, cwd=str(self.workspace.root), env=env,
                shell=False, capture_output=True, text=True,
                timeout=TIMEOUT_SECONDS)
            output = (proc.stdout or "") + (proc.stderr or "")
            exit_code, timed_out = proc.returncode, False
        except subprocess.TimeoutExpired as exc:
            output = ((exc.stdout or b"").decode("utf-8", "replace")
                      if isinstance(exc.stdout, bytes)
                      else (exc.stdout or ""))
            exit_code, timed_out = None, True
        except OSError as exc:
            output, exit_code, timed_out = \
                f"could not start: {exc}", None, False
        finally:
            if scratch:
                from .sandbox import cleanup
                cleanup(scratch)
        truncated = len(output) > OUTPUT_CAP
        entry = {
            "status": "ran", "tier": tier, "argv": argv,
            "exit_code": exit_code, "timed_out": timed_out,
            "isolation": isolation,
            "seconds": round(time.monotonic() - started, 3),
            "output": redact(output[-OUTPUT_CAP:]),
            "output_truncated": truncated}
        self.history.append(
            {k: entry[k] for k in
             ("argv", "tier", "exit_code", "timed_out",
              "seconds")})
        del self.history[:-50]
        return entry

    def reject(self, approval_id):
        if not isinstance(approval_id, str) or \
                not self.approvals.reject(approval_id):
            raise WorkspaceError("unknown approval", status=404)
        return {"rejected": True}
