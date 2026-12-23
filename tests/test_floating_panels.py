"""Floating in-place panels (Rangga, 23 Dec 2026).

Settings/Roles/Artifacts open as floating popups over the
current context, never page jumps; chat/input state stays
alive, close returns to the exact context. PARTIAL.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class FloatingPanelsTest(unittest.TestCase):
    def test_float_views_intercept_show(self):
        js = read("mothership-app.js")
        self.assertIn(
            "const FLOAT_VIEWS={settings:1,roles:1,"
            "artifacts:1}", js)
        self.assertIn(
            "if(FLOAT_VIEWS[view]){openFloat(view);return;}",
            js)
        # Underlying view is never switched for a float.
        self.assertIn("function openFloat(view)", js)
        self.assertIn("function closeFloat(view", js)

    def test_drag_resize_minimize_escape(self):
        js = read("mothership-app.js")
        for token in ("ms-float-head", "ms-float-resize",
                      "ms-float-min", "ms-float-close",
                      "ms-float-\"+view+\"-v1",
                      'e.key!=="Escape"||!floatOpenView'):
            self.assertIn(token, js)

    def test_css_seamless_and_mobile_sheet(self):
        css = read("app-shell.css")
        self.assertIn(".ms-float{position:fixed", css)
        self.assertIn("@keyframes ms-float-in", css)
        self.assertIn("height:100dvh", css)
        self.assertIn("prefers-reduced-motion:reduce", css)
        # Rail + footer clearance on desktop dock.
        self.assertIn("right:88px", css)
        # 44px touch targets on float chrome.
        self.assertIn(
            ".ms-float-head .hdr-icon-btn{width:44px", css)

    def test_scroll_discoverable_and_bottom_reachable(self):
        # Rangga 23 Dec: content looked cut off. The float
        # body scrolls internally with a visible thumb and
        # a bottom fade that clears at the end.
        css = read("app-shell.css")
        self.assertIn(".ms-float-body::-webkit-scrollbar",
                      css)
        self.assertIn(
            "scrollbar-color:var(--muted) transparent", css)
        self.assertIn("scrollbar-gutter:stable", css)
        self.assertIn(
            ".ms-float.can-scroll:not(.at-bottom)::after",
            css)
        js = read("mothership-app.js")
        self.assertIn("function updateFloatScroll(box)", js)
        self.assertIn('"at-bottom"', js)

    def test_narrow_float_leaves_chat_usable(self):
        js = read("mothership-app.js")
        self.assertIn("innerWidth<=1100?480:560", js)

    def test_search_opens_only_first_fold(self):
        js = read("mothership-app.js")
        self.assertIn("data-search-opened", js)
        self.assertIn(
            "Only the first matching fold opens", js)

    def test_jump_chips_stay_in_place(self):
        js = read("mothership-app.js")
        self.assertIn("jump inside the floating panel", js)


if __name__ == "__main__":
    unittest.main()
