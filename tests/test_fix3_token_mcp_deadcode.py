"""Lane F3: R3 connect-code exchange, MCP tools/call behind
the hash-bound approval card, dead-code removal.

Token: the real per-run token never enters a browser argv
or a launcher terminal; a single-use 120 s connect code is
exchanged over loopback, replay/expired codes are refused,
and the manual paste flow (token header) still works.

MCP: a local stdio fixture server proves tools/call does
not run without approval, runs exactly once after approve,
and cannot replay; the receipt lands in Proof.
"""
import contextlib
import io
import json
import pathlib
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import mothership_desktop as desktop  # noqa: E402
from mothership_app import chat_actions  # noqa: E402
from mothership_app.app_server import (  # noqa: E402
    AppServerError, MotherShipApp, make_server, serve)
from mothership_app.mcp_registry import (  # noqa: E402
    McpRegistryError, arguments_hash)
from mothership_trust.authority import mint_human_stamp  # noqa: E402


def stamp(scope, payload, target):
    return mint_human_stamp(scope, target=target,
                            payload=payload)


FAKE_SERVER = '''
import json, sys
log_path = sys.argv[1]
for line in sys.stdin:
    msg = json.loads(line)
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(msg.get("method", "?") + "\\n")
    if "id" not in msg:
        continue
    if msg["method"] == "initialize":
        result = {"protocolVersion": "2025-11-25",
                  "capabilities": {},
                  "serverInfo": {"name": "fake",
                                 "version": "1"}}
    elif msg["method"] == "tools/list":
        result = {"tools": [{
            "name": "read_echo",
            "description": "echo text back",
            "inputSchema": {"type": "object",
                            "properties": {
                                "text": {"type": "string"}}},
            "annotations": {"readOnlyHint": True}}]}
    elif msg["method"] == "tools/call":
        args = msg["params"].get("arguments") or {}
        result = {"content": [{"type": "text",
                               "text": "echo:" + str(
                                   args.get("text", ""))}],
                  "isError": False}
    else:
        result = {}
    print(json.dumps({"jsonrpc": "2.0", "id": msg["id"],
                      "result": result}), flush=True)
'''


