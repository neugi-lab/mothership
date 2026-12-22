"""Shell consistency guards (20 Dec 2026, Rangga).

One tooltip implementation, no native title on controls, one
53px proof header senada app, tagline in About only, one nav
per context, one theme picker position, aria-disabled locked
controls that explain themselves. Scope: the shell files
(theme.js/css, app-shell.css, styles.css, proof pages,
workspace, editor). app.html/mothership-app.js are other
lanes; the drawer/channel bridge in theme.js covers their
disabled+title locking at runtime.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SHELL = ["theme.js", "theme.css", "app-shell.css", "styles.css",
         "index.html", "feed.html", "inspector.html",
         "memory.html", "meter.html", "v050.html",
         "workspace.html", "editor.html"]
PROOF = ["index.html", "feed.html", "inspector.html",
         "memory.html", "meter.html", "v050.html"]


def read(name):
    return (UI / name).read_text(encoding="utf-8")


def header_block(html):
    m = re.search(r"<header.*?</header>", html, re.S)
    assert m, "header block missing"
    return m.group(0)


class OneTooltipTest(unittest.TestCase):
    def test_only_theme_js_implements_tooltip(self):
        js = read("theme.js")
        self.assertEqual(js.count('tip.className = "ms-tooltip"'), 1)
        self.assertIn("window.MSTooltip", js)
        for name in SHELL:
            text = read(name)
            self.assertNotIn("[data-tip]::after", text, name)
            self.assertNotIn('id="tooltip"', text, name)
            self.assertNotIn("#tooltip{", text, name)
            if name != "theme.js":
                self.assertNotIn("function showTip", text, name)
                self.assertNotIn("function queueTip", text, name)
                self.assertNotIn('className = "ms-tooltip"',
                                 text, name)

    def test_tooltip_honesty_and_aria(self):
        js = read("theme.js")
        # Tooltips-off setting really disables the one layer.
        self.assertIn("ms-no-tooltips", js)
        self.assertIn("function enabled()", js)
        # aria-describedby preserved, not clobbered.
        self.assertIn("prevDescribedBy", js)
        self.assertIn("restoreDescribedBy", js)
        # No flicker moving between children; no touch flash.
        self.assertIn("relatedTarget", js)
        self.assertIn("el.contains(e.relatedTarget)", js)
        self.assertIn('e.pointerType === "touch"', js)

    def test_no_native_title_on_controls(self):
        for name in SHELL:
            if not name.endswith((".html", ".js")):
                continue
            hits = re.findall(
                r'<(?:button|a|input|select|summary)[^>]*\stitle=',
                read(name))
            self.assertEqual(hits, [], f"{name}: {hits}")
        self.assertNotIn(".title =", read("theme.js"))
        self.assertNotIn("btn.title", read("theme.js"))

    def test_tips_short(self):
        for name in SHELL:
            for quote, tip in re.findall(
                    r'data-tip=(["\'])(.*?)\1', read(name), re.S):
                self.assertLessEqual(
                    len(tip), 90, f"{name}: {tip[:60]}")


class LockedControlsTest(unittest.TestCase):
    def test_aria_disabled_never_executes(self):
        js = read("theme.js")
        self.assertIn("window.MSSetDisabled", js)
        self.assertIn("window.MSSetLabel", js)
        self.assertIn('[aria-disabled="true"]', js)
        self.assertIn("stopPropagation", js)
        # Drawer + channel bridge for disabled+title locking.
        self.assertIn(".browser-drawer button", js)
        self.assertIn("[data-channel]", js)
        self.assertIn("syncLocked", js)
        self.assertIn("/to unlock/.test(cur)", js)

    def test_drawer_and_dap_and_accept_locked_visibly(self):
        js = read("theme.js")
        for bid in ("drawer-takeover", "drawer-go", "drawer-shot",
                    "drawer-click", "drawer-type"):
            m = re.search(rf'id="{bid}"[^>]*>', js)
            self.assertIsNotNone(m, bid)
            self.assertIn('aria-disabled="true"', m.group(0), bid)
            self.assertIn("data-tip=", m.group(0), bid)
            self.assertNotIn(" disabled", m.group(0), bid)
        ed = read("editor.html")
        self.assertIn('data-dap="continue" aria-disabled="true"',
                      ed)
        self.assertIn("MSSetDisabled(b,off", ed)
        ws = read("workspace.html")
        # Human word is "proof", not "evidence" (22 Dec 2026).
        self.assertIn("Open its proof first to unlock Accept",
                      ws)
        self.assertIn("MSSetDisabled(b,false)", ws)


class ProofHeaderTest(unittest.TestCase):
    def test_one_header_shape(self):
        for name in PROOF:
            head = header_block(read(name))
            self.assertIn('class="ms-proof-header"', head, name)
            self.assertIn("header-logo", head, name)
            self.assertIn('class="ms-page-name"', head, name)
            self.assertIn('class="ms-status"', head, name)
            self.assertIn('class="ms-version">v0.10.23<', head,
                          name)
            self.assertIn('class="ms-header-actions"', head, name)
            # Tagline never beside the logo again.
            self.assertNotIn("proof-carrying", head, name)
            self.assertNotIn('class="subtitle"', head, name)
            # Exactly one surfaces nav in the header.
            self.assertEqual(
                head.count('aria-label="MotherShip surfaces"'),
                1, name)
        css = read("theme.css")
        self.assertIn("--header-h:53px", css)
        self.assertIn("min-height:var(--header-h)", css)

    def test_about_and_picker_one_place(self):
        js = read("theme.js")
        # About injected once by theme.js into proof actions.
        self.assertIn("ms-about-open", js)
        self.assertIn("proof-carrying", js)
        self.assertIn('".ms-header-actions", "header.top", '
                      '"header"', js)
        self.assertNotIn('".brand", "header.top"', js)
        # app keeps Settings picker; workspace gets header one.
        self.assertIn('pageName !== "app.html"', js)
        self.assertNotIn('!document.querySelector("#theme-dd")',
                         js)

    def test_one_nav_per_context_and_embedded(self):
        css = read("theme.css")
        self.assertIn("body.ms-has-rail .site-nav", css)
        self.assertIn("body.ms-has-rail .surfaces", css)
        self.assertIn("body.ms-embedded .ms-proof-header .brand",
                      css)
        self.assertIn("body.ms-embedded header.top .brand", css)
        js = read("theme.js")
        self.assertIn('classList.add("ms-embedded")', js)
        # Editor duplicate nav label removed.
        ed = read("editor.html")
        self.assertNotIn(">Surfaces</summary>", ed)
        self.assertIn(">Sections</summary>", ed)
        ws = read("workspace.html")
        # "Run labels" became the human "About this example"
        # disclosure (saved example, not live).
        self.assertIn(">About this example<svg", ws)
        self.assertNotIn(">Run labels<", ws)
        self.assertNotIn("pill tagline", ws)


class TokenAndIconTest(unittest.TestCase):
    def test_one_token_font_scrollbar_owner(self):
        theme = read("theme.css")
        self.assertEqual(theme.count("@font-face"), 2)
        self.assertIn("--ctl-radius:8px", theme)
        self.assertIn("--ctl-h:38px", theme)
        for name in ("styles.css", "inspector.html"):
            text = read(name)
            self.assertNotIn("@font-face", text, name)
            self.assertNotIn("scrollbar-color", text, name)
        self.assertNotIn('html[data-theme="hull"]',
                         read("inspector.html"))
        self.assertNotIn("body{font-size:15px}",
                         read("inspector.html"))
        self.assertNotIn("body{font-size:16px}",
                         read("inspector.html"))

    def test_icons_one_path_one_meaning(self):
        js = read("theme.js")
        # Feed rail: edition page + proof check, not menu lines.
        self.assertNotIn("M4 6h16M4 12h16M4 18h10", js)
        self.assertIn("m7.5 16 2 2 3.5-3.5", js)
        # Fleet formation, never the saucer/orbit.
        self.assertIn("M12 3l4 8-4-2.4L8 11z", js)
        for name in ("workspace.html", "editor.html"):
            text = read(name)
            self.assertNotIn("M20.5 9.5A9", text, name)
            self.assertIn("M12 3l4 8-4-2.4L8 11z", text, name)
        # Refresh: one path in editor and theme drawer.
        self.assertIn("M20 12a8 8 0 1 1-2.3-5.6M20 4v5h-5", js)
        self.assertNotIn("M20 3v4h-4", read("editor.html"))
        # Close: one X path, no text multiplication sign button.
        self.assertNotIn("data-tip='Close tab'>×",
                         read("editor.html"))
        self.assertIn("M6 6l12 12M18 6L6 18",
                      read("editor.html"))

    def test_dynamic_labels_together(self):
        js = read("theme.js")
        self.assertGreaterEqual(js.count("MSSetLabel("), 4)
        for name in ("workspace.html", "editor.html"):
            self.assertIn("MSSetLabel", read(name), name)

    def test_workspace_intro_popup_removed(self):
        # Rangga 20 Dec 2026: the "A local workspace, honestly
        # labelled" intro card blocked the finished app. Gone for
        # good: no markup, no CSS, no dismiss state, no JS owner.
        text = read("editor.html")
        self.assertNotIn("A local workspace, honestly labelled", text)
        self.assertNotIn('id="empty"', text)
        self.assertNotIn("empty-close", text)
        self.assertNotIn("ms-workspace-empty-dismissed", text)
        self.assertNotIn("renderEmpty", text)
        self.assertNotIn(".empty .card", text)
        # The editor itself still guides: placeholder stays,
        # in human words (Files on the left, not "explorer").
        self.assertIn("Pick a file on the left to start "
                      "editing.", text)


if __name__ == "__main__":
    unittest.main()
