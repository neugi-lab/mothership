"""Floating sidepanel + theme readability (20 Dec 2026).

Rangga: sidepanel is the bridge between Work and Proof, a
minimal retractable floating panel; Proof must open inside
the shell like Work, not jump pages. Daylight was unreadable
(dark cards under dark text) and the logo vanished on
Daylight/Monogram.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def _read(name):
    return (UI / name).read_text(encoding="utf-8")


class SidepanelThemeTest(unittest.TestCase):
    def test_proof_opens_inside_shell(self):
        html = _read("app.html")
        js = _read("mothership-app.js")
        self.assertIn('id="view-proof"', html)
        self.assertIn('id="proof-frame"', html)
        # Every proof surface link carries data-proof and keeps
        # its href as the no-JS fallback.
        for target in ("index.html", "feed.html", "editor.html",
                       "workspace.html", "inspector.html",
                       "memory.html", "meter.html", "v050.html"):
            self.assertIn(f'href="{target}" data-proof="{target}"',
                          html, target)
        self.assertIn('a[data-proof]', js)
        self.assertIn('show("proof")', js)

    def test_floating_sidepanel_and_rail(self):
        shell = _read("app-shell.css")
        self.assertIn("Floating sidepanel", shell)
        self.assertIn("border-radius:14px", shell)
        theme_js = _read("theme.js")
        theme_css = _read("theme.css")
        self.assertIn("ms-rail", theme_js)
        self.assertIn(".ms-rail{position:fixed", theme_css)
        # Rail never duplicates the app sidebar, the editor IDE
        # rail, or the shell panel inside the proof frame.
        self.assertIn('window.top !== window.self', theme_js)
        self.assertIn('nav.thumb', theme_js)
        self.assertIn('"editor.html"', theme_js)

    def test_no_dark_literal_token_override(self):
        styles = _read("styles.css")
        # The Daylight killer: body.app-shell redefining panel
        # tokens with dark literals under dark Daylight text.
        self.assertNotIn("--panel:#1a1815", styles)
        self.assertNotIn("--ink:#121110;--panel:", styles)
        self.assertNotIn("background:#0d0c0a", styles)
        for page in ("editor.html", "workspace.html"):
            self.assertNotIn("background:#171512", _read(page), page)

    def test_every_theme_defines_readable_tokens(self):
        theme = _read("theme.css")
        for name in ("hull", "graphite", "daylight", "beacon",
                     "monogram"):
            block = re.search(
                r'html\[data-theme="%s"\]\{([^}]*)\}' % name,
                theme)
            self.assertIsNotNone(block, name)
            for token in ("--bg:", "--panel:", "--text:",
                          "--muted:", "--ink:", "--highlight:",
                          "--highlight-ink:"):
                self.assertIn(token, block.group(1),
                              f"{name} {token}")

    def test_animated_webm_logo_every_theme(self):
        # Rangga 20 Dec 2026: animated WebM on all logos, a
        # filter per theme instead of hiding it on
        # Daylight/Monogram. WebM bg is baked black, no alpha.
        styles = _read("styles.css")
        self.assertNotIn(
            'html[data-theme="daylight"] body.app-shell header '
            'video.header-logo,\n'
            'html[data-theme="monogram"] body.app-shell header '
            'video.header-logo{\n  display:none!important;',
            styles)
        self.assertIn("mix-blend-mode:screen", styles)
        self.assertIn(
            'html[data-theme="daylight"] body.app-shell header '
            'video.header-logo{\n'
            '  filter:invert(1) hue-rotate(180deg);\n'
            '  mix-blend-mode:multiply;',
            styles)
        self.assertIn(
            'html[data-theme="monogram"] body.app-shell header '
            'video.header-logo{\n'
            '  filter:grayscale(1) contrast(1.1);',
            styles)
        html = _read("app.html")
        self.assertIn(
            "assets/mothership-header-dot-pixel.webm", html)

    def test_demo_surface_copy_not_visible_in_chatbox(self):
        # Rangga 20 Dec 2026: the demo-surface sentence does
        # not belong in the chatbox; status is the small pill
        # plus About popover detail, copy stays sr-only.
        html = _read("app.html")
        self.assertIn('class="hint sr-only" id="chat-hint"', html)
        self.assertIn('id="chat-mode-badge"', html)
        self.assertIn('id="about-popover"', html)

    def test_logo_survives_daylight_and_monogram(self):
        theme_js = _read("theme.js")
        self.assertIn(
            "mothership-black-monogram-header-96.png", theme_js)
        self.assertIn(
            "mothership-white-monogram-header-96.png", theme_js)
        for asset in ("mothership-black-monogram-header-96.png",
                      "mothership-white-monogram-header-96.png",
                      "mothership-header-dot-pixel.webm"):
            self.assertTrue((UI / "assets" / asset).is_file(),
                            asset)


if __name__ == "__main__":
    unittest.main()
