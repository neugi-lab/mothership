"""CSP + first-run regression tests (reaudit d738a59 P0).

app.html died because its inline script outgrew the CSP hash.
The app logic now lives in mothership-app.js under script-src
'self'; every remaining inline script in ui/*.html must match
its page CSP hash exactly. First run must connect automatically
via URL-fragment single-use connect code exchanged
for the token over loopback, never manual paste.
"""
import base64
import hashlib
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def inline_scripts(html):
    return re.findall(r"<script>(.*?)</script>", html, re.S)


def csp_hashes(html):
    m = re.search(r'Content-Security-Policy" content="([^"]+)"', html)
    if not m:
        return None
    return re.findall(r"'sha256-([^']+)'", m.group(1))


class CspTest(unittest.TestCase):
    def test_every_inline_script_matches_csp(self):
        for page in sorted(UI.glob("*.html")):
            html = page.read_text(encoding="utf-8")
            hashes = csp_hashes(html)
            for script in inline_scripts(html):
                digest = base64.b64encode(
                    hashlib.sha256(script.encode()).digest()
                ).decode()
                self.assertIsNotNone(hashes, page.name)
                self.assertIn(digest, hashes,
                              f"{page.name}: inline script blocked "
                              "by stale CSP hash")

    def test_app_logic_external_under_self(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        self.assertIn('<script src="mothership-app.js"></script>',
                      html)
        self.assertIn("script-src 'self';", html)
        self.assertTrue((UI / "mothership-app.js").is_file())
        self.assertEqual(inline_scripts(html), [])


class FirstRunTest(unittest.TestCase):
    def test_fragment_handoff_and_scrub(self):
        js = (UI / "mothership-app.js").read_text(encoding="utf-8")
        self.assertIn("fragmentHandoff", js)
        self.assertIn("/api/connect/exchange", js)
        self.assertIn("location.hash", js)
        self.assertIn("history.replaceState", js)
        self.assertIn('sessionStorage.setItem("neugi-token"', js)
        self.assertIn("connectLocal({auto:true})", js)
        editor = (UI / "editor.html").read_text(encoding="utf-8")
        self.assertIn("location.hash", editor)
        self.assertIn("history.replaceState", editor)

    def test_launcher_opens_fragment_url(self):
        desktop = (ROOT / "mothership_desktop.py").read_text(
            encoding="utf-8")
        self.assertIn(
            "mint_connect_code(ttl=CONNECT_CODE_AUTO_TTL_SECONDS",
            desktop)
        self.assertNotIn("#token=", desktop)
        self.assertIn("window_command(browser, open_url, profile)",
                      desktop)
        self.assertIn("webbrowser.open(open_url)", desktop)
        server = (ROOT / "mothership_app" / "app_server.py"
                  ).read_text(encoding="utf-8")
        self.assertIn("/app.html", server)
        self.assertIn(
            "#connect={app.mint_connect_code(ttl=connect_ttl, purpose='app')}",
            server)
        self.assertNotIn("#token=", server)

    def test_manual_paste_is_fallback_only(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        self.assertIn("Manual token fallback", html)
        self.assertNotIn("paste the local token", html.lower())
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("connects automatically", readme)
        self.assertNotIn("Paste the one-time local", readme)

    def test_ui_consistency_shortcut_and_sw(self):
        manifest = json.loads(
            (UI / "manifest.webmanifest").read_text(
                encoding="utf-8"))
        shortcuts = {s["name"]: s["url"]
                     for s in manifest["shortcuts"]}
        self.assertEqual(shortcuts["Workspace IDE"],
                         "./editor.html")
        sw = (UI / "sw.js").read_text(encoding="utf-8")
        for asset in ("./editor.html", "./mothership-app.js",
                      "./theme.css", "./theme.js"):
            self.assertIn(asset, sw)


if __name__ == "__main__":
    unittest.main()
