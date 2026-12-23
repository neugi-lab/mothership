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
  ``node <file.js>``, ``npm test`` / ``npm run <script>``,
  ``python3 -m pip install <pkg>`` into the confined
  ``.mothership-packages`` dir, ``npm install``, git
  add/commit/push/init, and ``serve ...`` dev servers).
  Runs only after the human approves a single-use card
  bound to the exact argv + cwd; the approval is consumed
  by one run and expires. Commands that inherently need
  the network (pip/npm install, git push) or a loopback
  listener (serve) cannot run inside the no-network
  bubblewrap fence; they run policy-only and both the
  approval card and the result say so in plain words.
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
import atexit
import os
import pathlib
import re
import secrets
import shlex
import subprocess
import sys
import threading
import socket
import time

from mothership_process import run_capped, terminate_tree

from .confined_fs import (WorkspaceError, alias_component,
                          is_secret_name, is_skip_dir_name)

TIMEOUT_SECONDS = 20
OUTPUT_CAP = 32 * 1024
APPROVAL_TTL_SECONDS = 300
MAX_PENDING_APPROVALS = 20
MAX_SERVERS = 4
MAX_ACTIVE_RUNS = 4
RUN_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
RUN_TOMBSTONE_SECONDS = 120
SERVER_OUTPUT_CAP = 16 * 1024
# Approval-tier commands that need network or a loopback
# listener; the no-network fence would only break them, so
# they run policy-only with the label on card and result.
NETWORK_LABEL = ("policy-only (runs as your uid outside "
                 "the no-network fence: this command needs "
                 "network, a loopback listener, or your "
                 "git identity/hooks)")
_PACKAGE_SPEC = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(\[[A-Za-z0-9,._-]+\])?"
    r"((==|>=|<=|~=|!=|>|<)[A-Za-z0-9.*+!_-]+)?$")
_NPM_SPEC = re.compile(
    r"^(@[A-Za-z0-9._-]+/)?[A-Za-z0-9][A-Za-z0-9._-]*"
    r"(@[A-Za-z0-9.*+!_-]+)?$")
_PLAIN_ARG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/:=+-]*$")

# Backslash is deliberately not a metacharacter: with
# shell=False it is only a Windows path separator, and
# confinement below (resolve + secret-name check on both
# separators) is what keeps such paths inside the root.
_METACHARS = re.compile(r"[;&|<>$`\n\r\x00]|\$\(|&&|\|\|")
_ENV_ALLOW = ("PATH", "LANG", "LC_ALL", "TERM", "TMPDIR",
              # Dev servers/git identity need the real home;
              # without HOME macOS python startup stalls.
              "HOME", "USERPROFILE",
              # Windows children (git/python) need these to
              # start at all; none of them is a secret.
              "SystemRoot", "PATHEXT", "TEMP", "TMP")
_READONLY = {"pwd", "ls", "wc", "head", "tail"}
_GIT_READONLY = {"status", "diff", "log", "branch"}
_FLAG = re.compile(r"^-[A-Za-z0-9][A-Za-z0-9_-]*(=[^ ]*)?$")
_BUILTIN_FILE_CAP = 8 * 1024 * 1024
# Per-subcommand argument allowlists for safe-tier git.
# Anything not listed is refused, never guessed benign:
# branch is list-only (a bare positional creates a branch,
# -D/-m delete/rename one), and log/diff patch flags
# (-p/--patch/-u/--unified/-c/--cc) are absent because a
# patch prints file contents, secrets included, that the
# confined editor would never open.
_GIT_SAFE_FLAGS = {
    "status": {"--short", "-s", "--porcelain", "-b",
               "--branch", "--ahead-behind",
               "--no-ahead-behind"},
    "diff": {"--stat", "--name-only", "--name-status",
             "--shortstat", "--numstat", "--cached",
             "--staged"},
    "log": {"--oneline", "--stat", "--name-only",
            "--name-status", "--shortstat", "--decorate",
            "--no-decorate", "--graph", "--all",
            "--first-parent"},
    "branch": {"--list", "-l", "-a", "--all", "-r",
               "--remotes", "-v", "-vv", "--verbose",
               "--show-current"},
}
_GIT_VALUE_FLAGS = {
    "status": {"--porcelain"},
    "diff": set(),
    "log": {"--max-count"},
    "branch": set(),
}


