"""Test/lint loop with a hard budget (Lane I).

Absorbed patterns: edit -> lint -> test -> fix with failure output
fed back (Aider auto-lint/--auto-test, Cursor terminal loop,
OpenHands), stuck detection when the same failure repeats
(OpenHands), and a visible meter of iterations/time/output
(FREEHAND's meter, without its no-sandbox posture).

Commands are user-configured argv labels only — the model picks a
label, never a command string; no shell is ever involved. The loop
stops on green, on budget exhaustion, or on a repeated identical
failure signature (no-progress), whichever comes first. It never
claims green it did not observe: timeouts and spawn failures are
failures with reasons.

Risk classification lives here and is shared with the terminal
lane (v0.5.8 P0-3): a label whose argv is destructive/egress
shaped (``rm -rf``, ``/bin/sh``, ``python3 -c``, ``env curl``,
``find -delete`` ...) is *elevated* in the loop exactly as in the
terminal, and running it needs a human stamp bound to that exact
label+argv. The loop is not a side door around the terminal gate.
"""
import hashlib
import os
import pathlib
import re
import shlex
import time

from mothership_process import run_capped

from ._common import CodingError, redact_secrets, require_approval

__all__ = ["CommandTable", "TestLintLoop", "failure_signature",
           "classify_argv", "SHELL_BASENAMES"]

_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "SystemRoot")

SHELL_BASENAMES = frozenset({
    "sh", "bash", "zsh", "dash", "ash", "ksh", "mksh", "fish",
    "csh", "tcsh", "cmd", "cmd.exe", "powershell", "powershell.exe",
    "pwsh", "pwsh.exe",
})
_INTERPRETERS = re.compile(
    r"^(python[\d.]*|node|deno|bun|ruby|perl|php|lua[\d.]*|"
    r"rscript|julia|groovy|osascript|wscript|cscript)$", re.I)
_ALWAYS_ELEVATED = re.compile(
    r"^(mkfs(\..*)?|dd|shutdown|reboot|halt|poweroff|init|"
    r"curl|wget|nc|netcat|ncat|socat|ssh|scp|sftp|ftp|telnet|"
    r"sudo|su|doas|shred|truncate|kill|killall|pkill|"
    r"iptables|nft|mount|umount|chroot|nsenter|unshare)$", re.I)
_PACKAGE_MANAGERS = re.compile(
    r"^(pip[\d.]*|npm|yarn|pnpm|gem|cargo|apt|apt-get|brew|dnf|"
    r"yum|pacman|apk|conda|uv|poetry)$", re.I)
_PACKAGE_MUTATING = {"install", "add", "update", "upgrade",
                     "remove", "uninstall", "purge", "sync"}
_GIT_ELEVATED = {"push", "pull", "clone", "fetch", "reset",
                 "clean", "checkout", "restore",
                 "rebase", "merge", "config", "remote", "stash",
                 "branch", "tag", "worktree", "submodule", "gc",
                 "prune", "filter-branch", "update-ref"}


def _basename(argv0):
    return pathlib.PurePosixPath(
        str(argv0).replace("\\", "/")).name.lower()


def _short_flags(args):
    """Letters of combined/separate short flags: -r -f == -rf."""
    letters = set()
    for arg in args:
        if arg == "--":
            break
        if re.fullmatch(r"-[A-Za-z]+", arg or ""):
            letters.update(arg[1:])
    return letters


