"""Predator2 A-Z regressions (20 Dec 2026 deep play + audit).

Generic decision cards must not mint internal scopes whose
effect needs a payload they do not carry; the editor creates
nested folders inside the confined workspace; shipped docs
name one current version.
"""
import pathlib
import re
import tempfile
import unittest

from mothership_app.app_server import MotherShipApp
from mothership_gateway.settings import SettingsError
import version as version_mod

ROOT = pathlib.Path(__file__).resolve().parent.parent


class Predator2AzTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.ws = base / "ws"
        self.ws.mkdir()
        self.app = MotherShipApp(base / "home",
                                 workspace_root=self.ws)

    def tearDown(self):
        # Windows cannot delete the sqlite file while the
        # FTS connection is open (WinError 32 in CI).
        self.app.close()
        self.tmp.cleanup()

    def test_generic_card_cannot_mint_internal_scopes(self):
        for scope in ("workspace:file-write",
                      "browser:external"):
            with self.assertRaises(SettingsError):
                self.app.create_decision("x", "y", scope)

    def test_frigate_generic_card_still_mints(self):
        card = self.app.create_decision(
            "Run agent", "summarise this",
            "frigate:agent-run")
        self.assertEqual(card["status"], "pending")

    def test_editor_creates_nested_file(self):
        result = self.app.ws_write("notes/deep/lane.txt",
                                   "halo\n")
        self.assertTrue(result["created"])
        self.assertEqual(
            (self.ws / "notes" / "deep" / "lane.txt")
            .read_text(encoding="utf-8"), "halo\n")

    def test_docs_name_current_version(self):
        current = version_mod.__version__
        stale = []
        for rel in ("README.md", "docs/INSTALL.md",
                    "get.sh", "get.ps1", "install.sh"):
            text = (ROOT / rel).read_text(
                encoding="utf-8", errors="replace")
            for found in re.findall(
                    r"mothership-v(\d+\.\d+\.\d+(?:-[a-z]+)?)", text):
                if found != current:
                    stale.append((rel, found))
            for found in re.findall(
                    r"pinned v(\d+\.\d+\.\d+(?:-[a-z]+)?)", text):
                if found != current:
                    stale.append((rel, found))
        self.assertEqual(stale, [])


if __name__ == "__main__":
    unittest.main()
