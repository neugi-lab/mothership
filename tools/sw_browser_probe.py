#!/usr/bin/env python3
"""Real-Chromium service-worker probe (lane D, 21 Dec 2026).

The static guards pin sw.js text; this proves the worker in
a real browser: registration + activation, shell cache
contents, API traffic never cached, an updated shell (new
CACHE name + changed app.html/app.js, same origin and same
browser profile) replacing the old cache instead of serving
a stale UI, and the offline navigation fallback serving
the cached shell with the server down.

It copies ui/ to a temp dir (the repo tree is never
modified), serves it with the app server's cache contract
(HTML/sw.js no-cache, other assets max-age=3600
must-revalidate, /api/ no-store), and drives headless
Chromium with a persistent profile across phases.
Chromium discovery: $MOTHERSHIP_CHROMIUM, then PATH
(chromium, chromium-browser, google-chrome,
google-chrome-stable), then the Playwright browser cache.
Exit 0 = every assertion held, 1 = a check failed,
2 = no Chromium available (honest skip, not a pass).
Prints one JSON object with the measured evidence.
"""
import base64
import functools
import http.server
import json
import os
import pathlib
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent

PROBE_HTML = """<!doctype html><meta charset="utf-8">
<title>sw probe</title><pre id="result">pending</pre>
<script>
(async () => {
  const out = {};
  try {
    const reg = await navigator.serviceWorker.register(
      "sw.js", {updateViaCache: "none"});
    await reg.update().catch(() => {});
    const ready = await navigator.serviceWorker.ready;
    out.scope = ready.scope;
    out.active = !!(ready.active || reg.active);
    out.script = (ready.active || reg.active || {})
      .scriptURL || "";
    // Wait until this page is controlled (clients.claim)
    // or a bounded timeout, whichever comes first.
    for (let i = 0; i < 50 &&
         !navigator.serviceWorker.controller; i++)
      await new Promise(r => setTimeout(r, 100));
    out.controller = !!navigator.serviceWorker.controller;
    // Update phase: the new worker installs, skipWaiting
    // activates it and activate deletes the old cache.
    // Wait (bounded) until the expected cache is the
    // only shell cache, so the evidence is the settled
    // state, not mid-update (the old cache alone also
    // reads as "one cache" before install starts).
    const expect = new URLSearchParams(location.search)
      .get("expect");
    for (let i = 0; i < 300; i++) {
      const keys = (await caches.keys()).filter(
        n => n.startsWith("neugi-mothership-"));
      if (!expect || (keys.length === 1 &&
          keys[0] === expect)) break;
      await new Promise(r => setTimeout(r, 100));
    }
    out.caches = await caches.keys();
    const names = out.caches.filter(
      n => n.startsWith("neugi-mothership-"));
    out.shell_cache = names[0] || null;
    if (names.length) {
      const cache = await caches.open(names[0]);
      const keys = await cache.keys();
      out.cached_paths = keys.map(
        r => new URL(r.url).pathname).sort();
    }
    const api = await fetch("/api/probe");
    out.api_status = api.status;
    const shell = await fetch("app.html");
    const text = await shell.text();
    out.app_marker = (text.match(/probe-v\\d/) || [""])[0];
    out.logo_video = text.includes("header-logo-video");
    const js = await fetch("mothership-app.js");
    out.js_marker = ((await js.text())
      .match(/probe-js-v\\d/) || [""])[0];
    out.caches_after = await caches.keys();
  } catch (err) {
    out.error = String(err && err.message || err);
  }
  document.getElementById("result").textContent =
    JSON.stringify(out);
})();
</script>
"""


