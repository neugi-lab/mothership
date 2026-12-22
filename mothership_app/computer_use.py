"""Experimental computer use: one backend owner, honest detection.

Desktop actions OUTSIDE the browser only. Browser navigation,
click and typing stay with the existing browser-control owner
(loopback CDP drawer, ``browser_control.py``); this module
refuses browser-shaped actions instead of duplicating it.
Screen capture stays with the separate screen-watch opt-in
(no capture provider, redaction not built), so ``screenshot``
is not a capability here either.

A backend exists only when a real desktop tool is detected on
this machine (binary on PATH plus a display/session to act
on). Without one the feature is disabled with the reason
shown -- there is no stub that pretends to move a mouse.
Detected backends shell out with argv only (never a shell),
one bounded subprocess per approved action:

- Linux/X11: ``xdotool`` when ``DISPLAY`` is set.
- Linux/Wayland: ``ydotool`` when ``WAYLAND_DISPLAY`` is set
  (move/click/type subset; its daemon must be running, an
  action that cannot reach it fails and is labelled).
- macOS: ``cliclick`` when installed (no scroll).
- Windows: no desktop backend is bundled in this build.
  SendInput from an unsigned, unproven-on-physical-Windows
  path is not shipped as if it worked; the reason says so.

Every action still needs its own exact-call approval card
(the decision-card owner in ``app_server.py`` mints and
consumes it; this module validates, executes once when told
the card was approved, and returns the Proof receipt data).
The kill switch is latched: engaging it bumps a generation
counter so cards minted before the kill can never execute,
stops an in-flight backend subprocess, and stays engaged
until a human re-arms it. Turning the opt-in OFF does the
same generation bump (pending cards die) without latching.

PARTIAL: no backend here is proven on a physical desktop in
this build. Detection and argv construction are unit-tested;
a fake backend in tests proves approval/kill/proof logic
only and is never evidence of real desktop control.
"""
from __future__ import annotations

import hashlib
import json
import pathlib
import os
import re
import shutil
import subprocess
import sys
import threading
import time

WARNING = (
    "Warning: experimental, not for production. The agent "
    "could misread the screen or act on the wrong element; "
    "every desktop action asks for its own exact-call "
    "approval, and the kill switch stops it immediately.")
DISCLAIMER = (
    "Desktop actions run as your user on your real session "
    "through the detected tool named in the status. Browser "
    "actions stay in browser control; screen capture is not "
    "part of this feature. No backend is proven on a "
    "physical desktop in this build (PARTIAL).")

ACTIONS = ("move", "click", "type", "key", "scroll")
_BROWSER_ACTIONS = ("navigate", "submit", "download",
                    "screenshot", "snapshot", "fill", "press",
                    "wait", "takeover")
_BUTTONS = ("left", "right", "middle")
MAX_COORD = 32767
MAX_TYPE_CHARS = 300
_ACTION_TIMEOUT_S = 10

_KEY_NAMES = frozenset({
    "Return", "Escape", "Tab", "space", "BackSpace",
    "Delete", "Left", "Right", "Up", "Down", "Home", "End",
    "Page_Up", "Page_Down", "Insert",
} | {f"F{i}" for i in range(1, 13)})
_KEY_MODIFIERS = frozenset({"ctrl", "alt", "shift", "super"})
# cliclick key names differ for a few keys.
_CLICLICK_KEYS = {"Return": "return", "Escape": "esc",
                  "space": "space", "BackSpace": "delete",
                  "Delete": "fwd-delete", "Tab": "tab",
                  "Left": "arrow-left", "Right": "arrow-right",
                  "Up": "arrow-up", "Down": "arrow-down",
                  "Home": "home", "End": "end",
                  "Page_Up": "page-up", "Page_Down": "page-down"}


class ComputerUseError(RuntimeError):
    """Refusal/failure with a human reason; ``status`` is the
    HTTP status the app layer should surface, ``ran`` says
    whether a backend subprocess may have acted (uncertain)
    or provably nothing ran."""

    def __init__(self, message, status=409, ran=False):
        super().__init__(message)
        self.status = status
        self.ran = ran


def _coord(value, label):
    if not isinstance(value, int) or isinstance(value, bool) \
            or not 0 <= value <= MAX_COORD:
        raise ComputerUseError(
            f"{label} must be an integer 0..{MAX_COORD}",
            status=400)
    return value


