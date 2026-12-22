"""Editor mode UX guards (mode-ux lane, 21 Dec 2026).

Code / Preview / Team are the human face of the workspace
modes (22 Dec 2026 human-language lane; Cruiser / Frigate /
MotherShip remain the taxonomy names in docs/workspace), not
tabpanels: the switch stays a group of aria-pressed buttons
with arrow-key focus movement. These static checks pin the
auditor fixes: visible sublabels, Team panel auto-open
once plus a summary card when closed, Preview hint and
terminal-closed default, labelled narrow mode row, approval
double-run guard, and mode switching that never touches open
file, task, terminal, or approval state.

Honest scope: static text checks over the shipped bytes, the
same style as test_static_guards.py. Rendered behaviour is
proven separately in a real browser during the lane run.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
EDITOR = (ROOT / "ui" / "editor.html").read_text(encoding="utf-8")


def _mode_defaults():
    m = re.search(r"const MODE_DEFAULTS=\{(.*?)\};", EDITOR, re.S)
    assert m, "MODE_DEFAULTS not found"
    out = {}
    for name, body in re.findall(r"(\w+):\{([^}]*)\}", m.group(1)):
        out[name] = dict(re.findall(r"(\w+):([^,]+)", body))
    return out


class SublabelTest(unittest.TestCase):
    def test_visible_sublabels_not_tooltip_only(self):
        # Human face 22 Dec 2026: mode name says what you do,
        # sublabel says how, both visible (not tooltip-only).
        for name, sub in [("Code", "edit files"),
                          ("Preview", "describe it"),
                          ("Team", "agents help")]:
            self.assertIn(
                '<span class="mode-name">%s</span>'
                '<span class="mode-sub" aria-hidden="true">%s</span>'
                % (name, sub), EDITOR)

    def test_aria_labels_carry_sublabel_words(self):
        for label in ["Code mode, edit files yourself",
                      "Preview mode, describe a change and see it",
                      "Team mode, agents help and you approve"]:
            self.assertIn('aria-label="%s"' % label, EDITOR)


class SemanticsTest(unittest.TestCase):
    def test_pressed_button_group_not_fake_tabs(self):
        # Group label is the human question, not "Workspace mode".
        self.assertIn('<div class="mode-switch" role="group" '
                      'aria-label="How do you want to work?">',
                      EDITOR)
        for btn in re.findall(r"<button data-mode-btn=[^>]*>", EDITOR):
            self.assertIn("aria-pressed=", btn)
            self.assertNotIn('role="tab"', btn)
            self.assertIn("aria-keyshortcuts=", btn)

    def test_arrow_home_end_focus_movement(self):
        for key in ["ArrowRight", "ArrowDown", "ArrowLeft",
                    "ArrowUp", "Home", "End"]:
            self.assertIn('e.key==="%s"' % key, EDITOR)
        self.assertIn("modeBtns[j].focus()", EDITOR)


class AgenticPanelTest(unittest.TestCase):
    def test_auto_open_once_then_saved_layout_wins(self):
        self.assertIn('AGENTIC_SEEN="neugi-editor-agentic-panel-seen"',
                      EDITOR)
        body = re.search(r"function maybeAutoOpenAgentic\(\)\{(.*?)\n\}",
                         EDITOR, re.S).group(1)
        # Seen flag checked before opening, set before opening:
        # a later deliberate close is never overridden.
        self.assertLess(body.index("getItem(AGENTIC_SEEN)"),
                        body.index("panel-hidden"))
        self.assertIn('setItem(AGENTIC_SEEN,"1")', body)
        self.assertIn('body.classList.add("panel-open")', body)
        # Wired into both mode switch and boot restore.
        self.assertEqual(
            EDITOR.count("restore();maybeAutoOpenAgentic();"), 2)

    def test_summary_card_when_panel_closed(self):
        self.assertIn('id="mode-summary" hidden', EDITOR)
        self.assertIn("Team panel is closed.", EDITOR)
        self.assertIn("Agents, approvals and proof are in the "
                      "right panel.", EDITOR)
        self.assertIn('id="mode-summary-open"', EDITOR)
        self.assertIn('id="mode-summary-dismiss"', EDITOR)
        sync = re.search(r"function syncModeSummary\(\)\{(.*?)\}",
                         EDITOR, re.S).group(1)
        self.assertIn('mode==="agentic"', sync)
        self.assertIn("panelClosed()", sync)


class FrigateTest(unittest.TestCase):
    def test_hint_preview_vs_verified_change(self):
        hint = re.search(r'id="vibe-hint"[^>]*>([^<]+)<', EDITOR).group(1)
        # Preview hint in human words: nothing is written
        # until AI is asked and the change is reviewed.
        self.assertIn("Preview writes nothing", hint)
        self.assertIn("Ask AI when you want the real change",
                      hint)
        self.assertIn("review it before saving", hint)

    def test_terminal_closed_default_preview_room(self):
        defaults = _mode_defaults()
        # Layout booleans are hidden flags (see persist()).
        self.assertEqual(defaults["vibe"]["term"], "true")
        self.assertEqual(defaults["developer"]["term"], "false")
        self.assertEqual(defaults["agentic"]["term"], "false")
        self.assertGreaterEqual(
            int(defaults["vibe"]["panelW"].strip('"px')), 400)
        self.assertIn("body.mode-vibe #vibe-preview{height:320px}",
                      EDITOR)


class NarrowModeRowTest(unittest.TestCase):
    def test_labelled_full_width_mode_row(self):
        # The last narrow block wins over the old icon-only rule:
        # labels stay readable, three equal reachable targets.
        tail = EDITOR[EDITOR.index("Mode UX lane 21 Des"):]
        self.assertIn(".mode-switch{order:8;flex:1 1 100%", tail)
        self.assertIn("flex:1 1 0;width:auto", tail)
        self.assertIn("font-size:12px", tail)
        self.assertIn(".mode-sub{display:block;font-size:10px}", tail)
        self.assertNotIn("font-size:0", tail)


class ContinuityTest(unittest.TestCase):
    def test_apply_mode_never_touches_session_state(self):
        body = re.search(r"function applyMode\(next,quiet\)\{(.*?)\n\}",
                         EDITOR, re.S).group(1)
        for forbidden in ["tabs=", "tabs.splice", "active=",
                          "code.value", "term-out", "tasks=",
                          "iterations=", "closeModal",
                          "org-approvals", "breakpoints="]:
            self.assertNotIn(forbidden, body,
                             "applyMode must not touch %s" % forbidden)
        # It only persists/restores layout and refreshes views.
        self.assertIn("persist();", body)
        self.assertIn("restore();", body)

    def test_approval_card_single_verdict_click(self):
        self.assertIn(
            'card.querySelectorAll("button")'
            ".forEach(x=>x.disabled=true);", EDITOR)


class TerminalHistoryTest(unittest.TestCase):
    def test_arrow_history_preserves_draft_and_edits(self):
        for needle in [
                "const termHistory=[];",
                'e.key==="ArrowUp"||e.key==="ArrowDown"',
                "termHistorySaveCurrent();",
                "termHistoryDraft=input.value;",
                "termHistoryEdits[termHistoryIndex]=input.value;",
                "termHistoryShow(termHistoryIndex>=termHistory.length-1?",
                "input.setSelectionRange(input.value.length,"
                "input.value.length);",
                'aria-label="Terminal command. Use Arrow Up and '
                'Arrow Down for command history."']:
            self.assertIn(needle, EDITOR)

    def test_history_is_memory_only_capped_and_deduped(self):
        body = EDITOR[EDITOR.index("const termHistory=[];"):
                      EDITOR.index('$("term-clear")')]
        self.assertIn(
            "if(termHistory[termHistory.length-1]!==cmd)", body)
        self.assertIn("if(termHistory.length>100)termHistory.shift();",
                      body)
        self.assertNotIn("localStorage", body)
        self.assertNotIn("sessionStorage", body)
        # Recording happens before the connection check, so a
        # command typed while disconnected is still recallable.
        self.assertLess(body.index("termHistory.push(cmd);"),
                        body.index("if(!connected)"))


if __name__ == "__main__":
    unittest.main()
