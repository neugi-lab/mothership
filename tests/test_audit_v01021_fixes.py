"""Audit v0.10.21 fixes (Windows brutal session, 22 Dec 2026).

#1 kill switch surface, #2 daemon OFF consistency,
#3 memory revoke both stores, #4/#9 SW stale shell,
#5 per-operation timeouts, #6 approval reconciliation,
#7 tab_open tab_id, #8 connect budget, browser flake budget.
"""
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
EDITOR = (ROOT / "ui/editor.html").read_text(encoding="utf-8")
SW = (ROOT / "ui/sw.js").read_text(encoding="utf-8")
SERVER = (ROOT / "mothership_app/app_server.py").read_text(
    encoding="utf-8")
BROWSER = (ROOT / "mothership_app/browser_control.py").read_text(
    encoding="utf-8")
CLI = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")


class AuditV01021FixesTest(unittest.TestCase):
    def test_per_operation_timeouts(self):
        for needle in ("API_TIMEOUTS", '"/api/fs/list",30000',
                       '"/api/local-model/probe",15000',
                       '"/api/mcp/servers",15000',
                       '"/api/projects/switch",30000',
                       '"/api/proactive/tick",30000',
                       '"/api/decisions/resolve",30000'):
            self.assertIn(needle, JS)
        # GET-only single retry, POST never blind-retries.
        self.assertIn('verb==="GET"&&!_retried', JS)
        # Connect budget matches refreshConnectedState 20s.
        self.assertIn("api(path,null,candidate,20000)", JS)
        self.assertNotIn("api(path,null,candidate,5000)", JS)
        # Editor/feed/proof fetches carry a timeout too.
        self.assertIn("AbortController", EDITOR)
        self.assertIn("did not answer within", EDITOR)

    def test_tab_open_always_names_tab(self):
        self.assertIn('"held": True', SERVER)
        self.assertIn('"tab_id": None', SERVER)
        self.assertNotIn(
            'or self.browser_status().get(\n'
            '                            "active_tab_id")', SERVER)
        self.assertIn("tab_open returned no tab_id", SERVER)
        # Status snapshots the registry, never iterates live.
        self.assertIn("tabs_snapshot = list(self._tabs.values())",
                      BROWSER)
        # New-tab budget matches launch budget, not flat 5s.
        self.assertIn("timeout=launch_timeout_s())", BROWSER)
        self.assertNotIn('method="PUT", timeout=5.0)', BROWSER)

    def test_fs_list_capped_before_sort_no_drive_probe(self):
        self.assertIn("GetLogicalDrives", SERVER)
        self.assertIn('"truncated": truncated', SERVER)
        self.assertNotIn(
            "for e in sorted(it, key=lambda x: x.name.lower()):",
            SERVER)

    def test_kill_switch_api_ui_and_daemon_toggle(self):
        self.assertIn('"/api/proactive/kill"', SERVER)
        self.assertIn("def proactive_kill", SERVER)
        self.assertIn('id="proactive-kill"', HTML)
        self.assertIn('id="proactive-rearm"', HTML)
        self.assertIn("/api/proactive/kill", JS)
        self.assertIn("organismKillStatus", JS)
        from mothership_app.app_server import MotherShipApp
        with tempfile.TemporaryDirectory() as tmp:
            app = MotherShipApp(pathlib.Path(tmp) / "home")
            try:
                status = app.proactive_status()
                self.assertFalse(status["running"])
                self.assertFalse(status["daemon_running"])
                self.assertNotIn("ticking", status["label"])
                # Manual tick is not a back door around opt-in.
                out = app.proactive_tick(manual=True)
                self.assertEqual(out["report"]["verdict"],
                                 "opted_out")
                self.assertEqual(out["status"]["ticks"], 0)
                # Toggle owns the thread, fast OFF->ON works.
                app.set_setting("proactive_daemon", True)
                self.assertTrue(
                    app.proactive_status()["daemon_running"])
                app.set_setting("proactive_daemon", False)
                off = app.proactive_status()
                self.assertFalse(off["daemon_running"])
                self.assertFalse(off["running"])
                app.set_setting("proactive_daemon", True)
                self.assertTrue(
                    app.proactive_status()["daemon_running"])
                # Kill via API surface, named human required.
                with self.assertRaises(Exception):
                    app.proactive_kill({"action": "engage"})
                killed = app.proactive_kill(
                    {"action": "engage", "by": "Tester",
                     "reason": "audit test"})
                self.assertTrue(
                    killed["kill_switch"]["engaged"])
                out = app.proactive_tick(manual=True)
                self.assertEqual(out["report"]["verdict"],
                                 "killed")
                app.proactive_kill(
                    {"action": "rearm", "by": "Tester"})
                self.assertFalse(app.proactive_status()
                                 ["kill_switch"]["engaged"])
            finally:
                app.close()

    def test_memory_fts_purge_and_partial_flag(self):
        organism = (ROOT / "mothership_organism/memory.py"
                    ).read_text(encoding="utf-8")
        self.assertGreaterEqual(
            organism.count(
                "DELETE FROM memory_fts WHERE memory_id=?"),
            3)  # delete + direct revoke + propagate
        owner = (ROOT / "mothership_app/memory_owner.py"
                 ).read_text(encoding="utf-8")
        self.assertIn('"partial": self._partial(errors)',
                      owner)
        self.assertIn('dest="organism_home"', CLI)
        self.assertIn('"--home"', CLI)
        self.assertIn("PARTIAL: one memory store failed", CLI)
        self.assertIn("[{mem['status']}/chat]", CLI)

    def test_sw_update_banner_core_and_fallback(self):
        theme = (ROOT / "ui/theme.js").read_text(
            encoding="utf-8")
        self.assertIn("ms-sw-activated", SW)
        self.assertIn("ms-sw-banner:", theme)
        self.assertIn("setInterval", theme)
        self.assertNotIn("ms-sw-reloaded", JS)
        self.assertIn("const CORE", SW)
        self.assertIn("Promise.all(CORE.map", SW)
        self.assertIn("AbortSignal.timeout", SW)
        self.assertIn("fresh.status >= 500", SW)
        self.assertIn("archivo-black.woff2", SW)
        self.assertIn('ROOT_PATHS = new Set(["/", "/app"])',
                      SW)

    def test_approval_render_isolated_and_cap_hint(self):
        self.assertIn("approval render is isolated", JS)
        self.assertIn("lastPendingCount", JS)
        self.assertIn("morePendingCards", JS)
        self.assertIn("cardAlreadyDecided", JS)

    def test_computer_kill_latch_persists(self):
        from mothership_app.computer_use import (
            ComputerUseService)
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "kill.json"
            svc = ComputerUseService(
                lambda: True, state_path=path)
            svc.engage_kill()
            again = ComputerUseService(
                lambda: True, state_path=path)
            self.assertTrue(again.killed)
            again.rearm()
            third = ComputerUseService(
                lambda: True, state_path=path)
            self.assertFalse(third.killed)
            path.write_text("not json", encoding="utf-8")
            corrupt = ComputerUseService(
                lambda: True, state_path=path)
            self.assertTrue(corrupt.killed)  # fail closed


if __name__ == "__main__":
    unittest.main()