def redact(text):
    """Canonical redactor, one owner (injection_defense).

    The old label-only pattern let JWTs, github_pat_/glpat-
    tokens, Google keys, credential URLs, private keys and
    aws_secret values through terminal output and DAP reprs.
    Fail closed when the canonical redactor is unavailable:
    no redactor, no raw output."""
    try:
        from injection_defense import redact_secret_shapes
    except Exception:
        return "[redacted: redactor unavailable]"
    return redact_secret_shapes(text)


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
        self._servers = {}
        self._server_lock = threading.Lock()
        self._runs = {}
        self._run_tombstones = {}
        self._run_lock = threading.Lock()
        atexit.register(self.stop_all_servers)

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
        not name secret-shaped files. Judged by the same
        confinement owner as the editor (ConfinedWorkspace
        ._resolve): symlink components/final, .git in any
        case/position, skip dirs, alias spellings and the
        resolved target's secret name are all refused, so
        ``head notes.txt`` (symlink to .env) and
        ``head .git/config`` cannot leak what the editor
        would never open."""
        if arg.startswith("-"):
            if not _FLAG.match(arg):
                raise WorkspaceError(f"refused flag shape: {arg}")
            return
        self._builtin_path(arg)

    def _resolve_git(self):
        return self._resolve_program(
            "git", ("git.exe", "git") if os.name == "nt"
            else ("git",))

    def _git_exec(self, rest):
        """Git argv with repo-config execution neutralised.

        Audit v0.10.23 P1: a workspace repo could set
        diff.external/core.fsmonitor/hooks and execute code
        in the read-only tier. -c overrides beat repo config.
        """
        no_hooks = str(self.workspace.root
                       / ".mothership-no-hooks")
        return [self._resolve_git(),
                "-c", "core.fsmonitor=",
                "-c", "core.hooksPath=" + no_hooks,
                "-c", "core.pager=cat",
                "-c", "protocol.ext.allow=never"] + list(rest)

    def _resolve_program(self, label, names):
        """Absolute executable from PATH, never one inside
        the workspace (a workspace shim on PATH must not
        inherit an allowlisted tier). PATH entries are
        searched in order; a workspace-resident hit is
        skipped for a later system one, and refused when it
        is the only hit."""
        root = self.workspace.root
        refused_workspace_git = False
        for entry in os.environ.get("PATH", "").split(
                os.pathsep):
            if not entry:
                continue
            for name in names:
                candidate = pathlib.Path(entry) / name
                if not candidate.is_file() or not os.access(
                        candidate, os.X_OK):
                    continue
                # Absolute spelling for exec (resolving the
                # final symlink would rename a multicall
                # wrapper, e.g. git -> hatch-git, and break
                # it); the workspace check judges both the
                # spelling and the resolved target.
                absolute = candidate if candidate.is_absolute() \
                    else pathlib.Path.cwd() / candidate
                resolved = candidate.resolve()
                if absolute == root or root in absolute.parents \
                        or resolved == root \
                        or root in resolved.parents:
                    refused_workspace_git = True
                    continue
                return str(absolute)
        if refused_workspace_git:
            raise WorkspaceError(
                f"{label} resolves inside the workspace; "
                "refusing to run a workspace-resident "
                f"{label} in an allowlisted tier", status=403)
        raise WorkspaceError(
            f"{label} executable not found on PATH")

    def _classify_git(self, argv):
        subcommand = argv[1]
        allowed = _GIT_SAFE_FLAGS[subcommand]
        value_flags = _GIT_VALUE_FLAGS[subcommand]
        pathspec_only = False
        list_pattern_ok = False
        i = 2
        while i < len(argv):
            arg = argv[i]
            i += 1
            if arg == "--" and not pathspec_only:
                pathspec_only = True
                continue
            if pathspec_only:
                self._confined_arg(arg)
                continue
            if arg.startswith("-") and arg != "-":
                name, eq, value = arg.partition("=")
                if name in ("-n", "--max-count") \
                        and subcommand == "log":
                    if eq:
                        if not value.isdigit():
                            raise WorkspaceError(
                                f"refused git flag: {arg}")
                    elif i < len(argv) and argv[i].isdigit():
                        i += 1
                    else:
                        raise WorkspaceError(
                            "git log -n needs a number")
                    continue
                if subcommand == "log" and re.fullmatch(
                        r"-\d+", arg):
                    continue
                if name in value_flags and eq:
                    if subcommand == "status" and value not in (
                            "v1", "v2"):
                        raise WorkspaceError(
                            f"refused git flag: {arg}")
                    continue
                if arg in allowed:
                    if subcommand == "branch" and arg in (
                            "--list", "-l"):
                        list_pattern_ok = True
                    continue
                raise WorkspaceError(
                    f"refused git {subcommand} flag: {arg} "
                    "(safe tier is an explicit allowlist; "
                    "patch/mutation flags never run here)")
            # Positional: branch positional creates a branch
            # unless it is a --list pattern.
            if subcommand == "branch":
                if list_pattern_ok:
                    continue
                raise WorkspaceError(
                    "git branch safe tier is list-only: "
                    "git branch [--list [pattern] | -a | -r | "
                    "-v | --show-current]")
            if arg.startswith("!") or "::" in arg:
                raise WorkspaceError(
                    f"refused git argument: {arg}")
            if ":" in arg:
                # rev:path form: judge the path part.
                _rev, _sep, path_part = arg.partition(":")
                if path_part:
                    self._confined_arg(path_part)
                continue
            self._confined_arg(arg)
        # Audit v0.10.23 #19: bare `git diff` IS a patch and
        # prints file contents (tracked .env included); safe
        # tier is stat-only unless a content-free flag was
        # named. --no-ext-diff/--no-textconv neutralise repo
        # config drivers without breaking diff.
        rest = list(argv[1:])
        content_free = {"--stat", "--name-only",
                        "--name-status", "--shortstat",
                        "--numstat"}
        if subcommand == "diff" and not (
                content_free & set(argv[2:])):
            rest = ["diff", "--stat"] + rest[1:]
        if subcommand in ("diff", "log"):
            rest = [rest[0], "--no-ext-diff",
                    "--no-textconv"] + rest[1:]
        return ("safe", "read-only git", self._git_exec(rest))

    # -- full-stack dev loop (approval tier) ----------------
    def _plain_args(self, args):
        for arg in args:
            if arg.startswith("-"):
                raise WorkspaceError(
                    f"refused flag argument: {arg} (flags are "
                    "not allowlisted here; name plain values)")
            if "/" in arg or arg.endswith(
                    (".py", ".js", ".json", ".html", ".txt")):
                self._confined_arg(arg)
            elif not _PLAIN_ARG.match(arg):
                raise WorkspaceError(
                    f"refused argument shape: {arg}")

    def _classify_git_write(self, argv):
        sub = argv[1]
        git = self._resolve_git()
        if sub == "init":
            if len(argv) != 2:
                raise WorkspaceError(
                    "git init takes no arguments here")
            return ("approval",
                    "creates a git repository in the "
                    "workspace root (policy-only)", self._git_exec(["init"]))
        if sub == "add":
            paths = argv[2:]
            if not paths:
                raise WorkspaceError(
                    "git add needs explicit file paths here "
                    "(git add . and -A are refused so secret "
                    "files are never staged by accident)")
            for path in paths:
                if path in (".", "./") or path.startswith("-"):
                    raise WorkspaceError(
                        "git add needs explicit file paths "
                        "here (git add . and -A are refused "
                        "so secret files are never staged "
                        "by accident)")
                self._confined_arg(path)
            return ("approval",
                    "stages exactly these files for the "
                    "next commit (policy-only)",
                    self._git_exec(["add", "--"] + paths))
        if sub == "commit":
            if len(argv) < 4 or argv[2] != "-m":
                raise WorkspaceError(
                    'git commit is allowlisted as: '
                    'git commit -m "message" (commits what '
                    "git add staged; identity comes from "
                    "your git config)")
            message = " ".join(argv[3:]).strip()
            if not message or len(message) > 200 or \
                    message.startswith("-"):
                raise WorkspaceError(
                    "commit message must be 1-200 plain "
                    "characters")
            return ("approval",
                    "commits the staged files with this "
                    "exact message (policy-only; hooks "
                    "may run)",
                    self._git_exec(["commit", "-m", message]))
        if sub == "push":
            rest = argv[2:]
            if rest and not (len(rest) == 2
                             and rest[0] == "origin"
                             and re.fullmatch(
                                 r"[A-Za-z0-9][A-Za-z0-9._/-]*",
                                 rest[1])
                             and ".." not in rest[1]):
                raise WorkspaceError(
                    "git push is allowlisted as: git push, "
                    "or git push origin <branch> (no force, "
                    "no delete, no tags, no other remotes)")
            return ("approval",
                    "pushes to origin over the network with "
                    "your git credentials; policy-only, "
                    "outside the no-network fence",
                    self._git_exec(["push"] + rest))
        raise WorkspaceError(
            "git is allowlisted as: status, diff, log, "
            "branch (read-only), and approved init, "
            "add <files>, commit -m, push")

    def _classify_pip_install(self, specs):
        if not specs:
            raise WorkspaceError(
                "pip install needs package names, e.g. "
                "python3 -m pip install requests==2.32.3")
        for spec in specs:
            if not _PACKAGE_SPEC.match(spec):
                raise WorkspaceError(
                    f"refused package spec: {spec!r} (plain "
                    "PyPI names with optional version pins "
                    "only; no URLs, files, or index flags)")
        return ("approval",
                "downloads these packages from PyPI and "
                "installs them into .mothership-packages "
                "inside the workspace (install code runs; "
                "policy-only, network access)",
                [sys.executable, "-m", "pip", "install",
                 "--target", ".mothership-packages",
                 "--no-input",
                 "--disable-pip-version-check"] + specs)

    def _resolve_npm(self):
        # Windows npm is a .cmd shim CreateProcess cannot
        # run; drive npm-cli.js with node.exe instead when
        # that layout exists. Elsewhere plain npm.
        if os.name == "nt":
            try:
                node = self._resolve_program(
                    "node", ("node.exe", "node"))
            except WorkspaceError:
                node = None
            if node:
                cli = (pathlib.Path(node).parent
                       / "node_modules" / "npm" / "bin"
                       / "npm-cli.js")
                if cli.is_file():
                    return [node, str(cli)]
        return [self._resolve_program(
            "npm", ("npm.cmd", "npm") if os.name == "nt"
            else ("npm",))]

    def _classify_node(self, argv):
        rest = argv[1:]
        if not rest or rest[0].startswith("-") or not \
                rest[0].endswith((".js", ".mjs", ".cjs")):
            raise WorkspaceError(
                "node is allowlisted as: node <file.js> "
                "[plain args] (no -e, no flags)")
        self._confined_arg(rest[0])
        self._plain_args(rest[1:])
        node = self._resolve_program(
            "node", ("node.exe", "node") if os.name == "nt"
            else ("node",))
        return ("approval",
                "runs workspace JavaScript with your "
                "privileges", [node] + rest)

    def _classify_npm(self, argv):
        rest = argv[1:]
        if rest[:1] == ["test"] and len(rest) == 1:
            return ("approval",
                    "runs the package.json test script "
                    "(arbitrary workspace code)",
                    self._resolve_npm() + ["test"])
        if rest[:1] == ["run"] and len(rest) == 2 and \
                re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:_-]*",
                             rest[1]):
            return ("approval",
                    f"runs the package.json script "
                    f"{rest[1]!r} (arbitrary workspace "
                    "code; a dev server here still stops "
                    "at the terminal timeout, use serve "
                    "for a long-running server)",
                    self._resolve_npm() + rest)
        if rest[:1] == ["ci"] and len(rest) == 1:
            return ("approval",
                    "reinstalls node_modules from the "
                    "lockfile over the network (lifecycle "
                    "scripts run; policy-only)",
                    self._resolve_npm() + ["ci"])
        if rest[:1] == ["install"]:
            specs = rest[1:]
            for spec in specs:
                if not _NPM_SPEC.match(spec):
                    raise WorkspaceError(
                        f"refused package spec: {spec!r} "
                        "(plain registry names only; no "
                        "URLs, files, or flags)")
            return ("approval",
                    "installs npm packages into "
                    "node_modules over the network "
                    "(lifecycle scripts run; policy-only)",
                    self._resolve_npm() + rest)
        raise WorkspaceError(
            "npm is allowlisted as: npm test, npm run "
            "<script>, npm install [packages], npm ci "
            "(each needs approval)")

    def _classify_serve(self, argv):
        rest = argv[1:]
        if rest == ["status"]:
            return "safe", "lists dev servers", argv
        if rest[:1] == ["stop"] and len(rest) <= 2 and \
                (len(rest) == 1 or rest[1].isdigit()):
            return "safe", "stops dev servers", argv
        if rest[:3] == ["python3", "-m", "http.server"] or \
                rest[:3] == ["python", "-m", "http.server"]:
            port, directory = None, None
            i = 3
            while i < len(rest):
                arg = rest[i]
                if arg == "--directory" and \
                        i + 1 < len(rest):
                    directory = rest[i + 1]
                    self._confined_arg(directory)
                    i += 2
                elif arg.isdigit() and port is None:
                    port = int(arg)
                    i += 1
                else:
                    raise WorkspaceError(
                        "serve http is allowlisted as: "
                        "serve python3 -m http.server "
                        "[port] [--directory dir] (bind is "
                        "forced to 127.0.0.1)")
            if port is None:
                port = 8000
            if not 1024 <= port <= 65535:
                raise WorkspaceError(
                    "dev server port must be 1024-65535")
            # Inline server, not -m http.server: its
            # server_bind calls socket.getfqdn, whose
            # reverse-DNS lookup hangs >10 s on macOS
            # runners before the socket ever listens.
            code = (
                "import functools,http.server,socketserver,sys\n"
                "class S(http.server.ThreadingHTTPServer):"
                "\n def server_bind(self):"
                "\n  socketserver.TCPServer.server_bind(self)"
                "\n  self.server_name='127.0.0.1'"
                "\n  self.server_port=self.server_address[1]"
                "\nh=functools.partial("
                "http.server.SimpleHTTPRequestHandler,"
                "directory=sys.argv[2]);"
                "s=S(('127.0.0.1',int(sys.argv[1])),h);"
                "print('Serving HTTP on 127.0.0.1 port',"
                "sys.argv[1],flush=True);"
                "s.serve_forever()")
            exec_argv = [sys.executable, "-c", code,
                         str(port), directory or "."]
            return ("approval",
                    f"starts a dev server on "
                    f"http://127.0.0.1:{port} (loopback "
                    "only; runs until serve stop or "
                    "MotherShip exits; policy-only)",
                    exec_argv)
        if rest[:1] in (["python3"], ["python"]) and \
                len(rest) >= 2 and \
                rest[1].endswith(".py") and \
                not rest[1].startswith("-"):
            self._confined_arg(rest[1])
            self._plain_args(rest[2:])
            return ("approval",
                    "starts this Python file as a "
                    "long-running dev server (runs until "
                    "serve stop or MotherShip exits; "
                    "policy-only)",
                    [sys.executable] + rest[1:])
        if rest[:1] == ["node"]:
            _tier, _reason, exec_argv = \
                self._classify_node(rest)
            return ("approval",
                    "starts this JavaScript file as a "
                    "long-running dev server (runs until "
                    "serve stop or MotherShip exits; "
                    "policy-only)", exec_argv)
        raise WorkspaceError(
            "serve is allowlisted as: serve python3 -m "
            "http.server [port] [--directory dir], serve "
            "python3 <file.py>, serve node <file.js>, "
            "serve status, serve stop [port]")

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
            if len(argv) >= 2 and argv[1] in _GIT_READONLY:
                return self._classify_git(argv)
            if len(argv) >= 2 and argv[1] in (
                    "init", "add", "commit", "push"):
                return self._classify_git_write(argv)
            raise WorkspaceError(
                "git is allowlisted as: status, diff, log, "
                "branch (read-only), and approved init, "
                "add <files>, commit -m, push")
        if program in ("python3", "python"):
            rest = argv[1:]
            if rest[:2] == ["-m", "py_compile"] and len(rest) > 2:
                for arg in rest[2:]:
                    self._confined_arg(arg)
                return ("approval",
                        "byte-compiles workspace files",
                        [sys.executable, "-m", "py_compile"]
                        + rest[2:])
            if rest[:2] == ["-m", "pip"]:
                if rest[2:3] != ["install"]:
                    raise WorkspaceError(
                        "pip is allowlisted as: python3 -m "
                        "pip install <packages> (into "
                        ".mothership-packages in the "
                        "workspace)")
                return self._classify_pip_install(rest[3:])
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
                "python3 -m unittest ..., python3 -m "
                "py_compile <file.py>, or python3 -m pip "
                "install <packages> (each needs approval)")
        if program in ("pip", "pip3"):
            if argv[1:2] != ["install"]:
                raise WorkspaceError(
                    "pip is allowlisted as: pip install "
                    "<packages> (into .mothership-packages "
                    "in the workspace)")
            return self._classify_pip_install(argv[2:])
        if program == "node":
            return self._classify_node(argv)
        if program == "npm":
            return self._classify_npm(argv)
        if program == "serve":
            return self._classify_serve(argv)
        raise WorkspaceError(
            f"{program!r} is not on the terminal allowlist. "
            "Allowed: pwd, ls, wc, head, tail, git "
            "status/diff/log/branch, serve status/stop, "
            "and approved python3/node/npm/pip/git-write/"
            "serve runs. There is no free-form shell here.")

    # -- confined builtins (pwd/ls/wc/head/tail) ----------
    # No subprocess: these run the same on Windows and
    # POSIX, read only inside the root, and refuse
    # secret-shaped and binary files. Usage errors return
    # (message, exit_code) like the real tools; confinement
    # violations raise WorkspaceError (403), as classify
    # already promised.
    def _builtin_path(self, arg):
        """Confined target via the editor's owner. Absolute,
        drive and UNC spellings are refused before the
        resolver (which tolerates a leading slash); ``.``
        is the root itself."""
        if arg in (".", "./"):
            return self.workspace.root
        if arg.startswith("\\\\") or arg.startswith("/") \
                or arg.startswith("\\") or \
                re.match(r"^[A-Za-z]:", arg):
            raise WorkspaceError(
                "drive, UNC and absolute paths are refused; "
                "use a workspace-relative path", status=403)
        normalized = arg.replace("\\", "/")
        target, _rel = self.workspace._resolve(normalized)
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
                if is_skip_dir_name(child.name) or \
                        alias_component(child.name) or \
                        is_secret_name(child.name):
                    # Never enumerate .git (any case), cache
                    # internals or secret-shaped names, even
                    # with -a.
                    continue
                if child.is_symlink():
                    resolved = child.resolve()
                    root = self.workspace.root
                    if resolved != root and \
                            root not in resolved.parents:
                        continue
                    rel_parts = resolved.relative_to(
                        root).parts if resolved != root else ()
                    if is_secret_name(resolved.name) or \
                            any(is_skip_dir_name(part)
                                for part in rel_parts):
                        continue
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

    # -- dev servers (serve ...) ----------------------------
    @staticmethod
    def _is_network_command(argv):
        if argv[:1] == ["serve"]:
            return True
        if argv[:1] == ["git"] and argv[1:2] in (
                ["push"], ["add"], ["commit"], ["init"]):
            # Git write needs the user's git identity and
            # may run hooks; the fence's throwaway home
            # breaks both, so it is policy-only labelled.
            return True
        if argv[:1] == ["npm"] and argv[1:2] in (
                ["install"], ["ci"]):
            return True
        if argv[:1] in (["pip"], ["pip3"]):
            return True
        return argv[:1] in (["python3"], ["python"]) and \
            argv[1:3] == ["-m", "pip"]

    @staticmethod
    def _timeout_for(argv):
        if WorkspaceTerminal._is_network_command(argv) \
                and argv[:1] != ["serve"]:
            return 300
        if argv[:1] == ["npm"]:
            return 120
        return TIMEOUT_SECONDS

    def _server_view(self, record):
        proc = record["proc"]
        alive = proc.poll() is None
        return {
            "id": record["id"], "argv": record["argv"],
            "port": record["port"],
            "url": (f"http://127.0.0.1:{record['port']}"
                    if record["port"] else None),
            "alive": alive,
            "exit_code": None if alive else proc.returncode,
            "uptime_seconds": round(
                time.monotonic() - record["started"], 1),
            "output": redact("".join(
                record["output"])[-SERVER_OUTPUT_CAP:])}

    def _drain_server(self, record):
        try:
            for line in record["proc"].stdout:
                record["output"].append(line)
                total = sum(len(x) for x in record["output"])
                while total > SERVER_OUTPUT_CAP and \
                        len(record["output"]) > 1:
                    total -= len(record["output"].pop(0))
        except Exception:
            pass

    def _start_server(self, argv, exec_argv, env):
        with self._server_lock:
            alive = [r for r in self._servers.values()
                     if r["proc"].poll() is None]
            if len(alive) >= MAX_SERVERS:
                raise WorkspaceError(
                    f"already {MAX_SERVERS} dev servers "
                    "running; serve stop first")
            port = None
            if argv[1:4] in (["python3", "-m", "http.server"],
                             ["python", "-m", "http.server"]):
                # One parse owner: classify already built
                # exec_argv [..., str(port), directory];
                # reparsing user argv read --directory's
                # value as the port (audit #26).
                port = int(exec_argv[-2])
                if any(r["port"] == port for r in alive):
                    raise WorkspaceError(
                        f"a dev server already uses port "
                        f"{port}; serve stop {port} first")
            try:
                proc = subprocess.Popen(
                    exec_argv, cwd=str(self.workspace.root),
                    env=env, stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, text=True,
                    encoding="utf-8", errors="replace",
                    start_new_session=True)
            except OSError as exc:
                raise WorkspaceError(
                    f"could not start dev server: {exc}")
            record = {
                "id": "srv_" + secrets.token_hex(4),
                "argv": list(argv), "port": port,
                "proc": proc, "started": time.monotonic(),
                "output": []}
            self._servers[record["id"]] = record
        threading.Thread(target=self._drain_server,
                         args=(record,), daemon=True).start()
        # Give it a beat: a server that dies on startup
        # (bad port, syntax error) must report its real
        # exit and output, never a fake "serving".
        # Known port: serving means connectable, not just
        # alive after a beat (slow interpreter startup on
        # macOS runners outlived the old 0.8 s window).
        deadline = time.monotonic() + (10.0 if port else 0.8)
        connected = not port
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            if port:
                try:
                    with socket.create_connection(
                            ("127.0.0.1", port), timeout=0.25):
                        connected = True
                        break
                except OSError:
                    pass
            time.sleep(0.05)
        if port and not connected \
                and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            view = self._server_view(record)
            return {"status": "ran", "tier": "approval",
                    "argv": argv,
                    "exit_code": view["exit_code"],
                    "timed_out": True,
                    "isolation": NETWORK_LABEL,
                    "seconds": view["uptime_seconds"],
                    "output": (view["output"]
                               + "dev server did not accept "
                               f"connections on 127.0.0.1:"
                               f"{port} within 10 s; "
                               "stopped\n"),
                    "output_truncated": False,
                    "server": view}
        view = self._server_view(record)
        if not view["alive"]:
            return {"status": "ran", "tier": "approval",
                    "argv": argv,
                    "exit_code": view["exit_code"],
                    "timed_out": False,
                    "isolation": NETWORK_LABEL,
                    "seconds": view["uptime_seconds"],
                    "output": view["output"] or
                    "dev server exited during startup\n",
                    "output_truncated": False,
                    "server": view}
        return {"status": "serving", "tier": "approval",
                "argv": argv, "exit_code": None,
                "timed_out": False,
                "isolation": NETWORK_LABEL,
                "seconds": view["uptime_seconds"],
                "output": view["output"],
                "output_truncated": False,
                "server": view,
                "note": "Dev server running"
                + (f" at {view['url']}" if view["url"]
                   else " (port is whatever the program "
                   "binds; see its output)")
                + ". serve status lists it, serve stop"
                + (f" {port}" if port else "")
                + " ends it; it also ends when MotherShip "
                "exits."}

    def _serve_status(self):
        with self._server_lock:
            records = list(self._servers.values())
        views = [self._server_view(r) for r in records]
        if not views:
            text = "no dev servers started this session\n"
        else:
            text = "".join(
                f"{v['id']} {'alive' if v['alive'] else 'exited'}"
                f" {' '.join(v['argv'])}"
                f"{' ' + v['url'] if v['url'] else ''}\n"
                for v in views)
        return {"status": "ran", "tier": "safe",
                "argv": ["serve", "status"], "exit_code": 0,
                "timed_out": False,
                "isolation": "not-applicable (non-code, "
                "confined)", "seconds": 0.0,
                "output": text, "output_truncated": False,
                "servers": views}

    def _serve_stop(self, argv):
        wanted = int(argv[2]) if len(argv) == 3 else None
        stopped = []
        with self._server_lock:
            records = list(self._servers.values())
        for record in records:
            if wanted is not None and \
                    record["port"] != wanted:
                continue
            proc = record["proc"]
            if proc.poll() is None:
                # Tree kill, not leader-only: a grandchild
                # holding the port must not survive "stop".
                terminate_tree(proc, grace=3.0)
                stopped.append(record["id"])
        text = (f"stopped {len(stopped)} dev server(s)\n"
                if stopped else
                "no matching running dev server\n")
        return {"status": "ran", "tier": "safe",
                "argv": argv, "exit_code": 0,
                "timed_out": False,
                "isolation": "not-applicable (non-code, "
                "confined)", "seconds": 0.0,
                "output": text, "output_truncated": False,
                "stopped": stopped}

    def stop_all_servers(self):
        try:
            self._serve_stop(["serve", "stop"])
        except Exception:
            pass

    # -- execution --------------------------------------------
    def cancel_run(self, run_id):
        """Set the cancel event for one active run.

        Only the owning run thread signals the process
        group; this endpoint never touches a process, so a
        late cancel cannot kill a reused PID. Idempotent:
        unknown/finished ids report cancelling=False.
        Approval already consumed is never refunded.
        """
        if not isinstance(run_id, str) or \
                not RUN_ID_RE.match(run_id):
            raise WorkspaceError("invalid run_id", status=400)
        with self._run_lock:
            record = self._runs.get(run_id)
            if record is None:
                return {"run_id": run_id, "cancelling": False,
                        "state": "unknown-or-finished"}
            record["event"].set()
            record["state"] = "cancelling"
            return {"run_id": run_id, "cancelling": True,
                    "state": "cancelling"}

    def run(self, command_line, approval_id=None, run_id=None):
        if run_id is None:
            return self._run_inner(command_line, approval_id,
                                   None)
        if not isinstance(run_id, str) or \
                not RUN_ID_RE.match(run_id):
            raise WorkspaceError("invalid run_id", status=400)
        now = time.monotonic()
        event = threading.Event()
        with self._run_lock:
            self._run_tombstones = {
                k: v for k, v in
                self._run_tombstones.items()
                if now - v < RUN_TOMBSTONE_SECONDS}
            if run_id in self._runs or \
                    run_id in self._run_tombstones:
                raise WorkspaceError(
                    "run_id already used; mint a fresh one",
                    status=409)
            if len(self._runs) >= MAX_ACTIVE_RUNS:
                raise WorkspaceError(
                    "too many terminal runs active; "
                    "cancel or wait first", status=409)
            self._runs[run_id] = {
                "event": event, "state": "running",
                "started": now}
        try:
            result = self._run_inner(command_line,
                                     approval_id, event)
            if isinstance(result, dict):
                result.setdefault("run_id", run_id)
                result.setdefault(
                    "cancelled", bool(event.is_set()
                                      and result.get(
                                          "status") == "ran"
                                      and result.get(
                                          "exit_code") is None))
            return result
        finally:
            with self._run_lock:
                self._runs.pop(run_id, None)
                self._run_tombstones[run_id] = \
                    time.monotonic()

    def _run_inner(self, command_line, approval_id=None,
                   cancel_event=None):
        argv = self.parse(command_line)
        tier, reason, exec_argv = self.classify(argv)
        cwd_rel = "."
        if tier == "approval" and not approval_id:
            from .sandbox import isolation_status
            pending = self.approvals.request(argv, cwd_rel, reason)
            return {"status": "approval_required", "tier": tier,
                    "argv": argv, "reason": reason,
                    "approval": pending,
                    "isolation": NETWORK_LABEL
                    if self._is_network_command(argv)
                    else isolation_status()["effective"],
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
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        env["NO_COLOR"] = "1"
        if argv[:1] == ["git"]:
            # Repo/global config must not execute or redirect.
            if tier == "safe":
                env["GIT_CONFIG_NOSYSTEM"] = "1"
                env["GIT_CONFIG_GLOBAL"] = os.devnull
            env["GIT_TERMINAL_PROMPT"] = "0"
            env.pop("GIT_DIR", None)
            env.pop("GIT_WORK_TREE", None)
        packages = self.workspace.root / \
            ".mothership-packages"
        if packages.is_dir():
            env["PYTHONPATH"] = str(packages)
        if argv[:1] == ["serve"] and tier == "safe":
            if argv[1:2] == ["status"]:
                return self._serve_status()
            return self._serve_stop(argv)
        if argv[:1] == ["serve"]:
            return self._start_server(argv, exec_argv, env)
        isolation = "not-applicable (non-code, confined)"
        scratch = None
        if tier == "approval" and \
                self._is_network_command(argv):
            isolation = NETWORK_LABEL
        elif tier == "approval":
            from .sandbox import cleanup, wrap_code_argv
            exec_argv, isolation, scratch = wrap_code_argv(
                exec_argv, self.workspace.root, env)
        started = time.monotonic()
        if argv[0] in _READONLY:
            # Confined builtin: no binary to miss on
            # Windows, no shell, no stdin.
            output, exit_code = self._run_builtin(argv)
            timed_out = False
            cancelled = False
            entry = {
                "status": "ran", "tier": tier, "argv": argv,
                "exit_code": exit_code, "timed_out": timed_out,
                "cancelled": cancelled,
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
            # Spool-capped capture: capture_output buffered a
            # flooding child's whole output before OUTPUT_CAP
            # trimmed it. The spool keeps the tail; total
            # bytes still drive the truncated flag honestly.
            captured = run_capped(
                exec_argv, cwd=str(self.workspace.root), env=env,
                timeout=self._timeout_for(argv),
                spool_cap=max(OUTPUT_CAP, 256 * 1024),
                cancel_event=cancel_event)
            output = captured["output"]
            exit_code = captured["exit_code"]
            timed_out = captured["timed_out"]
            cancelled = captured.get("cancelled", False)
            total_bytes = captured["total_bytes"]
            if captured["spawn_error"]:
                output = (f"could not start: "
                          f"{captured['spawn_error']}")
                total_bytes = len(output)
        finally:
            if scratch:
                from .sandbox import cleanup
                cleanup(scratch)
        truncated = total_bytes > OUTPUT_CAP
        entry = {
            "status": "ran", "tier": tier, "argv": argv,
            "exit_code": exit_code, "timed_out": timed_out,
            "cancelled": cancelled,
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
