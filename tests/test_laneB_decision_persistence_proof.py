"""Lane B: decision-card persistence + Proof UI + browser
auto-run (20 Dec 2026).

Residuals closed here: cards lived only in memory (pending
verdict, single-use proof and uncertain outcome vanished on
restart), the Proof review list rendered neither the pinned
diff nor outcome/ledger, and approving a browser card from
Proof authorised but never ran the action. Cards now persist
write-through in the sealed store in the app home; approving
runs the exact stored browser action once through the same
browser_action owner; the Proof list renders diff +/-,
truncation, outcome and ledger through one shared renderer
(proven under node, not by string matching alone).
"""
import hashlib
import json
import pathlib
import shutil
import subprocess
import tempfile
import time
import unittest

from mothership_app.app_server import (
    AppServerError, MotherShipApp)
from tests.test_v0106_browser_m1 import make_controller

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")


class LaneBBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = pathlib.Path(self.tmp.name) / "home"
        self.ws = pathlib.Path(self.tmp.name) / "ws"
        self.ws.mkdir()
        self.app = self._new_app()

    def _new_app(self):
        return MotherShipApp(
            str(self.home), workspace_root=str(self.ws))

    def restart(self):
        self.app.close()
        self.app = self._new_app()
        return self.app

    def tearDown(self):
        self.app.close()
        self.tmp.cleanup()

    def proposal_card(self, path="notes/hello.txt",
                      content="halo dunia\n"):
        events = self.app._file_proposal_events(
            "```mothership-file path=" + path + "\n"
            + content + "```")
        cards = [e["card"] for e in events
                 if e["type"] == "approval"]
        self.assertEqual(len(cards), 1, events)
        return cards[0]

    def store_text(self):
        return (self.home / "decision-cards.json").read_text(
            encoding="utf-8")


