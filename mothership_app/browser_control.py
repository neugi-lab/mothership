"""Real browser control over loopback CDP (experimental).

Stdlib only. Two provider shapes, both loopback-only:

- attach: NEUGI_BROWSER_CDP_URL points at a Chromium the user
  started with --remote-debugging-port on 127.0.0.1. We drive
  its first page target and never kill that browser.
- launch: a local Chromium/Chrome/headless-shell binary is
  found (NEUGI_BROWSER_BIN, PATH, or the Playwright browser
  cache) and started headless with a profile under the app
  home, CDP bound to 127.0.0.1 on an OS-chosen port.

Actions are real CDP: Page.navigate, Input.dispatchMouseEvent
at the element's measured centre, Input.insertText after a
real focus click, Page.captureScreenshot. Page content is
untrusted data: evaluate results are returned as text/state,
never executed by the app.

Takeover: mode is "agent" or "takeover", one exclusive
input owner at a time, enforced here (not only in the app
layer): agent navigate/history/click/type are refused while
the human has taken over, and manual driving is refused
until takeover. Human input lands in the same page/session
(human_click by screenshot ratio, human_type, human_key);
its content is never written to the action log, only a
running count per kind. Resume hands the same page back to
the agent with no renavigation. Approval for external
agent actions lives in app_server.
"""
import base64
import hashlib
import json
import math
import os
import platform
import pathlib
import secrets
import shutil
import socket
import struct
import subprocess
import threading
import time
import urllib.request
from urllib.parse import urlparse

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
VIEWPORT = (1280, 800)
# Keys a human may send as keys (not text): name ->
# (CDP key, code, windowsVirtualKeyCode). Printable text
# goes through human_type / Input.insertText instead, so
# no arbitrary key chords can be smuggled through here.
HUMAN_KEYS = {
    "Enter": ("Enter", "Enter", 13),
    "Tab": ("Tab", "Tab", 9),
    "Escape": ("Escape", "Escape", 27),
    "Backspace": ("Backspace", "Backspace", 8),
    "Delete": ("Delete", "Delete", 46),
    "ArrowUp": ("ArrowUp", "ArrowUp", 38),
    "ArrowDown": ("ArrowDown", "ArrowDown", 40),
    "ArrowLeft": ("ArrowLeft", "ArrowLeft", 37),
    "ArrowRight": ("ArrowRight", "ArrowRight", 39),
    "Home": ("Home", "Home", 36),
    "End": ("End", "End", 35),
    "PageUp": ("PageUp", "PageUp", 33),
    "PageDown": ("PageDown", "PageDown", 34),
    "Space": (" ", "Space", 32),
}


class BrowserError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def is_external_url(url):
    """True for http(s) beyond this machine."""
    try:
        parsed = urlparse(url or "")
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and (
        (parsed.hostname or "") not in LOOPBACK_HOSTS)


def validate_navigate_url(url):
    if not isinstance(url, str) or not url.strip():
        raise BrowserError("url must be non-empty text")
    url = url.strip()
    if len(url) > 200_000:
        raise BrowserError("url is too long")
    parsed = urlparse(url)
    if parsed.scheme in ("http", "https"):
        if not parsed.hostname:
            raise BrowserError("url has no host")
        return url
    if parsed.scheme == "about" and url == "about:blank":
        return url
    if parsed.scheme == "data" and url.startswith(
            "data:text/html"):
        return url
    raise BrowserError(
        "only http(s), about:blank and data:text/html pages "
        "can be opened; file:, chrome: and javascript: are "
        "refused")


def _windows_browser_candidates(environ):
    """Installed Chromium paths on Windows (Chrome is rarely
    on PATH there; the desktop shell finds it by path, and
    browser control must too -- reaudit 20 Dec 2026)."""
    roots = []
    for var in ("PROGRAMFILES", "PROGRAMFILES(X86)",
                "LOCALAPPDATA"):
        value = (environ.get(var) or "").strip()
        if value:
            roots.append(value)
    if not roots:  # env stripped: standard install roots
        roots = [r"C:\Program Files",
                 r"C:\Program Files (x86)"]
    tails = (
        r"Google\Chrome\Application\chrome.exe",
        r"Microsoft\Edge\Application\msedge.exe",
        r"BraveSoftware\Brave-Browser\Application\brave.exe",
        r"Chromium\Application\chrome.exe",
    )
    return [root.rstrip("\\/") + "\\" + tail
            for tail in tails for root in roots]


