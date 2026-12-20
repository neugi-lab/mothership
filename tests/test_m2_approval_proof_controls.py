"""M2 controls guard tests (Lane E, 20 Dec 2026).

Exact-call approval hash one-time (changed/replay/expired
rejected), uncertain outcome state with no replay until
reconciliation, and the requirement-evidence Proof ledger
(no succeeded without evidence) -- all on the existing
decision-card owner, wired end-to-end through the chat
file-proposal approval path against a real workspace.
"""
import hashlib
import pathlib
import tempfile
import time
import unittest

from mothership_app.app_server import (
    AppServerError, MotherShipApp)
from mothership_gateway.settings import SettingsError


class M2ApprovalProofTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = pathlib.Path(self.tmp.name) / "ws"
        self.ws.mkdir()
        self.app = MotherShipApp(
            str(pathlib.Path(self.tmp.name) / "home"),
            workspace_root=str(self.ws))

    def tearDown(self):
        try:
            self.app.chat_memory.close()
        except Exception:
            pass
        self.tmp.cleanup()

    def _proposal_card(self, path="notes/hello.txt",
                       content="halo dunia\n"):
        events = self.app._file_proposal_events(
            "```mothership-file path=" + path + "\n"
            + content + "```")
        cards = [e["card"] for e in events
                 if e["type"] == "approval"]
        self.assertEqual(len(cards), 1, events)
        return cards[0]

    def test_file_proposal_end_to_end_proof_ledger(self):
        card = self._proposal_card()
        self.assertEqual(len(card["call_hash"]), 64)
        self.assertEqual(card["outcome_state"], "pending")
        self.assertTrue(all(
            not r["satisfied"] for r in card["requirements"]))
        view = self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["status"], "approved")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertTrue(all(
            r["satisfied"] and r["evidence"]
            for r in view["requirements"]))
        written = (self.ws / "notes" / "hello.txt").read_bytes()
        self.assertEqual(written, b"halo dunia\n")
        self.assertEqual(
            view["agent_result"]["sha256"],
            hashlib.sha256(written).hexdigest())
        # Proof ledger is hash-chained.
        ledger = view["proof_ledger"]
        self.assertEqual(len(ledger),
                         len(view["requirements"]))
        prev = "0" * 64
        for entry in ledger:
            self.assertEqual(entry["prev"], prev)
            body = {k: entry[k] for k in
                    ("requirement", "evidence", "ts", "prev")}
            self.assertEqual(
                entry["hash"],
                self.app._hash_payload(body))
            prev = entry["hash"]
        # Replay: spent card can never write again.
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")

    def test_changed_call_rejected_nothing_written(self):
        card = self._proposal_card()
        record = self.app._decisions[card["id"]]
        record["_file_write"]["content"] = "tampered\n"
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertFalse(
            (self.ws / "notes" / "hello.txt").exists())
        view = self.app._decision_view(record)
        self.assertEqual(view["status"], "rejected")
        self.assertEqual(view["outcome_state"], "not_executed")

    def test_changed_detail_rejected(self):
        card = self.app.create_decision(
            "Send note", "to one person", "send:note")
        self.app._decisions[card["id"]]["detail"] = \
            "to everyone"
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")

    def test_expired_card_rejected(self):
        card = self._proposal_card()
        record = self.app._decisions[card["id"]]
        record["expires_at"] = int(time.time()) - 1
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertFalse(
            (self.ws / "notes" / "hello.txt").exists())
        self.assertEqual(
            self.app._decision_view(record)["outcome_state"],
            "not_executed")

    def test_lying_proposal_hash_refused_at_mint(self):
        with self.assertRaises(SettingsError):
            self.app.create_decision(
                "Write file x.txt", "detail",
                "workspace:file-write",
                file_write={"path": "x.txt",
                            "content": "real\n",
                            "sha256": "0" * 64,
                            "bytes": 5})

    def test_uncertain_outcome_no_replay_then_reconcile(self):
        card = self._proposal_card()
        real_write = self.app.ws_write

        def boom(path, content, create_parents=False):
            raise OSError("disk vanished mid-write")

        self.app.ws_write = boom
        try:
            view = self.app.resolve_decision(
                card["id"], "approve")
        finally:
            self.app.ws_write = real_write
        self.assertEqual(view["outcome_state"], "uncertain")
        self.assertIsNone(view["agent_result"]["saved"])
        missing = [r["id"] for r in view["requirements"]
                   if not r["satisfied"]]
        self.assertIn("workspace_write_completed", missing)
        # No replay while uncertain.
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        # Reconcile needs evidence.
        with self.assertRaises(SettingsError):
            self.app.reconcile_decision(
                card["id"], "succeeded", "  ")
        view = self.app.reconcile_decision(
            card["id"], "failed",
            "checked workspace: file absent, disk error "
            "confirmed")
        self.assertEqual(view["outcome_state"], "failed")
        # Reconciliation is one-time too.
        with self.assertRaises(AppServerError):
            self.app.reconcile_decision(
                card["id"], "succeeded", "changed my mind")

    def test_mismatched_written_hash_is_uncertain(self):
        card = self._proposal_card()
        self.app.ws_write = lambda path, content, \
            create_parents=False: {
                "path": path, "size": 999,
                "sha256": "f" * 64, "created": True}
        view = self.app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["outcome_state"], "uncertain")
        self.assertFalse(any(
            r["id"] == "written_sha256_matches"
            and r["satisfied"]
            for r in view["requirements"]))
        view = self.app.reconcile_decision(
            card["id"], "succeeded",
            "inspected file on disk; content verified by "
            "hand against proposal")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertTrue(all(
            r["satisfied"] for r in view["requirements"]))

    def test_no_succeeded_without_evidence(self):
        card = self._proposal_card()
        record = self.app._decisions[card["id"]]
        # Even a direct success claim degrades to uncertain
        # while requirements are unevidenced.
        self.assertEqual(
            self.app._set_outcome(record, "succeeded"),
            "uncertain")

    def test_rejected_card_not_executed(self):
        card = self._proposal_card()
        view = self.app.resolve_decision(card["id"], "reject")
        self.assertEqual(view["outcome_state"], "not_executed")
        self.assertFalse(
            (self.ws / "notes" / "hello.txt").exists())

    def test_review_state_exposes_proof(self):
        card = self._proposal_card()
        self.app.resolve_decision(card["id"], "approve")
        review = self.app.review_state()
        item = {i["id"]: i for i in review["items"]}[card["id"]]
        self.assertEqual(item["outcome_state"], "succeeded")
        self.assertEqual(item["call_hash"], card["call_hash"])
        self.assertTrue(all(
            r["satisfied"] for r in item["requirements"]))


if __name__ == "__main__":
    unittest.main()