class PersistenceTest(LaneBBase):
    def test_pending_card_survives_restart_and_writes(self):
        card = self.proposal_card()
        self.restart()
        pending = [d for d in
                   self.app.live_state()["decisions"]
                   if d["id"] == card["id"]]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["call_hash"],
                         card["call_hash"])
        self.assertIn("+halo dunia",
                      pending[0]["file_write"]["diff"])
        view = self.app.resolve_decision(card["id"],
                                         "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            (self.ws / "notes" / "hello.txt").read_bytes(),
            b"halo dunia\n")
        # Proof ledger survived too, chain intact.
        self.restart()
        history = {d["id"]: d for d in
                   self.app.live_state()["approval_history"]}
        done = history[card["id"]]
        self.assertEqual(done["outcome_state"], "succeeded")
        self.assertTrue(done["proof_ledger"])
        self.assertTrue(
            self.app._proof_chain_ok(
                self.app._decisions[card["id"]]))
        # Replay after restart: spent is spent.
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")

    def test_expired_while_down_is_honest(self):
        card = self.proposal_card()
        record = self.app._decisions[card["id"]]
        with self.app._event_lock:
            record["expires_at"] = int(time.time()) - 1
            self.app._persist_decisions()
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["status"], "expired")
        self.assertEqual(view["outcome_state"],
                         "not_executed")
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertFalse(
            (self.ws / "notes" / "hello.txt").exists())

    def test_crash_inside_effect_reloads_uncertain(self):
        card = self.proposal_card()
        record = self.app._decisions[card["id"]]
        with self.app._event_lock:
            # The persisted pre-effect state resolve writes
            # before executing; then the process "dies".
            record["status"] = "approved"
            record["outcome_state"] = "executing"
            self.app._persist_decisions()
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["outcome_state"], "uncertain")
        self.assertIn("restarted", view["agent_result"]
                      ["error"])
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        view = self.app.reconcile_decision(
            card["id"], "failed",
            "checked workspace after restart: file absent")
        self.assertEqual(view["outcome_state"], "failed")
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["outcome_state"], "failed")
        with self.assertRaises(AppServerError):
            self.app.reconcile_decision(
                card["id"], "succeeded", "changed my mind")

    def test_uncertain_survives_restart_no_replay(self):
        card = self.proposal_card()
        real_write = self.app.ws_write
        self.app.ws_write = lambda *a, **k: (_ for _ in ()
                                             ).throw(
            OSError("disk vanished"))
        try:
            view = self.app.resolve_decision(card["id"],
                                             "approve")
        finally:
            self.app.ws_write = real_write
        self.assertEqual(view["outcome_state"], "uncertain")
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["outcome_state"], "uncertain")
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")

    def test_exact_hash_tamper_burned_on_load(self):
        card = self.proposal_card()
        record = self.app._decisions[card["id"]]
        with self.app._event_lock:
            # Sealed store stays valid; the exact call no
            # longer matches the hash the human was shown.
            record["_file_write"]["content"] = "tampered\n"
            self.app._persist_decisions()
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["status"], "rejected")
        self.assertEqual(view["outcome_state"],
                         "not_executed")
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        self.assertFalse(
            (self.ws / "notes" / "hello.txt").exists())

    def test_tampered_store_refuses_new_cards(self):
        self.proposal_card()
        path = self.home / "decision-cards.json"
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["items"] = {}
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.restart()
        self.assertIsNotNone(
            self.app._decision_store_error)
        self.assertIsNotNone(
            self.app.live_state()["decision_store_error"])
        self.assertIsNotNone(
            self.app.review_state()["decision_store_error"])
        with self.assertRaises(AppServerError):
            self.app.create_decision(
                "Send note", "to one person", "send:note")

    def test_plan_annotation_persists(self):
        self.app.set_setting(
            "experimental_plan_annotation", True)
        card = self.app.create_decision(
            "Run plan", "three steps", "plan:run",
            plan=["step one", "step two"])
        self.app.annotate_decision(
            card["id"], [{"line": 2,
                          "comment": "careful here"}])
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["status"], "pending")
        self.assertEqual(
            view["plan"]["annotations"][0]["comment"],
            "careful here")

    def test_proof_review_carries_diff_and_truncation(self):
        big = "".join(f"baris {i}\n" for i in range(3000))
        card = self.proposal_card(path="big.txt",
                                  content=big)
        self.assertTrue(card["file_write"]["diff_truncated"])
        review = self.app.review_state()
        item = {i["id"]: i for i in review["items"]}[
            card["id"]]
        self.assertEqual(item["outcome_state"], "pending")
        self.assertTrue(
            item["card"]["file_write"]["diff_truncated"])
        self.assertEqual(
            item["card"]["file_write"]["additions"], 3000)
        self.assertIn("+baris 0",
                      item["card"]["file_write"]["diff"])


