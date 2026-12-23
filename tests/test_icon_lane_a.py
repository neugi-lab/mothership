"""Icon simplification lane A (v0.10.23): header, right-panel
tabs, checklist/panel actions, browser takeover keys and raw
glyphs become icon + tooltip. Words live in aria-label,
data-tip and an sr-only span; data-i18n sits on that span,
never on the button, because the i18n walker sets
textContent on its element and would wipe the SVG child.
Visible-text buttons in app.html: 50 before, 31 after
(remaining text is onboarding, approval/destructive,
version, nav and other lanes). Human-language lane
22 Dec 2026 deliberately re-labels the right-panel tabs
and the browser CTA: a labelled rail beats icon-only
guessing, so those five left the icon-only set below.
"""
import html
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
CSS = (ROOT / "ui/app-shell.css").read_text(encoding="utf-8")

LANE_IDS = [
    "organism-open", "palette-open", "drawer-open",
    "activity-settings", "activity-checklist",
    "approval-jump",
    "drawer-human-send", "drawer-human-enter",
    "drawer-human-tab", "drawer-human-backspace",
    "fp-up", "fp-close", "proof-close", "new-events",
]
# Labelled on purpose (app rail berlabel, 22 Dec 2026):
# visible word + icon, words still in aria/tip/i18n.
LABELLED_IDS = {
    "right-tab-activity": "Activity",
    "right-tab-approval": "Approval",
    "right-tab-checkpoint": "Checkpoint",
    "right-tab-browser": "Browser",
    "browser-jump": "Open browser",
}


def button(button_id):
    m = re.search(
        r'<button\b([^>]*\bid="%s"[^>]*)>(.*?)</button>' % button_id,
        HTML, re.S)
    assert m, button_id
    return m.group(1), m.group(2)


def visible_text(inner):
    x = re.sub(r"<svg.*?</svg>", "", inner, flags=re.S)
    x = re.sub(r'<span[^>]*class="[^"]*sr-only[^"]*"[^>]*>'
               r".*?</span>", "", x, flags=re.S)
    x = re.sub(r'<span[^>]*class="[^"]*(action-badge|'
               r'proof-badge|organism-dot)[^"]*"[^>]*>'
               r".*?</span>", "", x, flags=re.S)
    return " ".join(html.unescape(
        re.sub(r"<[^>]+>", " ", x)).split())


class IconLaneATest(unittest.TestCase):
    def test_lane_buttons_icon_only_with_words(self):
        for bid in LANE_IDS:
            attrs, inner = button(bid)
            self.assertEqual("", visible_text(inner), bid)
            self.assertIn('aria-label="', attrs, bid)
            self.assertIn('data-tip="', attrs, bid)
            self.assertIn('data-i18n-aria="', attrs, bid)
            self.assertIn('data-i18n-tip="', attrs, bid)
            # i18n text on the sr-only span, not the button:
            # the walker would otherwise erase the icon.
            self.assertNotIn(' data-i18n="', attrs, bid)
            self.assertRegex(
                inner, r'class="sr-only" data-i18n="[^"]+"', bid)
            if bid != "organism-open":  # status dot is its icon
                self.assertIn("<svg", inner, bid)

    def test_labelled_rail_buttons_carry_words(self):
        for bid, word in LABELLED_IDS.items():
            attrs, inner = button(bid)
            self.assertEqual(word, visible_text(inner), bid)
            self.assertIn("<svg", inner, bid)
            self.assertIn('aria-label="', attrs, bid)
            self.assertIn('data-tip="', attrs, bid)
            self.assertIn('data-i18n-aria="', attrs, bid)
            self.assertIn('data-i18n-tip="', attrs, bid)
            self.assertRegex(
                inner, r'data-i18n="[^"]+"', bid)

    def test_no_visible_header_text_or_glyphs(self):
        self.assertNotIn("hdr-icon-label", HTML)
        self.assertNotIn('class="hdr-kbd"', HTML)
        for glyph in (">↑</button>", ">✕</button>",
                      "↓ new events</button>"):
            self.assertNotIn(glyph, HTML)

    def test_badge_only_actionable_approval(self):
        # Organism + approval-tab badges start hidden; the JS
        # unhides them only when approvals are pending.
        for bid in ("organism-badge", "approval-badge"):
            self.assertRegex(HTML, r'id="%s" hidden' % bid)
        for tab in ("activity", "checkpoint", "browser"):
            _, inner = button("right-tab-" + tab)
            self.assertNotIn("action-badge", inner, tab)

    def test_one_icon_button_component(self):
        for needle in (
                "body.app-shell .header-actions .hdr-icon-btn,",
                "body.app-shell .icon-row .icon-btn,",
                "body.app-shell .drawer-controls .icon-btn{",
                "width:36px;height:36px;min-width:36px;"
                "min-height:36px",
                "width:42px;height:42px;min-width:42px;"
                "min-height:42px",
                "body.app-shell .right-tabs .right-tab-icon svg{",
                "width:18px;height:18px"):
            self.assertIn(needle, CSS)

    def test_visible_text_button_count(self):
        body = re.sub(r"<!--.*?-->", "", HTML, flags=re.S)
        buttons = re.findall(r"<button\b[^>]*>(.*?)</button>",
                             body, re.S)
        visible = [b for b in buttons if visible_text(b)]
        # 31 before P0 rail; +5 = 4 rail tab labels
        # (Activity/Approval/Checkpoint/Browser, TUI terms)
        # + About update-check text button. Version text
        # button became a span (-1) and hdr-update text
        # button moved into About (+1): net 36.
        # Visual iteration +5: 4 rail summary tiles
        # (session/memory/helper/approvals labelled cards)
        # + labelled Open browser drawer CTA (one-action
        # empty state): net 41.
        # Integration +1: rail next-step CTA carries its
        # static default label (Connect this machine) so it
        # is never an unlabelled button before JS renders;
        # JS rewrites it per state. Net 42.
        # Human-language/app-chrome lane +6: 4 right-panel
        # tab labels (Activity/Approval/Checkpoint/Browser
        # now visible, not sr-only), +1 Open browser CTA
        # label, +1 checkpoint empty-state Connect CTA.
        # Net 48.
        # Lane A 22 Dec: +4 labelled helper buttons
        # (Check now/Stop now/Allow again/Refresh).
        # Custom-apps preview example 23 Dec: +1 disabled
        # Open panel on the labelled sample card. Net 57.
        self.assertEqual(57, len(visible))
        # Kept text is the allowed set: onboarding, approval,
        # destructive, nav, rail tabs.
        joined = " | ".join(visible_text(b) for b in visible)
        for kept in ("Approve (sample)", "Roll back",
                     "Start setup", "Activity", "Approval",
                     "Open browser"):
            self.assertIn(kept, joined)


if __name__ == "__main__":
    unittest.main()
