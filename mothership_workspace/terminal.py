"""Allowlisted terminal for the MotherShip editor stage.

There is deliberately no free-form shell. A command line is
parsed with ``shlex`` (shell metacharacters are refused, never
interpreted) and classified:

- ``safe``: read-only inspection from a fixed allowlist
  (``pwd``, ``ls``, ``wc``, ``head``, ``tail``, ``git status`` /
  ``diff`` / ``log`` with confined paths). Runs immediately.
  The five file commands are confined Python builtins, not
  spawned POSIX binaries, so they work identically on
  Windows (where ``ls``/``head``/... do not exist and used
  to die with WinError 2) and cannot read outside the root,
  secret-shaped files, or binary content.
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

# Backslash is deliberately not a metacharacter: with
# shell=False it is only a Windows path separator, and
# confinement below (resolve + secret-name check on both
# separators) is what keeps such paths inside the root.
_METACHARS = re.compile(r"[;&|<>$`\n\r\x00]|\$\(|&&|\|\|")
_SECRET_VALUE = re.compile(
    r"(?i)\b(api[_-]?key|secret|token|password|passwd)\b"
    r"\s*[:=]\s*\S+")
_ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR",
              # Windows children (git/python) need these to
              # start at all; none of them is a secret.
              "SystemRoot", "PATHEXT", "TEMP", "TMP")
_READONLY = {"pwd", "ls", "wc", "head", "tail"}
_GIT_READONLY = {"status", "diff", "log", "branch"}
_FLAG = re.compile(r"^-[A-Za-z0-9][A-Za-z0-9_-]*(=[^ ]*)?$")
_BUILTIN_FILE_CAP = 8 * 1024 * 1024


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
            if os.name == "nt":
                # POSIX shlex eats backslashes, mangling
                # Windows paths (src\calc.py -> srccalc.py).
                argv = [tok[1:-1] if len(tok) >= 2 and
                        tok[0] == tok[-1] and tok[0] in "\"'"
                        else tok
                        for tok in shlex.split(command_line,
                                               posix=False)]
            else:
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
        if arg.startswith("\\\\") or \
                re.match(r"^[A-Za-z]:", arg):
            raise WorkspaceError(
                "drive and UNC paths are refused; use a "
                "workspace-relative path", status=403)
        if is_secret_name(re.split(r"[/\\]", arg)[-1]):
            raise WorkspaceError(
                "secret-shaped files are not readable through "
                "the terminal either", status=403)
        # Backslash is a separator on every platform here,
        # so ..\\outside cannot slip past a POSIX resolve
        # as a literal filename and escape on Windows.
        normalized = arg.replace("\\", "/")
        target = (self.workspace.root / normalized).resolve() \
            if not os.path.isabs(normalized) else \
            pathlib.Path(normalized).resolve()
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
                # Builtins accept --all/--lines=N style;
                # the builtin itself refuses unknown names.
                # Git below keeps the strict flag shape, so
                # --output=... style injection stays refused.
                if re.match(r"^--[a-z]+(=\d+)?$", arg):
                    continue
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

    # -- confined builtins (pwd/ls/wc/head/tail) ----------
    # No subprocess: these run the same on Windows and
    # POSIX, read only inside the root, and refuse
    # secret-shaped and binary files. Usage errors return
    # (message, exit_code) like the real tools; confinement
    # violations raise WorkspaceError (403), as classify
    # already promised.
    def _builtin_path(self, arg):
        if arg.startswith("\\\\") or \
                re.match(r"^[A-Za-z]:", arg):
            raise WorkspaceError(
                "drive and UNC paths are refused; use a "
                "workspace-relative path", status=403)
        if is_secret_name(re.split(r"[/\\]", arg)[-1]):
            raise WorkspaceError(
                "secret-shaped files are not readable "
                "through the terminal either", status=403)
        normalized = arg.replace("\\", "/")
        if os.path.isabs(normalized) or \
                normalized.startswith("/"):
            target = pathlib.Path(normalized).resolve()
        else:
            target = (self.workspace.root /
                      normalized).resolve()
        if target != self.workspace.root and \
                self.workspace.root not in target.parents:
            raise WorkspaceError(
                f"path outside the workspace root: {arg}",
                status=403)
        return target

    def _builtin_read(self, arg):
        """Return (raw_bytes, error_or_None)."""
        target = self._builtin_path(arg)
        if not target.exists():
            return None, f"no such file: {arg}"
        if target.is_dir():
            return None, f"is a directory: {arg}"
        if target.stat().st_size > _BUILTIN_FILE_CAP:
            return None, (
                f"file is over the {_BUILTIN_FILE_CAP}-byte "
                f"terminal cap: {arg}")
        raw = target.read_bytes()
        if b"\x00" in raw:
            return None, f"binary file refused: {arg}"
        return raw, None

    def _run_builtin(self, argv):
        program, args = argv[0], argv[1:]
        if program == "pwd":
            if any(a not in ("-L", "-P") for a in args):
                return ("pwd: usage: pwd (no arguments)\n", 2)
            return (str(self.workspace.root) + "\n", 0)
        if program == "ls":
            return self._builtin_ls(args)
        if program == "wc":
            return self._builtin_wc(args)
        return self._builtin_head_tail(program, args)

    def _builtin_ls(self, args):
        show_all = long_form = False
        paths = []
        for arg in args:
            if arg == "--all":
                show_all = True
            elif arg.startswith("-") and arg != "-":
                for flag in arg[1:]:
                    if flag == "a":
                        show_all = True
                    elif flag == "l":
                        long_form = True
                    elif flag in ("1", "h"):
                        pass
                    else:
                        return (f"ls: unsupported flag -{flag} "
                                "(supported: -a -l -1)\n", 2)
            else:
                paths.append(arg)
        out, exit_code = [], 0
        for index, arg in enumerate(paths or ["."]):
            target = self._builtin_path(arg)
            if not target.exists():
                out.append(f"ls: no such file or directory: "
                           f"{arg}\n")
                exit_code = 1
                continue
            if len(paths) > 1:
                if index:
                    out.append("\n")
                out.append(f"{arg}:\n")
            if not target.is_dir():
                out.append(self._ls_line(target, arg,
                                         long_form))
                continue
            for child in sorted(target.iterdir(),
                                key=lambda p: p.name.lower()):
                if not show_all and \
                        child.name.startswith("."):
                    continue
                out.append(self._ls_line(child, child.name,
                                         long_form))
        return "".join(out), exit_code

    @staticmethod
    def _ls_line(path, label, long_form):
        if not long_form:
            suffix = "/" if path.is_dir() and \
                not path.is_symlink() else ""
            return f"{label}{suffix}\n"
        if path.is_symlink():
            kind, size = "l", 0
        elif path.is_dir():
            kind, size = "d", 0
        else:
            kind = "-"
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
        return f"{kind} {size:>10} {label}\n"

    def _builtin_wc(self, args):
        wanted = set()
        paths = []
        long_flags = {"--lines": "l", "--words": "w",
                      "--bytes": "c"}
        for arg in args:
            if arg in long_flags:
                wanted.add(long_flags[arg])
            elif arg.startswith("-") and arg != "-":
                for flag in arg[1:]:
                    if flag not in "lwc":
                        return (f"wc: unsupported flag "
                                f"-{flag} (supported: "
                                "-l -w -c)\n", 2)
                    wanted.add(flag)
            else:
                paths.append(arg)
        if not paths:
            return ("wc: name a file; this terminal never "
                    "reads stdin\n", 2)
        if not wanted:
            wanted = {"l", "w", "c"}
        out, exit_code = [], 0
        for arg in paths:
            raw, error = self._builtin_read(arg)
            if error:
                out.append(f"wc: {error}\n")
                exit_code = 1
                continue
            counts = {
                "l": raw.count(b"\n"),
                "w": len(raw.decode(
                    "utf-8", "replace").split()),
                "c": len(raw)}
            shown = " ".join(str(counts[k]) for k in "lwc"
                             if k in wanted)
            out.append(f"{shown} {arg}\n")
        return "".join(out), exit_code

    def _builtin_head_tail(self, program, args):
        count, unit, from_line, paths = 10, "lines", False, []
        i = 0
        while i < len(args):
            arg = args[i]
            value = None
            if arg in ("-n", "-c", "--lines", "--bytes"):
                unit = "bytes" if arg in ("-c", "--bytes") \
                    else "lines"
                i += 1
                if i >= len(args):
                    return (f"{program}: {arg} needs a "
                            "number\n", 2)
                value = args[i]
            elif re.match(r"^-[nc]\d+$", arg) or \
                    re.match(r"^--(lines|bytes)=\d+$", arg):
                unit = "bytes" if ("c" in arg[:2] or
                                   "bytes" in arg) \
                    else "lines"
                value = re.search(r"\d+$", arg).group()
            elif re.match(r"^-\d+$", arg):
                value = arg[1:]
            elif arg.startswith("-") and arg != "-":
                return (f"{program}: unsupported flag {arg} "
                        "(supported: -n N, -c N; no -f "
                        "follow here)\n", 2)
            else:
                paths.append(arg)
            if value is not None:
                if value.startswith("+"):
                    from_line = True
                    value = value[1:]
                if not value.isdigit():
                    return (f"{program}: not a count: "
                            f"{value}\n", 2)
                count = int(value)
            i += 1
        if not paths:
            return (f"{program}: name a file; this "
                    "terminal never reads stdin\n", 2)
        out, exit_code = [], 0
        for index, arg in enumerate(paths):
            raw, error = self._builtin_read(arg)
            if error:
                out.append(f"{program}: {error}\n")
                exit_code = 1
                continue
            if len(paths) > 1:
                if index:
                    out.append("\n")
                out.append(f"==> {arg} <==\n")
            text = raw.decode("utf-8", "replace")
            if text.startswith("\ufeff"):
                text = text[1:]
            if unit == "bytes":
                chunk = text.encode("utf-8", "replace")
                piece = chunk[:count] if program == "head" \
                    else chunk[-count:] if count else b""
                out.append(piece.decode("utf-8", "replace"))
                continue
            lines = text.splitlines(True)
            if program == "head":
                chosen = lines[:count]
            elif from_line:
                chosen = lines[max(count - 1, 0):]
            else:
                chosen = lines[-count:] if count else []
            out.append("".join(chosen))
        return "".join(out), exit_code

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
        if argv[0] in _READONLY:
            # Confined builtin: no binary to miss on
            # Windows, no shell, no stdin.
            output, exit_code = self._run_builtin(argv)
            timed_out = False
            entry = {
                "status": "ran", "tier": tier, "argv": argv,
                "exit_code": exit_code, "timed_out": timed_out,
                "isolation": isolation,
                "seconds": round(time.monotonic() - started, 3),
                "output": redact(output[-OUTPUT_CAP:]),
                "output_truncated": len(output) > OUTPUT_CAP}
            self.history.append(
                {k: entry[k] for k in
                 ("argv", "tier", "exit_code", "timed_out",
                  "seconds")})
            del self.history[:-50]
            return entry
        try:
            proc = subprocess.run(
                exec_argv, cwd=str(self.workspace.root), env=env,
                shell=False, capture_output=True, text=True,
                timeout=TIMEOUT_SECONDS, encoding="utf-8", errors="replace")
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