class BrowserAutoRunTest(LaneBBase):
    def held_fill_card(self, text="Rangga"):
        self.app.set_setting(
            "experimental_browser_control", True)
        controller = make_controller(
            "https://example.org/form")
        controller.snapshot()
        self.app._browser = controller
        held = self.app.browser_action({
            "action": "fill", "source": "agent",
            "ref": "e1_1", "text": text})
        self.assertTrue(held["needs_approval"], held)
        return controller, held["card"]

    def test_proof_approval_runs_exact_action_once(self):
        controller, card = self.held_fill_card()
        self.assertTrue(card["browser_runnable"])
        self.assertNotIn("Input.insertText",
                         controller._cdp.methods())
        # The Proof list approves through this same
        # endpoint; it holds no payload of its own.
        view = self.app.resolve_decision(card["id"],
                                         "approve")
        self.assertEqual(view["status"], "consumed")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(view["agent_result"]["filled"],
                         "e1_1")
        self.assertIn("Input.insertText",
                      controller._cdp.methods())
        # Stored payload scrubbed once terminal: the typed
        # text does not linger in the card store.
        self.assertNotIn("Rangga", self.store_text())
        # Replay: neither resolve nor approval_id reuse.
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")
        with self.assertRaises(AppServerError):
            self.app.browser_action({
                "action": "fill", "source": "agent",
                "approval_id": card["id"], "ref": "e1_1",
                "text": "Rangga"})
        self.restart()
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["outcome_state"], "succeeded")
        with self.assertRaises(AppServerError):
            self.app.resolve_decision(card["id"], "approve")

    def test_pending_browser_card_survives_restart(self):
        controller, card = self.held_fill_card()
        self.restart()
        # Browser setting persisted; a fresh controller on
        # the same page re-snapshots the same refs.
        controller2 = make_controller(
            "https://example.org/form")
        controller2.snapshot()
        self.app._browser = controller2
        view = self.app.resolve_decision(card["id"],
                                         "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertIn("Input.insertText",
                      controller2._cdp.methods())

    def test_browser_off_approval_is_honest_then_retry(self):
        controller, card = self.held_fill_card()
        # Turning the toggle OFF closes the real browser;
        # park the fake controller across that close.
        from mothership_app.browser_control import (
            BrowserController)
        self.app._browser = BrowserController(
            str(self.home))
        self.app.set_setting(
            "experimental_browser_control", False)
        self.app._browser = controller
        view = self.app.resolve_decision(card["id"],
                                         "approve")
        self.assertEqual(view["status"], "approved")
        self.assertEqual(view["outcome_state"], "approved")
        self.assertFalse(view["agent_result"]["ran"])
        self.assertIn("did not run",
                      view["agent_result"]["error"])
        self.assertNotIn("Input.insertText",
                         controller._cdp.methods())
        # Authorisation still briefly valid: the raising
        # surface can retry the exact action once.
        self.app.set_setting(
            "experimental_browser_control", True)
        ran = self.app.browser_action({
            "action": "fill", "source": "agent",
            "approval_id": card["id"], "ref": "e1_1",
            "text": "Rangga"})
        self.assertEqual(ran["result"]["filled"], "e1_1")
        view = self.app._decision_view(
            self.app._decisions[card["id"]])
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertNotIn("Rangga", self.store_text())

    def test_payloadless_card_says_why_it_cannot_run(self):
        self.app.set_setting(
            "experimental_browser_control", True)
        body = {"action": "navigate",
                "url": "https://example.org/"}
        card = self.app.create_decision(
            "Browser navigate (external)",
            "Agent wants to navigate on "
            "https://example.org/",
            "browser:external", connector="browser",
            policy_action="browser_navigate", risk="send",
            binding=self.app._browser_fingerprint(body))
        self.assertFalse(card["browser_runnable"])
        self.assertIn("no stored action", card["effect"])
        view = self.app.resolve_decision(card["id"],
                                         "approve")
        self.assertEqual(view["outcome_state"], "approved")
        self.assertFalse(view["agent_result"]["ran"])
        self.assertIn("no stored browser action",
                      view["agent_result"]["error"])


def slice_fn(src, start, end):
    return src[src.index(start):src.index(end,
                                           src.index(start))]


