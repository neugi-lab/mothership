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

Takeover: mode is "agent" or "takeover". In takeover the
human drives (source=manual) and agent actions are refused
by the app layer until resume. This module only tracks the
mode; approval for external actions lives in app_server.
"""
import base64
import hashlib
import json
import os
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


def discover_browser_binary():
    """Local Chromium binary or None. Never a remote one."""
    env = (os.environ.get("NEUGI_BROWSER_BIN") or "").strip()
    if env:
        path = pathlib.Path(env).expanduser()
        return str(path) if path.is_file() and os.access(
            path, os.X_OK) else None
    for name in ("chromium", "chromium-browser",
                 "google-chrome", "google-chrome-stable",
                 "chrome", "headless_shell",
                 "chrome-headless-shell"):
        found = shutil.which(name)
        if found:
            return found
    cache = pathlib.Path.home() / ".cache" / "ms-playwright"
    patterns = (
        "chromium-*/chrome-linux64/chrome",
        "chromium-*/chrome-linux/chrome",
        "chromium_headless_shell-*/"
        "chrome-headless-shell-linux64/chrome-headless-shell",
        "chromium_headless_shell-*/chrome-linux/headless_shell",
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
        try:
            self.sock.close()
        except OSError:
            pass


class _CDP:
    def __init__(self, ws_url):
        self.ws = _WebSocket(ws_url)
        self._next_id = 0
        self._lock = threading.Lock()
        self._pending = {}
        self._dead = None
        self._reader = threading.Thread(
            target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self):
        try:
            while True:
                message = json.loads(self.ws.recv_text())
                msg_id = message.get("id")
                if msg_id is None:
                    continue  # event; state is polled instead
                slot = self._pending.pop(msg_id, None)
                if slot is not None:
                    slot[1].append(message)
                    slot[0].set()
        except Exception as exc:  # socket died: fail waiters
            self._dead = exc
            for slot in list(self._pending.values()):
                slot[0].set()
            self._pending.clear()

    def call(self, method, params=None, timeout=20.0):
        if self._dead is not None:
            raise BrowserError(
                f"CDP connection lost ({self._dead})", 502)
        with self._lock:
            self._next_id += 1
            msg_id = self._next_id
            slot = (threading.Event(), [])
            self._pending[msg_id] = slot
        self.ws.send_text(json.dumps(
            {"id": msg_id, "method": method,
             "params": params or {}}))
        if not slot[0].wait(timeout):
            self._pending.pop(msg_id, None)
            raise BrowserError(
                f"CDP {method} timed out after {timeout}s",
                504)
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
        self._log = []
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
            "external": is_external_url(self._url or ""),
            "log": list(self._log[-12:]),
            "label": (
                "Browser is live over loopback CDP; "
                + ("you have taken over: agent actions are "
                   "paused until you resume."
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
            if url:
                self._attach(url)
            else:
                self._launch()
            self._cdp.call("Page.enable")
            self._cdp.call("Runtime.enable")
            self._cdp.call(
                "Emulation.setDeviceMetricsOverride",
                {"width": VIEWPORT[0], "height": VIEWPORT[1],
                 "deviceScaleFactor": 1, "mobile": False})
            self._refresh_state()
            self._note(source, "start",
                       self._browser_name or self._provider)
            return self.status()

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
        port_file = profile / "DevToolsActivePort"
        port_file.unlink(missing_ok=True)
        args = [
            binary,
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile}",
            "--no-first-run", "--no-default-browser-check",
            "--disable-gpu", "--no-sandbox",
            "--disable-dev-shm-usage",
            f"--window-size={VIEWPORT[0]},{VIEWPORT[1]}",
        ]
        if "headless" not in pathlib.Path(binary).name:
            args.append("--headless=new")
        args.append("about:blank")
        self._proc = subprocess.Popen(
            args, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 20
        port = None
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise BrowserError(
                    "local Chromium exited during startup "
                    f"(code {self._proc.returncode})", 502)
            if port_file.is_file():
                lines = port_file.read_text(
                    errors="replace").splitlines()
                if lines and lines[0].strip().isdigit():
                    port = int(lines[0].strip())
                    break
            time.sleep(0.1)
        if port is None:
            self._close_locked(kill=True)
            raise BrowserError(
                "local Chromium did not open its loopback "
                "CDP port within 20s", 504)
        base = f"http://127.0.0.1:{port}"
        version = _http_json(base + "/json/version")
        targets = _http_json(base + "/json/list")
        page = next(
            (t for t in targets if t.get("type") == "page"
             and t.get("webSocketDebuggerUrl")), None)
        if page is None:
            page = _http_json(
                base + "/json/new?about:blank", method="PUT")
        self._cdp = _CDP(page["webSocketDebuggerUrl"])
        self._provider = "cdp-launched"
        self._launched = True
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
        self._url = None
        self._title = None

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
        with self._lock:
            self.mode = "agent"
            self._note(source, "resume",
                       "agent may act again")
            return self.status()

    # -- page state / actions --------------------------------
    def _require(self):
        if not self.running:
            raise BrowserError(
                "browser is not started; start it first", 409)

    def _evaluate(self, expression):
        result = self._cdp.call("Runtime.evaluate", {
            "expression": expression,
            "returnByValue": True, "awaitPromise": True})
        if result.get("exceptionDetails"):
            detail = result["exceptionDetails"].get(
                "text", "page script error")
            raise BrowserError(
                f"page evaluation failed: {detail}", 502)
        return (result.get("result") or {}).get("value")

    def _refresh_state(self):
        state = self._evaluate(
            "({url: location.href, title: document.title,"
            " ready: document.readyState})") or {}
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

    def _wait_ready(self, timeout=15.0):
        deadline = time.monotonic() + timeout
        state = {}
        while time.monotonic() < deadline:
            try:
                state = self._refresh_state()
            except BrowserError:
                time.sleep(0.15)
                continue
            if state.get("ready") in ("interactive",
                                      "complete"):
                return state
            time.sleep(0.15)
        return state

    def navigate(self, url, source="agent"):
        url = validate_navigate_url(url)
        with self._lock:
            self._require()
            started = time.monotonic()
            result = self._cdp.call(
                "Page.navigate", {"url": url}, timeout=30)
            if result.get("errorText"):
                raise BrowserError(
                    f"navigation failed: {result['errorText']}",
                    502)
            state = self._wait_ready()
            self._note(source, "navigate", url[:160])
            return {"url": state.get("url") or url,
                    "title": state.get("title"),
                    "ready": state.get("ready"),
                    "external": is_external_url(url),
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
            self._require()
            started = time.monotonic()
            point = self._point_for(selector, text, x, y)
            for kind in ("mouseMoved", "mousePressed",
                         "mouseReleased"):
                params = {"type": kind, "x": point["x"],
                          "y": point["y"]}
                if kind != "mouseMoved":
                    params.update({"button": "left",
                                   "clickCount": 1})
                self._cdp.call("Input.dispatchMouseEvent",
                               params)
            time.sleep(0.25)
            state = self._wait_ready(timeout=5)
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
            self._require()
            started = time.monotonic()
            if selector:
                self.click(selector=selector, source=source)
            self._cdp.call("Input.insertText", {"text": text})
            if submit:
                for kind in ("keyDown", "keyUp"):
                    self._cdp.call(
                        "Input.dispatchKeyEvent",
                        {"type": kind, "key": "Enter",
                         "code": "Enter",
                         "windowsVirtualKeyCode": 13})
                time.sleep(0.25)
                self._wait_ready(timeout=5)
            value = self._evaluate(
                "document.activeElement ? "
                "(document.activeElement.value ?? "
                "document.activeElement.innerText ?? '')"
                ".toString().slice(0, 500) : ''")
            state = self._refresh_state()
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
            state = self._refresh_state()
            self._note(source, "screenshot", state.get("url"))
            return {"png_base64": data,
                    "bytes": len(base64.b64decode(data)),
                    "url": state.get("url"),
                    "title": state.get("title"),
                    "viewport": list(VIEWPORT),
                    "latency_ms": round(
                        (time.monotonic() - started) * 1000)}
