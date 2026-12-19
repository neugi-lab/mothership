"""v0.9.9: drawer/slider un-swap, tooltip layer, logo chain,
browser history/reconnect, mic enable flow, palette."""
import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
def read(p): return (ROOT / p).read_text(encoding="utf-8")

class DrawerSlider(unittest.TestCase):
    def test_drawer_push_resize_persistent(self):
        css = read("ui/styles.css"); js = read("ui/theme.js")
        self.assertIn("body.app-shell.drawer-open{padding-right:var(--drawer-w)}", css)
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
        self.assertIn("pointerdown", app)  # autoplay retry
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
    def test_version(self):
        self.assertIn('__version__ = "0.10.0"', read("version.py"))
        self.assertIn("shell-v0.10.0", read("ui/sw.js"))

if __name__ == "__main__":
    unittest.main()
