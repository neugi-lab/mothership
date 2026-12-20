"""DNS pinning for the Python/urllib egress leg
(mothership_http_transport, the one owner).

Offline and deterministic: stub resolvers, loopback servers,
and a local TLS fixture. No external network. Browser
page-egress stage A is resolve-and-block, not pinning, and is
not claimed here.
"""
import pathlib
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_http_transport import (
    PinnedEgressRefused, credential_opener, download_opener,
    pinned_addresses, read_capped)

PUBLIC = "93.184.216.34"  # genuinely global (example.com)


def _serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=lambda: server.serve_forever(0.05),
                              daemon=True)
    thread.start()
    return server, server.server_address[1]


class _Recorder:
    """Stub resolver: host -> [ip, ...] or host -> callable
    returning successive answers; counts every call."""

    def __init__(self, answers):
        self.answers = answers
        self.calls = []

    def __call__(self, host, port, timeout):
        self.calls.append(host)
        answer = self.answers[host]
        if callable(answer):
            return answer()
        return list(answer)


class AddressPolicy(unittest.TestCase):
    def resolve(self, host, answers, **kwargs):
        stub = _Recorder({host: answers})
        return pinned_addresses(
            host, 443, resolver=stub, **kwargs), stub

    def test_public_answers_pin(self):
        addrs, stub = self.resolve(
            "api.example.com", [PUBLIC, "8.8.8.8"])
        self.assertEqual(
            [sockaddr[0] for _fam, sockaddr in addrs],
            [PUBLIC, "8.8.8.8"])
        self.assertEqual(stub.calls, ["api.example.com"])

    def test_mixed_public_private_poisons_whole_lookup(self):
        with self.assertRaises(PinnedEgressRefused):
            self.resolve("api.example.com",
                         [PUBLIC, "10.0.0.5"])

    def test_non_public_answers_refused(self):
        for ip in ("10.0.0.5", "192.168.1.1", "172.16.0.9",
                   "169.254.169.254", "100.64.0.1",
                   "100.100.100.200", "127.0.0.1", "::1",
                   "fe80::1", "fd00::1", "fec0::1",
                   "::ffff:127.0.0.1", "::ffff:10.0.0.1",
                   "64:ff9b::a9fe:a9fe", "0.0.0.0"):
            with self.subTest(ip=ip):
                with self.assertRaises(PinnedEgressRefused):
                    self.resolve("api.example.com", [ip])

    def test_literal_private_and_numeric_spellings_refused(self):
        for host in ("10.0.0.5", "169.254.169.254",
                     "2130706433", "0x7f000001", "0177.0.0.1",
                     "127.1", "metadata", "printer.local"):
            with self.subTest(host=host):
                with self.assertRaises(PinnedEgressRefused):
                    pinned_addresses(host, 443,
                                     resolver=_Recorder({}))

    def test_fake_ip_needs_explicit_https_consent(self):
        with self.assertRaises(PinnedEgressRefused):
            self.resolve("api.example.com", ["198.18.0.7"])
        addrs, _stub = self.resolve(
            "api.example.com", ["198.18.0.7"],
            allow_fake_ip=True)
        self.assertEqual(addrs[0][1][0], "198.18.0.7")
        # Plaintext http: TLS identity cannot pin the leg.
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses(
                "api.example.com", 80, scheme="http",
                resolver=_Recorder(
                    {"api.example.com": ["198.18.0.7"]}),
                allow_fake_ip=True)
        # A literal fake-IP host stays refused even with
        # consent (check_egress_host parity).
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses("198.18.0.7", 443,
                             allow_fake_ip=True)
        # Fake-IP mixed with a genuinely private answer still
        # poisons the lookup under consent.
        with self.assertRaises(PinnedEgressRefused):
            self.resolve("api.example.com",
                         ["198.18.0.7", "10.0.0.5"],
                         allow_fake_ip=True)

    def test_loopback_shape_must_stay_loopback(self):
        addrs, _stub = self.resolve("localhost", ["127.0.0.1"])
        self.assertEqual(addrs[0][1][0], "127.0.0.1")
        addrs, _stub = self.resolve(
            "app.localhost", ["::1"])
        self.assertEqual(addrs[0][1][0], "::1")
        # Poisoned localhost escaping loopback is refused.
        for ip in (PUBLIC, "10.0.0.5"):
            with self.assertRaises(PinnedEgressRefused):
                self.resolve("localhost", [ip])
        # Literal loopback needs no DNS at all.
        addrs = pinned_addresses("127.0.0.1", 8080)
        self.assertEqual(addrs[0][1], ("127.0.0.1", 8080))

    def test_explicit_allow_private_hosts_only(self):
        addrs, _stub = self.resolve(
            "nas.home.arpa", ["192.168.1.10"],
            allow_private_hosts=("nas.home.arpa",))
        self.assertEqual(addrs[0][1][0], "192.168.1.10")
        with self.assertRaises(PinnedEgressRefused):
            self.resolve(
                "other.home.arpa", ["192.168.1.10"],
                allow_private_hosts=("nas.home.arpa",))


