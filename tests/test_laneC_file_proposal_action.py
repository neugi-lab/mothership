"""Lane C (deep-dive P1 #4): mothership-file proposal in
chat must carry a working action, never only Copy.

Root causes pinned here: (1) discuss mode dropped the
proposal silently (capability prompt still teaches the
block, the final-answer gate skipped it whole); (2) the
JS markdown fence regex did not accept the
``path=<relative>`` info string, so the proposal block
never rendered as a block and the closing fence opened a
stray code block; (3) no-workspace / refused proposals
had only prose, no structured disabled action.

Fix contract: proposal -> existing single-use approval
card (Approve once and write / Reject, diff + base_sha256
pin, Proof receipt); approve writes confined, reject and
replay write nothing, traversal refuses; discuss /
no-workspace / refused -> structured file_proposal event
rendered as a disabled action with the honest reason.
"""
import pathlib
import tempfile
import unittest

from mothership_app.app_server import (
    AppServerError, MotherShipApp)

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")

ANSWER = ("Here:\n```mothership-file path=notes/a.md\n"
          "hello\n```\nDone.")


class FileProposalActionTest(unittest.TestCase):
    def make_app(self, answer=ANSWER, workspace=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        ws = root / "ws"
        ws.mkdir()
        app = MotherShipApp(
            str(root / "home"),
            workspace_root=str(ws) if workspace else None,
            chat_transport_seam=lambda m: iter([answer]))
        self.addCleanup(app.close)
        return app, ws

    def chat(self, app, mode="hybrid"):
        return list(app.chat_events(
            {"message": "tulis", "history": [],
             "composer_mode": mode}))

    def test_proposal_card_approve_writes_proof_replay_noop(
            self):
        app, ws = self.make_app()
        events = self.chat(app)
        approvals = [e for e in events
                     if e["type"] == "approval"]
        self.assertEqual(len(approvals), 1)
        card = approvals[0]["card"]
        self.assertEqual(card["scope"],
                         "workspace:file-write")
        self.assertTrue(card["file_write"]["is_new"])
        self.assertFalse((ws / "notes" / "a.md").exists())
        resolved = app.resolve_decision(card["id"],
                                        "approve")
        self.assertTrue(resolved["agent_result"]["saved"])
        self.assertEqual(
            (ws / "notes" / "a.md").read_text(encoding="utf-8"), "hello\n")
        # Proof receipt rides the resolved card view.
        self.assertTrue(resolved["proof_ledger"])
        # Replay: single-use, executes nothing again.
        (ws / "notes" / "a.md").write_text("changed\n")
        with self.assertRaises(AppServerError):
            app.resolve_decision(card["id"], "approve")
        self.assertEqual(
            (ws / "notes" / "a.md").read_text(encoding="utf-8"), "changed\n")

    def test_reject_writes_nothing(self):
        app, ws = self.make_app()
        card = [e for e in self.chat(app)
                if e["type"] == "approval"][0]["card"]
        app.resolve_decision(card["id"], "reject")
        self.assertFalse((ws / "notes" / "a.md").exists())
        with self.assertRaises(AppServerError):
            app.resolve_decision(card["id"], "approve")
        self.assertFalse((ws / "notes" / "a.md").exists())

    def test_discuss_proposal_disabled_with_reason(self):
        app, ws = self.make_app()
        events = self.chat(app, mode="discuss")
        self.assertEqual(
            [e for e in events if e["type"] == "approval"],
            [])
        disabled = [e for e in events
                    if e["type"] == "file_proposal"]
        self.assertEqual(len(disabled), 1)
        self.assertEqual(disabled[0]["path"], "notes/a.md")
        self.assertEqual(disabled[0]["status"],
                         "unavailable")
        self.assertIn("Discuss mode",
                      disabled[0]["reason"])
        self.assertIn("Build or Hybrid",
                      disabled[0]["reason"])
        self.assertFalse((ws / "notes" / "a.md").exists())

    def test_no_workspace_proposal_disabled_with_reason(
            self):
        app, _ws = self.make_app(workspace=False)
        events = self.chat(app)
        self.assertEqual(
            [e for e in events if e["type"] == "approval"],
            [])
        disabled = [e for e in events
                    if e["type"] == "file_proposal"]
        self.assertEqual(len(disabled), 1)
        self.assertIn("No workspace is open",
                      disabled[0]["reason"])
        self.assertIn("--workspace", disabled[0]["reason"])

    def test_traversal_refused_disabled_nothing_written(
            self):
        app, ws = self.make_app(
            "```mothership-file path=../evil.md\nisi\n```")
        events = self.chat(app)
        self.assertEqual(
            [e for e in events if e["type"] == "approval"],
            [])
        disabled = [e for e in events
                    if e["type"] == "file_proposal"]
        self.assertEqual(len(disabled), 1)
        self.assertIn("Refused", disabled[0]["reason"])
        self.assertFalse((ws.parent / "evil.md").exists())

    def test_ui_proposal_block_and_actions(self):
        # Fence accepts path= info string; proposal header
        # names the target and the not-saved state; Copy
        # stays secondary on the block.
        self.assertIn(r"path=([^\s`]+)", APP_JS)
        self.assertIn("File proposal: ", APP_JS)
        self.assertIn("(not saved yet)", APP_JS)
        self.assertIn("md-proposal", APP_JS)
        # Working action on the card, disabled action with
        # reason when no card could be created.
        self.assertIn("Approve once and write", APP_JS)
        self.assertIn(
            "renderChatFileProposalUnavailable", APP_JS)
        self.assertIn('event.type==="file_proposal"',
                      APP_JS)
        self.assertIn("approve.disabled=true", APP_JS)
        self.assertIn("nothing written", APP_JS)


if __name__ == "__main__":
    unittest.main()
