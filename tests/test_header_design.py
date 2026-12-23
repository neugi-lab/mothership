"""Header + design-system tests (19 Dec 2026 night).

Rangga screenshot complaint: the header carried the tagline,
the long connected/demo sentence and "What is real here?" as
permanent text. Header is now logo + small status + version +
info icon; the honesty copy lives in the About popover behind
that icon, keeping its ids so connected/demo labelling and the
theme.js mirror keep working. The collapse toggle is the first
sidebar item, aligned with the nav icons. The animated logo
uses the existing dot-pixel webm with a static fallback.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def read(name):
    return (UI / name).read_text(encoding="utf-8")


def header_block(html):
    m = re.search(r"<header.*?</header>", html, re.S)
    assert m, "header block missing"
    return m.group(0)


class HeaderDesignTest(unittest.TestCase):
    def test_header_is_logo_status_version_info_only(self):
        html = read("app.html")
        head = header_block(html)
        # Visible header chrome before the popover: no tagline,
        # no long status sentence, no "What is real here?".
        visible = head.split('id="about-popover"')[0]
        self.assertNotIn("proof-carrying", visible)
        self.assertNotIn("What is real here?", visible)
        self.assertNotIn("Connected locally", visible)
        self.assertNotIn('class="subtitle"', html)
        for token in ('class="hdr-state" id="hdr-state"',
                      'id="about-open"',
                      'aria-haspopup="dialog"',
                      'aria-controls="about-popover"',
                      'data-tip="About"'):
            self.assertIn(token, visible)
        # Version is plain text (P0: update check lives in
        # About + palette, header carries <=6 icons).
        self.assertRegex(
            visible,
            r'<span[^>]*id="hdr-version"[^>]*>v0\.10\.24'
            r'</span>')
        self.assertNotIn('id="hdr-update"', visible)
        self.assertIn('id="about-update-check"', head)
        # Info icon is a custom svg with a tooltip, not text.
        btn = re.search(r'<button[^>]*id="about-open"[^>]*>(.*?)'
                        r"</button>", head, re.S)
        self.assertIsNotNone(btn)
        self.assertIn("<svg", btn.group(1))
        self.assertNotRegex(btn.group(1), r">\s*[A-Za-z]")

    def test_honesty_copy_moved_to_about_popover_ids_kept(self):
        html = read("app.html")
        head = header_block(html)
        pop = head.split('id="about-popover"', 1)[1]
        self.assertIn('role="dialog"', head)
        self.assertIn("hidden", head.split(
            'id="about-popover"', 1)[1].split(">", 1)[0])
        self.assertIn("proof-carrying mothership powered by", pop)
        self.assertIn("SubQ Savant + Snap reflex", pop)
        # Ids the JS labelling + theme.js mirror depend on.
        for token in ('id="status-line"', 'id="demo-badge"',
                      'id="demo-detail"', 'id="about-version"',
                      'id="about-close"'):
            self.assertIn(token, pop)
        self.assertIn("nothing here is stored, connected, or sent",
                      pop)
        js = read("mothership-app.js")
        self.assertIn("function setAbout(", js)
        self.assertIn('e.key==="Escape"', js)
        self.assertIn('closest("#about-open")', js)
        # Connected/demo labels still flip badge + header pill.
        # Header state wording comes from the one I18N
        # dictionary via dataset labels (21 Dec lane UI).
        self.assertIn("msConnectedLabel", js)
        self.assertIn("msPreviewLabel", js)
        self.assertIn('"#hdr-version","#about-version"', js)

    def test_collapse_toggle_first_in_sidebar(self):
        html = read("app.html")
        nav = re.search(r'<nav class="thumb" id="thumb".*?</nav>',
                        html, re.S).group(0)
        first_btn = re.search(r"<button[^>]*>", nav).group(0)
        self.assertIn('id="sidebar-toggle"', first_btn)
        self.assertLess(nav.index('id="sidebar-toggle"'),
                        nav.index('class="nav-label" '
                                  'data-nav-label="work">Work'))
        self.assertLess(nav.index('id="sidebar-toggle"'),
                        nav.index('data-view-link="chat"'))
        # Same icon+label structure as the other nav items.
        self.assertIn('<span class="ico"><svg', nav)
        self.assertIn('id="sidebar-toggle-text">Collapse<', nav)
        self.assertNotIn('id="sidebar-toggle"',
                         header_block(html))
        js = read("mothership-app.js")
        # show()/language must not stamp aria-pressed on it.
        self.assertEqual(
            js.count('nav.thumb button[data-view-link]'), 2)
        self.assertNotIn('$$("nav.thumb button")', js)
        self.assertIn('tx.textContent=collapsed?d.expand'
                      ':d.collapse', js)
        css = read("app-shell.css")
        self.assertIn("nav.thumb .sidebar-toggle", css)
        # No sidebar to collapse in the mobile bottom bar.
        self.assertRegex(
            css, r"max-width:759px\)\{[^}]*\.sidebar-toggle"
                 r"\{display:none")

    def test_animated_logo_webm_with_static_fallback(self):
        html = read("app.html")
        head = header_block(html)
        self.assertIn(
            'src="assets/mothership-header-dot-pixel.webm"', head)
        self.assertIn('type="video/webm"', head)
        self.assertIn("autoplay loop muted playsinline", head)
        self.assertIn(
            'poster="assets/mothership-header-64.png"', head)
        self.assertIn("header-logo-static", head)
        self.assertTrue(
            (UI / "assets"
             / "mothership-header-dot-pixel.webm").exists())
        js = read("theme.js")
        self.assertIn("prefers-reduced-motion: reduce", js)
        self.assertIn("logo-static-only", js)
        self.assertIn("visibilitychange", js)
        self.assertNotIn("header-logo-video",
                         read("mothership-app.js"))
        css = read("app-shell.css")
        self.assertIn("video.header-logo-video.logo-static-only",
                      css)
        self.assertRegex(
            css, r"prefers-reduced-motion:reduce\)\{[^}]*"
                 r"video\.header-logo\.header-logo-video\{"
                 r"\s*display:none")

    def test_one_design_system_tokens(self):
        css = read("app-shell.css")
        for token in ("--icon:19px", "--ctl-radius:8px",
                      "--nav-h:40px", "--touch-h:42px",
                      "--focus-ring:2px solid var(--accent)",
                      "font-size:14.4px"):  # 90% density kept
            self.assertIn(token, css)
        # Nav, header icons, icon buttons share the icon size.
        self.assertIn("nav.thumb .ico svg", css)
        self.assertIn("width:var(--icon);height:var(--icon)", css)
        # Toast + focus use the same tokens, colour from theme.
        self.assertIn("body.app-shell .toast", css)
        self.assertIn("outline:var(--focus-ring)", css)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{6}")
        # One tooltip layer (theme.js .ms-tooltip), no pseudo.
        self.assertNotIn("[data-tip]::after", css)
        self.assertIn(".ms-tooltip{position:fixed", read("theme.css"))
        theme = read("theme.css")
        self.assertIn("min-height:38px", theme)   # theme trigger
        self.assertIn("min-height:42px", theme)   # mobile picker


if __name__ == "__main__":
    unittest.main()
