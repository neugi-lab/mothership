"""Checkpoint timeline API + chat-first UI contract.

Pins the rewind lane end to end on real temp workspaces:
shadow-git snapshots live in the app home per project,
outside the workspace; list/snapshot run directly; restore
only ever runs through the exact-call approval card (mint
restores nothing, reject restores nothing, approve rewinds
once with a safety checkpoint first, the card is single-use
and never always-allowable, a tampered exact call burns).
Also: per-project isolation across a switch, no-project and
unknown-checkpoint refusals, the generic decisions route
cannot mint the internal restore scope, HTTP routes + auth,
and the chat view opening on the composer/chat card with
the checkpoint timeline as its one owner.
"""
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from mothership_app.app_server import (
    AppServerError, MotherShipApp, make_server)
from mothership_gateway.settings import SettingsError

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_HTML = (ROOT / "ui" / "app.html").read_text(
    encoding="utf-8")
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")


class CheckpointBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.home = self.root / "home"
        self.alpha = self.root / "alpha"
        self.beta = self.root / "beta"
        self.alpha.mkdir()
        self.beta.mkdir()
        (self.alpha / "note.txt").write_text(
            "alpha v1\n", encoding="utf-8", newline="\n")
        (self.beta / "note.txt").write_text(
            "beta v1\n", encoding="utf-8", newline="\n")
        self.apps = []
        self.addCleanup(self._close_apps)

    def _close_apps(self):
        for app in self.apps:
            app.close()

    def make_app(self, **kwargs):
        app = MotherShipApp(str(self.home), **kwargs)
        self.apps.append(app)
        return app

    def open_alpha(self, app):
        view = app.project_add(
            {"path": str(self.alpha), "name": "Alpha"})
        return view["active"]["id"]


class TimelineTest(CheckpointBase):
    def test_no_project_list_honest_snapshot_refuses(self):
        app = self.make_app()
        view = app.checkpoints_list()
        self.assertFalse(view["open"])
        self.assertEqual(view["checkpoints"], [])
        with self.assertRaises(Exception):
            app.checkpoint_snapshot({"label": "x"})

    def test_snapshot_list_shadow_outside_workspace(self):
        app = self.make_app()
        alpha_id = self.open_alpha(app)
        view = app.checkpoints_list()
        self.assertTrue(view["open"])
        self.assertEqual(view["checkpoints"], [])
        # A read never initialises the shadow repo.
        self.assertFalse(
            (self.home / "checkpoints").exists())
        snap = app.checkpoint_snapshot(
            {"label": "before edit"})
        cid = snap["checkpoint"]["id"]
        self.assertEqual(len(cid), 40)
        self.assertEqual(
            snap["checkpoint"]["label"], "before edit")
        rows = app.checkpoints_list()["checkpoints"]
        self.assertEqual([r["id"] for r in rows], [cid])
        self.assertIsInstance(rows[0]["ts"], int)
        # Shadow store: app home, per project, and nothing
        # checkpoint-shaped appears inside the workspace.
        shadow = (self.home / "checkpoints" / alpha_id)
        self.assertTrue((shadow / "HEAD").exists())
        self.assertEqual(
            sorted(p.name for p in self.alpha.iterdir()),
            ["note.txt"])
        # Default label + whitespace collapse.
        snap2 = app.checkpoint_snapshot({})
        self.assertEqual(
            snap2["checkpoint"]["label"],
            "Manual snapshot")
        labels = [r["label"] for r in
                  app.checkpoints_list()["checkpoints"]]
        self.assertEqual(
            labels, ["Manual snapshot", "before edit"])

    def test_snapshot_label_validation(self):
        app = self.make_app()
        self.open_alpha(app)
        with self.assertRaises(SettingsError):
            app.checkpoint_snapshot({"label": "x" * 201})
        with self.assertRaises(SettingsError):
            app.checkpoint_snapshot({"label": 3})
        with self.assertRaises(SettingsError):
            app.checkpoint_snapshot({"bogus": 1})


