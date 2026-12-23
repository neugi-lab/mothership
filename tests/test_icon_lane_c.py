"""Icon simplification lane C (v0.10.23, Rangga 22 Dec 2026):
feed/memory/inspector/index chrome is icon + tooltip
(theme.js data-tip layer), decisions stay text. Visible-text
buttons: feed 16->6 (only Do this/Not for me/Yes, book it/
Not yet/Approve once/Decline), memory 5->0, inspector 2->1
(Accept stays text; 5 JS badge filters icon too), index 8->0.
Every icon button: inline one-stroke SVG (aria-hidden),
aria-label == data-tip == sr-only words, so the accessible
name and tooltip can never drift apart."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
PAGES = {name: (UI / name).read_text(encoding="utf-8")
         for name in ("feed.html", "memory.html",
                      "inspector.html", "index.html")}
CSS = (UI / "theme.css").read_text(encoding="utf-8")

BUTTON = re.compile(r"<button\b([^>]*)>(.*?)</button>", re.S)


def visible_text(inner):
    inner = re.sub(r'<span class="sr-only">.*?</span>', "",
                   inner, flags=re.S)
    inner = re.sub(r"<svg\b.*?</svg>", "", inner, flags=re.S)
    return re.sub(r"<[^>]+>", "", inner).strip()


def buttons(page):
    return BUTTON.findall(PAGES[page])


def visible_buttons(page):
    return [visible_text(inner) for _, inner in buttons(page)
            if visible_text(inner)]


class IconLaneCTest(unittest.TestCase):
    def test_visible_text_button_counts(self):
        # Lane A 22 Dec: feed tabs + story actions carry a
        # short visible word (icon+label), decisions unchanged.
        self.assertEqual(
            visible_buttons("feed.html"),
            ["Feed", "Ideas", "Decide", "More",
             "Proof", "Useful", "Save",
             "Proof", "Useful", "Save",
             "Do this", "Not for me", "Yes, book it", "Not yet",
             "Approve once", "Decline"])
        self.assertEqual(visible_buttons("memory.html"), [])
        # Accept is a decision: text stays. The other match is
        # its JS template; refresh + filters are icons now.
        self.assertEqual(visible_buttons("inspector.html"),
                         ["Accept"])
        # Lane A 22 Dec: index section tabs are icon+label.
        self.assertEqual(visible_buttons("index.html"),
                         ["At a glance", "Shared notes",
                          "Agreement", "File changes"])

    def test_every_icon_button_labelled_three_ways(self):
        for page in PAGES:
            for attrs, inner in buttons(page):
                if "<svg" not in inner:
                    continue
                label = re.search(r'aria-label="([^"]+)"', attrs)
                tip = re.search(r'data-tip="([^"]+)"', attrs)
                sr = re.search(
                    r'<span class="sr-only">([^<]+)</span>', inner)
                self.assertIsNotNone(label, (page, attrs))
                self.assertIsNotNone(tip, (page, attrs))
                self.assertEqual(label.group(1), tip.group(1),
                                 (page, attrs))
                self.assertIn('viewBox="0 0 24 24"', inner)
                self.assertIn('aria-hidden="true"', inner)
                if sr is not None:
                    self.assertEqual(label.group(1), sr.group(1),
                                     (page, attrs))
                    self.assertEqual(visible_text(inner), "",
                                     (page, attrs))
                else:
                    # Lane A 22 Dec: icon+visible-word buttons;
                    # the word is part of the accessible name.
                    self.assertTrue(visible_text(inner),
                                    (page, attrs))

    def test_feed_actions_and_tabs_are_icons(self):
        feed = PAGES["feed.html"]
        for cls in ("proof-btn", "react-btn", "save-btn"):
            self.assertEqual(
                feed.count(f'class="{cls} icon-btn'), 2, cls)
        self.assertIn('class="tabs ms-seg" role="tablist"', feed)
        for tab in ("tab-feed", "tab-ideas", "tab-decide",
                    "tab-more"):
            self.assertRegex(
                feed, r'id="' + tab + r'"[^>]*aria-label="[^"]+"'
                r' data-tip="[^"]+"><svg')
        # Toggle JS updates labels, never wipes the SVG.
        # Lane A 22 Dec: short visible word follows state.
        self.assertIn("function setBtnLabel(btn, label, short)", feed)
        self.assertNotIn("btn.textContent = on ?", feed)
        self.assertNotIn('btn.textContent = proof.hidden', feed)
        self.assertIn('"Hide proof"', feed)
        self.assertIn('"Useful (marked)"', feed)
        self.assertIn('"Saved"', feed)

    def test_memory_refresh_and_status_filters(self):
        mem = PAGES["memory.html"]
        self.assertIn('class="icon-btn" data-proof-refresh '
                      'aria-label="Refresh from this machine"',
                      mem)
        self.assertIn('class="ms-seg" role="group" '
                      'aria-label="Filter by status"', mem)
        for value in ("all", "active", "superseded", "archived"):
            self.assertRegex(
                mem, r'data-status-filter="' + value +
                r'"[^>]*aria-label="[^"]+" data-tip="[^"]+">'
                r"<svg")

    def test_inspector_refresh_and_badge_filters(self):
        ins = PAGES["inspector.html"]
        self.assertIn('class="icon-btn" data-proof-refresh '
                      'aria-label="Refresh from this machine"',
                      ins)
        self.assertIn('class="filters ms-seg" id="filters"', ins)
        # Proof canon 23 Dec: claims face is "points".
        for label in ("All points", "Agreed points",
                      "Not agreed points", "Used points",
                      "Held back points"):
            self.assertIn(f'label:"{label}"', ins)
        self.assertIn('b.setAttribute("data-tip",meta.label)',
                      ins)
        self.assertNotIn('b.textContent=f==="all"', ins)
        # Accept keeps its words and its evidence gate.
        self.assertIn("data-accept-for", ins)
        self.assertIn(">Accept</button>", ins)

    def test_index_views_and_role_filters(self):
        idx = PAGES["index.html"]
        self.assertIn('class="main-nav ms-seg"', idx)
        for view in ("overview", "blackboard", "consensus",
                     "executor"):
            self.assertRegex(
                idx, r'data-view="' + view +
                r'"[^>]*aria-label="[^"]+" data-tip="[^"]+">'
                r"<svg")
        # human-language rename 22 Dec: role -> helper
        self.assertIn('aria-label="Filter by helper"', idx)
        for role in ("all", "planner", "reviewer", "critic"):
            self.assertRegex(
                idx, r'data-role-filter="' + role +
                r'"[^>]*aria-label="[^"]+" data-tip="[^"]+">'
                r"<svg")

    def test_shared_segmented_css_contract(self):
        for needle in (".ms-seg.ms-seg{", ".ms-seg.ms-seg button{",
                       "stroke-width:1.8",
                       '[aria-pressed="true"]',
                       '[aria-selected="true"]',
                       ".ms-icon-toggle[aria-expanded=\"true\"]",
                       "@media(pointer:coarse)",
                       "button.icon-btn>svg{border:0"):
            self.assertIn(needle, CSS)
        # Token colours only in the lane C block.
        block = CSS.split("Icon simplification lane C", 1)[1]
        self.assertNotRegex(block, r"#[0-9a-fA-F]{3,8}\b")


if __name__ == "__main__":
    unittest.main()
