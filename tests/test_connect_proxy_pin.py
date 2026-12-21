"""Browser page-egress DNS pin via local CONNECT proxy
(M4 stage B): mothership_http_transport.ConnectProxy plus
the policy/controller/app wiring that makes it opt-in,
born OFF and fail-closed.

Offline and deterministic: stub resolvers, a connector seam
that records the validated sockaddr the pin chose and then
relays to a loopback fixture origin, and a local TLS
fixture. No external network, no real Chromium (launch-flag
wiring is proven with a fake spawn; real-Chromium behaviour
is a manual probe, not claimed here).
"""
import os
import pathlib
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_http_transport import ConnectProxy  # noqa: E402
from mothership_app import browser_control  # noqa: E402
from mothership_app.browser_control import (  # noqa: E402
    BrowserController, BrowserError, pinned_proxy_args)
from mothership_app.browser_policy import (  # noqa: E402
    BrowserPolicy, PAGE_EGRESS_MODES)
from mothership_app.app_server import MotherShipApp  # noqa: E402

PUBLIC = "93.184.216.34"  # genuinely global (example.com)
METADATA = "169.254.169.254"


class _Origin:
    """Loopback TCP origin recording what arrives."""

    def __init__(self, responder):
        self.responder = responder
        self.received = []
        self.hits = 0
        self._lock = threading.Lock()
        self._srv = socket.socket()
        self._srv.setsockopt(
            socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(16)
        self.port = self._srv.getsockname()[1]
        threading.Thread(
            target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                conn, _addr = self._srv.accept()
            except OSError:
                return
            threading.Thread(
                target=self._handle, args=(conn,),
                daemon=True).start()

    def _handle(self, conn):
        with self._lock:
            self.hits += 1
        try:
            self.responder(conn, self)
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def record(self, data):
        with self._lock:
            self.received.append(data)

    def close(self):
        self._srv.close()


def _echo_responder(conn, origin):
    conn.settimeout(5)
    data = conn.recv(65536)
    origin.record(data)
    conn.sendall(b"ECHO:" + data)


def _http_responder(conn, origin):
    conn.settimeout(5)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            break
        data += chunk
    origin.record(data)
    body = b"origin-ok"
    conn.sendall(
        b"HTTP/1.1 200 OK\r\nContent-Length: "
        + str(len(body)).encode()
        + b"\r\nConnection: close\r\n\r\n" + body)


class _ProxyFixture(unittest.TestCase):
    def setUp(self):
        self.origin = _Origin(_echo_responder)
        self.answers = {}
        self.resolver_calls = []
        self.connects = []

        def resolver(host, port, timeout):
            self.resolver_calls.append(host)
            answer = self.answers[host]
            return list(answer() if callable(answer)
                        else answer)

        def connector(family, sockaddr, timeout):
            self.connects.append(sockaddr)
            return socket.create_connection(
                ("127.0.0.1", self.origin.port),
                timeout=timeout)

        self.proxy = ConnectProxy(
            resolver=resolver, connector=connector)
        self.port = self.proxy.start()

    def tearDown(self):
        self.proxy.stop()
        self.origin.close()

    def request(self, raw, read_until=None, timeout=5.0):
        sock = socket.create_connection(
            ("127.0.0.1", self.port), timeout=timeout)
        try:
            sock.sendall(raw)
            sock.settimeout(timeout)
            data = b""
            try:
                while True:
                    chunk = sock.recv(65536)
                    if not chunk:
                        break
                    data += chunk
                    if read_until and read_until in data:
                        break
            except socket.timeout:
                pass
            return data
        finally:
            sock.close()

    def connect(self, authority, payload=b"ping"):
        return self.request(
            f"CONNECT {authority} HTTP/1.1\r\n"
            f"Host: {authority}\r\n\r\n".encode() + payload,
            read_until=b"ECHO:")


class ConnectPin(_ProxyFixture):
    def test_legitimate_host_tunnels_to_validated_address(self):
        self.answers["good.example"] = [PUBLIC]
        data = self.connect("good.example:443")
        self.assertIn(b"200 Connection Established", data)
        self.assertIn(b"ECHO:ping", data)
        # Resolved exactly once; connected to the validated
        # public address, never re-resolved.
        self.assertEqual(self.resolver_calls, ["good.example"])
        self.assertEqual(self.connects, [(PUBLIC, 443)])
        self.assertEqual(self.proxy.status()["tunnels"], 1)

    def test_rebinding_poison_refused_before_connect(self):
        # One private/metadata answer poisons the whole
        # lookup even alongside a public one.
        self.answers["rebind.example"] = [PUBLIC, METADATA]
        data = self.connect("rebind.example:443")
        self.assertIn(b"403", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])
        self.assertEqual(self.origin.hits, 0)
        self.assertEqual(
            self.proxy.status()["refused_policy"], 1)

    def test_public_to_private_flip_refused_on_next_connect(self):
        # TTL-0 flip: first answer public (tunnel ok), the
        # flipped private answer is judged fresh per CONNECT
        # (no cache) and refused before connect.
        sequence = iter([[PUBLIC], ["10.0.0.7"]])
        self.answers["flip.example"] = lambda: next(sequence)
        self.assertIn(b"ECHO:ping",
                      self.connect("flip.example:443"))
        data = self.connect("flip.example:443")
        self.assertIn(b"403", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [(PUBLIC, 443)])
        self.assertEqual(
            self.resolver_calls,
            ["flip.example", "flip.example"])

    def test_private_metadata_loopback_literals_refused(self):
        for authority in (
                f"{METADATA}:80", "10.0.0.1:443",
                "192.168.1.1:443", "127.0.0.1:2375",
                "[::1]:2375", "localhost:2375",
                "2130706433:80", "0x7f000001:80"):
            with self.subTest(authority=authority):
                data = self.connect(authority)
                self.assertIn(b"403", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])
        self.assertEqual(self.origin.hits, 0)

    def test_hostname_resolving_only_private_refused(self):
        self.answers["sneaky.example"] = ["172.16.0.9"]
        data = self.connect("sneaky.example:443")
        self.assertIn(b"403", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])

    def test_unresolvable_fails_closed_502(self):
        def boom(host, port, timeout):
            raise OSError("nxdomain")
        self.proxy._resolver = boom
        data = self.connect("missing.example:443")
        self.assertIn(b"502", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])

    def test_malformed_requests_refused(self):
        for raw in (
                b"GET / HTTP/1.1\r\nHost: x\r\n\r\n",
                b"CONNECT noport HTTP/1.1\r\n\r\n",
                b"CONNECT user@good.example:443 HTTP/1.1\r\n\r\n",
                b"garbage\r\n\r\n"):
            with self.subTest(raw=raw[:30]):
                data = self.request(raw)
                self.assertIn(b"400", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])

    def test_proxy_stop_fails_closed_not_bypass(self):
        self.answers["good.example"] = [PUBLIC]
        self.assertIn(b"ECHO:ping",
                      self.connect("good.example:443"))
        self.proxy.stop()
        self.assertFalse(self.proxy.running)
        with self.assertRaises(OSError):
            socket.create_connection(
                ("127.0.0.1", self.port), timeout=2)