def validate_action(body):
    """Normalise one proposed desktop action or refuse.

    Pure and total: unknown/browser-shaped actions, bad
    coordinates, oversized or control-laden typed text and
    unlisted keys are refused before any card is minted, so
    the exact call a human approves is always well-formed.
    """
    if not isinstance(body, dict):
        raise ComputerUseError(
            "computer-use action must be an object", status=400)
    action = body.get("action")
    if action in _BROWSER_ACTIONS:
        raise ComputerUseError(
            f"{action!r} is not a desktop action: browser "
            "actions belong to experimental browser control "
            "and screen capture to screen watch; computer "
            "use does not duplicate either", status=400)
    if action not in ACTIONS:
        raise ComputerUseError(
            f"action must be one of {ACTIONS}", status=400)
    out = {"action": action}
    if action in ("move", "click", "scroll"):
        out["x"] = _coord(body.get("x"), "x")
        out["y"] = _coord(body.get("y"), "y")
    if action == "click":
        button = body.get("button") or "left"
        if button not in _BUTTONS:
            raise ComputerUseError(
                f"button must be one of {_BUTTONS}", status=400)
        clicks = body.get("clicks") or 1
        if clicks not in (1, 2) or isinstance(clicks, bool):
            raise ComputerUseError(
                "clicks must be 1 or 2", status=400)
        out["button"] = button
        out["clicks"] = clicks
    elif action == "type":
        text = body.get("text")
        if not isinstance(text, str) or not text \
                or len(text) > MAX_TYPE_CHARS:
            raise ComputerUseError(
                f"text must be 1..{MAX_TYPE_CHARS} characters "
                "(the approval card shows it in full)",
                status=400)
        if any(ord(ch) < 0x20 and ch not in "\n\t"
               or ord(ch) == 0x7f for ch in text):
            raise ComputerUseError(
                "text carries control characters; refused",
                status=400)
        out["text"] = text
    elif action == "key":
        key = body.get("key")
        if not isinstance(key, str) or not key \
                or len(key) > 40:
            raise ComputerUseError(
                "key must be a short key name", status=400)
        parts = key.split("+")
        mods, name = parts[:-1], parts[-1]
        if any(m not in _KEY_MODIFIERS for m in mods) \
                or len(set(mods)) != len(mods):
            raise ComputerUseError(
                f"key modifiers must be from "
                f"{sorted(_KEY_MODIFIERS)}", status=400)
        if name not in _KEY_NAMES and not (
                len(name) == 1 and name.isascii()
                and name.isalnum()):
            raise ComputerUseError(
                f"key name {name!r} is not allowlisted",
                status=400)
        out["key"] = "+".join([*mods, name])
    elif action == "scroll":
        dy = body.get("dy")
        if not isinstance(dy, int) or isinstance(dy, bool) \
                or dy == 0 or abs(dy) > 20:
            raise ComputerUseError(
                "dy must be a non-zero integer -20..20",
                status=400)
        out["dy"] = dy
    return out


def action_summary(action):
    """One-line exact summary for the approval card detail.
    Typed text rides in full (capped at mint) so the human
    approves what will actually be typed."""
    kind = action["action"]
    if kind == "move":
        return f"move mouse to ({action['x']}, {action['y']})"
    if kind == "click":
        return (f"{action['button']} click x{action['clicks']} "
                f"at ({action['x']}, {action['y']})")
    if kind == "type":
        return f"type text: {action['text']!r}"
    if kind == "key":
        return f"press key {action['key']}"
    return (f"scroll dy={action['dy']} at "
            f"({action['x']}, {action['y']})")


def action_hash(action):
    """Hash of the exact normalised action. Typed text is
    bound by hash in receipts/views, never copied there."""
    return hashlib.sha256(json.dumps(
        action, sort_keys=True).encode()).hexdigest()


# ------------------------------------------------------------------
# Backends (detected, argv-only, one subprocess per action)
# ------------------------------------------------------------------

