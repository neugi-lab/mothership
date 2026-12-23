"""Per-host fake-IP TUN consent (fix-all lane A).

The P1: on a fake-IP TUN network api.subq.ai resolves into
198.18.0.0/15 and every live credential leg (chat/discuss/
fix/Frigate/BYOK/Telegram/webhook/MCP-OAuth) was refused,
because allow_fake_ip consent existed in the transport but
was wired to no user surface. Now the ``fake_ip_hosts``
setting / ``--allow-fake-ip-host`` CLI flag registers an
exact-hostname allowlist with the one transport owner and
every opener consults it. Default empty = fail closed.

Offline fixtures only: stub resolvers, a fake socket that
records the connect target and relays to a loopback origin,
no real key, no external network.
"""
import pathlib
import socket
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mothership_http_transport as transport
from mothership_http_transport import (
    PinnedEgressRefused, credential_opener,
    fake_ip_consent_hosts, normalise_fake_ip_hosts,
    pinned_addresses, read_capped, set_fake_ip_consent_hosts)

FAKE = "198.18.0.7"
_REAL_SOCKET = socket.socket
CONSENTED = "api.subq.ai"
OTHER = "other.example.com"


def _resolver(answers):
    def resolve(host, port, timeout):
        return list(answers[host])
    return resolve


class _Origin(BaseHTTPRequestHandler):
    hits = []

    def do_GET(self):
        type(self).hits.append((self.path, dict(self.headers)))
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


class _FakeSocket:
    """Records the pinned connect target, then relays to the
    loopback origin so the request bytes are observable."""

    connects = []
    origin_port = None

    def __init__(self, family, kind):
        self._real = _REAL_SOCKET(socket.AF_INET,
                                   socket.SOCK_STREAM)

    def settimeout(self, timeout):
        self._real.settimeout(timeout)

    def connect(self, sockaddr):
        type(self).connects.append(sockaddr)
        self._real.connect(("127.0.0.1", type(self).origin_port))

    def sendall(self, data):
        self._real.sendall(data)

    def recv(self, n):
        return self._real.recv(n)

    def makefile(self, *a, **kw):
        return self._real.makefile(*a, **kw)

    def close(self):
        self._real.close()


class _FakeSslContext:
    """wrap_socket passthrough that records the SNI hostname
    the transport verifies against."""

    sni = []

    def wrap_socket(self, raw, server_hostname=None):
        type(self).sni.append(server_hostname)
        return raw