class RestoreApprovalTest(CheckpointBase):
    def _snapshot_then_change(self, app):
        self.open_alpha(app)
        cid = app.checkpoint_snapshot(
            {"label": "v1 state"})["checkpoint"]["id"]
        (self.alpha / "note.txt").write_text(
            "alpha v2\n", encoding="utf-8", newline="\n")
        (self.alpha / "added.txt").write_text(
            "new\n", encoding="utf-8", newline="\n")
        return cid

    def test_mint_and_reject_restore_nothing(self):
        app = self.make_app()
        cid = self._snapshot_then_change(app)
        mint = app.checkpoint_restore_card(cid, {})
        self.assertTrue(mint["needs_approval"])
        card = mint["card"]
        self.assertEqual(
            card["scope"], "workspace:checkpoint-restore")
        self.assertEqual(
            card["checkpoint_restore"]["checkpoint_id"],
            cid)
        self.assertFalse(card["always_allowable"])
        self.assertIn("safety checkpoint", card["effect"])
        # Minting alone changed nothing on disk.
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")
        view = app.resolve_decision(card["id"], "reject")
        self.assertEqual(view["status"], "rejected")
        self.assertEqual(view["outcome_state"],
                         "not_executed")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")
        self.assertTrue((self.alpha / "added.txt").exists())

    def test_approve_rewinds_once_with_safety_first(self):
        app = self.make_app()
        cid = self._snapshot_then_change(app)
        card = app.checkpoint_restore_card(cid, {})["card"]
        view = app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["status"], "approved")
        self.assertEqual(view["outcome_state"], "succeeded")
        result = view["agent_result"]
        self.assertEqual(result["restored_from"], cid)
        safety = result["safety_checkpoint"]
        self.assertTrue(safety)
        self.assertNotEqual(safety, cid)
        # Workspace rewound: content back, added file gone.
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v1\n")
        self.assertFalse(
            (self.alpha / "added.txt").exists())
        # Safety checkpoint is on the timeline, newest, so
        # the restore itself is undoable.
        rows = app.checkpoints_list()["checkpoints"]
        self.assertEqual(rows[0]["id"], safety)
        self.assertTrue(rows[0]["label"].startswith(
            "pre-restore safety"))
        # Proof requirements all evidenced.
        reqs = {r["id"]: r["satisfied"]
                for r in view["requirements"]}
        self.assertTrue(reqs["safety_checkpoint_taken"])
        self.assertTrue(reqs["checkpoint_restored"])
        self.assertTrue(reqs["exact_call_unchanged"])
        # Single-use: the spent card never resolves again.
        with self.assertRaises(AppServerError):
            app.resolve_decision(card["id"], "approve")
        # Undo path: restoring the safety checkpoint (via
        # its own card) brings v2 + the added file back.
        undo = app.checkpoint_restore_card(
            safety, {})["card"]
        view = app.resolve_decision(undo["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")
        self.assertTrue((self.alpha / "added.txt").exists())

    def test_always_verdict_refused(self):
        app = self.make_app()
        cid = self._snapshot_then_change(app)
        card = app.checkpoint_restore_card(cid, {})["card"]
        with self.assertRaises(SettingsError):
            app.resolve_decision(card["id"], "always")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")

    def test_tampered_exact_call_burns_card(self):
        app = self.make_app()
        cid = self._snapshot_then_change(app)
        card = app.checkpoint_restore_card(cid, {})["card"]
        # Swap the bound checkpoint after minting: the
        # exact-call hash no longer matches, resolve burns
        # the card and restores nothing.
        with app._event_lock:
            record = app._decisions[card["id"]]
            record["_checkpoint_restore"][
                "checkpoint_id"] = "0" * 40
        with self.assertRaises(AppServerError):
            app.resolve_decision(card["id"], "approve")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")

    def test_unknown_and_malformed_checkpoint_refuse(self):
        app = self.make_app()
        self.open_alpha(app)
        app.checkpoint_snapshot({"label": "only"})
        with self.assertRaises(AppServerError) as ctx:
            app.checkpoint_restore_card("a" * 40, {})
        self.assertEqual(ctx.exception.status, 404)
        with self.assertRaises(SettingsError):
            app.checkpoint_restore_card("short", {})
        with self.assertRaises(SettingsError):
            app.checkpoint_restore_card(
                "a" * 40, {"files": ["note.txt"]})

    def test_generic_decisions_cannot_mint_restore(self):
        app = self.make_app()
        self.open_alpha(app)
        with self.assertRaises(SettingsError):
            app.create_decision(
                "Restore checkpoint x",
                "rewind please",
                "workspace:checkpoint-restore")


class ProjectIsolationTest(CheckpointBase):
    def test_timeline_and_restore_follow_origin_project(self):
        app = self.make_app()
        alpha_id = self.open_alpha(app)
        cid = app.checkpoint_snapshot(
            {"label": "alpha v1"})["checkpoint"]["id"]
        view = app.project_add(
            {"path": str(self.beta), "name": "Beta"})
        beta_id = next(
            p["id"] for p in view["projects"]
            if p["name"] == "Beta")
        # Mint in Alpha, then switch to Beta: Beta's
        # timeline is its own (empty), and approving the
        # Alpha card rewinds Alpha, never Beta.
        (self.alpha / "note.txt").write_text(
            "alpha v2\n", encoding="utf-8", newline="\n")
        card = app.checkpoint_restore_card(cid, {})["card"]
        self.assertEqual(card["project_id"], alpha_id)
        app.project_switch({"id": beta_id})
        beta_view = app.checkpoints_list()
        self.assertEqual(
            beta_view["project"]["id"], beta_id)
        self.assertEqual(beta_view["checkpoints"], [])
        view = app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v1\n")
        self.assertEqual(
            (self.beta / "note.txt").read_text(
                encoding="utf-8"), "beta v1\n")
        # Alpha's shadow store stayed Alpha's.
        self.assertTrue(
            (self.home / "checkpoints" / alpha_id
             / "HEAD").exists())
        self.assertFalse(
            (self.home / "checkpoints" / beta_id).exists())


class HttpCheckpointsTest(CheckpointBase):
    def test_routes_roundtrip_and_auth(self):
        app = self.make_app(
            workspace_root=str(self.alpha))
        server = make_server(app, port=0)
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(
            lambda: (server.shutdown(),
                     server.server_close()))
        port = server.server_address[1]

        def call(method, path, body=None, token=None):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                method=method,
                data=json.dumps(body).encode()
                if body is not None else None,
                headers={
                    "Content-Type": "application/json",
                    **({"X-Neugi-Token": token}
                       if token else {})})
            try:
                with urllib.request.urlopen(
                        req, timeout=15) as resp:
                    return resp.status, json.loads(
                        resp.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        status, _ = call("GET", "/api/checkpoints")
        self.assertEqual(status, 401)
        status, view = call(
            "GET", "/api/checkpoints", token=app.token)
        self.assertEqual(status, 200)
        self.assertTrue(view["open"])
        self.assertEqual(view["checkpoints"], [])
        status, view = call(
            "POST", "/api/checkpoints",
            {"label": "http snapshot"}, token=app.token)
        self.assertEqual(status, 201)
        cid = view["checkpoint"]["id"]
        (self.alpha / "note.txt").write_text(
            "alpha v2\n", encoding="utf-8", newline="\n")
        # Restore route mints only.
        status, view = call(
            "POST", f"/api/checkpoints/{cid}/restore",
            {}, token=app.token)
        self.assertEqual(status, 201)
        self.assertTrue(view["needs_approval"])
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v2\n")
        card_id = view["card"]["id"]
        status, view = call(
            "POST", "/api/decisions/resolve",
            {"id": card_id, "verdict": "approve"},
            token=app.token)
        self.assertEqual(status, 200)
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            (self.alpha / "note.txt").read_text(
                encoding="utf-8"), "alpha v1\n")
        status, view = call(
            "GET", "/api/checkpoints", token=app.token)
        labels = [r["label"] for r in view["checkpoints"]]
        self.assertEqual(labels[1], "http snapshot")
        self.assertTrue(labels[0].startswith(
            "pre-restore safety"))
        # Unknown checkpoint + unknown sub-route.
        status, _ = call(
            "POST", "/api/checkpoints/" + "b" * 40
            + "/restore", {}, token=app.token)
        self.assertEqual(status, 404)
        status, _ = call(
            "POST", f"/api/checkpoints/{cid}/delete",
            {}, token=app.token)
        self.assertEqual(status, 404)