class _ArgvBackend:
    """Shared runner: bounded Popen, killable in flight."""

    name = "argv"
    capabilities = ACTIONS

    def __init__(self, exe, environ=None):
        self.exe = exe
        self._environ = dict(environ or {})
        self._lock = threading.Lock()
        self._proc = None

    def argv_for(self, action):  # pragma: no cover - overridden
        raise NotImplementedError

    def _env(self):
        keep = ("DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY",
                "XDG_RUNTIME_DIR", "HOME", "PATH", "LANG")
        env = {k: self._environ[k] for k in keep
               if self._environ.get(k)}
        env.setdefault("PATH", "/usr/local/bin:/usr/bin:/bin")
        return env

    def execute(self, action):
        argv = self.argv_for(action)
        started = time.monotonic()
        try:
            proc = subprocess.Popen(
                argv, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, env=self._env())
        except OSError as exc:
            raise ComputerUseError(
                f"desktop backend {self.name} could not "
                f"start {argv[0]}: {exc}", ran=False) from exc
        with self._lock:
            self._proc = proc
        try:
            out, err = proc.communicate(
                timeout=_ACTION_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise ComputerUseError(
                f"desktop backend {self.name} timed out "
                f"after {_ACTION_TIMEOUT_S}s; the action may "
                "have partially landed", ran=True) from None
        finally:
            with self._lock:
                self._proc = None
        if proc.returncode != 0:
            raise ComputerUseError(
                f"desktop backend {self.name} exited "
                f"{proc.returncode}: "
                + err.decode("utf-8", "replace")[:200],
                ran=True)
        return {"backend": self.name,
                "exit_code": proc.returncode,
                "duration_ms": int(
                    (time.monotonic() - started) * 1000),
                "stdout_sha256": hashlib.sha256(out).hexdigest()}

    def stop(self):
        with self._lock:
            proc = self._proc
        if proc is not None and proc.poll() is None:
            proc.kill()
            return True
        return False


class XdotoolBackend(_ArgvBackend):
    name = "xdotool (Linux/X11)"
    capabilities = ACTIONS

    def argv_for(self, action):
        exe, kind = self.exe, action["action"]
        if kind == "move":
            return [exe, "mousemove", "--sync",
                    str(action["x"]), str(action["y"])]
        if kind == "click":
            button = {"left": "1", "middle": "2",
                      "right": "3"}[action["button"]]
            return [exe, "mousemove", "--sync",
                    str(action["x"]), str(action["y"]),
                    "click", "--repeat",
                    str(action["clicks"]), button]
        if kind == "type":
            return [exe, "type", "--clearmodifiers",
                    "--delay", "0", "--", action["text"]]
        if kind == "key":
            return [exe, "key", "--clearmodifiers",
                    action["key"]]
        button = "4" if action["dy"] < 0 else "5"
        return [exe, "mousemove", "--sync",
                str(action["x"]), str(action["y"]),
                "click", "--repeat",
                str(abs(action["dy"])), button]


class YdotoolBackend(_ArgvBackend):
    # Subset on purpose: ydotool key needs evdev codes and
    # scroll has no direct verb; refusing beats guessing.
    name = "ydotool (Linux/Wayland)"
    capabilities = ("move", "click", "type")

    def argv_for(self, action):
        exe, kind = self.exe, action["action"]
        if kind == "move":
            return [exe, "mousemove", "--absolute",
                    "-x", str(action["x"]),
                    "-y", str(action["y"])]
        if kind == "click":
            code = {"left": "0xC0", "right": "0xC1",
                    "middle": "0xC2"}[action["button"]]
            argv = [exe, "mousemove", "--absolute",
                    "-x", str(action["x"]),
                    "-y", str(action["y"]), "click", code]
            if action["clicks"] == 2:
                argv += ["click", code]
            return argv
        if kind == "type":
            return [exe, "type", "--", action["text"]]
        raise ComputerUseError(
            f"{kind} is not supported by the ydotool "
            "backend (move/click/type only)", status=400)


class CliclickBackend(_ArgvBackend):
    name = "cliclick (macOS)"
    capabilities = ("move", "click", "type", "key")

    def argv_for(self, action):
        exe, kind = self.exe, action["action"]
        if kind == "move":
            return [exe, f"m:{action['x']},{action['y']}"]
        if kind == "click":
            if action["button"] == "middle":
                raise ComputerUseError(
                    "middle click is not supported by the "
                    "cliclick backend", status=400)
            verb = "rc" if action["button"] == "right" \
                else "dc" if action["clicks"] == 2 else "c"
            return [exe, f"{verb}:{action['x']},{action['y']}"]
        if kind == "type":
            return [exe, f"t:{action['text']}"]
        if kind == "key":
            parts = action["key"].split("+")
            mods, name = parts[:-1], parts[-1]
            if mods:
                raise ComputerUseError(
                    "modified keys are not supported by the "
                    "cliclick backend", status=400)
            mapped = _CLICLICK_KEYS.get(
                name, name.lower() if len(name) == 1 else None)
            if mapped is None:
                raise ComputerUseError(
                    f"key {name!r} is not supported by the "
                    "cliclick backend", status=400)
            return [exe, f"kp:{mapped}"]
        raise ComputerUseError(
            "scroll is not supported by the cliclick "
            "backend", status=400)


class UnavailableBackend:
    """No detected desktop tool: disabled, with the reason.
    Executing through it is a refusal, never a fake success."""

    name = None
    capabilities = ()

    def __init__(self, reason):
        self.reason = reason

    def execute(self, action):
        raise ComputerUseError(self.reason, ran=False)

    def stop(self):
        return False


def detect_backend(platform=None, environ=None, which=None):
    """Detect a real desktop backend or explain its absence.

    ``platform``/``environ``/``which`` are injectable so the
    detection logic is unit-testable on any host; production
    passes nothing and gets this machine's truth.
    """
    platform = sys.platform if platform is None else platform
    environ = os.environ if environ is None else environ
    which = shutil.which if which is None else which
    if platform.startswith("linux"):
        if environ.get("WAYLAND_DISPLAY"):
            exe = which("ydotool")
            if exe:
                return YdotoolBackend(exe, environ)
            return UnavailableBackend(
                "Wayland session detected but ydotool is not "
                "installed; no desktop backend is bundled, "
                "so computer use stays effectively OFF")
        if environ.get("DISPLAY"):
            exe = which("xdotool")
            if exe:
                return XdotoolBackend(exe, environ)
            return UnavailableBackend(
                "X11 display detected but xdotool is not "
                "installed; no desktop backend is bundled, "
                "so computer use stays effectively OFF")
        return UnavailableBackend(
            "no graphical session detected (DISPLAY and "
            "WAYLAND_DISPLAY are unset, headless host); "
            "computer use stays effectively OFF")
    if platform == "darwin":
        exe = which("cliclick")
        if exe:
            return CliclickBackend(exe, environ)
        return UnavailableBackend(
            "cliclick is not installed on this Mac; no "
            "desktop backend is bundled, so computer use "
            "stays effectively OFF (Accessibility permission "
            "would also be required)")
    if platform == "win32":
        return UnavailableBackend(
            "no Windows desktop backend is bundled in this "
            "build; a SendInput path is unproven on physical "
            "Windows and is not shipped as if it worked, so "
            "computer use stays effectively OFF on Windows")
    return UnavailableBackend(
        f"no desktop backend for platform {platform!r}; "
        "computer use stays effectively OFF")


# ------------------------------------------------------------------
# Service: opt-in + kill switch + one approved execution
# ------------------------------------------------------------------

class ComputerUseService:
    """Gate state for computer use. ``enabled`` reads the
    human's recorded opt-in; the backend is detected lazily
    once (injectable for tests, where a fake is labelled as
    test logic only, never desktop evidence)."""

    def __init__(self, enabled, backend=None,
                 state_path=None):
        self._enabled = enabled
        self._backend = backend
        self._lock = threading.Lock()
        self._killed = False
        self._generation = 0
        self._last_receipt = None
        # Audit v0.10.21 A3: the latch survives restart,
        # like organism/fleet.  Corrupt state fails closed
        # (killed) until a human re-arms.
        self._state_path = (pathlib.Path(state_path)
                            if state_path else None)
        if self._state_path and self._state_path.exists():
            try:
                data = json.loads(
                    self._state_path.read_text(
                        encoding="utf-8"))
                self._killed = bool(data["killed"])
                self._generation = int(data["generation"])
            except Exception:
                self._killed = True

    def _save_latch(self):
        if not self._state_path:
            return
        self._state_path.parent.mkdir(
            parents=True, exist_ok=True)
        tmp = self._state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(
            {"killed": self._killed,
             "generation": self._generation}),
            encoding="utf-8", newline="\n")
        tmp.replace(self._state_path)

    def backend(self):
        if self._backend is None:
            self._backend = detect_backend()
        return self._backend

    @property
    def generation(self):
        with self._lock:
            return self._generation

    @property
    def killed(self):
        with self._lock:
            return self._killed

    def status(self):
        backend = self.backend()
        available = backend.name is not None
        opt_in = bool(self._enabled())
        killed = self.killed
        effective = opt_in and available and not killed
        if effective:
            reason = ""
        elif killed:
            reason = ("kill switch engaged; re-arm it in "
                      "Settings before any desktop action")
        elif not opt_in:
            reason = "opt-in is OFF (default)"
            if not available:
                reason += "; " + backend.reason
        else:
            reason = backend.reason
        return {
            "available": available,
            "provider": backend.name,
            "opt_in": opt_in,
            "effective": effective,
            "reason": reason,
            "capabilities": list(backend.capabilities),
            "backend_reason": getattr(backend, "reason", ""),
            "kill_switch": {"engaged": killed,
                            "generation": self.generation},
            "warning": WARNING,
            "disclaimer": DISCLAIMER,
            "last_receipt": self._last_receipt,
            "label": "PARTIAL: detected-tool desktop actions "
                     "behind exact-call approval; unproven "
                     "on a physical desktop in this build"}

    def check_proposable(self, action):
        """Refuse before minting when nothing could run:
        opt-in OFF, kill engaged, no backend, or the backend
        cannot do this action. Returns the generation the
        card must bind."""
        status = self.status()
        if not status["opt_in"]:
            raise ComputerUseError(
                "experimental computer use is OFF (default); "
                "turn it on in Settings first")
        if status["kill_switch"]["engaged"]:
            raise ComputerUseError(
                "computer-use kill switch is engaged; "
                "re-arm it in Settings first")
        if not status["available"]:
            raise ComputerUseError(status["reason"])
        if action["action"] not in status["capabilities"]:
            raise ComputerUseError(
                f"{action['action']} is not supported by "
                f"the {status['provider']} backend "
                f"(capabilities: "
                f"{', '.join(status['capabilities'])})",
                status=400)
        return status["kill_switch"]["generation"]

    def execute_approved(self, action, generation):
        """Run one action whose exact-call card was approved.

        Re-checks opt-in, kill latch and generation at run
        time: a kill (or opt-in OFF) after minting means the
        approval no longer authorises anything. Returns the
        Proof receipt (hash-bound, typed text never copied).
        """
        status = self.status()
        if not status["opt_in"]:
            raise ComputerUseError(
                "experimental computer use was turned OFF "
                "after approval; nothing ran", ran=False)
        if status["kill_switch"]["engaged"] \
                or generation != status["kill_switch"][
                    "generation"]:
            raise ComputerUseError(
                "computer-use kill switch engaged after "
                "approval; nothing ran", ran=False)
        if not status["available"]:
            raise ComputerUseError(status["reason"],
                                   ran=False)
        backend = self.backend()
        result = backend.execute(action)
        receipt = {
            "backend": result.get("backend") or backend.name,
            "action": action["action"],
            "action_sha256": action_hash(action),
            "exit_code": result.get("exit_code"),
            "duration_ms": result.get("duration_ms"),
            "stdout_sha256": result.get("stdout_sha256"),
            "generation": generation,
            "ts": int(time.time()),
            "label": "desktop action executed once after "
                     "exact-call approval"}
        with self._lock:
            self._last_receipt = receipt
        return receipt

    def engage_kill(self):
        """Latch the kill switch: bump generation (minted
        cards die), stop any in-flight backend subprocess."""
        with self._lock:
            self._killed = True
            self._generation += 1
            generation = self._generation
            self._save_latch()
        stopped = self.backend().stop()
        return {"engaged": True, "generation": generation,
                "stopped_in_flight": bool(stopped)}

    def rearm(self):
        """Human re-arm. Generation stays bumped, so cards
        minted before the kill stay dead either way."""
        with self._lock:
            self._killed = False
            generation = self._generation
            self._save_latch()
        return {"engaged": False, "generation": generation}

    def stop_for_opt_out(self):
        """Opt-in turned OFF: pending cards die (generation
        bump) and in-flight work stops, without latching
        the kill switch for the next opt-in."""
        with self._lock:
            self._generation += 1
            self._save_latch()
        return self.backend().stop()