class ProofRenderNodeTest(unittest.TestCase):
    def test_proof_list_and_card_render_diff_outcome(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        esc = slice_fn(APP_JS, "const esc", "const $$")
        helpers = slice_fn(
            APP_JS, "function diffDetailsHtml",
            "function decisionCardHtml")
        card_fn = slice_fn(
            APP_JS, "function decisionCardHtml",
            "function tickTtl")
        review_fn = slice_fn(
            APP_JS, "async function loadReview",
            "document.addEventListener(\"click\",async e=>{\n"
            "  const btn=e.target.closest(\n"
            "    \"[data-review-approve]")
        card = {
            "id": "dec_test", "action": "Write file a.txt",
            "detail": "chat proposal", "scope":
            "workspace:file-write", "status": "pending",
            "created_at": 1000, "expires_at": 9999999999,
            "effect": "approving writes this ONE file",
            "call_hash": "a" * 64,
            "outcome_state": "pending",
            "requirements": [
                {"id": "exact_call_unchanged",
                 "satisfied": True, "evidence": "x"},
                {"id": "workspace_write_completed",
                 "satisfied": False, "evidence": None}],
            "proof_ledger": [{"hash": "b" * 64}],
            "file_write": {
                "path": "a.txt", "is_new": False,
                "additions": 2, "deletions": 1,
                "unchanged": False, "diff_truncated": True,
                "existing_bom": False,
                "diff": "--- a/a.txt\n+++ b/a.txt\n"
                        "-old <script>\n+new one\n"
                        "+new two\n"}}
        browser_card = dict(
            card, id="dec_browser",
            action="Browser fill (external)",
            scope="browser:external", file_write=None,
            browser_runnable=True)
        spec = {"card": card, "browser_card": browser_card}
        i18n = slice_fn(
            APP_JS, "const I18N={",
            "/* One lookup for dynamic strings")
        ui_text = slice_fn(
            APP_JS, "function uiText(",
            "/* Re-render connected/demo")
        harness = (
            i18n
            + 'const state={settings:{language:"English"}};\n'
            + ui_text + esc + helpers + card_fn
            + "let localConnected=true;\n"
            + "function setProofBadge(n){}\n"
            + "let proofBadgeSeq=0;\n"
            + "const box={innerHTML:\"\"};\n"
            + "const $=(s,r)=>s===\"#review-strip\"?box:null;\n"
            + "const spec=JSON.parse(require(\"fs\")"
              ".readFileSync(process.argv[2],\"utf8\"));\n"
            + "async function api(path){return {"
              "pending_count:2,items:["
              "{id:spec.card.id,kind:\"approval\","
              "intent:\"workspace\",title:spec.card.action,"
              "detail:spec.card.detail,status:\"pending\","
              "commands:[],test_evidence:null,"
              "snapshot_hash:\"c\".repeat(64),"
              "card:spec.card},"
              "{id:spec.browser_card.id,kind:\"approval\","
              "intent:\"browser\","
              "title:spec.browser_card.action,"
              "detail:\"fill\",status:\"pending\","
              "commands:[],test_evidence:null,"
              "snapshot_hash:\"d\".repeat(64),"
              "card:spec.browser_card}]};}\n"
            + review_fn
            + "\n(async()=>{"
              "console.log(decisionCardHtml(spec.card,"
              "\"live\"));"
              "await loadReview();"
              "console.log(box.innerHTML);})();\n")
        with tempfile.TemporaryDirectory() as tmp:
            harness_path = pathlib.Path(tmp) / "harness.cjs"
            spec_path = pathlib.Path(tmp) / "spec.json"
            harness_path.write_text(harness, encoding="utf-8")
            spec_path.write_text(json.dumps(spec),
                                 encoding="utf-8")
            out = subprocess.run(
                [node, str(harness_path), str(spec_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        html = out.stdout
        # Diff +/- counts, truncation flag, escaped diff.
        self.assertIn("+2 -1 lines", html)
        self.assertIn("diff truncated for display", html)
        self.assertIn("+new one", html)
        self.assertIn("-old &lt;script&gt;", html)
        self.assertNotIn("-old <script>", html)
        # Outcome + proof requirements + ledger, both in
        # the decision card and the Proof review list.
        self.assertGreaterEqual(
            html.count("outcome pending"), 2)
        self.assertIn("Proof 1/2 requirements evidenced",
                      html)
        self.assertIn("ledger 1 entry", html)
        # Browser card in Proof says approving runs it.
        self.assertIn(
            "Approving here runs the exact browser "
            "action once.", html)


if __name__ == "__main__":
    unittest.main()