class PlainHttpForward(_ProxyFixture):
    def setUp(self):
        super().setUp()
        self.origin.responder = _http_responder

    def test_absolute_uri_forwarded_origin_form_host_kept(self):
        self.answers["plain.example"] = [PUBLIC]
        data = self.request(
            b"GET http://plain.example:8080/path?q=1 HTTP/1.1\r\n"
            b"Host: plain.example:8080\r\n"
            b"Proxy-Authorization: Basic c2VjcmV0\r\n"
            b"Proxy-Connection: keep-alive\r\n"
            b"Accept: text/html\r\n\r\n",
            read_until=b"origin-ok")
        self.assertIn(b"origin-ok", data)
        self.assertEqual(self.connects, [(PUBLIC, 8080)])
        sent = self.origin.received[0]
        self.assertTrue(
            sent.startswith(b"GET /path?q=1 HTTP/1.1\r\n"))
        self.assertIn(b"Host: plain.example:8080", sent)
        self.assertNotIn(b"Proxy-Authorization", sent)
        self.assertNotIn(b"c2VjcmV0", sent)
        self.assertIn(b"Accept: text/html", sent)
        self.assertEqual(
            self.proxy.status()["forwarded_http"], 1)

    def test_http_to_private_resolving_host_refused(self):
        self.answers["sneaky.example"] = [METADATA]
        data = self.request(
            b"GET http://sneaky.example/latest/meta-data/ "
            b"HTTP/1.1\r\nHost: sneaky.example\r\n\r\n")
        self.assertIn(b"403", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])
        self.assertEqual(self.origin.hits, 0)

    def test_fake_ip_http_needs_pinned_consent(self):
        # Fake-IP TUN answer: forwarded under the pinned
        # opt-in consent (stage A parity), refused without.
        self.answers["tun.example"] = ["198.18.83.217"]
        data = self.request(
            b"GET http://tun.example/ HTTP/1.1\r\n"
            b"Host: tun.example\r\n\r\n",
            read_until=b"origin-ok")
        self.assertIn(b"origin-ok", data)
        self.assertEqual(
            self.connects, [("198.18.83.217", 80)])
        strict = ConnectProxy(
            resolver=lambda h, p, t: ["198.18.83.217"],
            connector=lambda f, s, t: self.fail(
                "must not connect"),
            allow_fake_ip=False)
        port = strict.start()
        try:
            sock = socket.create_connection(
                ("127.0.0.1", port), timeout=5)
            try:
                sock.sendall(
                    b"GET http://tun.example/ HTTP/1.1\r\n"
                    b"Host: tun.example\r\n\r\n")
                self.assertIn(b"403", sock.recv(4096))
            finally:
                sock.close()
        finally:
            strict.stop()

    def test_host_uri_mismatch_refused(self):
        self.answers["plain.example"] = [PUBLIC]
        data = self.request(
            b"GET http://plain.example/ HTTP/1.1\r\n"
            b"Host: other.example\r\n\r\n")
        self.assertIn(b"400", data.split(b"\r\n")[0])
        self.assertEqual(self.connects, [])