class ConsentRegistry(unittest.TestCase):
    def setUp(self):
        set_fake_ip_consent_hosts("")
        self.addCleanup(set_fake_ip_consent_hosts, "")

    def test_default_empty_fail_closed(self):
        self.assertEqual(fake_ip_consent_hosts(), frozenset())
        with self.assertRaises(PinnedEgressRefused) as ctx:
            pinned_addresses(
                CONSENTED, 443,
                resolver=_resolver({CONSENTED: [FAKE]}),
                allow_fake_ip=fake_ip_consent_hosts())
        self.assertIn("fake-IP consent", str(ctx.exception))
        self.assertIn(CONSENTED, str(ctx.exception))

    def test_allowlist_shape_refuses_wildcards_and_ips(self):
        for bad in ("*.subq.ai", "198.18.0.7", "10.0.0.1",
                    "localhost", "printer.local", "intranet",
                    "https://api.subq.ai", "api.subq.ai:443"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    normalise_fake_ip_hosts(bad)
        self.assertEqual(
            normalise_fake_ip_hosts("API.SubQ.ai, api.subq.ai"),
            frozenset({CONSENTED}))

    def test_consented_host_allowed_other_host_refused(self):
        set_fake_ip_consent_hosts(CONSENTED)
        addrs = pinned_addresses(
            CONSENTED, 443,
            resolver=_resolver({CONSENTED: [FAKE]}),
            allow_fake_ip=fake_ip_consent_hosts())
        self.assertEqual(addrs[0][1], (FAKE, 443))
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses(
                OTHER, 443,
                resolver=_resolver({OTHER: [FAKE]}),
                allow_fake_ip=fake_ip_consent_hosts())
        # Subdomain of a consented host is a different host.
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses(
                "evil." + CONSENTED, 443,
                resolver=_resolver({"evil." + CONSENTED: [FAKE]}),
                allow_fake_ip=fake_ip_consent_hosts())

    def test_rebinding_private_still_refused_with_consent(self):
        set_fake_ip_consent_hosts(CONSENTED)
        for answers in ([FAKE, "10.0.0.5"], ["10.0.0.5"],
                        ["169.254.169.254"], ["127.0.0.1"],
                        [FAKE, "169.254.169.254"]):
            with self.subTest(answers=answers):
                with self.assertRaises(PinnedEgressRefused):
                    pinned_addresses(
                        CONSENTED, 443,
                        resolver=_resolver({CONSENTED: answers}),
                        allow_fake_ip=fake_ip_consent_hosts())

    def test_plaintext_and_literal_still_refused(self):
        set_fake_ip_consent_hosts(CONSENTED)
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses(
                CONSENTED, 80, scheme="http",
                resolver=_resolver({CONSENTED: [FAKE]}),
                allow_fake_ip=fake_ip_consent_hosts())
        with self.assertRaises(PinnedEgressRefused):
            pinned_addresses(
                FAKE, 443,
                allow_fake_ip=fake_ip_consent_hosts())


class CredentialWire(unittest.TestCase):
    """The opener every credential leg builds: consent in
    force at construction, refusal before any connect."""

    def setUp(self):
        set_fake_ip_consent_hosts("")
        self.addCleanup(set_fake_ip_consent_hosts, "")
        _Origin.hits = []
        _FakeSocket.connects = []
        _FakeSslContext.sni = []
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Origin)
        thread = threading.Thread(
            target=lambda: server.serve_forever(0.05),
            daemon=True)
        thread.start()
        self.addCleanup(
            lambda s=server: (s.shutdown(), s.server_close()))
        _FakeSocket.origin_port = server.server_address[1]
        # Shim the transport module's socket reference only;
        # patching stdlib socket.socket would break the
        # loopback origin's accept() too.
        import types
        shim = types.SimpleNamespace(
            socket=_FakeSocket, AF_INET=socket.AF_INET,
            AF_INET6=socket.AF_INET6,
            SOCK_STREAM=socket.SOCK_STREAM,
            SOL_SOCKET=socket.SOL_SOCKET,
            SO_REUSEADDR=socket.SO_REUSEADDR,
            SHUT_RDWR=socket.SHUT_RDWR,
            SHUT_WR=socket.SHUT_WR,
            timeout=socket.timeout,
            IPPROTO_TCP=socket.IPPROTO_TCP,
            getaddrinfo=socket.getaddrinfo)
        real_module = transport.socket
        transport.socket = shim
        self.addCleanup(setattr, transport, "socket",
                        real_module)

    def _opener(self):
        return credential_opener(
            resolver=_resolver({CONSENTED: [FAKE],
                                OTHER: [FAKE]}),
            ssl_context=_FakeSslContext())

    def test_no_consent_credential_never_connects(self):
        req = urllib.request.Request(
            f"https://{CONSENTED}/v1/chat",
            headers={"Authorization": "Bearer fixture-key"})
        with self.assertRaises(PinnedEgressRefused):
            self._opener().open(req, timeout=5)
        self.assertEqual(_FakeSocket.connects, [])
        self.assertEqual(_Origin.hits, [])

    def test_consented_host_connects_pinned_with_credential(self):
        set_fake_ip_consent_hosts(CONSENTED)
        req = urllib.request.Request(
            f"https://{CONSENTED}/v1/chat",
            headers={"Authorization": "Bearer fixture-key"})
        with self._opener().open(req, timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(read_capped(resp, 1024),
                             b'{"ok": true}')
        # Connected to the validated fake-IP address, TLS
        # identity named the consented hostname, Host and
        # credential went to that host only.
        self.assertEqual(_FakeSocket.connects, [(FAKE, 443)])
        self.assertEqual(_FakeSslContext.sni, [CONSENTED])
        self.assertEqual(_Origin.hits[0][1]["Host"], CONSENTED)
        self.assertEqual(
            _Origin.hits[0][1]["Authorization"],
            "Bearer fixture-key")

    def test_wrong_host_credential_never_leaks(self):
        set_fake_ip_consent_hosts(CONSENTED)
        req = urllib.request.Request(
            f"https://{OTHER}/v1/chat",
            headers={"Authorization": "Bearer fixture-key"})
        with self.assertRaises(PinnedEgressRefused):
            self._opener().open(req, timeout=5)
        self.assertEqual(_FakeSocket.connects, [])
        self.assertEqual(_Origin.hits, [])

    def test_explicit_false_overrides_registry(self):
        set_fake_ip_consent_hosts(CONSENTED)
        opener = credential_opener(
            resolver=_resolver({CONSENTED: [FAKE]}),
            ssl_context=_FakeSslContext(),
            allow_fake_ip=False)
        req = urllib.request.Request(f"https://{CONSENTED}/")
        with self.assertRaises(PinnedEgressRefused):
            opener.open(req, timeout=5)
        self.assertEqual(_FakeSocket.connects, [])


class SettingsAndCliSurface(unittest.TestCase):
    def setUp(self):
        set_fake_ip_consent_hosts("")
        self.addCleanup(set_fake_ip_consent_hosts, "")

    def test_setting_defaults_empty_and_validates(self):
        from mothership_gateway.settings import (
            SettingsError, SettingsStore)
        from mothership_trust.authority import mint_human_stamp
        with tempfile.TemporaryDirectory() as home:
            store = SettingsStore(home)
            self.assertEqual(store.get("fake_ip_hosts"), "")
            card = next(c for c in store.cards()
                        if c["key"] == "fake_ip_hosts")
            self.assertIn("198.18", card["help"])
            self.assertIn("Warning", card["help"])

            def save(value):
                stamp = mint_human_stamp(
                    "settings", target="fake_ip_hosts",
                    payload={"key": "fake_ip_hosts",
                             "value": value})
                return store.set("fake_ip_hosts", value,
                                 provenance=stamp)

            self.assertEqual(
                save("API.SubQ.ai, api.example.com"),
                "api.example.com,api.subq.ai")
            self.assertEqual(store.get("fake_ip_hosts"),
                             "api.example.com,api.subq.ai")
            # CLI settings set splits commas into a list.
            self.assertEqual(save(["api.subq.ai"]), CONSENTED)
            for bad in ("*.subq.ai", "198.18.0.7", "localhost"):
                with self.subTest(bad=bad):
                    with self.assertRaises(SettingsError):
                        save(bad)
            self.assertEqual(store.get("fake_ip_hosts"),
                             CONSENTED)

    def test_app_sync_registers_and_clears(self):
        from mothership_app.app_server import MotherShipApp
        with tempfile.TemporaryDirectory() as home:
            app = MotherShipApp(home)
            try:
                self.assertEqual(fake_ip_consent_hosts(),
                                 frozenset())
                app.set_setting("fake_ip_hosts", CONSENTED)
                self.assertEqual(fake_ip_consent_hosts(),
                                 frozenset({CONSENTED}))
                app.set_setting("fake_ip_hosts", "")
                self.assertEqual(fake_ip_consent_hosts(),
                                 frozenset())
            finally:
                app.close()

    def test_cli_flags_exist(self):
        import subprocess
        for command in ("fix", "assist", "models",
                        "research"):
            out = subprocess.run(
                [sys.executable, str(ROOT / "neugi_cli.py"),
                 command, "--help"],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(out.returncode, 0, out.stderr)
            self.assertIn("--allow-fake-ip-host", out.stdout,
                          command)

    def test_cli_apply_merges_setting_and_flags(self):
        import types
        import neugi_cli
        from mothership_gateway.settings import SettingsStore
        from mothership_trust.authority import mint_human_stamp
        with tempfile.TemporaryDirectory() as home:
            store = SettingsStore(home)
            stamp = mint_human_stamp(
                "settings", target="fake_ip_hosts",
                payload={"key": "fake_ip_hosts",
                         "value": "api.example.com"})
            store.set("fake_ip_hosts", "api.example.com",
                      provenance=stamp)
            args = types.SimpleNamespace(
                organism_home=home,
                allow_fake_ip_host=[CONSENTED])
            self.assertIsNone(
                neugi_cli._apply_fake_ip_consent(args))
            self.assertEqual(
                fake_ip_consent_hosts(),
                frozenset({CONSENTED, "api.example.com"}))
            bad = types.SimpleNamespace(
                organism_home=home,
                allow_fake_ip_host=["*.subq.ai"])
            self.assertEqual(
                neugi_cli._apply_fake_ip_consent(bad), 2)


class OtherLegsConsultRegistry(unittest.TestCase):
    """Connector runtime + MCP HTTP pin in their own owners;
    both must honour the same per-host consent, https only."""

    def setUp(self):
        set_fake_ip_consent_hosts("")
        self.addCleanup(set_fake_ip_consent_hosts, "")

    def test_connector_runtime(self):
        from unittest import mock
        from mothership_connectors import connector_runtime
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                  (FAKE, 443))]
        with mock.patch.object(
                connector_runtime, "_resolve_bounded",
                return_value=infos):
            with self.assertRaises(
                    connector_runtime.RuntimeRefused):
                connector_runtime._resolve_validated(
                    CONSENTED, 443, False)
            set_fake_ip_consent_hosts(CONSENTED)
            out = connector_runtime._resolve_validated(
                CONSENTED, 443, False)
            self.assertEqual(out[0][1], (FAKE, 443))
            with self.assertRaises(
                    connector_runtime.RuntimeRefused):
                connector_runtime._resolve_validated(
                    OTHER, 443, False)
            with self.assertRaises(
                    connector_runtime.RuntimeRefused):
                connector_runtime._resolve_validated(
                    CONSENTED, 80, False, scheme="http")

    def test_web_research_per_host(self):
        from unittest import mock
        import web_research
        infos = [(socket.AF_INET, socket.SOCK_STREAM, 6, "",
                  (FAKE, 443))]
        with mock.patch.object(
                web_research, "_resolve_bounded",
                return_value=infos):
            with self.assertRaises(
                    web_research.WebResearchError):
                web_research._resolve_provider(
                    CONSENTED, 5, fake_ip_consent=frozenset())
            out, mode = web_research._resolve_provider(
                CONSENTED, 5,
                fake_ip_consent=frozenset({CONSENTED}))
            self.assertEqual(mode, "fake_ip_tun")
            with self.assertRaises(
                    web_research.WebResearchError):
                web_research._resolve_provider(
                    OTHER, 5,
                    fake_ip_consent=frozenset({CONSENTED}))


if __name__ == "__main__":
    unittest.main()