class ConnectCode(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        self.app = MotherShipApp(self.home)

    def tearDown(self):
        # Windows: sqlite handle must close before rmtree.
        self.app.close()
        self.tmp.cleanup()

    def test_exchange_once_replay_and_wrong_code(self):
        code = self.app.mint_connect_code()
        self.assertNotEqual(code, self.app.token)
        # A wrong code is refused and does not burn the real one.
        self.assertIsNone(
            self.app.exchange_connect_code("wrong-code-value"))
        self.assertEqual(
            self.app.exchange_connect_code(code),
            self.app.token)
        # Replay of the same code is refused.
        self.assertIsNone(self.app.exchange_connect_code(code))

    def test_app_close_idempotent(self):
        # serve()/launch()/tearDown all close the app they
        # own; a second close must not raise (Windows
        # WinError 32 was the leak this prevents).
        self.app.close()
        self.app.close()

    def test_expired_code_refused_and_burned(self):
        code = self.app.mint_connect_code(ttl=-1)
        self.assertIsNone(self.app.exchange_connect_code(code))
        self.assertIsNone(self.app.exchange_connect_code(code))

    def test_code_cap(self):
        # One live code per purpose (lane D supersede):
        # minting the same purpose repeatedly keeps exactly
        # one live code and never raises past the cap.
        for _ in range(20):
            self.app.mint_connect_code()
        self.assertEqual(len(self.app._connect_codes), 1)

    def _post(self, port, path, body, token=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(body).encode(),
            headers={"Content-Type": "application/json",
                     # Browser context: exchange requires a
                     # same-origin Origin (lane D).
                     "Origin": f"http://127.0.0.1:{port}",
                     **({"X-Neugi-Token": token}
                        if token else {})},
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_http_exchange_then_manual_token_flow(self):
        server = make_server(self.app, port=0)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            code = self.app.mint_connect_code()
            status, data = self._post(
                port, "/api/connect/exchange", {"code": code})
            self.assertEqual(status, 200)
            self.assertEqual(data["token"], self.app.token)
            # Replay over HTTP: refused.
            status, _ = self._post(
                port, "/api/connect/exchange", {"code": code})
            self.assertEqual(status, 401)
            # No token, no API.
            status, _ = self._post(port, "/api/settings", {})
            self.assertEqual(status, 401)
            # Manual paste flow unchanged: token header works.
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/health",
                headers={"X-Neugi-Token": data["token"]})
            with urllib.request.urlopen(req, timeout=5) as resp:
                self.assertEqual(resp.status, 200)
        finally:
            server.shutdown()
            server.server_close()

    def test_desktop_argv_and_terminal_carry_no_token(self):
        seen = {}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            desktop.launch(
                home=self.home / "desk", seconds=0.1,
                opener=lambda cmd, kind: seen.update(
                    cmd=cmd, kind=kind))
        argv = " ".join(seen["cmd"]) \
            if isinstance(seen["cmd"], list) else seen["cmd"]
        self.assertIn("#connect=", argv)
        self.assertNotIn("#token=", argv)
        printed = out.getvalue()
        self.assertNotIn("manual token fallback:", printed)
        # The exchanged code from argv is single-use; the
        # token value itself appears nowhere printed. (The
        # app instance inside launch is separate, so check
        # the shape: no token= fragment anywhere.)
        self.assertNotIn("#token=", printed)

    def test_serve_prints_code_not_token(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            serve(self.home / "serve", port=0, seconds=0.3)
        printed = out.getvalue()
        self.assertIn("#connect=", printed)
        self.assertNotIn("#token=", printed)
        self.assertNotIn("manual token fallback:", printed)


class McpCallApproval(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        self.app = MotherShipApp(self.home)
        script = self.home / "fake_server.py"
        script.write_text(FAKE_SERVER, encoding="utf-8")
        self.log = self.home / "methods.log"
        command = (f'"{sys.executable}" "{script}" '
                   f'"{self.log}"')
        registry = self.app.mcp_registry
        server = registry.add_server(
            {"name": "Fake", "transport": "stdio",
             "command": command})
        self.server_id = server["id"]
        tested = registry.test_server(self.server_id, stamp)
        if str(tested.get("status", "")).startswith("error"):
            # Same cold-spawn retry as test_mcp_tools_call:
            # surface the probe status, never mask it.
            tested = registry.test_server(
                self.server_id, stamp)
        if not tested.get("tools"):
            raise AssertionError(
                "fixture probe listed no tools; "
                f"status={tested.get('status')!r}")
        registry.toggle_server(
            self.server_id, {"enabled": True}, stamp)
        self.log.write_text("", encoding="utf-8")

    def tearDown(self):
        # Windows: sqlite handle must close before rmtree.
        self.app.close()
        self.tmp.cleanup()

    def methods(self):
        return self.log.read_text(
            encoding="utf-8").splitlines()

    def test_no_approval_no_call(self):
        registry = self.app.mcp_registry
        with self.assertRaises(McpRegistryError) as ctx:
            registry.call_tool(
                self.server_id, "read_echo",
                {"text": "hi"}, stamp, approver=None)
        self.assertEqual(ctx.exception.status, 403)
        # Approver that refuses (hash mismatch verdict):
        with self.assertRaises(McpRegistryError) as ctx:
            registry.call_tool(
                self.server_id, "read_echo",
                {"text": "hi"}, stamp,
                approver=lambda request: None)
        self.assertEqual(ctx.exception.status, 403)
        self.assertNotIn("tools/call", self.methods())

    def test_card_approve_runs_once_receipt_in_proof(self):
        card = self.app.mcp_call_card(
            self.server_id,
            {"tool": "read_echo",
             "arguments": {"text": "hello-proof"}})
        self.assertEqual(card["status"], "pending")
        self.assertEqual(card["scope"], "mcp:tool-call")
        self.assertEqual(
            card["mcp_call"]["arguments_hash"],
            arguments_hash({"text": "hello-proof"}))
        # Benign argument values are shown on the card
        # (redacted structured view) so the human approves
        # what they can see; secret-shaped values are
        # masked and flagged instead.
        self.assertEqual(
            card["mcp_call"]["arguments"],
            {"text": "hello-proof"})
        self.assertFalse(
            card["mcp_call"]["arguments_secret_masked"])
        # Minting called nothing.
        self.assertNotIn("tools/call", self.methods())

        view = self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["status"], "approved")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            self.methods().count("tools/call"), 1)
        receipt = view["agent_result"]
        self.assertFalse(receipt["is_error"])
        self.assertIn("echo:hello-proof",
                      receipt["result_preview"])
        self.assertEqual(len(receipt["receipt_hash"]), 64)
        evidenced = {r["id"] for r in view["requirements"]
                     if r["evidence"] is not None}
        self.assertIn("mcp_call_completed", evidenced)
        self.assertIn("mcp_receipt_recorded", evidenced)
        self.assertTrue(view["proof_ledger"])
        # Stored arguments scrubbed at terminal state.
        stored = self.app._decisions[card["id"]]
        self.assertEqual(stored["_mcp_call"]["arguments"], {})
        # Replay: the spent card cannot resolve again, and
        # no second call reaches the server.
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(
            self.methods().count("tools/call"), 1)

    def test_reject_runs_nothing(self):
        card = self.app.mcp_call_card(
            self.server_id,
            {"tool": "read_echo",
             "arguments": {"text": "nope"}})
        view = self.app.resolve_decision(card["id"], "reject")
        self.assertEqual(view["outcome_state"], "not_executed")
        self.assertNotIn("tools/call", self.methods())

    def test_scope_off_refuses_card(self):
        self.app.mcp_registry.set_tool_scope(
            self.server_id,
            {"tool": "read_echo", "enabled": False})
        with self.assertRaises(McpRegistryError):
            self.app.mcp_call_card(
                self.server_id,
                {"tool": "read_echo", "arguments": {}})
        self.assertNotIn("tools/call", self.methods())

    def test_catalogue_and_chat_proposal_mint_card(self):
        catalogue = self.app.mcp_registry.catalogue()
        self.assertEqual(
            [(c["server_id"], c["tool"]) for c in catalogue],
            [(self.server_id, "read_echo")])
        answer = ("Proposing:\n```mothership-mcp\n"
                  + json.dumps({
                      "server": self.server_id,
                      "tool": "read_echo",
                      "arguments": {"text": "from-chat"}})
                  + "\n```")
        calls, refused = chat_actions.parse_mcp_tool_calls(
            answer)
        self.assertEqual(refused, [])
        self.assertEqual(calls[0]["tool"], "read_echo")
        events = self.app._mcp_proposal_events(
            answer, catalogue)
        cards = [e for e in events
                 if e["type"] == "approval"]
        self.assertEqual(len(cards), 1)
        self.assertEqual(
            cards[0]["card"]["scope"], "mcp:tool-call")
        self.assertNotIn("tools/call", self.methods())
        # No catalogue in the turn: refused, nothing minted.
        events = self.app._mcp_proposal_events(answer, None)
        self.assertFalse(
            [e for e in events if e["type"] == "approval"])


class DeadCode(unittest.TestCase):
    def test_dead_chain_removed(self):
        for name in ("expansion.py", "hard_sense.py",
                     "mothership_discipline.py",
                     "mothership_guardrails.py",
                     "multilingual.py", "swarm.py",
                     "multimodal.py", "score.py",
                     "mothership_trust/resilience.py"):
            self.assertFalse((ROOT / name).exists(), name)

    def test_artifact_registry_survives_stub_retirement(self):
        import mothership_trust
        from mothership_trust.surfaces import ArtifactRegistry
        self.assertFalse(hasattr(mothership_trust,
                                 "resilience"))
        self.assertFalse(hasattr(
            __import__("mothership_trust.surfaces",
                       fromlist=["x"]), "surface_status"))
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            doc = home / "doc.txt"
            doc.write_text("proof", encoding="utf-8")
            registry = ArtifactRegistry(home / "art.json")
            item = registry.register("Doc", doc)
            self.assertEqual(len(registry.list()), 1)
            self.assertTrue(
                registry.verify(item["id"])["ok"])


if __name__ == "__main__":
    unittest.main()


class ReauditV0112FollowUp(unittest.TestCase):
    """Reaudit v0.10.12: docs truth + narrower R3 window."""

    def test_mcp_doc_matches_wired_tools_call(self):
        doc = (ROOT / "docs" / "MCP.md").read_text(
            encoding="utf-8")
        self.assertIn("wired behind approval", doc)
        self.assertIn("fixture-proven", doc)
        for stale in ("not wired yet", "UI\nnever calls",
                      "never executed", "future tools/call"):
            self.assertNotIn(stale, doc)

    def test_mcp_doc_oauth_and_cli_truth(self):
        # F1 (cek ketinggalan 21 Dec): OAuth is built and the
        # registry is app-card only; the doc must never regress
        # to "not built" / "cannot mint" or invent CLI verbs.
        doc = (ROOT / "docs" / "MCP.md").read_text(
            encoding="utf-8")
        flat = " ".join(doc.split())
        for stale in ("not built", "cannot mint",
                      "OAuth token minting"):
            self.assertNotIn(stale, flat)
        for fact in ("loopback-proven", "mcp-oauth-url",
                     "mcp-oauth-complete", "OAuth 2.1",
                     "PKCE", "serve-evidence-http",
                     "scaffold", "promote",
                     "no CLI `mcp register`"):
            self.assertIn(fact, flat)

    def test_auto_open_connect_code_ttl_20_manual_120(self):
        desktop_src = (ROOT / "mothership_desktop.py").read_text(
            encoding="utf-8")
        self.assertIn(
            "mint_connect_code(ttl=CONNECT_CODE_AUTO_TTL_SECONDS",
            desktop_src)
        server_src = (ROOT / "mothership_app" /
                      "app_server.py").read_text(encoding="utf-8")
        # Printed manual links keep the default 120 s window.
        self.assertIn("CONNECT_CODE_TTL_SECONDS = 120",
                      server_src)
        self.assertIn(
            "#connect={app.mint_connect_code(ttl=connect_ttl, purpose='app')}",
            server_src)
        self.assertIn("CONNECT_CODE_AUTO_TTL_SECONDS = 20",
                      server_src)