class PinnedWire(unittest.TestCase):
    def _origin(self, hits):
        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, dict(self.headers)))
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server, port = _serve(Origin)
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        return port

    def test_connect_uses_validated_ip_resolve_once(self):
        hits = []
        port = self._origin(hits)
        answers = iter([["127.0.0.1"], ["127.0.0.2"]])
        stub = _Recorder(
            {"pinned.test": lambda: next(answers)})
        opener = credential_opener(
            resolver=stub,
            allow_private_hosts=("pinned.test",))
        req = urllib.request.Request(
            f"http://pinned.test:{port}/chat",
            headers={"Authorization": "Bearer k"})
        with opener.open(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(read_capped(resp, 1024),
                             b'{"ok": true}')
        # Exactly one resolution; a second (rebinding) answer
        # was never even asked for, and the Host header names
        # the original host, not the pinned IP.
        self.assertEqual(stub.calls, ["pinned.test"])
        self.assertEqual(hits[0][1]["Host"],
                         f"pinned.test:{port}")
        self.assertEqual(hits[0][1]["Authorization"],
                         "Bearer k")

    def test_rebinding_answer_refused_before_connect(self):
        hits = []
        port = self._origin(hits)
        stub = _Recorder({"evil.test": ["127.0.0.1"]})
        opener = credential_opener(resolver=stub)
        req = urllib.request.Request(
            f"http://evil.test:{port}/steal",
            headers={"Authorization": "Bearer k"})
        with self.assertRaises(PinnedEgressRefused):
            opener.open(req, timeout=5)
        self.assertEqual(hits, [])  # target never contacted

    def test_connect_falls_back_across_validated_addresses(self):
        hits = []
        port = self._origin(hits)
        stub = _Recorder(
            {"pinned.test": ["127.0.0.2", "127.0.0.1"]})
        opener = credential_opener(
            resolver=stub,
            allow_private_hosts=("pinned.test",))
        req = urllib.request.Request(
            f"http://pinned.test:{port}/chat")
        with opener.open(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            read_capped(resp, 1024)
        self.assertEqual(len(hits), 1)

    def test_ipv6_loopback_literal_wire(self):
        hits = []
        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append(dict(self.headers))
                body = b"{}"
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        class Server6(ThreadingHTTPServer):
            address_family = __import__("socket").AF_INET6

        try:
            server = Server6(("::1", 0), Origin)
        except OSError:
            self.skipTest("no IPv6 loopback on this host")
        thread = threading.Thread(
            target=lambda: server.serve_forever(0.05),
            daemon=True)
        thread.start()
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        port = server.server_address[1]
        req = urllib.request.Request(
            f"http://[::1]:{port}/json/version")
        with credential_opener().open(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(read_capped(resp, 1024), b"{}")
        self.assertEqual(hits[0]["Host"], f"[::1]:{port}")

    def test_error_status_shape_preserved(self):
        class Broken(BaseHTTPRequestHandler):
            def do_GET(self):
                body = b"provider says no"
                self.send_response(500)
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server, port = _serve(Broken)
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/x")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            credential_opener().open(req, timeout=5)
        self.assertEqual(ctx.exception.code, 500)
        self.assertEqual(ctx.exception.read(),
                         b"provider says no")


class DownloadRedirects(unittest.TestCase):
    def _servers(self):
        seen = {"target": []}

        class Target(BaseHTTPRequestHandler):
            def do_GET(self):
                seen["target"].append(dict(self.headers))
                body = b"artifact-bytes"
                self.send_response(200)
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        target, target_port = _serve(Target)
        self.addCleanup(
            lambda s=target: (s.shutdown(), s.server_close()))
        self.target_port = target_port
        return seen

    def _redirector(self, location):
        class Redirector(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", location)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *a):
                pass

        server, port = _serve(Redirector)
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        return port

    def test_redirect_repins_and_strips_auth_cross_host(self):
        seen = self._servers()
        redir_port = self._redirector(
            f"http://cdn.test:{self.target_port}/file")
        stub = _Recorder({"origin.test": ["127.0.0.1"],
                          "cdn.test": ["127.0.0.1"]})
        opener = download_opener(
            resolver=stub,
            allow_private_hosts=("origin.test", "cdn.test"))
        req = urllib.request.Request(
            f"http://origin.test:{redir_port}/file",
            headers={"Authorization": "Bearer k",
                     "Cookie": "session=1"})
        with opener.open(req, timeout=5) as resp:
            self.assertEqual(read_capped(resp, 1024),
                             b"artifact-bytes")
            self.assertIn("cdn.test", resp.geturl())
        # Re-resolved (and so re-validated/re-pinned) per hop.
        self.assertEqual(stub.calls,
                         ["origin.test", "cdn.test"])
        self.assertNotIn("Authorization", seen["target"][0])
        self.assertNotIn("Cookie", seen["target"][0])
        self.assertEqual(seen["target"][0]["Host"],
                         f"cdn.test:{self.target_port}")

    def test_redirect_to_private_refused(self):
        seen = self._servers()
        for location in (
                f"http://evil.test:{self.target_port}/file",
                "http://169.254.169.254/latest/meta-data"):
            with self.subTest(location=location):
                redir_port = self._redirector(location)
                stub = _Recorder(
                    {"origin.test": ["127.0.0.1"],
                     "evil.test": ["127.0.0.1"]})
                opener = download_opener(
                    resolver=stub,
                    allow_private_hosts=("origin.test",))
                req = urllib.request.Request(
                    f"http://origin.test:{redir_port}/file")
                with self.assertRaises(PinnedEgressRefused):
                    opener.open(req, timeout=5)
        self.assertEqual(seen["target"], [])


@unittest.skipUnless(shutil.which("openssl"),
                     "openssl needed for the TLS fixture")
class PinnedTls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(cls.tmp.name)
        cls.certs = {}
        for name in ("pinned.test", "other.test"):
            key = base / f"{name}.key"
            cert = base / f"{name}.crt"
            subprocess.run(
                ["openssl", "req", "-x509", "-newkey",
                 "rsa:2048", "-keyout", str(key), "-out",
                 str(cert), "-days", "2", "-nodes",
                 "-subj", f"/CN={name}",
                 "-addext",
                 f"subjectAltName=DNS:{name}"],
                check=True, capture_output=True)
            cls.certs[name] = (cert, key)
        bundle = base / "bundle.pem"
        bundle.write_bytes(
            cls.certs["pinned.test"][0].read_bytes()
            + cls.certs["other.test"][0].read_bytes())
        cls.bundle = bundle

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def _tls_origin(self, cert_name, hits, sni_seen):
        class Origin(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((self.path, dict(self.headers)))
                if self.path == "/downgrade":
                    self.send_response(302)
                    self.send_header(
                        "Location",
                        "http://pinned.test/file")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                body = b'{"ok": true}'
                self.send_response(200)
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cert, key = self.certs[cert_name]
        context.load_cert_chain(str(cert), str(key))
        context.sni_callback = (
            lambda sock, name, ctx: sni_seen.append(name))
        server.socket = context.wrap_socket(
            server.socket, server_side=True)
        thread = threading.Thread(
            target=lambda: server.serve_forever(0.05),
            daemon=True)
        thread.start()
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        return server.server_address[1]

    def _opener(self, follow=False):
        stub = _Recorder({"pinned.test": ["127.0.0.1"]})
        factory = download_opener if follow \
            else credential_opener
        return factory(
            resolver=stub,
            ssl_context=ssl.create_default_context(
                cafile=str(self.bundle)),
            allow_private_hosts=("pinned.test",)), stub

    def test_sni_host_and_cert_name_the_original_host(self):
        hits, sni_seen = [], []
        port = self._tls_origin("pinned.test", hits, sni_seen)
        opener, stub = self._opener()
        req = urllib.request.Request(
            f"https://pinned.test:{port}/chat",
            headers={"Authorization": "Bearer k"})
        with opener.open(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(read_capped(resp, 1024),
                             b'{"ok": true}')
        self.assertEqual(stub.calls, ["pinned.test"])
        self.assertEqual(sni_seen, ["pinned.test"])
        self.assertEqual(hits[0][1]["Host"],
                         f"pinned.test:{port}")

    def test_cert_hostname_mismatch_refused(self):
        hits, sni_seen = [], []
        # Trusted cert, wrong name: verification is against
        # the original hostname, not the pinned IP.
        port = self._tls_origin("other.test", hits, sni_seen)
        opener, _stub = self._opener()
        req = urllib.request.Request(
            f"https://pinned.test:{port}/chat",
            headers={"Authorization": "Bearer k"})
        with self.assertRaises(urllib.error.URLError) as ctx:
            opener.open(req, timeout=5)
        self.assertIsInstance(
            ctx.exception.reason,
            ssl.SSLCertVerificationError)
        self.assertEqual(hits, [])

    def test_https_to_http_redirect_downgrade_refused(self):
        hits, sni_seen = [], []
        port = self._tls_origin("pinned.test", hits, sni_seen)
        opener, _stub = self._opener(follow=True)
        req = urllib.request.Request(
            f"https://pinned.test:{port}/downgrade")
        with self.assertRaises(PinnedEgressRefused):
            opener.open(req, timeout=5)


if __name__ == "__main__":
    unittest.main()
