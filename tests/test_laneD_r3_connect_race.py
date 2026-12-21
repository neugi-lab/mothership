"""Lane D: R3 same-uid connect-code race hardening.

What is proved here: replay/expired/superseded codes are
refused and told apart in the audit ring, brute-force
hammering locks exchange briefly without burning the
legitimate code, the HTTP exchange requires a same-origin
browser Origin, and no code/digest/token ever lands in the
audit events or Proof. What is NOT claimed: a same-uid
process that reads the code inside its window and forges
the Origin still wins the race -- that residual is
documented in docs/THREAT-MODEL.md, not tested away.
"""
import contextlib
import hashlib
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

from mothership_app.app_server import (  # noqa: E402
    CONNECT_CODE_AUTO_TTL_SECONDS, CONNECT_CODE_TTL_SECONDS,
    CONNECT_EXCHANGE_MAX_FAILURES, MotherShipApp, make_server,
    serve)


class ConnectRace(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name)
        self.app = MotherShipApp(self.home)

    def tearDown(self):
        self.app.close()
        self.tmp.cleanup()

    def audit_kinds(self):
        return [e["kind"] for e in self.app.connect_audit()]

    def test_replay_refused_and_audited_as_replay(self):
        code = self.app.mint_connect_code(ttl=20)
        token, outcome, _ = \
            self.app.exchange_connect_code_detailed(code)
        self.assertEqual((token, outcome),
                         (self.app.token, "ok"))
        token, outcome, _ = \
            self.app.exchange_connect_code_detailed(code)
        self.assertEqual((token, outcome), (None, "replay"))
        self.assertEqual(
            self.audit_kinds(),
            ["connect.minted", "connect.exchanged",
             "connect.replay_refused"])

    def test_parallel_exchange_exactly_one_winner(self):
        code = self.app.mint_connect_code(ttl=120)
        results = []
        threads = [threading.Thread(
            target=lambda: results.append(
                self.app.exchange_connect_code(code)))
            for _ in range(16)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(
            sum(1 for r in results if r == self.app.token), 1)
        self.assertEqual(
            sum(1 for r in results if r is None), 15)

    def test_expired_refused_and_audited_as_expired(self):
        code = self.app.mint_connect_code(ttl=-1)
        token, outcome, _ = \
            self.app.exchange_connect_code_detailed(code)
        self.assertEqual((token, outcome), (None, "expired"))
        # Second presentation is a replay of a burned code.
        token, outcome, _ = \
            self.app.exchange_connect_code_detailed(code)
        self.assertEqual((token, outcome), (None, "replay"))
        self.assertIn("connect.refused", self.audit_kinds())

    def test_mint_supersedes_same_purpose_only(self):
        old_app = self.app.mint_connect_code(ttl=120)
        editor = self.app.mint_connect_code(
            ttl=120, purpose="editor")
        new_app = self.app.mint_connect_code(ttl=120)
        # Relaunch killed the old app code wherever it was
        # copied; the editor code is untouched.
        token, outcome, _ = \
            self.app.exchange_connect_code_detailed(old_app)
        self.assertEqual((token, outcome), (None, "replay"))
        self.assertEqual(
            self.app.exchange_connect_code(editor),
            self.app.token)
        self.assertEqual(
            self.app.exchange_connect_code(new_app),
            self.app.token)
        minted = [e["summary"]
                  for e in self.app.connect_audit()
                  if e["kind"] == "connect.minted"]
        self.assertTrue(any("superseded=1" in s
                            for s in minted))

    def test_brute_force_lockout_spares_valid_code(self):
        code = self.app.mint_connect_code(ttl=120)
        for i in range(CONNECT_EXCHANGE_MAX_FAILURES):
            token, outcome, _ = \
                self.app.exchange_connect_code_detailed(
                    f"guess-{i}-not-the-code")
            self.assertIsNone(token)
            self.assertEqual(outcome, "unknown")
        # Locked now: even the valid code waits, unburned,
        # and hammering during lockout does not extend it.
        until = self.app._connect_lockout_until
        self.assertGreater(until, 0)
        token, outcome, retry = \
            self.app.exchange_connect_code_detailed(code)
        self.assertEqual((token, outcome), (None, "locked"))
        self.assertGreaterEqual(retry, 1)
        self.app.exchange_connect_code_detailed("more-guess")
        self.assertEqual(self.app._connect_lockout_until,
                         until)
        # Lockout audited once, not per flooded attempt.
        locked = [e for e in self.app.connect_audit()
                  if "lockout" in e["summary"]]
        self.assertLessEqual(len(locked), 2)
        # After the lockout the same code still exchanges:
        # the flood delayed the launch, it did not eat it.
        self.app._connect_lockout_until = 0.0
        self.assertEqual(
            self.app.exchange_connect_code(code),
            self.app.token)

    def test_success_clears_failure_count(self):
        for i in range(CONNECT_EXCHANGE_MAX_FAILURES - 1):
            self.app.exchange_connect_code_detailed(
                f"guess-{i}")
        code = self.app.mint_connect_code(ttl=120)
        self.assertEqual(
            self.app.exchange_connect_code(code),
            self.app.token)
        for i in range(CONNECT_EXCHANGE_MAX_FAILURES - 1):
            _t, outcome, _r = \
                self.app.exchange_connect_code_detailed(
                    f"guess2-{i}")
            self.assertEqual(outcome, "unknown")
        code2 = self.app.mint_connect_code(ttl=120)
        self.assertEqual(
            self.app.exchange_connect_code(code2),
            self.app.token)

    def test_no_code_digest_or_token_in_audit_or_proof(self):
        code = self.app.mint_connect_code(ttl=120)
        self.app.exchange_connect_code(code)
        self.app.exchange_connect_code(code)  # replay
        digest = hashlib.sha256(code.encode()).hexdigest()
        audit = json.dumps(self.app.connect_audit())
        proof = json.dumps(self.app.proof_live_state())
        events = json.dumps(self.app.events_since(0))
        for blob in (audit, proof, events):
            self.assertNotIn(code, blob)
            self.assertNotIn(digest, blob)
            self.assertNotIn(self.app.token, blob)
        self.assertIn("connect_audit",
                      self.app.proof_live_state())

    def _post(self, port, body, origin="same"):
        headers = {"Content-Type": "application/json"}
        if origin == "same":
            headers["Origin"] = f"http://127.0.0.1:{port}"
        elif origin:
            headers["Origin"] = origin
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/connect/exchange",
            data=json.dumps(body).encode(), headers=headers,
            method="POST")
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read() or b"{}")

    def test_http_origin_required_and_lockout_429(self):
        server = make_server(self.app, port=0)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            code = self.app.mint_connect_code(ttl=120)
            # No Origin: refused, code not burned.
            status, _ = self._post(
                port, {"code": code}, origin=None)
            self.assertEqual(status, 403)
            # Foreign Origin: guard refusal, code not burned.
            status, _ = self._post(
                port, {"code": code},
                origin="http://evil.example")
            self.assertEqual(status, 403)
            # Same-origin browser context: exchanges.
            status, data = self._post(port, {"code": code})
            self.assertEqual(status, 200)
            self.assertEqual(data["token"], self.app.token)
            # Replay and unknown share one message (no oracle
            # about which refusal it was).
            s_replay, d_replay = self._post(
                port, {"code": code})
            s_unknown, d_unknown = self._post(
                port, {"code": "never-minted-code"})
            self.assertEqual((s_replay, s_unknown), (401, 401))
            self.assertEqual(d_replay["error"],
                             d_unknown["error"])
            # Hammering locks exchange with a retry hint.
            for i in range(CONNECT_EXCHANGE_MAX_FAILURES):
                self._post(port, {"code": f"guess-{i}"})
            status, data = self._post(
                port, {"code": "guess-final"})
            self.assertEqual(status, 429)
            self.assertGreaterEqual(
                data["retry_after_seconds"], 1)
        finally:
            server.shutdown()
            server.server_close()

    def test_auto_ttl_20_manual_120_and_mint_late(self):
        self.assertEqual(CONNECT_CODE_AUTO_TTL_SECONDS, 20)
        self.assertEqual(CONNECT_CODE_TTL_SECONDS, 120)
        desktop = (ROOT / "mothership_desktop.py").read_text(
            encoding="utf-8")
        # Mint happens after the server answers and a
        # browser is found, immediately before handoff.
        self.assertLess(desktop.index("_wait_ready(url)"),
                        desktop.index("mint_connect_code"))
        self.assertLess(desktop.index("find_browser"),
                        desktop.index("mint_connect_code"))
        main = (ROOT / "src-tauri/src/main.rs").read_text(
            encoding="utf-8")
        self.assertIn('"--connect-ttl", "20"', main)

    def test_fragment_scrubbed_before_exchange(self):
        js = (ROOT / "ui/mothership-app.js").read_text(
            encoding="utf-8")
        self.assertLess(js.index("history.replaceState"),
                        js.index("/api/connect/exchange"))
        self.assertIn("retry_after_seconds", js)
        editor = (ROOT / "ui/editor.html").read_text(
            encoding="utf-8")
        self.assertLess(editor.index("history.replaceState"),
                        editor.index("/api/connect/exchange"))
        self.assertIn("retry_after_seconds", editor)

    def test_serve_auto_path_mints_no_editor_code(self):
        ws = self.home / "ws"
        ws.mkdir()
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            serve(self.home / "auto", port=0, seconds=0.3,
                  workspace_root=ws,
                  connect_ttl=CONNECT_CODE_AUTO_TTL_SECONDS)
        printed = out.getvalue()
        self.assertIn("app.html#connect=", printed)
        self.assertNotIn("editor.html#connect=", printed)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            serve(self.home / "manual", port=0, seconds=0.3,
                  workspace_root=ws)
        printed = out.getvalue()
        self.assertIn("app.html#connect=", printed)
        self.assertIn("editor.html#connect=", printed)


if __name__ == "__main__":
    unittest.main()