def _env_split_string(args):
    """The ``env -S``/``--split-string`` operand, or None.

    Savant run1 P1: the env unwrapper had no -S case, so a
    configured ``env -S "sh -c ..."`` label classified normal
    and bypassed the per-run human stamp. -S makes env parse
    one string into a whole command line (quoting, ${VAR}
    expansion), so the argv shape no longer shows the real
    program. Detect every spelling in the option region:
    ``-S str``, ``-Sstr``, combined ``-iS str``,
    ``--split-string str`` and ``--split-string=str``.
    Scanning stops at ``--`` or at the command token.
    """
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            return None
        if arg == "--split-string":
            return args[i + 1] if i + 1 < len(args) else ""
        if arg.startswith("--split-string="):
            return arg.split("=", 1)[1]
        if arg in ("-u", "--unset", "-C", "--chdir"):
            i += 2
            continue
        if arg.startswith(("--unset=", "--chdir=")) or \
                arg in ("-i", "--ignore-environment", "-0",
                        "--null", "-"):
            i += 1
            continue
        if re.match(r"-[A-Za-z]", arg or ""):
            # Short-option cluster; -S may carry its operand
            # attached, spaces and all (`-S"sh -c id"` arrives
            # as one argv token). -u/-C consume the rest of
            # the cluster as their own operand, so an S after
            # them is not a split-string.
            cluster = arg[1:]
            for pos, letter in enumerate(cluster):
                if letter in ("u", "C"):
                    break
                if letter == "S":
                    rest = cluster[pos + 1:]
                    if rest:
                        return rest
                    return (args[i + 1]
                            if i + 1 < len(args) else "")
                if not letter.isalpha():
                    break
            i += 1
            continue
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", arg or ""):
            i += 1  # assignment; options may still follow
            continue
        return None  # the command token; its flags are its own
    return None

def _elevated(reason):
    return {"risk": "elevated", "reason": reason}