def _registry_browser_candidates():
    """HKLM/HKCU App Paths for chrome.exe / msedge.exe."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive in (winreg.HKEY_CURRENT_USER,
                 winreg.HKEY_LOCAL_MACHINE):
        for exe in ("chrome.exe", "msedge.exe", "brave.exe"):
            key = ("SOFTWARE\\Microsoft\\Windows\\"
                   "CurrentVersion\\App Paths\\" + exe)
            try:
                with winreg.OpenKey(hive, key) as handle:
                    value, _ = winreg.QueryValueEx(handle, None)
            except OSError:
                continue
            if value:
                found.append(str(value))
    return found


def discover_browser_binary(environ=None, system=None,
                            which=shutil.which, exists=None):
    """Local Chromium binary or None. Never a remote one."""
    environ = os.environ if environ is None else environ
    system = system or platform.system()
    exists = exists or (
        lambda p: pathlib.Path(p).is_file()
        and os.access(p, os.X_OK))
    env = (environ.get("NEUGI_BROWSER_BIN") or "").strip()
    if env:
        path = pathlib.Path(env).expanduser()
        return str(path) if exists(str(path)) else None
    for name in ("chromium", "chromium-browser",
                 "google-chrome", "google-chrome-stable",
                 "chrome", "chrome.exe", "msedge",
                 "msedge.exe", "brave", "brave.exe",
                 "headless_shell", "chrome-headless-shell"):
        found = which(name)
        if found:
            return found
    candidates = []
    if system == "Windows":
        candidates += _windows_browser_candidates(environ)
        candidates += _registry_browser_candidates()
    elif system == "Darwin":
        candidates += [
            "/Applications/Google Chrome.app/Contents/MacOS/"
            "Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/"
            "Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/"
            "Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
    for candidate in candidates:
        if exists(candidate):
            return candidate
    cache = pathlib.Path.home() / ".cache" / "ms-playwright"
    patterns = (
        "chromium-*/chrome-linux64/chrome",
        "chromium-*/chrome-linux/chrome",
        "chromium-*/chrome-win/chrome.exe",
        "chromium-*/chrome-mac/Chromium.app/Contents/MacOS/"
        "Chromium",
        "chromium_headless_shell-*/"
        "chrome-headless-shell-linux64/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-linux/headless_shell",
        "chromium_headless_shell-*/chrome-win/"
        "headless_shell.exe",
    )
    for pattern in patterns:
        hits = sorted(cache.glob(pattern), reverse=True)
        for hit in hits:
            if hit.is_file() and os.access(hit, os.X_OK):
                return str(hit)
    return None


def _http_json(url, method="GET", timeout=3.0):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(1_000_000)
    return json.loads(raw or b"null")


class _WebSocket:
    """Minimal RFC6455 client: enough for CDP text frames."""

    def __init__(self, url, timeout=10.0):
        parsed = urlparse(url)
        if parsed.scheme != "ws" or (
                parsed.hostname or "") not in LOOPBACK_HOSTS:
            raise BrowserError(
                "CDP websocket must be ws loopback", 403)
        self.sock = socket.create_connection(
            (parsed.hostname, parsed.port), timeout=timeout)
        self.sock.settimeout(timeout)
        self._buf = b""
        key = base64.b64encode(secrets.token_bytes(16)).decode()
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        request = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {parsed.hostname}:{parsed.port}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(request.encode())
        head = self._read_until(b"\r\n\r\n")
        status = head.split(b"\r\n", 1)[0]
        if b" 101" not in status:
            raise BrowserError(
                f"CDP websocket upgrade refused: {status!r}",
                502)
        accept = base64.b64encode(hashlib.sha1(
            (key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11")
            .encode()).digest()).decode()
        if accept.encode() not in head:
            raise BrowserError(
                "CDP websocket accept key mismatch", 502)
        # The handshake timeout must not outlive the
        # handshake: left in place, recv() raised
        # TimeoutError after 10s without CDP traffic and
        # killed the reader thread, so any page slower
        # than 10s (or any idle drawer) reported "CDP
        # connection lost" while the browser was fine.
        # The reader thread blocks here for the life of
        # the session; close() shuts the socket down.
        self.sock.settimeout(None)
        self._send_lock = threading.Lock()

    def _read_until(self, marker):
        while marker not in self._buf:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise BrowserError("CDP socket closed", 502)
            self._buf += chunk
        head, self._buf = self._buf.split(marker, 1)
        return head

    def _read_exact(self, count):
        while len(self._buf) < count:
            chunk = self.sock.recv(262144)
            if not chunk:
                raise BrowserError("CDP socket closed", 502)
            self._buf += chunk
        out, self._buf = self._buf[:count], self._buf[count:]
        return out

    def send_text(self, text):
        payload = text.encode()
        mask = secrets.token_bytes(4)
        header = bytearray([0x81])
        size = len(payload)
        if size < 126:
            header.append(0x80 | size)
        elif size < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", size)
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", size)
        masked = bytes(b ^ mask[i % 4]
                       for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(bytes(header) + mask + masked)

    def _send_pong(self, payload):
        mask = secrets.token_bytes(4)
        masked = bytes(b ^ mask[i % 4]
                       for i, b in enumerate(payload))
        with self._send_lock:
            self.sock.sendall(
                bytes([0x8A, 0x80 | len(payload)]) + mask
                + masked)

    def recv_text(self):
        """One complete text message (fragments joined)."""
        parts = []
        while True:
            first, second = self._read_exact(2)
            fin = first & 0x80
            opcode = first & 0x0F
            masked = second & 0x80
            size = second & 0x7F
            if size == 126:
                size = struct.unpack(
                    ">H", self._read_exact(2))[0]
            elif size == 127:
                size = struct.unpack(
                    ">Q", self._read_exact(8))[0]
            mask = self._read_exact(4) if masked else None
            payload = self._read_exact(size) if size else b""
            if mask:
                payload = bytes(
                    b ^ mask[i % 4]
                    for i, b in enumerate(payload))
            if opcode == 0x9:      # ping
                self._send_pong(payload)
                continue
            if opcode == 0x8:      # close
                raise BrowserError("CDP websocket closed", 502)
            if opcode in (0x1, 0x2, 0x0):
                parts.append(payload)
                if fin:
                    return b"".join(parts).decode(
                        "utf-8", "replace")

    def close(self):
        # shutdown first: the reader thread is blocked in
        # recv() with no timeout and close() alone does
        # not reliably wake it.
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass  # already dead: close() below still runs
        try:
            self.sock.close()
        except OSError:
            pass  # idempotent close; nothing to release


class _CDP:
    """One CDP websocket. Slots are [Event, messages,
    method]; _lock guards _pending/_event_waiters/_dead
    so the reader thread and callers cannot race a
    registration against a delivery or a death."""

    def __init__(self, ws_url):
        self.ws = _WebSocket(ws_url)
        self._next_id = 0
        self._lock = threading.Lock()
        self._pending = {}
        self._event_waiters = {}
        self._dead = None
        self._reader = threading.Thread(
            target=self._read_loop, daemon=True)
        self._reader.start()

    def _fail(self, exc):
        """Socket died: wake every waiter now, including
        event waiters, instead of leaving navigate to
        sit out its full load-event timeout on a corpse
        and then report the old page as success."""
        with self._lock:
            if self._dead is None:
                self._dead = exc
            slots = list(self._pending.values())
            for waiters in self._event_waiters.values():
                slots += waiters
            self._pending.clear()
            self._event_waiters.clear()
        for slot in slots:
            slot[0].set()

    def _read_loop(self):
        try:
            while True:
                message = json.loads(self.ws.recv_text())
                msg_id = message.get("id")
                if msg_id is None:
                    # CDP event (Page.loadEventFired etc.):
                    # wake anyone waiting on it instead of
                    # dropping it and polling evaluate in a
                    # destroyed execution context, which hung
                    # navigate on the reaudit machine.
                    with self._lock:
                        waiters = self._event_waiters.pop(
                            message.get("method"), [])
                    for slot in waiters:
                        slot[1].append(message)
                        slot[0].set()
                    continue
                with self._lock:
                    slot = self._pending.pop(msg_id, None)
                if slot is not None:
                    slot[1].append(message)
                    slot[0].set()
        except Exception as exc:  # socket died: fail waiters
            self._fail(exc)

    def call(self, method, params=None, timeout=20.0):
        with self._lock:
            if self._dead is not None:
                raise BrowserError(
                    f"CDP connection lost ({self._dead})",
                    502)
            self._next_id += 1
            msg_id = self._next_id
            slot = [threading.Event(), [], method]
            self._pending[msg_id] = slot
        try:
            self.ws.send_text(json.dumps(
                {"id": msg_id, "method": method,
                 "params": params or {}}))
        except Exception as exc:
            # A failed send means the socket is gone; mark
            # it dead so the next action reattaches instead
            # of every call failing one by one, and do not
            # leak the pending slot.
            with self._lock:
                self._pending.pop(msg_id, None)
            self._fail(exc)
            raise BrowserError(
                f"CDP connection lost ({exc})", 502) from None
        if not slot[0].wait(timeout):
            with self._lock:
                self._pending.pop(msg_id, None)
            raise BrowserError(
                f"CDP {method} timed out after {timeout}s; "
                "the browser may still finish it", 504)
        if not slot[1]:
            raise BrowserError(
                f"CDP connection lost ({self._dead})", 502)
        message = slot[1][0]
        if "error" in message:
            raise BrowserError(
                f"CDP {method} failed: "
                f"{message['error'].get('message', message['error'])}",
                502)
        return message.get("result") or {}

    def expect_event(self, method):
        """Register before the triggering call; returns a
        slot to wait on. One-shot, like a promise. The
        slot must be consumed by wait_event/discard_event
        or it would swallow a later page's event."""
        slot = [threading.Event(), [], method]
        with self._lock:
            if self._dead is not None:
                slot[0].set()
            else:
                self._event_waiters.setdefault(
                    method, []).append(slot)
        return slot

    def event_fired(self, slot):
        return bool(slot and slot[1])

    def discard_event(self, slot):
        if not slot:
            return
        with self._lock:
            waiters = self._event_waiters.get(slot[2]) or []
            if slot in waiters:
                waiters.remove(slot)
            if not waiters:
                self._event_waiters.pop(slot[2], None)

    def wait_event(self, slot, timeout):
        """True only if the event actually arrived; a
        death wakeup or a timeout is False, and either
        way the slot is unregistered."""
        slot[0].wait(timeout)
        self.discard_event(slot)
        return bool(slot[1])

    def close(self):
        self.ws.close()