@unittest.skipUnless(shutil.which("openssl"),
                     "openssl needed for the TLS fixture")
class TlsEndToEnd(_ProxyFixture):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="ms-connect-tls-")
        cls.cert = pathlib.Path(cls.tmp) / "pinned.crt"
        key = pathlib.Path(cls.tmp) / "pinned.key"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048",
             "-keyout", str(key), "-out", str(cls.cert),
             "-days", "2", "-nodes",
             "-subj", "/CN=pinned.example",
             "-addext", "subjectAltName=DNS:pinned.example"],
            check=True, capture_output=True)
        cls.key = key

    def test_sni_host_and_cert_name_original_host(self):
        seen = {}

        def tls_responder(conn, origin):
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(
                str(self.cert), str(self.key))
            context.sni_callback = (
                lambda _s, name, _c: seen.update(sni=name))
            with context.wrap_socket(
                    conn, server_side=True) as tls:
                data = tls.recv(65536)
                origin.record(data)
                body = b"tls-ok"
                tls.sendall(
                    b"HTTP/1.1 200 OK\r\nContent-Length: "
                    + str(len(body)).encode()
                    + b"\r\nConnection: close\r\n\r\n" + body)
        self.origin.responder = tls_responder
        self.answers["pinned.example"] = [PUBLIC]
        raw = socket.create_connection(
            ("127.0.0.1", self.port), timeout=5)
        try:
            raw.sendall(
                b"CONNECT pinned.example:443 HTTP/1.1\r\n"
                b"Host: pinned.example:443\r\n\r\n")
            head = b""
            while b"\r\n\r\n" not in head:
                head += raw.recv(4096)
            self.assertIn(b"200 Connection Established", head)
            context = ssl.create_default_context(
                cafile=str(self.cert))
            with context.wrap_socket(
                    raw, server_hostname="pinned.example") as tls:
                tls.sendall(
                    b"GET / HTTP/1.1\r\n"
                    b"Host: pinned.example\r\n"
                    b"Connection: close\r\n\r\n")
                data = b""
                while True:
                    chunk = tls.recv(4096)
                    if not chunk:
                        break
                    data += chunk
            self.assertIn(b"tls-ok", data)
        finally:
            raw.close()
        # TLS was end-to-end: SNI and Host name the original
        # hostname, the cert verified against it, and the
        # connect went to the validated public address.
        self.assertEqual(seen.get("sni"), "pinned.example")
        self.assertIn(b"Host: pinned.example",
                      self.origin.received[0])
        self.assertEqual(self.connects, [(PUBLIC, 443)])