def classify_argv(argv):
    """risk: 'normal' | 'elevated' (needs per-run human stamp).

    Classification is over argv shape, deterministic, no model.
    Wrappers (env/busybox/xargs/timeout/nice/nohup/command) are
    unwrapped so the real program is what gets classified
    (v0.5.8 P0-3: ``env curl``, ``busybox rm -rf``, ``find
    -delete`` and ``rm -r -f`` all used to read as normal).
    """
    if not argv or not all(isinstance(a, str) and a for a in argv):
        raise CodingError("empty or invalid argv")
    argv = list(argv)
    prog = _basename(argv[0])
    args = argv[1:]

    if prog in ("make", "gmake", "ninja", "just", "task", "docker",
                "podman", "kubectl", "helm", "terraform", "ansible",
                "openssl", "awk", "gawk", "mawk", "sed", "npx",
                "uvx", "bunx", "pnpm", "yarn"):
        # Build/orchestration/container/crypto tools and package
        # runners execute arbitrary code or egress by design
        # (v0.5.9 P1-7). yarn/pnpm run/exec included; plain
        # yarn --version still needs a stamp, which is cheap.
        return _elevated(f"{prog} executes arbitrary code/egress")
    if prog == "env":
        if _env_split_string(args) is not None:
            # env -S parses a command line out of one string;
            # what actually runs is not visible in argv shape,
            # so it is always elevated (per-run human stamp),
            # never unwrapped-and-trusted.
            return _elevated(
                "env -S/--split-string parses a command line "
                "from a string")
        # Dangerous env assignments turn a benign inner command
        # into code execution (LD_PRELOAD & friends).
        for arg in args:
            name = arg.split("=", 1)[0]
            if "=" in arg and name in (
                    "LD_PRELOAD", "LD_LIBRARY_PATH",
                    "DYLD_INSERT_LIBRARIES", "DYLD_LIBRARY_PATH",
                    "PYTHONPATH", "PYTHONSTARTUP", "NODE_OPTIONS",
                    "GIT_SSH_COMMAND", "GIT_EXTERNAL_DIFF",
                    "GIT_PAGER", "PAGER", "BROWSER", "EDITOR",
                    "VISUAL", "IFS", "PATH", "HOME"):
                return _elevated(
                    f"env sets dangerous variable {name}")
        rest, i = [], 0
        while i < len(args):
            arg = args[i]
            if arg in ("-i", "--ignore-environment", "-0", "--null"):
                i += 1
            elif arg in ("-u", "--unset"):
                i += 2
            elif arg.startswith("--unset=") or \
                    re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", arg):
                i += 1
            elif arg == "--":
                rest = args[i + 1:]
                break
            else:
                rest = args[i:]
                break
        if not rest:
            return {"risk": "normal", "reason": ""}
        inner = classify_argv(rest)
        if inner["risk"] == "elevated":
            return _elevated("env wraps elevated command: "
                             + inner["reason"])
        return inner
    if prog == "busybox":
        if not args:
            return _elevated("busybox without an applet is opaque")
        return classify_argv(args)
    if prog == "xargs":
        rest, i = [], 0
        while i < len(args):
            arg = args[i]
            if arg == "--":
                rest = args[i + 1:]
                break
            if arg.startswith("-") and arg != "-":
                i += 2 if re.fullmatch(r"-[InPdEaLs]", arg) else 1
                continue
            rest = args[i:]
            break
        if not rest:
            return {"risk": "normal", "reason": ""}
        inner = classify_argv(rest)
        return _elevated("xargs feeds input to a command"
                         + (": " + inner["reason"]
                            if inner["risk"] == "elevated" else ""))
    if prog in ("timeout", "nice", "nohup", "command", "stdbuf",
                "setsid", "ionice"):
        # Skip only the wrapper's own options/operands; the
        # inner argv (including its flags) is classified whole.
        rest, i = [], 0
        while i < len(args):
            arg = args[i]
            if arg == "--":
                rest = args[i + 1:]
                break
            if arg.startswith("-") and arg != "-":
                i += 2 if arg in ("-n", "-k", "-s", "--signal",
                                  "--kill-after", "-o", "-e",
                                  "-i", "-c") else 1
                continue
            rest = args[i:]
            break
        if prog == "timeout" and rest:
            rest = rest[1:]  # duration operand
        if prog == "nice" and rest and \
                re.fullmatch(r"[+-]?\d+", rest[0]):
            rest = rest[1:]
        if not rest:
            return {"risk": "normal", "reason": ""}
        return classify_argv(rest)

    if prog in SHELL_BASENAMES:
        return _elevated(f"{prog} is a shell interpreter")
    if _INTERPRETERS.match(prog):
        # python -m pytest/unittest is the configured test loop
        # shape, not arbitrary module execution.
        if prog.startswith("python") and len(args) >= 2 \
                and args[0] == "-m" and args[1] in (
                    "pytest", "unittest"):
            return {"risk": "normal", "reason": ""}
        if any(a in ("-c", "-e", "--eval", "-", "-r", "-m",
                     "--run", "-p") or
               a.startswith(("--eval=", "-c", "-e"))
               for a in args) or prog in ("deno", "bun") and \
                any(a in ("run", "eval", "repl") for a in args):
            return _elevated(
                f"{prog} running code from an argument/stdin")
        return {"risk": "normal", "reason": ""}

    if _ALWAYS_ELEVATED.match(prog):
        return _elevated(f"{prog} can destroy data or egress")
    if prog == "rm":
        flags = _short_flags(args)
        if flags & {"r", "R", "f"} or any(
                a in ("--recursive", "--force", "--dir")
                for a in args):
            return _elevated("rm with recursive/force flags")
    if prog == "find":
        if any(a in ("-delete", "-exec", "-execdir", "-ok",
                     "-okdir", "-fprintf", "-fprint", "-fprint0",
                     "-fls") for a in args):
            return _elevated("find with -delete/-exec mutates")
    if prog in ("chmod", "chown", "chgrp"):
        flags = _short_flags(args)
        if "R" in flags or "--recursive" in args or any(
                a in ("777", "0777", "666", "0666", "a+rwx",
                      "ugo+rwx", "o+w", "a+w") or
                re.fullmatch(r"[0-7]*[2367][2367]", a or "")
                for a in args):
            return _elevated(f"{prog} recursive/world-writable")
    if prog in ("cp", "mv", "install", "tee", "dd"):
        if any(a in ("/dev/null", "/dev/zero") for a in args):
            return _elevated(
                f"{prog} with /dev/null can destroy a file")
    if prog == "git":
        if any(a.startswith("-c") or a == "--config-env" or
               a.startswith("--config-env=") for a in args):
            return _elevated(
                "git -c/--config-env can set ssh/pager commands")
        sub, i = None, 0
        while i < len(args):
            arg = args[i]
            if arg in ("-C", "-c", "--git-dir", "--work-tree",
                       "--namespace"):
                i += 2
                continue
            if arg.startswith("-"):
                i += 1
                continue
            sub = arg
            break
        if sub in _GIT_ELEVATED:
            return _elevated(f"git {sub} rewrites history/egress")
    if _PACKAGE_MANAGERS.match(prog):
        if any(a in _PACKAGE_MUTATING | {"exec", "run", "dlx",
                                         "x", "create"}
               for a in args):
            return _elevated(f"{prog} mutating packages (egress)")
    if prog == "rsync" and any(":" in a for a in args):
        return _elevated("rsync to/from a remote host (egress)")
    joined = " ".join(argv)
    if re.search(r"[;|&`]|\$\(|\$\{", joined):
        return _elevated("shell metacharacters in argv")
    return {"risk": "normal", "reason": ""}


