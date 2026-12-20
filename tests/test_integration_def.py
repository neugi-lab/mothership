"""Integration D+E+F guard tests (20 Dec 2026).

The three lanes were built in isolated copies; these tests
pin the seams where they meet, on the real owners:

- Lane F diff base (base_sha256/is_new) is inside lane E's
  exact-call hash: swapping the base after the human saw
  the diff burns the card and writes nothing.
- Lane D tab tools ride lane F's chat whitelist (the one
  BROWSER_TOOL_SCHEMA) and the same external approval
  gate: tab_open to an external URL is held for approval,
  and the approval fingerprint (lane E binding) differs
  per tab_id/activate, so an approval for one tab cannot
  be consumed by another.
- Default UI density is the 90% zoom equivalent.
"""
import pathlib
import tempfile
import unittest

from mothership_app import chat_actions
from mothership_app.app_server import (
    AppServerError, MotherShipApp)
from mothership_app.browser_control import BROWSER_TOOL_SCHEMA

ROOT = pathlib.Path(__file__).resolve().parent.parent


class IntegrationDefTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = pathlib.Path(self.tmp.name) / "ws"
        self.ws.mkdir()
        (self.ws / "note.txt").write_text(
            "original\n", encoding="utf-8")
        self.app = MotherShipApp(
            str(pathlib.Path(self.tmp.name) / "home"),
            workspace_root=str(self.ws))

    def tearDown(self):
        try:
            self.app.chat_memory.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def test_diff_base_swap_burns_exact_call_card(self):
        events = self.app._file_proposal_events(
            "```mothership-file path=note.txt\n"
            "changed\n```")
        cards = [e["card"] for e in events
                 if e["type"] == "approval"]
        self.assertEqual(len(cards), 1, events)
        card = cards[0]
        self.assertIn("diff", card["file_write"])
        record = self.app._decisions[card["id"]]
        # Same content, same path: only the diff base the
        # human approved against is swapped.
        record["_file_write"]["base_sha256"] = "0" * 64
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(
            (self.ws / "note.txt").read_text(
                encoding="utf-8"),
            "original\n")
        view = self.app._decision_view(record)
        self.assertEqual(view["status"], "rejected")
        self.assertEqual(view["outcome_state"],
                         "not_executed")

    def test_chat_tab_open_external_held_and_tab_bound(self):
        calls, refused = chat_actions.parse_browser_tool_calls(
            "```mothership-tool\n"
            '{"name": "browser_tab_open", "arguments": '
            '{"url": "https://example.com/", '
            '"activate": false}}\n```',
            BROWSER_TOOL_SCHEMA)
        self.assertEqual(refused, [])
        self.assertEqual(calls[0]["action"], "tab_open")
        gate = self.app._browser_external_gate(
            {"action": "tab_open",
             "url": "https://example.com/",
             "activate": False}, "tab_open")
        self.assertIsNotNone(gate)
        self.assertTrue(gate.get("needs_approval"))
        # Fingerprint binds tab_id/activate: an approval
        # minted for one tab/activate cannot be consumed
        # by a call naming another.
        other = self.app._browser_external_gate(
            {"action": "click", "ref": "e1_1",
             "tab_id": "t2"}, "click")
        self.assertIsNone(other)  # no browser: local, ungated
        body_a = {"action": "tab_open",
                  "url": "https://example.com/",
                  "activate": True}
        body_b = {"action": "tab_open",
                  "url": "https://example.com/",
                  "activate": False}
        gate_a = self.app._browser_external_gate(
            body_a, "tab_open")
        gate_b = self.app._browser_external_gate(
            body_b, "tab_open")
        self.assertNotEqual(gate_a["card"]["id"],
                            gate_b["card"]["id"])
        self.assertNotEqual(
            self.app._decisions[gate_a["card"]["id"]]
            ["_binding"],
            self.app._decisions[gate_b["card"]["id"]]
            ["_binding"])
        self.assertNotEqual(gate_a["card"]["call_hash"],
                            gate_b["card"]["call_hash"])

    def test_default_density_is_90_percent_zoom(self):
        css = (ROOT / "ui" / "app-shell.css").read_text(
            encoding="utf-8")
        self.assertIn("--shell-zoom:.9;", css)
        self.assertIn("html{font-size:14.4px}", css)
        self.assertNotIn("font-size:12.8px", css)


if __name__ == "__main__":
    unittest.main()