def find_chromium():
    env = os.environ.get("MOTHERSHIP_CHROMIUM")
    if env and pathlib.Path(env).exists():
        return env
    for name in ("chromium", "chromium-browser",
                 "google-chrome", "google-chrome-stable",
                 "chrome"):
        found = shutil.which(name)
        if found:
            return found
    cache = pathlib.Path.home() / ".cache" / "ms-playwright"
    full = sorted(cache.glob(
        "chromium-*/chrome-linux64/chrome"))
    if full:
        return str(full[-1])
    shell = sorted(cache.glob(
        "chromium_headless_shell-*/"
        "chrome-headless-shell-linux64/"
        "chrome-headless-shell"))
    return str(shell[-1]) if shell else None


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


    def end_headers(self):
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        elif path.endswith((".html", "/sw.js")) \
                or path == "/":
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header(
                "Cache-Control",
                "max-age=3600, must-revalidate")
        super().end_headers()

    def do_GET(self):
        if self.path.startswith("/api/"):
            body = b'{"probe": true}'
            self.send_response(200)
            self.send_header("Content-Type",
                             "application/json")
            self.send_header("Content-Length",
                             str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        super().do_GET()


class Cdp:
    """Minimal CDP websocket client (stdlib only).

    --dump-dom races async service-worker install; CDP
    Runtime.evaluate with awaitPromise waits for the real
    registration/cache state instead of guessing."""

    def __init__(self, ws_url):
        match = re.match(r"ws://([^:/]+):(\d+)(/.*)", ws_url)
        host, port, path = (match.group(1),
                            int(match.group(2)),
                            match.group(3))
        self.sock = socket.create_connection(
            (host, port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("CDP handshake closed")
            buf += chunk
        if b" 101 " not in buf.split(b"\r\n", 1)[0]:
            raise RuntimeError(
                "CDP handshake refused: "
                + buf[:200].decode(errors="replace"))
        self._buf = buf.split(b"\r\n\r\n", 1)[1]
        self._id = 0

    def _read_exact(self, count):
        while len(self._buf) < count:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("CDP socket closed")
            self._buf += chunk
        out, self._buf = self._buf[:count], self._buf[count:]
        return out

    def _send_frame(self, payload):
        data = payload.encode()
        mask = os.urandom(4)
        header = bytearray([0x81])
        if len(data) < 126:
            header.append(0x80 | len(data))
        elif len(data) < 65536:
            header.append(0x80 | 126)
            header += struct.pack(">H", len(data))
        else:
            header.append(0x80 | 127)
            header += struct.pack(">Q", len(data))
        masked = bytes(b ^ mask[i % 4]
                       for i, b in enumerate(data))
        self.sock.sendall(bytes(header) + mask + masked)

    def _recv_message(self):
        parts = []
        while True:
            first, second = self._read_exact(2)
            fin = first & 0x80
            opcode = first & 0x0F
            length = second & 0x7F
            if length == 126:
                length = struct.unpack(
                    ">H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack(
                    ">Q", self._read_exact(8))[0]
            payload = self._read_exact(length) \
                if length else b""
            if opcode == 9:  # ping -> pong
                self.sock.sendall(b"\x8a\x80" + os.urandom(4))
                continue
            if opcode == 8:
                raise RuntimeError("CDP closed by browser")
            parts.append(payload)
            if fin:
                return b"".join(parts).decode(
                    encoding="utf-8", errors="replace")

    def call(self, method, **params):
        self._id += 1
        call_id = self._id
        self._send_frame(json.dumps(
            {"id": call_id, "method": method,
             "params": params}))
        while True:
            message = json.loads(self._recv_message())
            if message.get("id") == call_id:
                if "error" in message:
                    raise RuntimeError(
                        f"CDP {method}: {message['error']}")
                return message.get("result") or {}

    def evaluate(self, expression):
        result = self.call(
            "Runtime.evaluate", expression=expression,
            awaitPromise=True, returnByValue=True,
            timeout=60000)
        if result.get("exceptionDetails"):
            raise RuntimeError(
                "page evaluate failed: " + json.dumps(
                    result["exceptionDetails"])[:400])
        return (result.get("result") or {}).get("value")


def chrome_session(chrome, profile, url, expression):
    """One headless Chromium run on a persistent profile:
    navigate, evaluate (awaiting promises), close."""
    port_file = pathlib.Path(profile) / "DevToolsActivePort"
    if port_file.exists():
        port_file.unlink()
    proc = subprocess.Popen(
        [chrome, "--headless=new", "--disable-gpu",
         "--no-sandbox", "--disable-dev-shm-usage",
         f"--user-data-dir={profile}",
         "--remote-debugging-port=0", "about:blank"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 30
        port = None
        while time.time() < deadline:
            if port_file.exists():
                lines = port_file.read_text(
                    encoding="utf-8").splitlines()
                if lines and lines[0].strip().isdigit():
                    port = int(lines[0])
                    break
            if proc.poll() is not None:
                raise RuntimeError(
                    "Chromium exited before CDP was ready")
            time.sleep(0.1)
        if port is None:
            raise RuntimeError("Chromium CDP port never came up")
        sys.path.insert(0, str(ROOT))
        from mothership_http_transport import loopback_opener
        opener = loopback_opener()
        with opener.open(
                f"http://127.0.0.1:{port}/json/list",
                timeout=10) as resp:
            targets = json.loads(resp.read())
        page = next(t for t in targets
                    if t.get("type") == "page")
        cdp = Cdp(page["webSocketDebuggerUrl"])
        cdp.call("Page.enable")
        cdp.call("Runtime.enable")
        cdp.call("Page.navigate", url=url)
        return cdp.evaluate(expression)
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=15)


_WAIT_RESULT = """
new Promise((resolve, reject) => {
  const deadline = Date.now() + 45000;
  const tick = () => {
    const el = document.getElementById("result");
    if (el && el.textContent !== "pending")
      resolve(el.textContent);
    else if (Date.now() > deadline)
      reject(new Error("probe result timeout"));
    else setTimeout(tick, 100);
  };
  tick();
})
"""

_OFFLINE_CHECK = """
new Promise((resolve) => {
  const deadline = Date.now() + 30000;
  const tick = () => {
    const html = document.documentElement
      ? document.documentElement.outerHTML : "";
    if (html.includes("probe-v2") ||
        Date.now() > deadline)
      resolve(JSON.stringify({
        marker_v2: html.includes("probe-v2"),
        marker_v1: html.includes("probe-v1"),
        logo_video: html.includes("header-logo-video"),
        dom_bytes: html.length,
        href: location.href}));
    else setTimeout(tick, 200);
  };
  tick();
})
"""


def probe_phase(chrome, profile, base, expect=None):
    try:
        url = base + "/probe.html"
        if expect:
            url += "?expect=" + expect
        raw = chrome_session(
            chrome, profile, url, _WAIT_RESULT)
        return json.loads(raw)
    except Exception as exc:
        return {"error": str(exc)[:500]}


def main():
    chrome = find_chromium()
    if not chrome:
        print(json.dumps({
            "ok": False, "skipped": True,
            "reason": "no Chromium found (set "
                      "MOTHERSHIP_CHROMIUM)"}))
        return 2
    version = subprocess.run(
        [chrome, "--version"], capture_output=True,
        text=True, encoding="utf-8",
        errors="replace", timeout=30).stdout.strip()
    evidence = {"chromium": chrome, "version": version,
                "checks": {}}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = pathlib.Path(tmp)
        serve = tmp / "ui"
        shutil.copytree(ROOT / "ui", serve)
        (serve / "probe.html").write_text(
            PROBE_HTML, encoding="utf-8", newline="\n")
        app_html = serve / "app.html"
        app_js = serve / "mothership-app.js"
        sw_js = serve / "sw.js"
        app_html.write_text(
            app_html.read_text(encoding="utf-8").replace(
                "</body>",
                '<div id="probe-marker">probe-v1</div>'
                "</body>", 1),
            encoding="utf-8", newline="\n")
        app_js.write_text(
            app_js.read_text(encoding="utf-8")
            + "\n/* probe-js-v1 */\n", encoding="utf-8",
            newline="\n")
        handler = functools.partial(Handler,
                                    directory=str(serve))
        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                pass  # browser socket close is not a failure
        server = Server(("127.0.0.1", 0), handler)
        port = server.server_address[1]
        base = f"http://127.0.0.1:{port}"
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        profile = tmp / "profile"
        original_cache = re.search(
            r"neugi-mothership-shell-v[0-9.]+",
            sw_js.read_text(encoding="utf-8")).group(0)
        try:
            first = probe_phase(chrome, profile, base,
                                expect=original_cache)
            evidence["phase1"] = first
            # Release update: changed shell bytes + bumped
            # CACHE name, same origin, same profile.
            app_html.write_text(
                app_html.read_text(encoding="utf-8")
                .replace("probe-v1", "probe-v2"),
                encoding="utf-8", newline="\n")
            app_js.write_text(
                app_js.read_text(encoding="utf-8")
                .replace("probe-js-v1", "probe-js-v2"),
                encoding="utf-8", newline="\n")
            sw_text = sw_js.read_text(encoding="utf-8")
            bumped = re.sub(
                r'neugi-mothership-shell-v[0-9.]+',
                "neugi-mothership-shell-v0.0.0-probe2",
                sw_text, count=1)
            assert bumped != sw_text, "CACHE name not found"
            sw_js.write_text(bumped, encoding="utf-8",
                             newline="\n")
            second = probe_phase(
                chrome, profile, base,
                expect="neugi-mothership-shell-v0.0.0-probe2")
            evidence["phase2"] = second
        finally:
            server.shutdown()
            server.server_close()
        # Offline: server down, navigation must fall back
        # to the cached (v2) shell, logo markup included.
        try:
            evidence["offline"] = json.loads(chrome_session(
                chrome, profile, base + "/app.html",
                _OFFLINE_CHECK))
        except Exception as exc:
            evidence["offline"] = {
                "error": str(exc)[:500],
                "marker_v2": False, "marker_v1": False,
                "logo_video": False, "dom_bytes": 0}
    first = evidence.get("phase1") or {}
    second = evidence.get("phase2") or {}
    cached = first.get("cached_paths") or []
    checks = {
        "registered_active": bool(
            first.get("active")
            and first.get("script", "").endswith("/sw.js")),
        "controlled": bool(first.get("controller")),
        "shell_cached": bool(
            first.get("shell_cache")
            and any(p.endswith("/app.html") for p in cached)
            and any(p.endswith("/mothership-app.js")
                    for p in cached)
            and any(p.endswith("/theme.css")
                    for p in cached)),
        "api_never_cached": bool(
            first.get("api_status") == 200
            and not any("/api/" in p for p in cached)),
        "phase1_marker_v1": first.get("app_marker")
        == "probe-v1",
        "update_serves_v2": bool(
            second.get("app_marker") == "probe-v2"
            and second.get("js_marker") == "probe-js-v2"),
        "old_cache_deleted": bool(
            second.get("caches_after") == [
                "neugi-mothership-shell-v0.0.0-probe2"]),
        "offline_shell_v2": bool(
            evidence["offline"]["marker_v2"]
            and not evidence["offline"]["marker_v1"]
            and evidence["offline"]["logo_video"]),
    }
    evidence["checks"] = checks
    evidence["ok"] = all(checks.values())
    print(json.dumps(evidence, indent=1, sort_keys=True))
    return 0 if evidence["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
