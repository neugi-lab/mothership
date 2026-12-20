"""Animated WebM logo consistency (20 Dec 2026, Rangga).

Regression: only app.html carried the animated dot-pixel
WebM; editor, workspace and every proof surface stayed
static, while sizing/blend/fallback rules were scattered
over styles.css, theme.css, app-shell.css, inline page
styles and mothership-app.js. One owner now: theme.js
(playback, loaded by every surface) + app-shell.css
(sizing/blend/fallback, loaded by every surface), and the
same video+static pair in every header.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SURFACES = ["app.html", "editor.html", "workspace.html",
            "index.html", "feed.html", "inspector.html",
            "memory.html", "meter.html", "v050.html"]
VIDEO = ('<video class="header-logo header-logo-video" '
         'autoplay loop muted playsinline preload="metadata" '
         'poster="assets/mothership-header-64.png" '
         'width="512" height="64" role="img" '
         'aria-label="MotherShip">'
         '<source src="assets/mothership-header-dot-pixel.webm" '
         'type="video/webm"></video>')


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class LogoWebmConsistencyTest(unittest.TestCase):
    def test_same_pair_every_surface(self):
        for name in SURFACES:
            html = read(name)
            self.assertEqual(html.count(VIDEO), 1, name)
            self.assertEqual(
                html.count('class="header-logo '
                           'header-logo-static"'), 1, name)
            # Adjacent siblings: CSS fallback swap depends on it.
            self.assertRegex(
                html, re.escape(VIDEO)
                + r'\s*<img class="header-logo '
                  r'header-logo-static"', name)
            # Both owners loaded on every surface.
            self.assertIn('src="theme.js"', html, name)
            self.assertIn('href="app-shell.css"', html, name)

    def test_one_css_owner_no_scattered_logo_rules(self):
        css = read("app-shell.css")
        for token in ("--logo-h:28px", "--logo-h:24px",
                      "aspect-ratio:8/1",
                      "mix-blend-mode:screen",
                      "mix-blend-mode:multiply",
                      "filter:invert(1) hue-rotate(180deg)",
                      "filter:grayscale(1) contrast(1.1)",
                      "logo-static-only",
                      "body.ms-reduced-motion",
                      "forced-colors:active",
                      "prefers-reduced-motion:reduce"):
            self.assertIn(token, css, token)
        for name in ("styles.css", "theme.css"):
            self.assertNotIn("header-logo", read(name), name)
        for name in ("editor.html", "workspace.html",
                     "inspector.html"):
            self.assertNotIn(".brand img.header-logo",
                             read(name), name)

    def test_one_js_owner_playback_and_fallback(self):
        js = read("theme.js")
        for token in ("video.header-logo-video",
                      "prefers-reduced-motion: reduce",
                      "ms-reduced-motion",
                      "logo-static-only", "logoFailed",
                      "visibilitychange",
                      "IntersectionObserver",
                      "MutationObserver",
                      'canPlayType(\'video/webm; codecs="vp9"\')',
                      'video.setAttribute("poster", src)',
                      "header-wordmark header-logo-static"):
            self.assertIn(token, js, token)
        # The app-only copy is gone, not duplicated.
        self.assertNotIn("header-logo-video",
                         read("mothership-app.js"))

    def test_offline_cache_carries_every_fallback(self):
        sw = read("sw.js")
        for asset in ("mothership-header-64.png",
                      "mothership-header-96.png",
                      "mothership-black-monogram-header-96.png",
                      "mothership-white-monogram-header-96.png",
                      "mothership-header-dot-pixel.webm",
                      "neugi-mothership-logo.webp"):
            self.assertIn(asset, sw, asset)
            path = (UI / "assets" / asset
                    if asset.startswith("mothership-")
                    else UI / asset)
            self.assertTrue(path.is_file(), asset)

    def test_webm_asset_is_real_webm(self):
        data = (UI / "assets"
                / "mothership-header-dot-pixel.webm").read_bytes()
        self.assertEqual(data[:4], b"\x1a\x45\xdf\xa3")
        self.assertGreater(len(data), 10000)


if __name__ == "__main__":
    unittest.main()