class _FakeCDP:
    _dead = None

    def __init__(self):
        self.calls = []

    def call(self, method, params=None, timeout=None):
        self.calls.append(method)
        if method == "Runtime.evaluate":
            return {"result": {"value": {
                "url": "about:blank", "title": "",
                "ready": "complete"}}}
        return {}

    def close(self):
        pass


class _FakeProc:
    def poll(self):
        return None

    def terminate(self):
        pass

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass


class WiringFailClosed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-pinned-wire-")

    def test_born_off_and_pinned_is_a_mode(self):
        policy = BrowserPolicy(self.tmp)
        self.assertEqual(policy.page_egress_mode(), "off")
        self.assertIn("pinned", PAGE_EGRESS_MODES)
        policy.set_page_egress_mode({"mode": "pinned"})
        self.assertEqual(
            BrowserPolicy(self.tmp).page_egress_mode(),
            "pinned")
        view = policy.egress_view()
        self.assertIn("pinned", view["page_egress_modes"])
        self.assertIn("CONNECT proxy", view["note"])

    def test_pinned_policy_decides_like_deny_list(self):
        policy = BrowserPolicy(self.tmp)
        policy.set_page_egress_mode({"mode": "pinned"})
        policy.add_egress_rule({
            "effect": "deny", "host": "tracker.example",
            "methods": ["*"]})
        blocked = policy.page_egress_decide(
            "https://tracker.example/x.js", "GET", "Script")
        self.assertEqual(blocked["decision"], "block")
        private = policy.page_egress_decide(
            f"https://{METADATA}/latest/", "GET", "XHR")
        self.assertEqual(private["decision"], "block")

    def test_launch_args_have_no_direct_fallback(self):
        args = pinned_proxy_args(43123)
        self.assertIn(
            "--proxy-server=http://127.0.0.1:43123", args)
        self.assertIn("--proxy-bypass-list=<-loopback>", args)
        self.assertIn("--disable-quic", args)
        self.assertTrue(any(
            "disable_non_proxied_udp" in a for a in args))
        self.assertFalse(any(
            "direct" in a for a in args))

    def test_toggle_pinned_on_running_unproxied_refused(self):
        controller = BrowserController(self.tmp)
        controller._cdp = _FakeCDP()
        controller.set_page_egress("deny_list", lambda *a: {})
        with self.assertRaises(BrowserError) as ctx:
            controller.set_page_egress(
                "pinned", lambda *a: {})
        self.assertEqual(
            ctx.exception.code,
            "browser.page_egress_unavailable")
        # Mode unchanged: nothing claimed a pin it lacks.
        self.assertEqual(
            controller.page_egress_status()["mode"],
            "deny_list")

    def test_attach_in_pinned_mode_refused(self):
        controller = BrowserController(self.tmp)
        controller.set_page_egress("pinned", lambda *a: {})
        with mock.patch.dict(os.environ, {
                "NEUGI_BROWSER_CDP_URL":
                "http://127.0.0.1:9222"}):
            with self.assertRaises(BrowserError) as ctx:
                controller.start()
        self.assertEqual(
            ctx.exception.code,
            "browser.page_egress_unavailable")
        self.assertFalse(controller.running)

    def _fake_launch(self, controller):
        spawns = []

        def fake_popen(args, **kwargs):
            spawns.append(list(args))
            return _FakeProc()

        def fake_http_json(url, timeout=None, method=None):
            if url.endswith("/json/version"):
                return {"Browser": "Chromium/fake"}
            return [{
                "type": "page", "id": "tgt-1",
                "url": "about:blank", "title": "",
                "webSocketDebuggerUrl":
                "ws://127.0.0.1:9/devtools/page/tgt-1"}]

        patches = [
            mock.patch.object(
                browser_control, "discover_browser_binary",
                return_value="/fake/chrome"),
            mock.patch.object(
                browser_control.subprocess, "Popen",
                side_effect=fake_popen),
            mock.patch.object(
                browser_control, "_http_json",
                side_effect=fake_http_json),
            mock.patch.object(
                BrowserController, "_connect_cdp",
                return_value=_FakeCDP()),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return spawns

    def test_launch_injects_live_proxy_and_close_stops_it(self):
        controller = BrowserController(self.tmp)
        controller.set_page_egress("pinned", lambda *a: {})
        spawns = self._fake_launch(controller)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("NEUGI_BROWSER_CDP_URL", None)
            status = controller.start()
        self.assertEqual(len(spawns), 1)
        proxy = status["page_egress"]["pinned_proxy"]
        self.assertTrue(proxy["running"])
        self.assertTrue(proxy["required"])
        args = spawns[0]
        self.assertIn(
            f"--proxy-server=http://127.0.0.1:{proxy['port']}",
            args)
        self.assertIn("--disable-quic", args)
        # The injected proxy is really live and refuses a
        # metadata destination before any connect.
        sock = socket.create_connection(
            ("127.0.0.1", proxy["port"]), timeout=5)
        try:
            sock.sendall(
                f"CONNECT {METADATA}:80 HTTP/1.1\r\n"
                f"Host: {METADATA}:80\r\n\r\n".encode())
            self.assertIn(b"403", sock.recv(4096))
        finally:
            sock.close()
        controller.close()
        self.assertFalse(
            controller.page_egress_status()
            ["pinned_proxy"]["running"])
        with self.assertRaises(OSError):
            socket.create_connection(
                ("127.0.0.1", proxy["port"]), timeout=2)

    def test_proxy_start_failure_refuses_launch(self):
        controller = BrowserController(self.tmp)
        controller.set_page_egress("pinned", lambda *a: {})
        spawns = self._fake_launch(controller)
        with mock.patch.object(
                ConnectProxy, "start",
                side_effect=OSError("bind failed")):
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("NEUGI_BROWSER_CDP_URL", None)
                with self.assertRaises(BrowserError) as ctx:
                    controller.start()
        self.assertEqual(
            ctx.exception.code,
            "browser.page_egress_unavailable")
        # Chromium was never spawned unpinned.
        self.assertEqual(spawns, [])
        self.assertFalse(controller.running)

    def test_app_rolls_back_mode_on_controller_refusal(self):
        app = MotherShipApp(pathlib.Path(self.tmp) / "home")
        try:
            app.browser_egress_set_page_mode(
                {"mode": "deny_list"})
            app._browser._cdp = _FakeCDP()
            app._browser.set_page_egress(
                "deny_list", app._page_egress_decide)
            with self.assertRaises(BrowserError):
                app.browser_egress_set_page_mode(
                    {"mode": "pinned"})
            # Persisted policy and controller agree again.
            self.assertEqual(
                app.browser_policy.page_egress_mode(),
                "deny_list")
            self.assertEqual(
                app._browser.page_egress_status()["mode"],
                "deny_list")
        finally:
            app.close()


if __name__ == "__main__":
    unittest.main()
