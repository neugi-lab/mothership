"""MCP live-provider lane: external-process proof + opt-in live.

Offline, deterministic part: tools/call end-to-end against the
standalone fixture server in examples/mcp_fixture_server.py,
running as a SEPARATE process MotherShip does not host:

- stdio: registry add (born disabled) -> test (tools/list
  only) -> toggle (pin) -> approval card mint (runs nothing)
  -> approve (exactly one tools/call, Proof receipt) ->
  replay refused.
- HTTP: same flow against the fixture's Streamable-HTTP mode
  requiring a bearer token. The registry stores only the
  bearer_env NAME; the value comes from the process
  environment at connect time. Unset env refuses before any
  request is sent, a wrong token gets the server's 401, and
  the token value appears in neither the registry file, the
  audit log, the API view, nor the receipt.

Live part (opt-in, skipped honestly without env): set
  MOTHERSHIP_MCP_LIVE_URL=https://provider.example/mcp
  MOTHERSHIP_MCP_LIVE_BEARER_ENV=NAME_OF_ENV_VAR_WITH_TOKEN
      (optional; omit for a no-auth provider)
to run initialize + tools/list against a real provider
through the same registry gates (born disabled, test, pin on
toggle). A real tools/call additionally needs
  MOTHERSHIP_MCP_LIVE_TOOL=<tool name>
  MOTHERSHIP_MCP_LIVE_ARGS='{"...": ...}'   (optional)
  MOTHERSHIP_MCP_LIVE_APPROVE=1
because calling a third-party tool can cost money or change
state; without all three, nothing is called. No key is ever
hardcoded here, and no paid service is contacted by default.
"""
import json
import os
import pathlib
import queue
import threading
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.app_server import (  # noqa: E402
    AppServerError, MotherShipApp)
from mothership_app.mcp_registry import (  # noqa: E402
    McpRegistryError)
from mothership_trust.authority import mint_human_stamp  # noqa: E402
from mothership_mcp.client import (  # noqa: E402
    HttpTransport, McpError)

FIXTURE = ROOT / "examples" / "mcp_fixture_server.py"
# Built by concatenation; a fixture value, not a real secret.
TOKEN = "fixture-" + "token-" + "x" * 24
CLIENT_ENV = "MOTHERSHIP_TEST_MCP_BEARER"
SERVER_ENV = "MCP_FIXTURE_TOKEN"


def stamp(scope, payload, target):
    return mint_human_stamp(scope, target=target,
                            payload=payload)


class ExternalFixtureBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        self.app = MotherShipApp(self.home)
        self.registry = self.app.mcp_registry
        self.log = self.home / "fixture.log"
        self.proc = None

    def tearDown(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                # Reap after kill too: a still-dying fixture
                # holds its port/log into the next test and
                # blocks tmp cleanup on Windows.
                self.proc.wait(timeout=5)
            if self.proc.stdout is not None:
                self.proc.stdout.close()
        self.app.close()
        self.tmp.cleanup()

    def log_lines(self):
        if not self.log.exists():
            return []
        return self.log.read_text(
            encoding="utf-8").splitlines()

    def calls(self):
        return [line[5:] for line in self.log_lines()
                if line.startswith("call:")]

    def enable(self, server_id):
        tested = self.registry.test_server(server_id, stamp)
        self.assertTrue(tested["status"].startswith("ok"),
                        tested["status"])
        self.assertNotIn("tools/call", self.log_lines())
        view = self.registry.toggle_server(
            server_id, {"enabled": True}, stamp)
        self.assertTrue(view["enabled"])
        for tool in view["tools"]:
            self.assertEqual(tool["pin_status"], "pinned")
        return view


class ExternalStdioFixture(ExternalFixtureBase):
    def test_tools_call_against_standalone_process(self):
        server = self.registry.add_server({
            "name": "External Fixture", "transport": "stdio",
            "command": f'"{sys.executable}" "{FIXTURE}" '
                       f'--log "{self.log}"'})
        self.assertFalse(server["enabled"])  # born disabled
        self.enable(server["id"])
        card = self.app.mcp_call_card(
            server["id"],
            {"tool": "add", "arguments": {"a": 2, "b": 3}})
        self.assertEqual(self.calls(), [])  # mint runs nothing
        view = self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(self.calls(), ["add"])  # exactly once
        receipt = view["agent_result"]
        self.assertIn('"5"', receipt["result_preview"])
        self.assertFalse(receipt["trusted"])
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(self.calls(), ["add"])  # no replay


class ExternalHttpFixture(ExternalFixtureBase):
    def start_fixture(self):
        # Port 0 + the fixture's own READY line: no
        # free-port race (another process taking the port
        # between probe and bind, resetting connections)
        # and no throwaway probe connection for the
        # single accept loop to abort on (reaudit
        # v0.10.14 ConnectionAbortedError flake).
        env = dict(os.environ)
        env[SERVER_ENV] = TOKEN
        err_path = self.home / "fixture-stderr.log"
        with open(err_path, "wb") as err:
            self.proc = subprocess.Popen(
                [sys.executable, str(FIXTURE), "--http", "0",
                 "--token-env", SERVER_ENV,
                 "--log", str(self.log)],
                env=env, stdout=subprocess.PIPE, stderr=err)
        lines = queue.Queue()

        def _read_ready():
            try:
                lines.put(self.proc.stdout.readline())
            except Exception:
                lines.put("")

        threading.Thread(
            target=_read_ready, daemon=True).start()
        try:
            line = lines.get(timeout=20)
        except queue.Empty:
            line = ""
        if isinstance(line, bytes):
            line = line.decode("ascii", errors="replace")
        parts = line.split()
        if len(parts) != 2 or parts[0] != "READY" \
                or not parts[1].isdigit():
            detail = err_path.read_text(
                encoding="utf-8", errors="replace")[-500:]
            self.fail(
                "fixture HTTP server did not start: "
                f"ready={line!r} stderr={detail!r}")
        return f"http://127.0.0.1:{parts[1]}/mcp"

    def add_http(self, url):
        return self.registry.add_server({
            "name": "External HTTP", "transport": "http",
            "url": url, "bearer_env": CLIENT_ENV})

    def test_bearer_env_end_to_end_and_token_never_stored(self):
        url = self.start_fixture()
        with mock.patch.dict(os.environ,
                             {CLIENT_ENV: TOKEN}):
            server = self.add_http(url)
            self.assertFalse(server["enabled"])
            self.assertEqual(server["bearer_env"], CLIENT_ENV)
            self.enable(server["id"])
            card = self.app.mcp_call_card(
                server["id"],
                {"tool": "echo",
                 "arguments": {"text": "over http"}})
            self.assertEqual(self.calls(), [])
            view = self.app.resolve_decision(
                card["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(self.calls(), ["echo"])
        self.assertIn("echo:over http",
                      view["agent_result"]["result_preview"])
        self.assertIn("auth:ok", self.log_lines())
        # The token value is in no stored or shown artifact:
        # registry file, audit log, API view, receipt.
        for path in ("mcp-servers.json", "mcp-audit.jsonl"):
            text = (self.home / path).read_text(
                encoding="utf-8")
            self.assertNotIn(TOKEN, text, path)
        self.assertNotIn(
            TOKEN, json.dumps(self.registry.list_servers()))
        self.assertNotIn(TOKEN, json.dumps(view))

    def test_unset_bearer_env_refuses_before_any_request(self):
        url = self.start_fixture()
        with mock.patch.dict(os.environ):
            os.environ.pop(CLIENT_ENV, None)
            server = self.add_http(url)
            tested = self.registry.test_server(
                server["id"], stamp)
        self.assertIn("error", tested["status"])
        self.assertIn(CLIENT_ENV, tested["status"])
        self.assertEqual(tested["tools"], [])
        self.assertFalse(tested["enabled"])
        self.assertEqual(self.log_lines(), [])  # nothing sent

    def test_wrong_bearer_token_gets_401_and_calls_nothing(self):
        url = self.start_fixture()
        with mock.patch.dict(os.environ,
                             {CLIENT_ENV: "wrong-" + "y" * 24}):
            server = self.add_http(url)
            tested = self.registry.test_server(
                server["id"], stamp)
        self.assertIn("401", tested["status"])
        self.assertEqual(tested["tools"], [])
        self.assertIn("auth:reject", self.log_lines())
        self.assertEqual(self.calls(), [])


class BearerEnvValidation(ExternalFixtureBase):
    def test_bearer_env_shape_and_transport_rules(self):
        bad = [
            # stdio takes no bearer_env
            {"name": "A", "transport": "stdio",
             "command": "true", "bearer_env": CLIENT_ENV},
            # a value, not a name
            {"name": "B", "transport": "http",
             "url": "https://example.com/mcp",
             "bearer_env": "NAME=" + TOKEN},
            {"name": "C", "transport": "http",
             "url": "https://example.com/mcp",
             "bearer_env": TOKEN},
            {"name": "D", "transport": "http",
             "url": "https://example.com/mcp",
             "bearer_env": ""},
            {"name": "E", "transport": "http",
             "url": "https://example.com/mcp",
             "bearer_env": 42},
            # unknown secret field still refused outright
            {"name": "F", "transport": "http",
             "url": "https://example.com/mcp",
             "token": TOKEN},
        ]
        for body in bad:
            with self.assertRaises(McpRegistryError, msg=body):
                self.registry.add_server(body)
        # No-auth HTTP stays valid; bearer_env is optional.
        server = self.registry.add_server({
            "name": "NoAuth", "transport": "http",
            "url": "https://example.com/mcp"})
        self.assertIsNone(server["bearer_env"])
        self.assertFalse(server["enabled"])


@unittest.skipUnless(
    os.environ.get("MOTHERSHIP_MCP_LIVE_URL"),
    "live MCP provider not configured: set "
    "MOTHERSHIP_MCP_LIVE_URL (and optionally "
    "MOTHERSHIP_MCP_LIVE_BEARER_ENV naming the env var "
    "holding the token); see module docstring")
class LiveProviderOptIn(ExternalFixtureBase):
    """Real provider, only when the user opts in via env."""

    def test_live_provider(self):
        body = {"name": "Live Provider", "transport": "http",
                "url": os.environ["MOTHERSHIP_MCP_LIVE_URL"]}
        bearer_env = os.environ.get(
            "MOTHERSHIP_MCP_LIVE_BEARER_ENV")
        if bearer_env:
            body["bearer_env"] = bearer_env
        server = self.registry.add_server(body)
        self.assertFalse(server["enabled"])  # born disabled
        tested = self.registry.test_server(server["id"], stamp)
        self.assertTrue(tested["status"].startswith("ok"),
                        tested["status"])
        self.assertTrue(tested["tools"],
                        "provider listed no tools")
        view = self.registry.toggle_server(
            server["id"], {"enabled": True}, stamp)
        self.assertTrue(view["enabled"])
        tool = os.environ.get("MOTHERSHIP_MCP_LIVE_TOOL")
        if not tool or os.environ.get(
                "MOTHERSHIP_MCP_LIVE_APPROVE") != "1":
            # Listing proven; calling a third-party tool is a
            # separate explicit opt-in (cost/state).
            return
        self.registry.set_tool_scope(
            server["id"], {"tool": tool, "enabled": True})
        arguments = json.loads(os.environ.get(
            "MOTHERSHIP_MCP_LIVE_ARGS", "{}"))
        self.assertIsInstance(arguments, dict)
        card = self.app.mcp_call_card(
            server["id"],
            {"tool": tool, "arguments": arguments})
        view = self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded",
                         view.get("agent_result"))
        self.assertFalse(view["agent_result"]["trusted"])


class ConnectRetryUnits(unittest.TestCase):
    """Pre-send connect abort retries; refused does not.

    Reaudit v0.10.14: wrong-bearer test died with
    ConnectionAbortedError before any request byte was
    sent. Retrying that connect cannot replay a call.
    """

    def _transport_with_fake_socket(self, failures):
        import socket as socket_module
        attempts = []

        class FakeSocket:
            def settimeout(self, value):
                pass

            def connect(self, sockaddr):
                attempts.append(sockaddr)
                if failures:
                    raise failures.pop(0)

            def close(self):
                pass

        transport = HttpTransport("http://127.0.0.1:9/mcp")
        patcher = mock.patch.object(
            socket_module, "socket",
            lambda family, kind: FakeSocket())
        patcher.start()
        self.addCleanup(patcher.stop)
        return transport, attempts

    def test_aborted_connect_retries_then_succeeds(self):
        transport, attempts = \
            self._transport_with_fake_socket([
                ConnectionAbortedError(10053, "aborted"),
                ConnectionResetError(10054, "reset")])
        sock = transport._connect_pinned(
            [(2, ("127.0.0.1", 9))], lambda: 5.0)
        self.assertIsNotNone(sock)
        self.assertEqual(len(attempts), 3)

    def test_refused_connect_fails_at_once(self):
        transport, attempts = \
            self._transport_with_fake_socket([
                ConnectionRefusedError(111, "refused")])
        with self.assertRaises(McpError) as ctx:
            transport._connect_pinned(
                [(2, ("127.0.0.1", 9))], lambda: 5.0)
        self.assertIn("ConnectionRefusedError",
                      str(ctx.exception))
        self.assertEqual(len(attempts), 1)

    def test_aborted_connect_gives_up_bounded(self):
        transport, attempts = \
            self._transport_with_fake_socket([
                ConnectionAbortedError(10053, "aborted")
                for _ in range(10)])
        with self.assertRaises(McpError) as ctx:
            transport._connect_pinned(
                [(2, ("127.0.0.1", 9))], lambda: 5.0)
        self.assertIn("ConnectionAbortedError",
                      str(ctx.exception))
        self.assertEqual(len(attempts), 3)


if __name__ == "__main__":
    unittest.main()
