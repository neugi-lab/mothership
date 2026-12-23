"""Right drawer + header-logo canon (Rangga, 23 Dec 2026).

One right drawer, four tabs, 360-520px resizable and
remembered, never gepeng. Wide viewports push header/main
only; the NeuGI MotherShip footer stays a stable full-width
bar. Narrow viewports overlay. Approval arrival is badge
only. Animated logo default lives in the header only, with
poster/reduced-motion static fallback that never removes it.
Behaviour is proven in Chromium visual QA; these pins keep
the wiring from silently regressing before Rangga's audit
is merged. Not finalised, not pushed.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class RightDrawerCanonTest(unittest.TestCase):
    def test_one_width_token_clamped_360_520(self):
        css = read("app-shell.css") + read("styles.css")
        self.assertIn("--drawer-w:440px", css)
        self.assertNotIn("--drawer-w:560px", css)
        self.assertIn(
            "width:min(var(--drawer-w),96vw)", css)
        theme = read("theme.js")
        self.assertIn("Math.max(360, Math.min(520, w))", theme)
        self.assertIn("browserWorkspace ? 720 : 440", theme)
        self.assertIn('"ms-drawer-w"', theme)
        app = read("mothership-app.js")
        self.assertIn("Math.min(520,Math.max(360,", app)
        self.assertNotIn("Math.min(640,Math.max(300,", app)

    def test_wide_pushes_main_not_footer_narrow_overlays(self):
        css = read("app-shell.css")
        self.assertIn("@media(min-width:1280px)", css)
        self.assertIn(
            "body.app-shell.drawer-open main", css)
        self.assertIn(
            "body.app-shell.right-open main", css)
        self.assertIn(
            "body.app-shell .app-footer{margin-right:0;"
            "width:auto}", css)
        # Body itself is never padded: that moved the footer.
        styles = read("styles.css")
        self.assertNotIn(
            "body.app-shell.drawer-open{padding-right:", styles)
        # Chat keeps a safe minimum; rail yields to drawer.
        self.assertIn(
            "grid-template-columns:minmax(560px,2fr) "
            "minmax(360px,1fr)", css)
        self.assertIn(
            "body.app-shell.drawer-open .chat-rail", css)
        # Browser tab gets the full drawer height.
        self.assertIn(".browser-drawer{height:100dvh}", css)
        self.assertIn(
            ".browser-drawer .drawer-body{flex:1 1 auto;"
            "min-height:0}", css)

    def test_four_tabs_icon_tooltip_badge_only_approval(self):
        html = read("app.html")
        for tab in ("activity", "approval", "checkpoint",
                    "browser"):
            self.assertIn('data-rail-tab="%s"' % tab, html)
            self.assertIn('data-right-tab="%s"' % tab, html)
        self.assertIn('id="rail-approval-badge"', html)
        app = read("mothership-app.js")
        # Badge render never opens a panel or switches tabs.
        badge = app[app.index("const badge="):
                    app.index("const badge=") + 600]
        self.assertNotIn("setRightPanel(true", badge)
        self.assertNotIn("uxSelectRailTab", badge)

    def test_animated_logo_header_only_with_fallback(self):
        for path in sorted(UI.glob("*.html")):
            html = path.read_text(encoding="utf-8")
            for match in re.finditer(
                    r"<video class=\"header-logo", html):
                before = html[max(0, match.start() - 400):
                              match.start()]
                self.assertTrue(
                    "<header" in before or 'class="brand"' in before
                    or 'class="top"' in before,
                    "%s: animated logo outside header" % path.name)
            # Footer/panel never carry a logo video or image.
            footer = re.search(
                r"<footer.*?</footer>", html, re.S)
            if footer:
                self.assertNotIn("header-logo", footer.group(0),
                                 path.name)
        css = read("app-shell.css")
        self.assertIn("prefers-reduced-motion:reduce", css)
        self.assertIn("header-logo-static", css)
        html = read("app.html")
        self.assertIn(
            'poster="assets/mothership-header-64.png"', html)

    def test_version_label_one_owner_no_stale_fallback(self):
        # Screenshot gate 23 Dec: header showed v0.10.23 because
        # visual QA ran before the bump; the desktop fallback
        # also hardcoded the stale version. version.py owns it.
        version = (ROOT / "version.py").read_text(
            encoding="utf-8")
        self.assertIn('__version__ = "0.10.24"', version)
        desktop = (ROOT / "mothership_desktop.py").read_text(
            encoding="utf-8")
        self.assertNotIn('__version__ = "0.', desktop)
        self.assertIn('__version__ = "unknown"', desktop)
        for path in sorted(UI.glob("*.html")):
            html = path.read_text(encoding="utf-8")
            for label in re.findall(
                    r'ms-version">v([0-9.]+)<', html):
                self.assertEqual("0.10.24", label, path.name)

    def test_toast_never_covers_composer(self):
        css = read("app-shell.css")
        self.assertIn("body.app-shell .toast{top:64px;bottom:auto",
                      css)
        # Toast reserves its strip: never covers Getting
        # started or the composer (screenshot gate 23 Dec).
        self.assertIn("body.app-shell.toast-open main{padding-top:64px}",
                      css)

    def test_drawer_notes_short_warning_kept(self):
        app = read("mothership-app.js")
        for key in ("drawerNotePreview", "drawerNoteOff",
                    "drawerNoteNotRunning", "drawerNoteAgent",
                    "drawerNoteDriving", "connectedToast"):
            for value in re.findall(key + r':"([^"]*)"', app):
                self.assertLessEqual(len(value), 130,
                                     key + ": " + value)
        self.assertIn("External actions ask approval.", app)
        self.assertIn("External actions ask approval.", app)

    def test_browser_workspace_mode_wide_for_input(self):
        # Rangga 23 Dec: browser too small for input. Control
        # drawer stays 360-520/440; workspace 560-960 default 720,
        # remembered separately, expand/collapse + address
        # focus + page-open triggers, full-screen narrow.
        theme = read("theme.js")
        self.assertIn("Math.max(560, Math.min(960, w))", theme)
        self.assertIn('"ms-browser-w"', theme)
        self.assertIn('id="drawer-expand"', theme)
        self.assertIn("Expand: wide browser workspace", theme)
        self.assertIn("Collapse: back to control drawer", theme)
        self.assertIn('addressEl.addEventListener("focus"', theme)
        self.assertIn("drawer-actionbar", theme)
        css = read("app-shell.css")
        self.assertIn(".browser-drawer.workspace", css)
        self.assertIn("width:100vw", css)
        self.assertIn("object-fit:contain", css)

    def test_browser_popup_floating_in_place(self):
        # Rangga 23 Dec: popup like Muse, floating, chat
        # streaming visible, drag/resize/minimize-dock,
        # position+size remembered, no new page/route.
        theme = read("theme.js")
        for pin in ('id="drawer-minimize"', "ms-browser-float-v2",
                    "drawer-float-resize", "drawer-live",
                    "applyFloat", "minimized"):
            self.assertIn(pin, theme)
        css = read("app-shell.css")
        self.assertIn(".browser-drawer.workspace{position:fixed",
                      css)
        self.assertIn("cursor:move", css)
        self.assertIn(".browser-drawer.minimized", css)

    def test_browser_agent_first_manual_hidden(self):
        theme = read("theme.js")
        for pin in ('id="drawer-manual"', 'id="drawer-pause"',
                    "drawer-manual", "setManual"):
            self.assertIn(pin, theme)
        css = read("app-shell.css")
        self.assertIn(
            ".browser-drawer:not(.manual) .drawer-manual", css)

    def test_ux_deepening_p0_gates(self):
        app = read("mothership-app.js")
        # Approval arrival: badge only, no auto tab switch.
        self.assertNotIn('uxSelectRailTab("approval",false);\n  uxPendingSeen', app)
        self.assertIn("badge only", app)
        # Checkpoint inline host must not push main/hide rail.
        self.assertIn("floatingHost", app)
        theme = read("theme.js")
        self.assertIn('["approvalsAction", "#rail-tab-approval"]', theme)
        html = read("app.html")
        self.assertIn("Advanced: request a card manually", html)
        editor = read("editor.html")
        self.assertIn("Dismiss (overlay/Escape) is an explicit Reject", editor)
        self.assertIn("const quoted=argv.map", editor)
        # Residual deepening: settings advanced grouping with
        # experimental ON count, activity last-event (no fake
        # render timestamp), roles/forms collapsed, editor
        # tasks/git/debugger advanced, terminal manual hidden
        # + serving Stop, composer model/effort advanced,
        # duplicate palette/session buttons gone.
        for pin in ("settings-advanced", "expOn", "activity-last",
                    "uxDeepenCollapse", "composer-model"):
            self.assertIn(pin, app)
        self.assertNotIn('id="chat-search-open"', html)
        self.assertNotIn('id="chat-sessions-open"', html)
        self.assertNotIn('id="activity-checked"', html)
        for pin in ('id="term-manual"', 'id="term-stop"',
                    'id="term-status"', "panel-advanced",
                    '<details class="tasks"'):
            self.assertIn(pin, editor)
        theme2 = theme
        for pin in ("drawer-agentbar", "drawer-enable-btn",
                    "window.innerHeight - h - 56"):
            self.assertIn(pin, theme2)


if __name__ == "__main__":
    unittest.main()
