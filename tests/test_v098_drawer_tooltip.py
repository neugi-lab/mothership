"""v0.9.9: drawer/slider un-swap, tooltip layer, logo chain,
browser history/reconnect, mic enable flow, palette."""
import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
def read(p): return (ROOT / p).read_text(encoding="utf-8")

class DrawerSlider(unittest.TestCase):
    def test_drawer_push_resize_persistent(self):
        css = read("ui/styles.css") + read("ui/app-shell.css")
        js = read("ui/theme.js")
        # Drawer canon 23 Dec: push header/main, footer stable.
        self.assertIn("body.app-shell.drawer-open header.app-header", css)
        self.assertIn("body.app-shell.drawer-open main", css)
        self.assertIn(".drawer-resize", css)
        self.assertIn("ms-drawer-w", js)
        self.assertIn("ms-browser-open", js)
        self.assertIn("Session is persistent", js)
    def test_no_duplicate_surfaces_nav(self):
        self.assertNotIn("drawer-surfaces", read("ui/theme.js"))
        self.assertEqual(read("ui/app.html").count(
            'aria-label="MotherShip surfaces"'), 1)
    def test_history_buttons(self):
        js = read("ui/theme.js"); app = read("ui/mothership-app.js")
        for b in ("drawer-back", "drawer-forward", "drawer-reload"):
            self.assertIn(b, js); self.assertIn(b, app)
    def test_tooltip_layer_and_rail_tips(self):
        js = read("ui/theme.js"); css = read("ui/theme.css")
        self.assertIn("ms-tooltip", js); self.assertIn(".ms-tooltip", css)
        self.assertIn("data-tip=\"' + label", js)
        self.assertIn("aria-describedby", js)
    def test_logo_fallback_chain(self):
        js = read("ui/theme.js"); app = read("ui/mothership-app.js")
        self.assertIn("header-wordmark", js)
        self.assertIn("neugi-mothership-logo.webp", js)
        self.assertIn("pointerdown", js)  # autoplay retry, theme.js owner
        self.assertNotIn("header-logo-video", app)
    def test_palette_and_mic_flow(self):
        self.assertIn("ms-palette", read("ui/theme.js"))
        app = read("ui/mothership-app.js")
        self.assertIn("ms-highlight", app)
        self.assertIn('data-setting="experimental_voice_control"', app)
    def test_browser_backend(self):
        bc = read("mothership_app/browser_control.py")
        self.assertIn("Page.loadEventFired", bc)
        self.assertIn("def history", bc)
        self.assertIn("def _reconnect", bc)
        self.assertIn("can_back", bc)
        srv = read("mothership_app/app_server.py")
        self.assertIn('"back", "forward"', srv)
    def test_header_panel_icons_use_tooltip_layer(self):
        # Rangga 20 Dec: header/slide-panel icons had no mouseover
        # tooltip. Root cause: float panel buttons and close/dock
        # icon buttons used the native title attribute, which the
        # tooltip layer never sees. Every icon button must carry
        # data-tip; native title on a button is a regression.
        js = read("ui/theme.js")
        # Float panels are gone (P0 overhaul): Activity,
        # Approval, Checkpoint and Browser are rail tabs in
        # app.html, each carrying data-tip in markup; theme.js
        # must not resurrect float openers or native titles.
        self.assertNotIn("float-open", js)
        self.assertNotIn("btn.title", js)
        self.assertNotIn('title="Close"', js)
        app = read("ui/app.html")
        for tab in ("rail-tab-activity", "rail-tab-approval",
                    "rail-tab-checkpoint", "rail-tab-browser"):
            self.assertRegex(
                app,
                r'id="%s"[^>]*data-tip="' % tab)
        self.assertIn('data-tip="Dismiss"', read("ui/app.html"))
        self.assertIn('data-tip="Close settings"',
                      read("ui/workspace.html"))
        ed = read("ui/editor.html")
        self.assertIn('setAttribute("data-tip","Close tab")', ed)
        self.assertIn("data-tip='Delete task'", ed)
    def test_fleet_icon_is_formation_not_ufo(self):
        js = read("ui/theme.js")
        self.assertNotIn("M3 15l3-6h12l3 6-4 3H7z", js)  # saucer
        self.assertIn("M12 3l4 8-4-2.4L8 11z", js)      # captain
        self.assertIn("M4.5 10l3 6-3-1.8L2 16z", js)    # wingman
        # Discuss is overlapping bubbles, not a generic list.
        self.assertNotIn("M9 6h12M9 12h12M9 18h12", js)
        self.assertIn("M8 5h11a2 2 0 0 1 2 2v6", js)
    def test_version(self):
        self.assertIn('__version__ = "0.10.24"', read("version.py"))
        self.assertIn("shell-v0.10.24", read("ui/sw.js"))

if __name__ == "__main__":
    unittest.main()
