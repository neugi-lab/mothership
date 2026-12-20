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
         'autoplay loop muted playsinline preload="auto" '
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
                      'video.setAttribute("poster", poster)',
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

    def test_audit_fix_all_logo(self):
        """20 Dec 2026 logo audit fix-all regression pins."""
        js = read("theme.js")
        # Pre-init error race: state checked before first sync.
        self.assertIn("video.networkState === 3", js)
        self.assertIn("video.error", js)
        # AbortError is our own pause, not an autoplay block.
        self.assertIn('err.name === "AbortError"', js)
        # Daylight poster must survive invert+multiply.
        self.assertIn(
            'theme === "daylight" || theme === "monogram"', js)
        self.assertIn(
            "mothership-white-monogram-header-96.png", js)
        # Tri-state logo motion, default auto.
        self.assertIn("ms-logo-motion", js)
        self.assertIn("data-logo-motion", js)
        self.assertIn("setLogoMotion", js)
        # SW registration: one owner in theme.js, editor too.
        self.assertIn('navigator.serviceWorker.register("sw.js"',
                      js)
        for name in SURFACES + ["mothership-app.js"]:
            self.assertNotIn("serviceWorker.register",
                             read(name), name)
        css = read("app-shell.css")
        # Blend backdrop for transformed .brand (editor/ws).
        self.assertIn("body header.top .brand{background:", css)
        self.assertIn('html[data-logo-motion="on"]', css)
        self.assertIn('html[data-logo-motion="off"]', css)
        self.assertIn("forced-colors:active", css)
        self.assertIn(
            "mothership-black-monogram-header-96.png", css)
        # Honest sizes matching the 192/224 render box.
        for name in SURFACES:
            self.assertIn(
                'sizes="(max-width:759px) 192px, 224px"',
                read(name), name)
        # Settings control exists in the app surface.
        self.assertIn('id="logo-motion-picker"', read("app.html"))
        # SW never caches a partial response.
        self.assertIn("response.status !== 200", read("sw.js"))
        # Deterministic static MIME on every OS (Windows
        # registry must not decide the logo video type).
        server = (ROOT / "mothership_app"
                  / "app_server.py").read_text(encoding="utf-8")
        self.assertIn('".webm": "video/webm"', server)
        self.assertIn("_static_mime(target.name)", server)
        self.assertNotIn("mimetypes.guess_type(target.name)",
                         server)

    def test_forced_colors_beats_explicit_motion_on(self):
        """Lane B probe (20 Dec 2026): forced-colors light +
        logo-motion "on" hid the monogram static and showed
        the screen-blended WebM on forced white, so the
        mandatory logo vanished. The forced-colors override
        must sit AFTER the tri-state rules at equal-or-
        higher specificity, and playback must pause too."""
        css = read("app-shell.css")
        on_block = css.index('html[data-logo-motion="on"]')
        forced_block = css.rindex("@media(forced-colors:active)")
        self.assertGreater(forced_block, on_block)
        tail = css[forced_block:]
        self.assertIn(
            "html[data-logo-motion] body header\n"
            "    video.header-logo.header-logo-video{\n"
            "    display:none!important}", tail)
        self.assertIn(
            "img.header-logo.header-logo-static", tail)
        js = read("theme.js")
        self.assertIn(
            'window.matchMedia("(forced-colors: active)")', js)
        self.assertIn("if (forced.matches) return false;", js)
        self.assertIn(
            'forced.addEventListener("change", sync)', js)

    def test_webm_asset_is_real_webm(self):
        data = (UI / "assets"
                / "mothership-header-dot-pixel.webm").read_bytes()
        self.assertEqual(data[:4], b"\x1a\x45\xdf\xa3")
        self.assertGreater(len(data), 10000)


if __name__ == "__main__":
    unittest.main()
