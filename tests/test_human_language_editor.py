"""Human-language editor face (22 Dec 2026).

The editor's visible face speaks plain words: Code / Preview /
Team modes, human section names, one-sentence notes, and jargon
only inside closed <details> or tooltips. Function, element
ids, data-mode values and API paths are untouched; these static
checks pin the wording contract over the shipped bytes, the
same style as test_editor_mode_ux.py.

Honest scope: static text checks. Rendered behaviour and the
ID dictionary entries for the new EN strings (owned by
ui/mothership-app.js) are the coordinator's follow-up.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
EDITOR = (ROOT / "ui" / "editor.html").read_text(encoding="utf-8")
STATIC = EDITOR.split('<script>\n"use strict"')[0]


def _face():
    """Static chrome with closed details and comments removed:
    what a person sees before asking for more."""
    face = re.sub(r"<details.*?</details>", "", STATIC, flags=re.S)
    face = re.sub(r"<!--.*?-->", "", face, flags=re.S)
    face = re.sub(r"/\*.*?\*/", "", face, flags=re.S)
    return face


class ModeLabelTest(unittest.TestCase):
    def test_human_mode_names_and_sublabels(self):
        for name, sub in [("Code", "edit files"),
                          ("Preview", "describe it"),
                          ("Team", "agents help")]:
            self.assertIn(
                '<span class="mode-name">%s</span>'
                '<span class="mode-sub" aria-hidden="true">%s</span>'
                % (name, sub), EDITOR)

    def test_mode_buttons_keep_ids_and_data_modes(self):
        for mode in ("developer", "vibe", "agentic"):
            self.assertIn('data-mode-btn="%s"' % mode, EDITOR)
        for label in ("Code mode, edit files yourself",
                      "Preview mode, describe a change and see it",
                      "Team mode, agents help and you approve"):
            self.assertIn('aria-label="%s"' % label, EDITOR)

    def test_mode_tooltips_explain_in_one_line(self):
        for tip in ("Code: edit files yourself. Ctrl+Alt+1",
                    "Preview: describe a change, see it live. "
                    "Ctrl+Alt+2",
                    "Team: agents research and propose, you "
                    "approve. Ctrl+Alt+3"):
            self.assertIn('data-tip="%s"' % tip, EDITOR)


class JargonOffTheFaceTest(unittest.TestCase):
    def test_no_ship_or_engine_jargon_visible(self):
        face = _face()
        for word in ("Cruiser", "Frigate", "Orchestrate",
                     "allowlist", "confined", "LSP", "blackboard",
                     "organism", "single-use", "loopback",
                     "diagnostics", "Workspace IDE",
                     "Recorded workspace", "Evidence inspector",
                     "Measured leaps", "token"):
            self.assertNotIn(word, face, word)

    def test_jargon_lives_in_closed_details(self):
        # Technical truth is kept, one tap away, never open.
        self.assertGreaterEqual(STATIC.count('<details class="more">'), 6)
        self.assertNotIn('<details class="more" open', STATIC)
        details = " ".join(re.findall(
            r"<details.*?</details>", STATIC, flags=re.S))
        self.assertIn("blackboard", details)
        self.assertIn("bubblewrap", details)


class ShortNoteTest(unittest.TestCase):
    def test_notes_are_one_short_sentence(self):
        for m in re.finditer(r'class="note"[^>]*>(.*?)</(?:div|p)>',
                             STATIC, re.S):
            text = re.sub(r"<details.*", "", m.group(1), flags=re.S)
            text = re.sub(r"<[^>]+>", "", text).strip()
            self.assertLessEqual(len(text.split()), 16, text)

    def test_terminal_opens_with_one_human_line(self):
        # Visual QA 22 Dec 2026: no allowlist wall on open;
        # the detail stays in the closed Why details.
        self.assertIn(
            'termPrint("Agent runs commands here; risky ones '
            'ask first. Manual input is behind the sliders '
            'icon.\\n");', EDITOR)
        self.assertNotIn("Allowlisted terminal", EDITOR)
        self.assertNotIn("paths confined to the root", EDITOR)
        self.assertIn("Safe commands run at once; running code asks first.", EDITOR)

    def test_connect_and_terminal_notes(self):
        self.assertIn('id="tree-note">Connect to see your files.',
                      EDITOR)
        self.assertIn("How connecting works", EDITOR)
        self.assertIn("Safe commands run at once", EDITOR)
        self.assertIn('id="term-status"', EDITOR)


class SectionNavTest(unittest.TestCase):
    def test_human_section_names_with_tooltips(self):
        for href, name in [("index.html", "Overview"),
                           ("app.html", "App"),
                           ("feed.html", "Feed"),
                           ("editor.html", "Editor"),
                           ("workspace.html", "Past work"),
                           ("inspector.html", "Proof"),
                           ("memory.html", "Memory"),
                           ("meter.html", "Usage"),
                           ("v050.html", "Progress")]:
            m = re.search(r'<a href="%s"[^>]*>([^<]+)</a>' % href,
                          EDITOR)
            self.assertIsNotNone(m, href)
            self.assertEqual(m.group(1), name, href)
            self.assertIn("data-tip=", m.group(0), href)


class PanelHeadingTest(unittest.TestCase):
    def test_human_panel_headings(self):
        for heading in ("Files ", "Outline ", "Problems ", "Git ",
                        "Build a project ", "Debugger ", "Sources ",
                        "Describe a change ", "Preview ",
                        "Earlier tries ", "Team ", "Approvals ",
                        "Evidence ", "History ", "How proof works"):
            self.assertIn(heading, STATIC, heading)


if __name__ == "__main__":
    unittest.main()