class BrowserController:
    """One page target, agent/takeover mode, action log."""

    def __init__(self, home):
        self.home = pathlib.Path(home)
        self.mode = "agent"        # or "takeover"
        self._cdp = None
        self._proc = None
        self._launched = False
        self._provider = None      # cdp-attach | cdp-launched
        self._binary = None
        self._browser_name = None
        self._url = None
        self._title = None
        self._base = None       # loopback CDP http base
        self._target_id = None  # page target we own
        self._can_back = False
        self._can_forward = False
        self._log = []
        # Human takeover input is counted, never recorded:
        # no text, key name or click position enters the
        # log, status or any return value.
        self._human_input_counts = {
            "click": 0, "type": 0, "key": 0}
        self._lock = threading.RLock()

    # -- lifecycle -------------------------------------------
    def provider_status(self):
        """Cheap, honest: can a browser be driven at all?"""
        url = (os.environ.get("NEUGI_BROWSER_CDP_URL")
               or "").strip()
        if url:
            parsed = urlparse(url)
            if parsed.scheme != "http" or (
                    parsed.hostname or "") not in LOOPBACK_HOSTS:
                return {"available": False, "provider": None,
                        "reason": "NEUGI_BROWSER_CDP_URL must "
                                  "be http loopback; refused "
                                  "without probing"}
            try:
                payload = _http_json(
                    url.rstrip("/") + "/json/version",
                    timeout=0.7)
                browser = str(payload.get("Browser") or "")
                return {"available": bool(browser),
                        "provider": "cdp-attach",
                        "browser": browser[:120],
                        "reason": "" if browser else
                        "CDP endpoint answered without a "
                        "Browser identity"}
            except Exception as exc:
                return {"available": False, "provider": None,
                        "reason": "CDP endpoint did not answer "
                                  f"({type(exc).__name__}); "
                                  "start the browser with "
                                  "--remote-debugging-port or "
                                  "unset NEUGI_BROWSER_CDP_URL "
                                  "to launch a local Chromium"}
        binary = discover_browser_binary()
        if binary:
            return {"available": True,
                    "provider": "cdp-launched",
                    "browser": pathlib.Path(binary).name,
                    "reason": "local Chromium found; the app "
                              "launches it headless on "
                              "loopback CDP when you start "
                              "the browser drawer"}
        return {"available": False, "provider": None,
                "reason": "no local Chromium binary found and "
                          "no NEUGI_BROWSER_CDP_URL loopback "
                          "endpoint configured"}

    @property
    def running(self):
        return self._cdp is not None and self._cdp._dead is None

    def status(self):
        return {
            "running": self.running,
            "mode": self.mode,
            "takeover": self.mode == "takeover",
            "provider": self._provider,
            "browser": self._browser_name,
            "url": self._url,
            "title": self._title,
            "can_back": self._can_back,
            "can_forward": self._can_forward,
            "session_persistent": True,
            "external": is_external_url(self._url or ""),
            "human_input_counts": dict(
                self._human_input_counts),
            "log": list(self._log[-12:]),
            "label": (
                "Browser is live over loopback CDP; "
                + ("you have taken over: click the "
                   "screenshot or type in the drawer to "
                   "drive this page yourself; your input "
                   "is counted, never logged, and agent "
                   "actions are paused until you resume."
                   if self.mode == "takeover" else
                   "agent may navigate/click/type; external "
                   "actions ask approval first.")
                if self.running else
                "Browser not started. Starting launches a "
                "local headless Chromium (or attaches to "
                "your loopback CDP endpoint); nothing is "
                "loaded until you navigate."),
        }

    def _note(self, source, action, detail):
        self._log.append({
            "at": int(time.time()), "source": source,
            "action": action, "detail": str(detail)[:200]})
        self._log = self._log[-50:]

    def start(self, source="manual"):
        with self._lock:
            if self.running:
                return self.status()
            self._close_locked(kill=True)
            url = (os.environ.get("NEUGI_BROWSER_CDP_URL")
                   or "").strip()
            try:
                if url:
                    self._attach(url)
                else:
                    self._launch()
                self._enable_page()
                self._refresh_state()
            except Exception:
                # Never leave a half-live session behind:
                # a CDP whose Page.enable failed would make
                # the next start() return early (running)
                # with load events silently never delivered.
                self._close_locked(kill=True)
                raise
            self._note(source, "start",
                       self._browser_name or self._provider)
            return self.status()

    def _enable_page(self, timeout=10):
        self._cdp.call("Page.enable", timeout=timeout)
        self._cdp.call("Runtime.enable", timeout=timeout)
        try:
            self._cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": VIEWPORT[0],
                 "height": VIEWPORT[1],
                 "deviceScaleFactor": 1, "mobile": False},
                timeout=timeout)
        except BrowserError:
            # Attach mode on a real window may refuse the
            # override; human_click scales by the live
            # viewport, so this is not fatal.
            pass

    def _attach(self, url):
        parsed = urlparse(url)
        if parsed.scheme != "http" or (
                parsed.hostname or "") not in LOOPBACK_HOSTS:
            raise BrowserError(
                "NEUGI_BROWSER_CDP_URL must be http loopback",
                403)
        base = url.rstrip("/")
        try:
            version = _http_json(base + "/json/version")
            targets = _http_json(base + "/json/list")
        except Exception as exc:
            raise BrowserError(
                f"CDP endpoint did not answer "
                f"({type(exc).__name__})", 502) from None
        page = next(
            (t for t in targets if t.get("type") == "page"
             and t.get("webSocketDebuggerUrl")), None)
        if page is None:
            page = _http_json(
                base + "/json/new?about:blank", method="PUT")
        self._cdp = _CDP(page["webSocketDebuggerUrl"])
        self._base = base
        self._target_id = page.get("id")
        self._provider = "cdp-attach"
        self._launched = False
        self._browser_name = str(
            version.get("Browser") or "Chromium")[:120]

    def _launch(self):
        binary = discover_browser_binary()
        if not binary:
            raise BrowserError(
                "no local Chromium binary found; install "
                "Chromium/Chrome or set NEUGI_BROWSER_BIN / "
                "NEUGI_BROWSER_CDP_URL (loopback)", 503)
        profile = self.home / "browser-profile"
        profile.mkdir(parents=True, exist_ok=True)
        # Explicit free port + poll /json/version. The old
        # --remote-debugging-port=0 + DevToolsActivePort file
        # read never completed on the reaudit Windows machine
        # (Chrome launched, port file unread within 20s);
        # an explicit loopback port is observable directly.
        last_error = None
        for attempt in (1, 2):
            for stale in ("DevToolsActivePort", "SingletonLock",
                          "SingletonSocket", "SingletonCookie"):
                (profile / stale).unlink(missing_ok=True)
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            args = [
                binary,
                "--remote-debugging-address=127.0.0.1",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check",
                "--disable-gpu", "--no-sandbox",
                "--disable-dev-shm-usage", "--mute-audio",
                f"--window-size={VIEWPORT[0]},{VIEWPORT[1]}",
            ]
            if "headless" not in pathlib.Path(binary).name:
                args.append("--headless=new")
            args.append("about:blank")
            log_path = profile / "browser-launch.log"
            log_handle = open(log_path, "wb")
            kwargs = {}
            if os.name == "nt":
                kwargs["creationflags"] = getattr(
                    subprocess, "CREATE_NO_WINDOW", 0)
            try:
                self._proc = subprocess.Popen(
                    args, stdout=log_handle,
                    stderr=log_handle, **kwargs)
            finally:
                log_handle.close()
            base = f"http://127.0.0.1:{port}"
            deadline = time.monotonic() + 20
            version = None
            while time.monotonic() < deadline:
                if self._proc.poll() is not None:
                    break
                try:
                    version = _http_json(
                        base + "/json/version", timeout=1.0)
                    break
                except Exception:
                    time.sleep(0.15)
            if version is not None:
                break
            tail = ""
            try:
                tail = log_path.read_text(
                    errors="replace")[-400:].strip()
            except OSError:
                pass  # log tail is best-effort diagnostics
            exited = self._proc.poll()
            last_error = BrowserError(
                "local Chromium did not answer loopback CDP "
                f"on port {port} within 20s"
                + (f" (exited code {exited})"
                   if exited is not None else "")
                + (f"; browser log tail: {tail}" if tail
                   else ""), 504)
            self._launched = True  # so close kills the proc
            self._close_locked(kill=True)
        else:
            raise last_error
        try:
            targets = _http_json(base + "/json/list")
            page = next(
                (t for t in targets if t.get("type") == "page"
                 and t.get("webSocketDebuggerUrl")), None)
            if page is None:
                page = _http_json(
                    base + "/json/new?about:blank",
                    method="PUT")
        except Exception as exc:
            self._launched = True
            self._close_locked(kill=True)
            raise BrowserError(
                "CDP answered /json/version but no page "
                f"target could be opened ({exc})", 502) from None
        # Mark launched before connecting so a failed
        # websocket cannot leak the Chromium process.
        self._launched = True
        self._cdp = _CDP(page["webSocketDebuggerUrl"])
        self._base = base
        self._target_id = page.get("id")
        self._provider = "cdp-launched"
        self._binary = binary
        self._browser_name = str(
            version.get("Browser") or
            pathlib.Path(binary).name)[:120]

    def _close_locked(self, kill=False):
        if self._cdp is not None:
            self._cdp.close()
            self._cdp = None
        if kill and self._launched and self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            self._proc = None
            self._launched = False
        self._provider = None
        self._target_id = None
        self._url = None
        self._title = None
        self._base = None
        self._can_back = self._can_forward = False

    def close(self, source="manual"):
        with self._lock:
            was = self.running
            self._close_locked(kill=True)
            self.mode = "agent"
            if was:
                self._note(source, "close", "browser closed")
            return self.status()

    def takeover(self, source="manual"):
        with self._lock:
            self.mode = "takeover"
            self._note(source, "takeover",
                       "human took over; agent paused")
            return self.status()

    def resume(self, source="manual"):
        """Hand the same page/session back to the agent.
        No renavigation, no new target: the agent continues
        exactly where the human left the page."""
        with self._lock:
            self.mode = "agent"
            self._note(source, "resume",
                       "agent may act again")
            return self.status()

    # -- exclusive input owner -------------------------------
    def _require_input_owner(self, source):
        """One driver at a time, enforced in the controller
        so no caller can race human against agent. Caller
        must hold _lock (every action does), which also
        serialises the CDP input itself."""
        if source not in ("agent", "manual"):
            raise BrowserError(
                "source must be agent or manual", 400)
        if self.mode == "takeover" and source == "agent":
            raise BrowserError(
                "you have taken over the browser; agent "
                "actions are paused until you resume", 409)
        if self.mode != "takeover" and source == "manual":
            raise BrowserError(
                "manual driving needs takeover first, so "
                "agent and human never fight over the "
                "page", 409)

    def _require_takeover(self):
        if self.mode != "takeover":
            raise BrowserError(
                "human input needs takeover first; the "
                "agent is driving until you take over", 409)

    def _note_human_input(self, kind):
        self._human_input_counts[kind] += 1
        self._note("manual", "human_input",
                   f"human input: {kind} "
                   f"#{self._human_input_counts[kind]}")

    def _viewport_size(self):
        """Live CSS viewport for ratio scaling (attach mode
        may not match the launch override); falls back to
        the override size rather than failing the click."""
        try:
            size = self._evaluate(
                "({w: innerWidth, h: innerHeight})",
                timeout=3) or {}
            width, height = size.get("w"), size.get("h")
            if (isinstance(width, (int, float))
                    and isinstance(height, (int, float))
                    and not isinstance(width, bool)
                    and not isinstance(height, bool)
                    and 0 < width <= 100_000
                    and 0 < height <= 100_000):
                return float(width), float(height)
        except BrowserError:
            pass  # fall through to the default viewport
        return float(VIEWPORT[0]), float(VIEWPORT[1])

    def human_click(self, x_ratio, y_ratio):
        """Human click on the drawer screenshot, as ratios
        0..1 of the displayed image, scaled to the live
        viewport and sent as real CDP mouse input to the
        same page the agent was driving."""
        for ratio in (x_ratio, y_ratio):
            if (isinstance(ratio, bool)
                    or not isinstance(ratio, (int, float))
                    or not math.isfinite(ratio)
                    or not 0 <= ratio <= 1):
                raise BrowserError(
                    "human_click ratios must be numbers "
                    "between 0 and 1", 400)
        with self._lock:
            self._require_takeover()
            self._require()
            started = time.monotonic()
            width, height = self._viewport_size()
            x, y = x_ratio * width, y_ratio * height
            before_url = self._before_url()
            loaded = self._cdp.expect_event(
                "Page.loadEventFired")
            try:
                for kind in ("mouseMoved", "mousePressed",
                             "mouseReleased"):
                    params = {"type": kind, "x": x, "y": y}
                    if kind != "mouseMoved":
                        params.update({"button": "left",
                                       "clickCount": 1})
                    self._cdp.call(
                        "Input.dispatchMouseEvent", params)
            except Exception:
                self._cdp.discard_event(loaded)
                raise
            self._settle_after_input(loaded, before_url)
            self._sync_history()
            self._note_human_input("click")
            return {"ok": True, "mode": self.mode,
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def human_type(self, text):
        """Human typing into the page's focused field.
        The text goes to the page only: it is not logged,
        not read back, and not returned."""
        if not isinstance(text, str) or not text:
            raise BrowserError("text must be non-empty")
        if len(text) > 4000:
            raise BrowserError("text is too long (max 4000)")
        with self._lock:
            self._require_takeover()
            self._require()
            started = time.monotonic()
            self._cdp.call("Input.insertText",
                           {"text": text})
            self._note_human_input("type")
            return {"ok": True, "mode": self.mode,
                    "typed_chars": len(text),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def human_key(self, key):
        """One allowlisted human key (Enter, Tab, arrows,
        ...). Printable characters belong in human_type."""
        if key == " ":
            key = "Space"
        spec = HUMAN_KEYS.get(key) if isinstance(
            key, str) else None
        if spec is None:
            raise BrowserError(
                "key must be one of: "
                + ", ".join(sorted(HUMAN_KEYS)), 400)
        cdp_key, code, vk = spec
        with self._lock:
            self._require_takeover()
            self._require()
            started = time.monotonic()
            before_url = self._before_url() if key in (
                "Enter", "Space") else None
            loaded = self._cdp.expect_event(
                "Page.loadEventFired") if key in (
                    "Enter", "Space") else None
            try:
                for kind in ("keyDown", "keyUp"):
                    self._cdp.call(
                        "Input.dispatchKeyEvent",
                        {"type": kind, "key": cdp_key,
                         "code": code,
                         "windowsVirtualKeyCode": vk,
                         "nativeVirtualKeyCode": vk})
            except Exception:
                if loaded is not None:
                    self._cdp.discard_event(loaded)
                raise
            if loaded is not None:
                self._settle_after_input(loaded, before_url)
                self._sync_history()
            self._note_human_input("key")
            return {"ok": True, "mode": self.mode,
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    # -- page state / actions --------------------------------
    def _reconnect(self):
        """Persistent session recovery: the drawer closing,
        a dropped CDP socket, or a page crash must not lose
        the browser session (profile, history, page). If
        the Chromium process / CDP endpoint still answers,
        reattach to the SAME page target (never whichever
        tab happens to be first) and prove it answers
        before claiming the session is back."""
        if not self._base:
            return False
        if self._launched and self._proc is not None \
                and self._proc.poll() is not None:
            return False
        try:
            targets = _http_json(
                self._base + "/json/list", timeout=2.0)
            pages = [t for t in targets
                     if t.get("type") == "page"
                     and t.get("webSocketDebuggerUrl")]
            page = next(
                (t for t in pages
                 if self._target_id
                 and t.get("id") == self._target_id), None)
            if page is None and self._target_id and pages:
                # Our target is gone (closed/crashed) but
                # the browser lives: adopt a remaining page
                # rather than losing the whole session, and
                # say so in the log instead of pretending
                # it is the same page.
                page = pages[0]
                self._note("system", "reconnect",
                           "original page target gone; "
                           "adopted another page in the "
                           "same browser session")
            if page is None:
                page = _http_json(
                    self._base + "/json/new?about:blank",
                    method="PUT", timeout=2.0)
            old, self._cdp = self._cdp, _CDP(
                page["webSocketDebuggerUrl"])
            if old is not None:
                old.close()
            self._target_id = page.get("id")
            self._enable_page(timeout=5)
            # Prove the target is alive (a crashed renderer
            # still lists in /json/list and accepts the
            # websocket, then hangs every evaluate).
            self._refresh_state(timeout=3)
            self._note("system", "reconnect",
                       "CDP reattached; session kept")
            return True
        except Exception:
            if self._cdp is not None:
                self._cdp.close()
                self._cdp = None
            return False

    def _require(self):
        if not self.running and not self._reconnect():
            raise BrowserError(
                "browser is not started; start it first", 409)

    def _evaluate(self, expression, timeout=20.0):
        result = self._cdp.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True, "awaitPromise": True},
            timeout=timeout)
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"].get(
                "text", "page script error")
            raise BrowserError(
                f"page evaluation failed: {detail}", 502)
        return (result.get("result") or {}).get("value")

    def _refresh_state(self, timeout=20.0):
        state = self._evaluate(
            "({url: location.href, title: document.title,"
            " ready: document.readyState})",
            timeout=timeout) or {}
        self._url = state.get("url")
        self._title = state.get("title")
        return state

    def page_state(self, with_text=False):
        with self._lock:
            self._require()
            state = self._refresh_state()
            out = {"url": state.get("url"),
                   "title": state.get("title"),
                   "ready": state.get("ready"),
                   "external": is_external_url(
                       state.get("url") or "")}
            if with_text:
                out["text"] = self._evaluate(
                    "document.body ? document.body.innerText"
                    ".slice(0, 4000) : ''") or ""
            return out

    def _sync_history(self):
        try:
            hist = self._cdp.call(
                "Page.getNavigationHistory", timeout=3)
            idx = hist.get("currentIndex", 0)
            entries = hist.get("entries") or []
            self._can_back = idx > 0
            self._can_forward = idx < len(entries) - 1
        except BrowserError:
            pass  # keep last known back/forward state

    def _wait_ready(self, timeout=15.0):
        deadline = time.monotonic() + timeout
        state = {}
        while time.monotonic() < deadline:
            try:
                # Short evaluate timeout: mid-navigation the
                # execution context is destroyed and a 20s
                # evaluate is exactly what hung Go.
                state = self._refresh_state(timeout=2.5)
            except BrowserError:
                time.sleep(0.15)
                continue
            if state.get("ready") in ("interactive",
                                      "complete"):
                return state
            time.sleep(0.15)
        return state

    def _before_url(self):
        try:
            return self._refresh_state(
                timeout=2.5).get("url") or self._url
        except BrowserError:
            return self._url

    def _await_navigation(self, loaded, before_url,
                          target_url, timeout=20.0):
        """Wait for a navigation to actually commit.

        Success needs evidence, not elapsed time: the URL
        changed from before, or Page.loadEventFired for
        this navigation (registered before it started, so
        it cannot be missed or belong to the last page),
        plus readyState interactive/complete. The old
        discipline waited 10s for the load event and then
        polled readyState, which happily returned the
        OLD page (still "complete") as a successful Go
        whenever the new page was slower than that.
        Slow is not dead: a committed page still loading
        at the deadline returns ready="loading" honestly;
        a navigation that never commits raises 504; a
        dead socket reattaches once and re-checks, else
        raises 502."""
        deadline = time.monotonic() + timeout
        state = {}
        recovered = False
        try:
            while time.monotonic() < deadline:
                if not self.running:
                    if recovered or not self._reconnect():
                        raise BrowserError(
                            "CDP connection lost during "
                            "navigation and the browser "
                            "session could not be "
                            "reattached", 502)
                    recovered = True
                    loaded = None  # events died with it
                fired = bool(loaded) and self._cdp.event_fired(
                    loaded)
                try:
                    state = self._refresh_state(timeout=2.5)
                except BrowserError:
                    # Execution context destroyed by the
                    # commit, or the socket just died; the
                    # loop head distinguishes the two.
                    time.sleep(0.15)
                    continue
                url = state.get("url")
                committed = bool(url) and (
                    fired or url != before_url
                    or (recovered and target_url
                        and url == target_url))
                if committed and state.get("ready") in (
                        "interactive", "complete"):
                    return state
                if loaded is not None:
                    # Wake the moment the load event lands
                    # instead of polling past it.
                    loaded[0].wait(0.15)
                else:
                    time.sleep(0.15)
        finally:
            if loaded is not None and self._cdp is not None:
                self._cdp.discard_event(loaded)
        url = state.get("url")
        if url and url != before_url:
            return state  # committed, still loading: honest
        if recovered and state.get("ready") in (
                "interactive", "complete"):
            # Reattached mid-navigation to the same URL:
            # the load event died with the old socket, so
            # a ready page on the recovered session is the
            # best evidence available, not a 504.
            return state
        raise BrowserError(
            f"navigation to {target_url or 'the page'} did "
            f"not commit within {timeout:.0f}s; the page "
            "may still be loading in the drawer", 504)

    def _settle_after_input(self, loaded, before_url,
                            timeout=5.0):
        """After a click/key that may navigate: give the
        navigation a short grace period to start, then
        await its commit. Without this, readyState of the
        old page ("complete") ended the wait before the
        new page even committed and the next screenshot
        showed the page the user just left."""
        grace_deadline = time.monotonic() + 0.4
        state = {}
        while time.monotonic() < grace_deadline:
            if loaded is not None and self._cdp is not None \
                    and self._cdp.event_fired(loaded):
                break
            try:
                state = self._refresh_state(timeout=2.5)
            except BrowserError:
                break  # context destroyed: navigating
            if state.get("url") != before_url or \
                    state.get("ready") == "loading":
                break
            time.sleep(0.07)
        else:
            if loaded is not None and self._cdp is not None:
                self._cdp.discard_event(loaded)
            return state
        return self._await_navigation(
            loaded, before_url, None, timeout=timeout)

    def navigate(self, url, source="agent"):
        url = validate_navigate_url(url)
        with self._lock:
            self._require_input_owner(source)
            self._require()
            started = time.monotonic()
            before_url = self._before_url()
            loaded = self._cdp.expect_event(
                "Page.loadEventFired")
            try:
                result = self._cdp.call(
                    "Page.navigate", {"url": url}, timeout=20)
            except Exception:
                self._cdp.discard_event(loaded)
                raise
            if result.get("errorText"):
                self._cdp.discard_event(loaded)
                raise BrowserError(
                    f"navigation failed: {result['errorText']}",
                    502)
            state = self._await_navigation(
                loaded, before_url, url, timeout=20)
            self._sync_history()
            self._note(source, "navigate", url[:160])
            return {"url": state.get("url") or url,
                    "title": state.get("title"),
                    "ready": state.get("ready"),
                    "external": is_external_url(url),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def history(self, direction, source="agent"):
        """Back / forward / reload on the persistent
        session, same wait discipline as navigate."""
        with self._lock:
            self._require_input_owner(source)
            self._require()
            started = time.monotonic()
            before_url = self._before_url()
            target_url = before_url
            entry_id = None
            if direction != "reload":
                # Validate before registering the load
                # waiter: a refused history move must not
                # leak a waiter that swallows the next
                # page's load event.
                hist = self._cdp.call(
                    "Page.getNavigationHistory", timeout=5)
                idx = hist.get("currentIndex", 0)
                entries = hist.get("entries") or []
                target = idx - 1 if direction == "back" \
                    else idx + 1
                if not 0 <= target < len(entries):
                    raise BrowserError(
                        f"no page {direction} in history", 409)
                entry_id = entries[target]["id"]
                target_url = entries[target].get("url")
            loaded = self._cdp.expect_event(
                "Page.loadEventFired")
            try:
                if direction == "reload":
                    self._cdp.call("Page.reload", timeout=10)
                else:
                    self._cdp.call(
                        "Page.navigateToHistoryEntry",
                        {"entryId": entry_id}, timeout=15)
            except Exception:
                self._cdp.discard_event(loaded)
                raise
            state = self._await_navigation(
                loaded, before_url, target_url, timeout=20)
            self._sync_history()
            self._note(source, direction,
                       state.get("url") or "")
            return {"url": state.get("url"),
                    "title": state.get("title"),
                    "ready": state.get("ready"),
                    "can_back": self._can_back,
                    "can_forward": self._can_forward,
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def _point_for(self, selector=None, text=None,
                   x=None, y=None):
        if selector:
            if not isinstance(selector, str) or len(
                    selector) > 500:
                raise BrowserError("selector must be short text")
            point = self._evaluate(
                "(() => { const el = document.querySelector("
                + json.dumps(selector) + ");"
                " if (!el) return null;"
                " el.scrollIntoView({block: 'center'});"
                " const r = el.getBoundingClientRect();"
                " return {x: r.left + r.width / 2,"
                " y: r.top + r.height / 2,"
                " tag: el.tagName,"
                " label: (el.innerText || el.value || '')"
                ".slice(0, 80)}; })()")
            if not point:
                raise BrowserError(
                    f"no element matches selector {selector!r}",
                    404)
            return point
        if text:
            if not isinstance(text, str) or len(text) > 200:
                raise BrowserError("text must be short text")
            point = self._evaluate(
                "(() => { const want = "
                + json.dumps(text) + ";"
                " const els = [...document.querySelectorAll("
                "'a,button,input,[role=button]')];"
                " const el = els.find(e => ((e.innerText ||"
                " e.value || e.getAttribute('aria-label') ||"
                " '').trim().includes(want)));"
                " if (!el) return null;"
                " el.scrollIntoView({block: 'center'});"
                " const r = el.getBoundingClientRect();"
                " return {x: r.left + r.width / 2,"
                " y: r.top + r.height / 2, tag: el.tagName,"
                " label: (el.innerText || el.value || '')"
                ".slice(0, 80)}; })()")
            if not point:
                raise BrowserError(
                    f"no clickable element contains {text!r}",
                    404)
            return point
        if isinstance(x, (int, float)) and isinstance(
                y, (int, float)) and not isinstance(x, bool):
            return {"x": float(x), "y": float(y),
                    "tag": None, "label": ""}
        raise BrowserError(
            "click needs a selector, visible text, or x/y")

    def click(self, selector=None, text=None, x=None, y=None,
              source="agent"):
        with self._lock:
            self._require_input_owner(source)
            self._require()
            started = time.monotonic()
            point = self._point_for(selector, text, x, y)
            before_url = self._before_url()
            loaded = self._cdp.expect_event(
                "Page.loadEventFired")
            try:
                for kind in ("mouseMoved", "mousePressed",
                             "mouseReleased"):
                    params = {"type": kind, "x": point["x"],
                              "y": point["y"]}
                    if kind != "mouseMoved":
                        params.update({"button": "left",
                                       "clickCount": 1})
                    self._cdp.call(
                        "Input.dispatchMouseEvent", params)
            except Exception:
                self._cdp.discard_event(loaded)
                raise
            state = self._settle_after_input(
                loaded, before_url)
            self._note(source, "click",
                       selector or text or
                       f"{point['x']:.0f},{point['y']:.0f}")
            return {"clicked": point,
                    "url": state.get("url"),
                    "title": state.get("title"),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def type_text(self, text, selector=None, submit=False,
                  source="agent"):
        if not isinstance(text, str) or not text:
            raise BrowserError("text must be non-empty")
        if len(text) > 4000:
            raise BrowserError("text is too long (max 4000)")
        with self._lock:
            self._require_input_owner(source)
            self._require()
            started = time.monotonic()
            if selector:
                self.click(selector=selector, source=source)
            self._cdp.call("Input.insertText", {"text": text})
            if submit:
                before_url = self._before_url()
                loaded = self._cdp.expect_event(
                    "Page.loadEventFired")
                try:
                    for kind in ("keyDown", "keyUp"):
                        self._cdp.call(
                            "Input.dispatchKeyEvent",
                            {"type": kind, "key": "Enter",
                             "code": "Enter",
                             "windowsVirtualKeyCode": 13})
                except Exception:
                    self._cdp.discard_event(loaded)
                    raise
                self._settle_after_input(loaded, before_url)
            try:
                value = self._evaluate(
                    "document.activeElement ? "
                    "(document.activeElement.value ?? "
                    "document.activeElement.innerText ?? '')"
                    ".toString().slice(0, 500) : ''",
                    timeout=3)
            except BrowserError:
                # Submit navigated and destroyed the context
                # the readback would run in; the typing
                # itself already landed.
                value = ""
            try:
                state = self._refresh_state(timeout=3)
            except BrowserError:
                state = {"url": self._url,
                         "title": self._title}
            self._note(source, "type",
                       f"{len(text)} chars"
                       + (" + Enter" if submit else ""))
            return {"typed_chars": len(text),
                    "field_value": value,
                    "url": state.get("url"),
                    "title": state.get("title"),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}

    def screenshot(self, source="manual"):
        with self._lock:
            self._require()
            started = time.monotonic()
            result = self._cdp.call(
                "Page.captureScreenshot",
                {"format": "png", "captureBeyondViewport":
                 False}, timeout=30)
            data = result.get("data") or ""
            if not data:
                raise BrowserError(
                    "screenshot returned no image", 502)
            try:
                state = self._refresh_state(timeout=3)
            except BrowserError:
                state = {"url": self._url,
                         "title": self._title}
            self._note(source, "screenshot", state.get("url"))
            return {"png_base64": data,
                    "bytes": len(base64.b64decode(data)),
                    "url": state.get("url"),
                    "title": state.get("title"),
                    "viewport": list(VIEWPORT),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}
