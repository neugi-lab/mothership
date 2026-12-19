"""Browser control Windows reaudit fixes (20 Dec 2026).

Chrome installed but not on PATH must be discovered by
install path; launch must not depend on DevToolsActivePort;
stale tab token must drop the Connected claim.
"""
import pathlib
import unittest

from mothership_app.browser_control import (
    _windows_browser_candidates, discover_browser_binary)

ROOT = pathlib.Path(__file__).resolve().parent.parent


class DiscoveryWindows(unittest.TestCase):
    def test_program_files_chrome_found_off_path(self):
        env = {"PROGRAMFILES": r"C:\Program Files",
               "PROGRAMFILES(X86)": r"C:\Program Files (x86)",
               "LOCALAPPDATA": r"D:\AppData\Local"}
        found = discover_browser_binary(
            environ=env, system="Windows",
            which=lambda name: None,
            exists=lambda p: p == (
                r"C:\Program Files\Google\Chrome"
                r"\Application\chrome.exe"))
        self.assertEqual(
            found,
            r"C:\Program Files\Google\Chrome"
            r"\Application\chrome.exe")

    def test_localappdata_chrome_found(self):
        env = {"LOCALAPPDATA": r"D:\AppData\Local"}
        found = discover_browser_binary(
            environ=env, system="Windows",
            which=lambda name: None,
            exists=lambda p: "AppData" in p
            and p.endswith("chrome.exe"))
        self.assertTrue(found.endswith("chrome.exe"))

    def test_candidates_cover_edge_and_brave(self):
        cands = _windows_browser_candidates(
            {"PROGRAMFILES": r"C:\Program Files"})
        self.assertTrue(any(c.endswith("msedge.exe")
                            for c in cands))
        self.assertTrue(any(c.endswith("brave.exe")
                            for c in cands))

    def test_env_override_still_wins_and_validates(self):
        env = {"NEUGI_BROWSER_BIN": r"D:\tools\chrome.exe",
               "PROGRAMFILES": r"C:\Program Files"}
        self.assertIsNone(discover_browser_binary(
            environ=env, system="Windows",
            which=lambda name: None,
            exists=lambda p: "Program Files" in p))


class LaunchContract(unittest.TestCase):
    def test_no_devtools_active_port_dependency(self):
        src = (ROOT / "mothership_app"
               / "browser_control.py").read_text(encoding="utf-8")
        self.assertNotIn('"--remote-debugging-port=0"', src)
        self.assertIn("/json/version", src)
        self.assertIn("browser-launch.log", src)


class TokenStaleUi(unittest.TestCase):
    def test_hashchange_and_401_reset_wired(self):
        js = (ROOT / "ui" / "mothership-app.js").read_text(encoding="utf-8")
        self.assertIn('addEventListener("hashchange"', js)
        self.assertIn("markTokenStale", js)
        self.assertIn("localToken===candidate", js)


if __name__ == "__main__":
    unittest.main()
