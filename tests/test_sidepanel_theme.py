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
        # Reaudit 21 Dec 2026 (UI request): Proof opens as a
        # floating side panel, never replacing the view under it.
        self.assertNotIn('show("proof")', js)
        self.assertIn('proofView.classList.add("open")', js)
        self.assertIn('id="proof-close"', html)

    def test_proof_loading_indicator(self):
        # Reaudit 21 Dec 2026: proof surfaces take 1-2.5s in
        # the frame; the stale surface under the new title
        # read as the wrong page. One owner shows the
        # overlay on a real src change and clears it on
        # that surface's load event.
        html = _read("app.html")
        js = _read("mothership-app.js")
        shell = _read("app-shell.css")
        self.assertIn('id="proof-loading"', html)
        self.assertIn('role="status"', html)
        self.assertIn('id="proof-loading-text"', html)
        self.assertIn("function setProofLoading", js)
        self.assertIn("function clearProofLoading", js)
        self.assertIn('setAttribute("aria-busy","true")', js)
        self.assertIn('addEventListener("load"', js)
        # Rapid second click is not cleared by the first
        # surface's load: pathname must match the target.
        self.assertIn('path.endsWith("/"+proofExpected)', js)
        # Slow load is said honestly, overlay never traps.
        self.assertIn("loadingSlow", js)
        self.assertIn("Memuat {name}", js)
        self.assertIn("Loading {name}", js)
        self.assertIn(".proof-loading[hidden]{display:none}",
                      shell)
        # Motion only when the user allows it.
        self.assertIn("proof-loading-slide", shell)
        slide = shell.index("proof-loading-slide")
        guard = shell.rindex("prefers-reduced-motion:no-preference",
                             0, slide)
        self.assertGreater(slide, guard)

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
        # Consistency fix: app-shell.css is the only logo CSS
        # owner and every surface carries the same pair.
        css = _read("app-shell.css")
        self.assertIn("mix-blend-mode:screen", css)
        self.assertIn("filter:invert(1) hue-rotate(180deg)", css)
        self.assertIn("mix-blend-mode:multiply", css)
        self.assertIn("filter:grayscale(1) contrast(1.1)", css)
        self.assertNotIn("header-logo", _read("styles.css"))
        for name in ("app.html", "editor.html", "workspace.html",
                     "index.html", "feed.html", "inspector.html",
                     "memory.html", "meter.html", "v050.html"):
            self.assertIn(
                "assets/mothership-header-dot-pixel.webm",
                _read(name), name)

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
