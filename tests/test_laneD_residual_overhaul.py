"""Lane D residual overhaul (21 Dec 2026).

1. Discuss, background/fleet handoff and voice turns land
   in the persistent chat session owner (chat_sessions.py),
   survive a fresh app on the same home (reload), replay
   without double-appending, and refuse an unknown session
   before the model runs.
2. Checkpoints: ignored + secret-shaped files never enter
   a snapshot (including paths that become ignored later),
   restore-all never deletes/overwrites them, explicit
   secret restore refuses, auto checkpoints fire before an
   editor save and after a chat turn with tree dedupe,
   throttle and the prune cap.
3. Service worker in real Chromium via
   tools/sw_browser_probe.py (skip honestly without a
   browser; MOTHERSHIP_E2E_REQUIRED=1 makes it a failure).
"""
import importlib.util
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time
import unittest

from mothership_app.app_server import MotherShipApp
from mothership_app.chat_sessions import ChatSessionError
from mothership_coding import ShadowCheckpoints
from mothership_coding._common import CodingError

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "sw_browser_probe",
        ROOT / "tools" / "sw_browser_probe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class LaneDBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.home = self.root / "home"
        self.apps = []
        self.addCleanup(self._close_apps)
        self.calls = []

    def _close_apps(self):
        for app in self.apps:
            app.close()

    def transport(self, messages):
        self.calls.append(messages)
        yield ("brainstorm answer\n"
               "OPTIONS: Do it now | Research first | Park it")

    def make_app(self, **kwargs):
        kwargs.setdefault("chat_transport_seam",
                          self.transport)
        app = MotherShipApp(str(self.home), **kwargs)
        self.apps.append(app)
        return app

    def wait_task(self, app, kind="discuss"):
        deadline = time.time() + 30
        while time.time() < deadline:
            state = (app.discuss_state() if kind == "discuss"
                     else app.fleet_state())
            tasks = state["tasks"]
            if tasks and tasks[0]["status"] in (
                    "done", "failed", "cancelled"):
                return tasks[0]
            time.sleep(0.05)
        self.fail(f"{kind} task never finished")


class DiscussHandoffVoiceSessionTest(LaneDBase):
    def test_discuss_turn_persists_reload_no_double(self):
        app = self.make_app()
        session = app.chat_session_create({})
        body = {"message": "plan the launch",
                "request_id": "discuss-req-1",
                "session_id": session["id"]}
        result = app.discuss_turn(body)
        self.assertTrue(result["session_saved"])
        self.assertEqual(result["session_id"], session["id"])
        # Replay with the same request_id: one model run,
        # one saved turn.
        replay = app.discuss_turn(body)
        self.assertTrue(replay["session_saved"])
        self.assertEqual(len(self.calls), 1)
        got = app.chat_session_get(session["id"])
        self.assertEqual(got["message_count"], 2)
        self.assertEqual(
            [(m["role"], m["source"]) for m in got["messages"]],
            [("user", "discuss"), ("assistant", "discuss")])
        self.assertIn("brainstorm answer",
                      got["messages"][1]["content"])
        # Reload: a fresh app on the same home resumes it.
        app.close()
        reopened = self.make_app()
        got = reopened.chat_session_get(session["id"])
        self.assertEqual(got["message_count"], 2)
        self.assertEqual(got["title"], "plan the launch")

    def test_discuss_unknown_session_refused_before_model(self):
        app = self.make_app()
        with self.assertRaises(ChatSessionError):
            app.discuss_turn({
                "message": "hello",
                "session_id": "chat_0123456789abcdef"})
        self.assertEqual(self.calls, [])

    def test_handoff_lands_in_session_after_gas(self):
        app = self.make_app()
        session = app.chat_session_create({})
        result = app.discuss_turn({
            "message": "ship it?",
            "request_id": "discuss-req-2",
            "session_id": session["id"]})
        option = result["options"][0]
        app.discuss_choose({
            "option_id": option["option_id"],
            "scope_hash": result["scope_hash"],
            "execute": True})
        task = self.wait_task(app)
        self.assertEqual(task["status"], "done")
        self.assertTrue(task["session_saved"])
        got = app.chat_session_get(session["id"])
        self.assertEqual(got["message_count"], 3)
        handoff = got["messages"][-1]
        self.assertEqual(handoff["role"], "assistant")
        self.assertEqual(handoff["source"], "handoff")
        self.assertTrue(
            handoff["content"].startswith("Handoff: "))
        app.close()
        reopened = self.make_app()
        self.assertEqual(
            reopened.chat_session_get(
                session["id"])["message_count"], 3)

    def test_fleet_handoff_lands_in_session(self):
        app = self.make_app()
        session = app.chat_session_create({})
        app.fleet_action({
            "action": "dispatch", "prompt": "check the logs",
            "session_id": session["id"],
            "idempotency_key": "fleet-req-1"})
        task = self.wait_task(app, kind="fleet")
        self.assertEqual(task["status"], "done")
        self.assertTrue(task["session_saved"])
        got = app.chat_session_get(session["id"])
        self.assertEqual(got["message_count"], 1)
        self.assertEqual(got["messages"][0]["source"],
                         "handoff")
        self.assertIn("Drone handoff: check the logs",
                      got["messages"][0]["content"])

    def test_voice_turn_source_persists_bad_source_refused(self):
        app = self.make_app()
        session = app.chat_session_create({})
        events = list(app.chat_events({
            "message": "spoken question", "history": [],
            "session_id": session["id"], "source": "voice",
            "request_id": "voice-req-1"}))
        self.assertTrue(events[-1]["session_saved"])
        got = app.chat_session_get(session["id"])
        self.assertEqual(
            [m["source"] for m in got["messages"]],
            ["voice", "voice"])
        with self.assertRaises(ChatSessionError):
            list(app.chat_events({
                "message": "x", "history": [],
                "session_id": session["id"],
                "source": "telepathy"}))
        # History handed to the model stays role/content.
        history = app.chat_sessions.history(session["id"])
        self.assertTrue(all(
            set(m) == {"role", "content"} for m in history))

    def test_ui_wiring_contract(self):
        for needle in (
                "session_id:chatSessionId||undefined",
                "voiceTurnPending=true",
                'turnSource=voiceTurnPending?"voice"',
                "!t.session_saved"):
            self.assertIn(needle, APP_JS, needle)
        # Discuss + drone + wingman dispatch all carry it.
        self.assertGreaterEqual(
            APP_JS.count("session_id:chatSessionId"), 4)