class CommandTable:
    """User-configured label -> argv. The only commands that exist."""

    def __init__(self, table):
        if not isinstance(table, dict) or not table:
            raise CodingError("command table must be a non-empty dict")
        self.table = {}
        for label, argv in table.items():
            if not isinstance(label, str) or not label.strip():
                raise CodingError("command label must be non-empty")
            if not isinstance(argv, (list, tuple)) or not argv \
                    or not all(isinstance(a, str) and a for a in argv):
                raise CodingError(
                    f"command {label!r} must be a non-empty argv list "
                    "(shell strings are refused)")
            # Basename, not exact argv[0] (P0-3): /bin/sh, ./bash
            # and powershell.exe are shells too. Wrapper forms
            # resolving to a shell (env sh, busybox sh) are refused
            # as well; other elevated shapes stay configurable but
            # need a stamp at run time.
            prog = _basename(argv[0])
            # Wrapper forms resolving to a shell are refused
            # wherever the shell token sits (the old argv[1:3]
            # window missed `timeout -k 5 10 sh`, `xargs -I{} sh`
            # and, Savant run1 P1, `env -S "sh -c ..."` where
            # the shell hides inside one split-string operand).
            # Fail closed: a wrapper label naming a shell
            # anywhere is refused, even as an argument.
            split = _env_split_string(argv[1:]) \
                if prog == "env" else None
            split_shell = False
            if split is not None:
                try:
                    tokens = shlex.split(split)
                except ValueError:
                    tokens = None
                if tokens is None:
                    raise CodingError(
                        f"command {label!r} has an unparseable "
                        "env -S split-string; refusing")
                split_shell = any(
                    _basename(tok) in SHELL_BASENAMES
                    for tok in tokens)
            if prog in SHELL_BASENAMES or split_shell or (
                    prog in ("env", "busybox", "xargs", "timeout",
                             "command", "nohup", "nice",
                             "stdbuf", "setsid", "ionice")
                    and any(_basename(a) in SHELL_BASENAMES
                            for a in argv[1:])):
                raise CodingError(
                    f"command {label!r} may not be a shell interpreter")
            self.table[label] = list(argv)

    def argv(self, label):
        if label not in self.table:
            raise CodingError(
                f"unknown command label {label!r}; configured: "
                f"{sorted(self.table)}")
        return list(self.table[label])


def failure_signature(output):
    """Stable signature of a failure: normalized output hash, so
    timestamps/addresses don't hide an identical repeat."""
    lines = [ln.strip() for ln in (output or "").splitlines()
             if ln.strip()]
    norm = "\n".join(lines[-40:])
    return hashlib.sha256(norm.encode()).hexdigest()[:16]