class ChatFirstUiTest(unittest.TestCase):
    def test_chat_card_before_example_discuss_fleet(self):
        section = APP_HTML[
            APP_HTML.index('id="view-chat"'):
            APP_HTML.index('id="view-ide"')]
        chat = section.index('class="card chat-card"')
        composer = section.index('id="composer"')
        for marker in ('id="decision-card"',
                       'id="discuss-card"',
                       'id="fleet-card"'):
            self.assertLess(chat, section.index(marker),
                            marker)
            self.assertLess(
                composer, section.index(marker), marker)
        # Checkpoint timeline: one owner, right slide-in panel
        # behind the header icon left of Browser (Rangga
        # 22 Dec), not a long card under chat.
        self.assertNotIn('id="checkpoint-card"', section)
        self.assertEqual(
            APP_HTML.count('id="checkpoint-card"'), 1)
        self.assertEqual(
            APP_HTML.count('id="checkpoint-list"'), 1)
        self.assertLess(APP_HTML.index('id="checkpoint-open"'),
                        APP_HTML.index('id="drawer-open"'))
        self.assertIn('class="checkpoint-panel"', APP_HTML)
        self.assertIn('aria-controls="checkpoint-card"', APP_HTML)
        for marker in ('id="checkpoint-form"',
                       'id="checkpoint-label"',
                       'id="checkpoint-snapshot"',
                       'id="checkpoint-refresh"',
                       'id="checkpoint-close"'):
            self.assertIn(marker, APP_HTML)

    def test_js_wiring_and_i18n_keys(self):
        for marker in ('"/api/checkpoints"',
                       '"/restore"',
                       "data-checkpoint-restore",
                       "loadCheckpoints",
                       "renderCheckpoints",
                       "checkpointRestoreProposed"):
            self.assertIn(marker, APP_JS, marker)
        # Destructive rollback confirm: Restore only arms the
        # inline confirm; the API call lives behind Confirm.
        for marker in ("checkpoint-confirm",
                       "setCheckpointConfirm",
                       "pendingCheckpointRestore",
                       "checkpointConfirmText"):
            self.assertIn(marker, APP_JS + APP_HTML, marker)
        # Restore button mints + scrolls to the card; the
        # resolve endpoint stays the only execution path.
        self.assertIn('$("#decision-live")', APP_JS)
        for key in ("checkpointTitle", "checkpointHint",
                    "checkpointSnapshot",
                    "checkpointRestore",
                    "checkpointEmpty",
                    "checkpointSnapshotDone"):
            self.assertGreaterEqual(
                APP_JS.count(key + ":"), 2, key)


if __name__ == "__main__":
    unittest.main()
