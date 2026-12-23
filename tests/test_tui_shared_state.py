"""TUI/GUI shared state (lane B): one home, one card store.

Proves with real subprocesses and the real MotherShipApp store
(no dummy executor as evidence):
- the TUI queue + mode/model/effort survive quit/restart in
  the app home the GUI uses (composer-session.json);
- a build item mints a real GUI approval card and TUI y/n
  decides that same card through resolve_decision, including
  the single-use 409 when already decided elsewhere;
- /run consumes a queued discuss item through the app chat
  transport into the shared chat session (dummy mode labelled
  no-model when no brain is connected);
- checkpoint naming separates project checkpoint, evolution
  checkpoint and session resume;
- browser status follows the real provider discovery.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_core_session import (  # noqa: E402
    CoreError, CoreSession, SharedSessionStore,
    checkpoint_systems, decision_card_summary)


def _env(home, **extra):
    env = dict(os.environ)
    env.pop("SUBQ_API_KEY", None)
    env.pop("NO_COLOR", None)
    env.pop("NEUGI_BROWSER_CDP_URL", None)
    env["NEUGI_MOTHERSHIP_HOME"] = str(home)
    env.update(extra)
    return env


def _tui(home, stdin, *argv, **env_extra):
    return subprocess.run(
        [sys.executable, str(ROOT / "neugi_cli.py"), "tui",
         *argv],
        input=stdin, capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=ROOT,
        env=_env(home, **env_extra), timeout=120)


class QueuePersistenceAcrossRestart(unittest.TestCase):
    def test_queue_and_choices_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            proc = _tui(home, "/mode plan\n/model savant-x\n"
                              "/effort high\n"
                              "discuss this please\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(
                (home / "composer-session.json").is_file())
            # Proses baru: antrean + pilihan terbaca kembali,
            # tanpa argumen mode/model/effort.
            proc = _tui(home, "/status\n/queue\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Restored shared queue", proc.stdout)
            self.assertIn("plan · savant-x · effort high",
                          proc.stdout)
            self.assertIn("discuss · discuss this please",
                          proc.stdout)
            self.assertIn("1 queued", proc.stdout)
            # Argumen eksplisit menang atas simpanan.
            proc = _tui(home, "/status\nq\n", "--mode", "hybrid")
            self.assertIn("hybrid · savant-x", proc.stdout)

    def test_corrupt_store_fail_closed_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            store_file = home / "composer-session.json"
            store_file.write_text("{not json", encoding="utf-8")
            proc = _tui(home, "hello\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("in-memory only", proc.stdout)
            self.assertEqual(
                store_file.read_text(encoding="utf-8"),
                "{not json")

    def test_store_merge_two_writers_keep_both_queues(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = SharedSessionStore(tmp)
            first = CoreSession(mode="hybrid")
            first.begin_turn("a")
            first.submit("from first tui")
            store.save(first)
            second = CoreSession(mode="hybrid")
            second.begin_turn("b")
            second.submit("from second tui")
            store.save(second)
            doc = store.load()
            texts = {i["text"]
                     for i in doc["session"]["items"]}
            self.assertEqual(
                texts, {"from first tui", "from second tui"})

    def test_running_item_not_resurrected_as_running(self):
        session = CoreSession(mode="build")
        session.begin_turn("x")
        item = session.submit("apply it")
        session.approve(
            session.approval_pending()[0].approval_id)
        session.mark_running(item.item_id)
        restored = CoreSession.restore_persistent(
            session.snapshot_persistent())
        got = restored.items()[0]
        self.assertEqual(got.status.value, "dibatalkan")
        self.assertIn("Interrupted by a restart", got.reply)
        with self.assertRaises(CoreError):
            CoreSession.restore_persistent({"items": "nope"})


class ApprovalCardSharedWithGui(unittest.TestCase):
    def _gui_app(self, home):
        from mothership_app.app_server import MotherShipApp
        return MotherShipApp(home)

    def test_tui_approve_decides_gui_card_and_409(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            # Kartu dimint sisi GUI (store yang sama).
            app = self._gui_app(home)
            card = app.create_decision(
                "Frigate agent run: review the parser",
                "review the parser", "frigate:agent-run")
            app.close()
            # TUI menampilkan ringkasan manusia + scope, bukan
            # ID mentah sebagai judul, lalu /approve memutusnya.
            proc = _tui(home, "/approve\n/approve\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Approval needed", proc.stdout)
            self.assertIn("Frigate agent run: review the parser",
                          proc.stdout)
            self.assertIn("scope: Frigate agent run",
                          proc.stdout)
            self.assertIn("Approved. The GUI card path ran",
                          proc.stdout)
            # Home tes tanpa kunci: jujur tidak ada model.
            self.assertIn("No model called", proc.stdout)
            self.assertIn("No approval pending", proc.stdout)
            # Sisi GUI melihat kartu yang sama sudah diputus.
            app = self._gui_app(home)
            try:
                history = app.live_state()["approval_history"]
                decided = [v for v in history
                           if v["id"] == card["id"]]
                self.assertEqual(len(decided), 1)
                self.assertEqual(decided[0]["status"],
                                 "approved")
                # Jalur resolve yang sama menolak putusan kedua.
                from mothership_app.app_server import \
                    AppServerError
                with self.assertRaises(AppServerError) as ctx:
                    app.resolve_decision(card["id"], "approve")
                self.assertEqual(ctx.exception.status, 409)
            finally:
                app.close()
            # Helper TUI yang sama melaporkan 409 sebagai
            # catatan manusia, bukan eksekusi kedua.
            import neugi_cli
            view, note = neugi_cli._tui_resolve_card(
                home, card["id"], True)
            self.assertIsNone(view)
            self.assertIn("Already decided elsewhere (409)",
                          note)

    def test_build_item_mints_card_reject_syncs_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            proc = _tui(home, "/build fix the parser\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("GUI approval card pending"
                          if "GUI approval card pending"
                          in proc.stdout else "Approval needed",
                          proc.stdout)
            # Restart: kartu masih pending, item masih antre.
            proc = _tui(home, "/reject\n/history\nq\n")
            self.assertIn("Rejected. Nothing ran.", proc.stdout)
            self.assertIn("rejected build · fix the parser",
                          proc.stdout)
            app = self._gui_app(home)
            try:
                history = app.live_state()["approval_history"]
                self.assertEqual(history[0]["status"],
                                 "rejected")
            finally:
                app.close()

    def test_file_write_card_shows_diff_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            app = self._gui_app(home)
            app.create_decision(
                "Write parser.py", "chat proposed a file write",
                "workspace:file-write",
                file_write={
                    "path": "parser.py",
                    "content": "x = 2\n",
                    "is_new": False, "additions": 1,
                    "deletions": 1,
                    "diff": "--- a/parser.py\n"
                            "+++ b/parser.py\n"
                            "-x = 1\n+x = 2\n"})
            app.close()
            proc = _tui(home, "q\n", "--once",
                        COLUMNS="80", LINES="40")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("scope: write one workspace file",
                          proc.stdout)
            self.assertIn("file: parser.py (edit · +1/-1 lines)",
                          proc.stdout)
            self.assertIn("-x = 1", proc.stdout)
            self.assertIn("+x = 2", proc.stdout)

    def test_card_summary_never_raw_id_title(self):
        lines = decision_card_summary({
            "id": "dec_deadbeef", "action": "Do the thing",
            "scope": "mcp:tool-call", "detail": "details",
            "effect": "approving runs it once",
            "mcp_call": {"tool": "search",
                         "server_id": "docs",
                         "arguments": {"q": "x"}}})
        self.assertEqual(lines[0], "Do the thing")
        self.assertNotIn("dec_deadbeef", "\n".join(lines))
        self.assertIn("scope: MCP tool call", lines)


class ExecutorConsumesQueue(unittest.TestCase):
    def test_run_discuss_through_chat_transport_shared_session(
            self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            proc = _tui(home, "halo, apa kabar?\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            proc = _tui(home, "/run\n/history\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            # Transport chat aplikasi nyata; tanpa otak
            # terhubung modenya dummy dan dilabeli begitu.
            self.assertIn("dummy mode: no model ran",
                          proc.stdout)
            self.assertIn("(Dummy, no model ran)", proc.stdout)
            self.assertIn("done discuss · halo, apa kabar?",
                          proc.stdout)
            # Sesi chat bersama yang sama dengan GUI terisi.
            doc = json.loads(
                (home / "chat-sessions.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(len(doc["sessions"]), 1)
            messages = doc["sessions"][0]["messages"]
            self.assertEqual(
                [m["role"] for m in messages],
                ["user", "assistant"])
            self.assertEqual(messages[0]["content"],
                             "halo, apa kabar?")
            # Restart: item selesai, tidak antre lagi, /run
            # berikutnya jujur kosong.
            proc = _tui(home, "/run\n/queue\nq\n")
            self.assertIn("No queued discuss item to run",
                          proc.stdout)
            self.assertIn("queue empty", proc.stdout)

    def test_run_refuses_build_without_approval(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            proc = _tui(home, "/build fix it\n/run\nq\n")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("No queued discuss item to run",
                          proc.stdout)
            self.assertIn("Build items run only through",
                          proc.stdout)


class CheckpointNamingAndBrowser(unittest.TestCase):
    def test_checkpoint_systems_three_names(self):
        names = [name for name, _ in checkpoint_systems()]
        self.assertEqual(names, ["project checkpoint",
                                 "evolution checkpoint",
                                 "session resume"])

    def test_checkpoint_command_distinguishes_systems(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            (home / "checkpoints" / "proj_abc123").mkdir(
                parents=True)
            (home / "evolution" / "checkpoints" / "cycle1"
             ).mkdir(parents=True)
            proc = _tui(home, "/checkpoint\nq\n", COLUMNS="120")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("1 project checkpoint timeline",
                          proc.stdout)
            self.assertIn("1 evolution checkpoint",
                          proc.stdout)
            self.assertIn("session resume continues",
                          proc.stdout)

    def test_browser_status_follows_real_provider(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = pathlib.Path(tmp)
            # Binary tidak ada: mati dengan alasan provider.
            proc = _tui(home, "/browser\nq\n",
                        NEUGI_BROWSER_BIN="/nonexistent/chrome")
            self.assertIn("browser off", proc.stdout)
            self.assertNotIn("no provider in this package",
                             proc.stdout)
            # Binary Chromium nyata di disk (file executable):
            # discovery GUI menemukannya, status siap + label
            # drawer yang mengemudi, bukan TUI.
            fake = home / "chrome"
            fake.write_text("#!/bin/sh\nexit 0\n",
                            encoding="utf-8")
            fake.chmod(0o755)
            proc = _tui(home, "/browser\nq\n",
                        NEUGI_BROWSER_BIN=str(fake))
            self.assertIn("browser provider ready",
                          proc.stdout)
            self.assertIn("cdp-launched", proc.stdout)
            self.assertIn("GUI drawer drives it", proc.stdout)
            self.assertIn("experimental control OFF",
                          proc.stdout)


if __name__ == "__main__":
    unittest.main()