class CheckpointIgnoreSecretTest(LaneDBase):
    def setUp(self):
        super().setUp()
        self.ws = self.root / "ws"
        self.ws.mkdir()
        (self.ws / ".gitignore").write_text(
            "ignored.txt\nbuild/\n", encoding="utf-8",
            newline="\n")
        (self.ws / "note.txt").write_text(
            "v1\n", encoding="utf-8", newline="\n")
        (self.ws / "ignored.txt").write_text(
            "ignored v1\n", encoding="utf-8", newline="\n")
        (self.ws / "build").mkdir()
        (self.ws / "build" / "out.bin").write_text(
            "bin\n", encoding="utf-8", newline="\n")
        (self.ws / ".env").write_text(
            "TOKEN=secret\n", encoding="utf-8", newline="\n")
        (self.ws / "key.pem").write_text(
            "pem\n", encoding="utf-8", newline="\n")
        (self.ws / "sub").mkdir()
        (self.ws / "sub" / ".env.local").write_text(
            "local secret\n", encoding="utf-8", newline="\n")
        (self.ws / "sub" / "code.py").write_text(
            "x = 1\n", encoding="utf-8", newline="\n")
        self.shadow = self.root / "shadow"
        self.store = ShadowCheckpoints(self.ws, self.shadow)

    def tree(self, cid):
        out = subprocess.run(
            ["git", f"--git-dir={self.shadow}", "ls-tree",
             "-r", "--name-only", cid],
            capture_output=True, text=True, errors="replace", encoding="utf-8", check=True)
        return set(out.stdout.splitlines())

    def test_snapshot_excludes_ignored_and_secret(self):
        cid = self.store.snapshot("v1")
        files = self.tree(cid)
        self.assertIn("note.txt", files)
        self.assertIn("sub/code.py", files)
        for absent in ("ignored.txt", "build/out.bin",
                       ".env", "key.pem", "sub/.env.local"):
            self.assertNotIn(absent, files)

    def test_becomes_ignored_is_untracked_next_snapshot(self):
        (self.ws / "data.txt").write_text(
            "data v1\n", encoding="utf-8", newline="\n")
        first = self.store.snapshot("with data")
        self.assertIn("data.txt", self.tree(first))
        with open(self.ws / ".gitignore", "a",
                  encoding="utf-8", newline="\n") as handle:
            handle.write("data.txt\n")
        second = self.store.snapshot("data ignored now")
        self.assertNotIn("data.txt", self.tree(second))
        # The worktree file itself was never touched.
        self.assertEqual(
            (self.ws / "data.txt").read_text(
                encoding="utf-8"), "data v1\n")

    def test_restore_all_leaves_ignored_and_secret(self):
        app = self.make_app(workspace_root=str(self.ws))
        cid = app.checkpoint_snapshot(
            {"label": "v1"})["checkpoint"]["id"]
        (self.ws / "note.txt").write_text(
            "v2\n", encoding="utf-8", newline="\n")
        (self.ws / "ignored.txt").write_text(
            "ignored v2\n", encoding="utf-8", newline="\n")
        (self.ws / ".env").write_text(
            "TOKEN=rotated\n", encoding="utf-8",
            newline="\n")
        (self.ws / "added.txt").write_text(
            "new\n", encoding="utf-8", newline="\n")
        card = app.checkpoint_restore_card(cid, {})["card"]
        view = app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            (self.ws / "note.txt").read_text(
                encoding="utf-8"), "v1\n")
        self.assertFalse((self.ws / "added.txt").exists())
        # Ignored + secret: current content survives.
        self.assertEqual(
            (self.ws / "ignored.txt").read_text(
                encoding="utf-8"), "ignored v2\n")
        self.assertEqual(
            (self.ws / ".env").read_text(encoding="utf-8"),
            "TOKEN=rotated\n")

    def test_explicit_secret_restore_refuses(self):
        cid = self.store.snapshot("v1")
        with self.assertRaises(CodingError):
            self.store.restore(cid, None, files=[".env"])

    def test_auto_snapshot_dedupe_and_cap(self):
        self.assertIsNotNone(
            self.store.auto_snapshot("Auto: first"))
        self.assertIsNone(
            self.store.auto_snapshot("Auto: unchanged"))
        capped = ShadowCheckpoints(
            self.ws, self.root / "shadow-cap",
            max_checkpoints=3)
        for i in range(5):
            (self.ws / "note.txt").write_text(
                f"v{i}\n", encoding="utf-8", newline="\n")
            self.assertIsNotNone(
                capped.auto_snapshot(f"Auto: {i}"))
        self.assertLessEqual(len(capped.list(limit=50)), 3)

    def test_auto_before_save_and_after_chat_turn(self):
        app = self.make_app(workspace_root=str(self.ws))
        result = app.ws_write("note.txt", "saved v2\n")
        self.assertTrue(result["auto_checkpoint"])
        labels = [r["label"] for r in
                  app.checkpoints_list()["checkpoints"]]
        self.assertIn("Auto: before editor save", labels)
        # The auto checkpoint holds the pre-save state.
        rows = app.checkpoints_list()["checkpoints"]
        auto = next(r for r in rows if r["label"].startswith(
            "Auto:"))
        card = app.checkpoint_restore_card(
            auto["id"], {})["card"]
        app.resolve_decision(card["id"], "approve")
        self.assertEqual(
            (self.ws / "note.txt").read_text(
                encoding="utf-8"), "v1\n")
        # Chat turn with a moved tree mints one auto row;
        # an unchanged repeat is throttled/deduped away.
        (self.ws / "note.txt").write_text(
            "external edit\n", encoding="utf-8",
            newline="\n")
        app._auto_checkpoint_at.clear()
        session = app.chat_session_create({})
        events = list(app.chat_events({
            "message": "hello", "history": [],
            "session_id": session["id"],
            "request_id": "auto-req-1"}))
        self.assertTrue(events[-1]["auto_checkpoint"])
        labels = [r["label"] for r in
                  app.checkpoints_list()["checkpoints"]]
        self.assertIn("Auto: after chat turn", labels)
        count = len(labels)
        events = list(app.chat_events({
            "message": "again", "history": [],
            "session_id": session["id"],
            "request_id": "auto-req-2"}))
        self.assertIsNone(events[-1]["auto_checkpoint"])
        self.assertEqual(
            len(app.checkpoints_list()["checkpoints"]),
            count)


class ServiceWorkerBrowserTest(unittest.TestCase):
    def test_sw_in_real_chromium(self):
        probe = load_probe()
        if probe.find_chromium() is None:
            if os.environ.get(
                    "MOTHERSHIP_E2E_REQUIRED") == "1":
                self.fail("no Chromium for SW probe")
            self.skipTest(
                "no Chromium available for SW probe")
        proc = subprocess.run(
            [sys.executable,
             str(ROOT / "tools" / "sw_browser_probe.py")],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        evidence = json.loads(proc.stdout)
        self.assertEqual(proc.returncode, 0, evidence)
        self.assertTrue(evidence["ok"], evidence["checks"])
        self.assertTrue(all(evidence["checks"].values()))


if __name__ == "__main__":
    unittest.main()
