"""Proof live refresh: Memory + Inspector fetch this
machine's real data when connected (auditor residual
21 Dec 2026), seed/recorded stays labelled otherwise."""
import pathlib
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


class ProofLiveStateTest(unittest.TestCase):
    def test_live_state_from_existing_owners(self):
        from mothership_app.app_server import MotherShipApp
        with tempfile.TemporaryDirectory() as tmp:
            app = MotherShipApp(pathlib.Path(tmp) / "home")
            app.remember_memory(
                {"text": "Proof live refresh marker fact"})
            state = app.proof_live_state()
            self.assertTrue(state["live"])
            memories = state["memory"]["memories"]
            self.assertEqual(len(memories), 1)
            self.assertEqual(
                memories[0]["claim"],
                "Proof live refresh marker fact")
            self.assertEqual(memories[0]["status"], "active")
            self.assertEqual(
                state["memory"]["audit"]["counts"]["active"], 1)
            self.assertIn("items", state["inspector"])
            self.assertIn("recorded", state["label"])
            app.close()

    def test_route_and_shared_js_wiring(self):
        server = (ROOT / "mothership_app" / "app_server.py"
                  ).read_text(encoding="utf-8")
        self.assertIn('path == "/api/proof"', server)
        js = (UI / "proof-live.js").read_text(encoding="utf-8")
        self.assertIn('fetch("/api/proof"', js)
        self.assertIn("neugi-proof-live", js)
        self.assertIn("data-proof-refresh", js)
        for page in ("memory.html", "inspector.html"):
            html = (UI / page).read_text(encoding="utf-8")
            self.assertIn("connect-src 'self'", html, page)
            self.assertIn(
                '<script src="proof-live.js"></script>',
                html, page)
            self.assertIn("data-proof-refresh", html, page)
            self.assertIn(
                "Refresh from this machine", html, page)
        memory = (UI / "memory.html").read_text(
            encoding="utf-8")
        self.assertIn("neugi-proof-live", memory)
        self.assertIn("Live memories from this", memory)
        # Recorded surfaces stay recorded, not fake-live.
        for page in ("index.html", "meter.html",
                     "v050.html", "workspace.html"):
            html = (UI / page).read_text(encoding="utf-8")
            self.assertIn("connect-src 'none'", html, page)


if __name__ == "__main__":
    unittest.main()
