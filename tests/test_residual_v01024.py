import pathlib
import sys
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class TerminalCancelTests(unittest.TestCase):
    def test_cancel_event_kills_grandchild(self):
        from mothership_process import run_capped
        with tempfile.TemporaryDirectory() as td:
            marker = pathlib.Path(td) / "marker.txt"
            code = (
                "import subprocess,sys,time;"
                "subprocess.Popen([sys.executable,'-c',"
                f"\"import time;time.sleep(1.2);"
                f"open({str(marker)!r},'w').write('x')\"]);"
                "time.sleep(30)")
            event = threading.Event()
            threading.Timer(0.3, event.set).start()
            started = time.monotonic()
            out = run_capped([sys.executable, "-c", code],
                             timeout=20, cancel_event=event)
            self.assertTrue(out["cancelled"])
            self.assertFalse(out["timed_out"])
            self.assertLess(time.monotonic() - started, 8)
            time.sleep(1.4)
            self.assertFalse(marker.exists())

    def test_cancel_before_spawn(self):
        from mothership_process import run_capped
        event = threading.Event()
        event.set()
        out = run_capped([sys.executable, "-c", "print(1)"],
                         cancel_event=event)
        self.assertTrue(out["cancelled"])
        self.assertEqual(out["output"], "")


class FleetCancelTests(unittest.TestCase):
    def _fleet(self, td, run_turn):
        from mothership_app.wingman import Fleet
        return Fleet(pathlib.Path(td), run_turn)

    def test_cancel_running_drone_discards(self):
        started = threading.Event()
        release = threading.Event()

        def run_turn(prompt, pin, scope):
            started.set()
            release.wait(5)
            return {"answer": "late", "mode": "mock"}

        with tempfile.TemporaryDirectory() as td:
            fleet = self._fleet(td, run_turn)
            task = fleet.dispatch("work")["task"]
            self.assertTrue(started.wait(5))
            fleet.cancel_task(task["id"])
            release.set()
            for _ in range(50):
                state = fleet.state()
                row = [t for t in state["tasks"]
                       if t["id"] == task["id"]][0]
                if row["status"] == "cancelled":
                    break
                time.sleep(0.1)
            self.assertEqual(row["status"], "cancelled")
            self.assertIsNone(row["result"])

    def test_global_stop_resume_race_discards(self):
        started = threading.Event()
        release = threading.Event()

        def run_turn(prompt, pin, scope):
            started.set()
            release.wait(5)
            return {"answer": "late", "mode": "mock"}

        with tempfile.TemporaryDirectory() as td:
            fleet = self._fleet(td, run_turn)
            task = fleet.dispatch("work")["task"]
            self.assertTrue(started.wait(5))
            fleet.global_stop()
            fleet.resume()
            release.set()
            for _ in range(50):
                row = [t for t in fleet.state()["tasks"]
                       if t["id"] == task["id"]][0]
                if row["status"] in ("cancelled", "done"):
                    break
                time.sleep(0.1)
            self.assertEqual(row["status"], "cancelled")


class SurfacePinTests(unittest.TestCase):
    def read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_tui_activity_modules_expiry(self):
        core = self.read("mothership_core_session.py")
        cli = self.read("neugi_cli.py")
        self.assertIn('"/activity"', core)
        self.assertIn('"/modules"', core)
        self.assertIn("expires in", core)
        self.assertIn('cmd == "/activity"', cli)
        self.assertIn('cmd == "/modules"', cli)

    def test_editor_ask_agent_all_modes_terminal_cancel(self):
        editor = self.read("ui/editor.html")
        self.assertIn(
            '<section data-modes="developer vibe agentic">'
            '<h2 class="head">Describe a change', editor)
        self.assertIn("/api/ws/terminal/cancel", editor)
        self.assertIn("run_id:runId", editor)

    def test_browser_dock_and_module_float(self):
        theme = self.read("ui/theme.js")
        css = self.read("ui/app-shell.css")
        app = self.read("ui/mothership-app.js")
        self.assertIn("ms-browser-dock-v1", theme)
        self.assertIn("drawer-dock-status", theme)
        self.assertIn("Math.min(460", theme)
        self.assertIn(".browser-drawer.minimized", css)
        self.assertIn("data-module-open", app)
        self.assertNotIn(
            'target="_blank" rel="noopener">${esc(uiText("moduleOpenPanel"))}',
            app)


if __name__ == "__main__":
    unittest.main()


class FirstRunSettingsDockDiscoverabilityTests(unittest.TestCase):
    def _read(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_footer_anchored_and_welcome_centred(self):
        css = self._read("ui/app-shell.css")
        self.assertIn("body.app-shell{display:flex;flex-direction:column;",
                      css)
        self.assertIn("min-height:100dvh", css)
        self.assertIn("#view-welcome.active{display:flex;", css)
        self.assertIn("justify-content:center;", css)

    def test_settings_surface_human_language(self):
        html = self._read("ui/app.html")
        for banned in (">Connectors<", ">MCP<", "Brain &amp; models",
                       "(MCP servers)", "Demo connectors"):
            self.assertNotIn(banned, html)
        for label in ("Connected apps", "Extra tools", "Chat apps"):
            self.assertIn(label, html)
        js = self._read("ui/mothership-app.js")
        self.assertIn('settingsGroupBrain:"AI assistant"', js)
        self.assertIn('label:"Assistant (which AI answers you)"', js)
        # Technical terms stay findable via search keywords.
        self.assertIn('data-keywords="mcp mcp servers', html)
        self.assertIn("card.dataset.keywords", js)

    def test_dock_status_short_not_truncated_sentence(self):
        theme = self._read("ui/theme.js")
        self.assertIn('text = /preview/i.test(full) ? "Preview"', theme)
        self.assertIn('el.setAttribute("aria-label", full)', theme)

    def test_edge_rail_always_discoverable(self):
        html = self._read("ui/app.html")
        for tab in ("activity", "approval", "checkpoint", "browser"):
            self.assertIn(f'data-edge-tab="{tab}"', html)
        self.assertIn('id="edge-approval-badge"', html)
        js = self._read("ui/mothership-app.js")
        self.assertIn('$("#edge-approval-badge")', js)
        self.assertIn('$$("[data-edge-tab]")', js)
        css = self._read("ui/app-shell.css")
        self.assertIn(".right-edge-tabs{position:fixed;", css)
        self.assertIn("body.right-open .right-edge-tabs{display:none}",
                      css)