class TestLintLoop:
    def __init__(self, root, commands, max_iterations=5,
                 max_seconds=600, per_run_timeout=120,
                 output_cap=16384, repeat_limit=2):
        self.root = pathlib.Path(root).resolve()
        if not self.root.is_dir():
            raise CodingError("loop root is not a directory")
        self.commands = commands if isinstance(
            commands, CommandTable) else CommandTable(commands)
        if max_iterations < 1 or max_seconds <= 0 \
                or per_run_timeout <= 0 or repeat_limit < 1:
            raise CodingError("loop budgets must be positive")
        if isinstance(output_cap, bool) \
                or not isinstance(output_cap, int) \
                or output_cap < 0:
            raise CodingError("output_cap must be an int >= 0")
        self.max_iterations = max_iterations
        self.max_seconds = max_seconds
        self.per_run_timeout = per_run_timeout
        self.output_cap = output_cap
        self.repeat_limit = repeat_limit
        self.history = []
        self._started = None

    def _cap(self, output):
        # output_cap=0 means zero bytes, not "unlimited" (P2-5:
        # output[-0:] is the whole string).
        if self.output_cap == 0:
            return ""
        return redact_secrets(output[-self.output_cap:])

    def run_once(self, label, provenance=None):
        argv = self.commands.argv(label)
        risk = classify_argv(argv)
        if risk["risk"] == "elevated":
            require_approval(
                provenance, "coding:test-loop-elevated", label,
                {"label": label, "argv": argv},
                f"run elevated test-loop command {label} "
                f"({risk['reason']})")
        timeout = self.per_run_timeout
        if self._started is not None:
            remaining = self.max_seconds - \
                (time.monotonic() - self._started)
            if remaining <= 0:
                return {"label": label, "exit_code": None,
                        "passed": False, "timed_out": True,
                        "budget_exhausted": True, "seconds": 0.0,
                        "output": "",
                        "signature": failure_signature(
                            "budget exhausted"),
                        "risk": risk["risk"]}
            timeout = min(timeout, remaining)
        env = {k: os.environ[k] for k in _ENV_ALLOW
               if k in os.environ}
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        t0 = time.monotonic()
        # Spool-capped: a flooding test run must not buffer
        # unbounded output before output_cap applies. The
        # 4 MiB spool tail feeds failure_signature; a failure
        # signature over more than that was never stable
        # evidence anyway.
        captured = run_capped(
            argv, cwd=str(self.root), env=env, timeout=timeout,
            spool_cap=max(self.output_cap, 4 * 1024 * 1024))
        output = captured["output"]
        if captured["spawn_error"]:
            output = ""
            result = {"label": label, "exit_code": None,
                      "passed": False, "timed_out": False,
                      "spawn_error": captured["spawn_error"]}
        elif captured["timed_out"]:
            result = {"label": label, "exit_code": None,
                      "passed": False, "timed_out": True}
        else:
            result = {"label": label,
                      "exit_code": captured["exit_code"],
                      "passed": captured["exit_code"] == 0,
                      "timed_out": False}
        result["seconds"] = round(time.monotonic() - t0, 3)
        result["output"] = self._cap(output)
        result["signature"] = failure_signature(output) \
            if not result["passed"] else None
        result["risk"] = risk["risk"]
        return result

    def run_until_green(self, labels, fix=None, provenance=None):
        """Run labels in order; on failure call fix(result) -> bool
        (True = a fix was applied, loop again). Stops honestly.
        ``provenance`` is the human stamp for elevated labels; a
        stamp is single-use, so an elevated label that must run
        more than once needs ``provenance`` as a callable minting
        a fresh stamp per run."""
        if not labels:
            raise CodingError("loop needs at least one command label")
        for label in labels:
            self.commands.argv(label)
        self._started = time.monotonic()
        repeats = {}
        for iteration in range(1, self.max_iterations + 1):
            if time.monotonic() - self._started > self.max_seconds:
                return self._verdict("budget_exhausted",
                                     iteration - 1)
            results = []
            for label in labels:
                if time.monotonic() - self._started \
                        > self.max_seconds:
                    results.append({
                        "label": label, "exit_code": None,
                        "passed": False, "timed_out": True,
                        "budget_exhausted": True, "seconds": 0.0,
                        "output": "",
                        "signature": failure_signature(
                            "budget exhausted")})
                    continue
                stamp = provenance() if callable(provenance) \
                    else provenance
                results.append(self.run_once(label, stamp))
            self.history.append({"iteration": iteration,
                                 "results": results})
            failed = [r for r in results if not r["passed"]]
            if not failed:
                if time.monotonic() - self._started \
                        > self.max_seconds:
                    return self._verdict("budget_exhausted",
                                         iteration)
                return self._verdict("green", iteration)
            if any(r.get("budget_exhausted") or r["timed_out"]
                   for r in failed) and \
                    time.monotonic() - self._started \
                    >= self.max_seconds:
                return self._verdict("budget_exhausted", iteration)
            for r in failed:
                repeats[r["signature"]] = \
                    repeats.get(r["signature"], 0) + 1
                if repeats[r["signature"]] > self.repeat_limit:
                    return self._verdict(
                        "stuck_no_progress", iteration,
                        signature=r["signature"])
            if iteration == self.max_iterations:
                break
            if fix is None:
                return self._verdict("failed_no_fix", iteration)
            if not fix(failed[0]):
                return self._verdict("fix_declined", iteration)
        return self._verdict("budget_exhausted",
                             self.max_iterations)

    def _verdict(self, status, iterations, **extra):
        return {"status": status, "iterations": iterations,
                "seconds": round(time.monotonic() - self._started, 3)
                if self._started else 0,
                "history": self.history, **extra}
