"""Safe interactive terminal sessions (Lane I).

Absorbed patterns: sandbox x approval as independent layers (Codex),
per-category auto-approve (Cline), confirmation tiers (OpenHands),
visible time/output meter (FREEHAND). Deliberately NOT absorbed:
a free-form shell tool. A session runs only user-configured argv
labels (CommandTable), in a confined cwd, with a whitelisted
environment, per-command timeout, output cap, secret redaction,
and a risk classifier that refuses destructive/network-egress
shapes even inside a configured label unless a human stamp bound
to that exact argv approves the single run.

Session state is explicit and inspectable: cwd (confined), extra
env vars (allowlisted names, no secret-shaped values), history
with exit codes and durations. There is no hidden shell state to
drift — what the transcript shows is what ran.
"""
import os
import pathlib
import re
import time

from mothership_process import run_capped

from ._common import CodingError, redact_secrets, require_approval
from .loop import CommandTable, classify_argv  # noqa: F401  (shared classifier, P0-3)

__all__ = ["TerminalSession", "classify_argv"]

_ENV_ALLOW = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "TERM")
_ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{0,40}$")
class TerminalSession:
    def __init__(self, root, commands, timeout=60, output_cap=16384):
        self.root = pathlib.Path(root).resolve()
        if not self.root.is_dir():
            raise CodingError("session root is not a directory")
        self.commands = commands if isinstance(commands, CommandTable) \
            else CommandTable(commands)
        if isinstance(timeout, bool) or not isinstance(
                timeout, (int, float)) or not 0 < timeout <= 3600:
            raise CodingError("timeout must be in (0, 3600]")
        if isinstance(output_cap, bool) or not isinstance(
                output_cap, int) or not 0 <= output_cap <= 1_000_000:
            raise CodingError(
                "output_cap must be an int in [0, 1000000]")
        self.timeout, self.output_cap = timeout, output_cap
        self.cwd = self.root
        self.extra_env = {}
        self.history = []

    def cd(self, relpath):
        target = (self.cwd / relpath).resolve() \
            if not pathlib.Path(relpath).is_absolute() \
            else pathlib.Path(relpath).resolve()
        try:
            target.relative_to(self.root)
        except ValueError:
            raise CodingError("cd outside session root refused")
        if not target.is_dir():
            raise CodingError(f"not a directory: {relpath}")
        self.cwd = target
        return str(self.cwd.relative_to(self.root)) or "."

    def set_env(self, name, value):
        if not _ENV_NAME.match(name or ""):
            raise CodingError(f"invalid env name: {name}")
        # Allowlist, not denylist (v0.5.9 P1-8): only benign
        # locale/terminal vars may be set; everything else
        # (GIT_SSH_COMMAND, DYLD_*, PYTHONSTARTUP, ...) refused.
        if name not in ("LANG", "LC_ALL", "LC_CTYPE", "TERM",
                        "TZ", "NO_COLOR", "FORCE_COLOR", "CI",
                        "EDITOR_MODE", "COLUMNS", "LINES"):
            raise CodingError(
                f"env {name} is not on the terminal allowlist")
        if re.search(r"(?i)(key|secret|token|password)", name):
            raise CodingError("secret-shaped env vars are refused; "
                              "use the secure vault seam")
        if not isinstance(value, str) or len(value) > 512 \
                or "\x00" in value:
            raise CodingError("invalid env value")
        self.extra_env[name] = value

    def run(self, label, provenance=None):
        argv = self.commands.argv(label)
        risk = classify_argv(argv)
        if risk["risk"] == "elevated":
            require_approval(
                provenance, "coding:terminal-elevated", label,
                {"label": label, "argv": argv,
                 "cwd": str(self.cwd.relative_to(self.root))},
                f"run elevated command {label} ({risk['reason']})")
        env = {k: os.environ[k] for k in _ENV_ALLOW if k in os.environ}
        env.update(self.extra_env)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONUTF8"] = "1"  # explicit: never locale/cp1252
        t0 = time.monotonic()
        captured = run_capped(
            argv, cwd=str(self.cwd), env=env,
            timeout=self.timeout,
            spool_cap=max(self.output_cap, 65536))
        if captured["spawn_error"]:
            output = ""
            entry = {"label": label, "argv": argv,
                     "exit_code": None, "timed_out": False,
                     "spawn_error": captured["spawn_error"]}
        elif captured["timed_out"]:
            output, entry = "", {"label": label, "argv": argv,
                                 "exit_code": None,
                                 "timed_out": True}
        else:
            output = captured["output"]
            entry = {"label": label, "argv": argv,
                     "exit_code": captured["exit_code"],
                     "timed_out": False}
        entry["seconds"] = round(time.monotonic() - t0, 3)
        entry["risk"] = risk["risk"]
        entry["output"] = "" if self.output_cap == 0 else \
            redact_secrets(output[-self.output_cap:])
        self.history.append(entry)
        return entry
