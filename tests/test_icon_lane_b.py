"""Icon simplification lane B (v0.10.23): editor + workspace.

Toolbar/debug/composer actions are icon-only with aria-label
and the data-tip tooltip canon (native title would double with
the theme.js tooltip). Visible button text stays only for
consequential actions (Commit/Push/Approve/Reject/Accept),
mode and theme identity labels, density choice and Reset
layout. Static checks over the shipped bytes, same style as
test_static_guards.py.
"""
import base64
import hashlib
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
EDITOR = (ROOT / "ui" / "editor.html").read_text(encoding="utf-8")
WORKSPACE = (ROOT / "ui" / "workspace.html").read_text(encoding="utf-8")


def _static(html):
    return html.split('<script>\n"use strict"')[0]


def _buttons(html):
    """(attrs, inner, visible_text) for static buttons."""
    out = []
    for attrs, inner in re.findall(
            r"<button\b([^>]*)>(.*?)</button>", _static(html), re.S):
        text = re.sub(r"<svg.*?</svg>", "", inner, flags=re.S)
        text = re.sub(r"<[^>]+>", " ", text)
        out.append((attrs, inner, re.sub(r"\s+", " ", text).strip()))
    return out


def _by_id(html, bid):
    for attrs, inner, text in _buttons(html):
        if 'id="%s"' % bid in attrs:
            return attrs, inner, text
    raise AssertionError("button #%s not found" % bid)


def _assert_icon_button(case, html, bid):
    attrs, inner, text = _by_id(html, bid)
    case.assertEqual(text, "", "#%s still shows text %r" % (bid, text))
    case.assertIn("<svg", inner, "#%s has no inline svg" % bid)
    case.assertIn('stroke-width="1.8"', inner,
                  "#%s svg is not the one-stroke set" % bid)
    case.assertIn("aria-label=", attrs, "#%s lacks aria-label" % bid)
    case.assertIn("data-tip=", attrs, "#%s lacks tooltip" % bid)
    case.assertNotIn("title=", attrs,
                     "#%s native title doubles the tooltip" % bid)


class EditorIconTest(unittest.TestCase):
    def test_visible_text_buttons_are_identity_and_consequential(self):
        visible = [t for _, _, t in _buttons(EDITOR) if t]
        # Human face 22 Dec 2026: Code/Preview/Team replace
        # Cruiser/Frigate/MotherShip on the editor switch.
        self.assertEqual(visible, [
            "Code edit files", "Preview describe it",
            "Team agents help", "Commit", "Push"])

    def test_toolbar_and_panel_actions_are_icons(self):
        for bid in ["palette-btn", "connect-btn", "focus-done",
                    "mode-summary-open", "mode-summary-dismiss",
                    "git-status-btn", "git-add-btn",
                    "debug-status-refresh", "debug-run", "research-go",
                    "vibe-iterate", "vibe-copy", "vibe-agent",
                    "save-btn", "complete-btn", "define-btn"]:
            _assert_icon_button(self, EDITOR, bid)

    def test_debug_actions_are_icons(self):
        # "Launch" read as jargon; the button says what it does.
        for dap, label in [("launch", "Start debugging"),
                           ("continue", "Continue"),
                           ("next", "Next"), ("stepIn", "Step in"),
                           ("stepOut", "Step out"), ("pause", "Pause"),
                           ("disconnect", "Stop")]:
            m = re.search(r'<button[^>]*data-dap="%s"[^>]*>(.*?)</button>'
                          % dap, EDITOR, re.S)
            self.assertIsNotNone(m, dap)
            self.assertIn('aria-label="%s"' % label, m.group(0))
            self.assertIn("data-tip=", m.group(0))
            text = re.sub(r"<svg.*?</svg>", "", m.group(1), flags=re.S)
            self.assertEqual(text.strip(), "", dap)

    def test_consequential_text_kept(self):
        for word in [">Commit</button>", ">Push</button>",
                     ">Reject</button>", ">Approve once</button>",
                     ">Approve</button>"]:
            self.assertIn(word, EDITOR)

    def test_connect_state_never_wipes_icon(self):
        self.assertNotIn('$("connect-btn").textContent', EDITOR)
        self.assertIn('_cb.setAttribute("aria-label"', EDITOR)

    def test_dynamic_close_and_copy_are_icons(self):
        self.assertIn("id='sc-close' aria-label='Close'", EDITOR)
        self.assertIn("aria-label='Copy citation'", EDITOR)
        self.assertNotIn(">Copy citation</button>", EDITOR)


class WorkspaceIconTest(unittest.TestCase):
    def test_visible_text_buttons_are_identity_and_choices(self):
        visible = [t for _, _, t in _buttons(WORKSPACE) if t]
        self.assertEqual(len(visible), 15, visible)
        for kept in ["Code edit files", "Preview describe it",
                     "Team agents help", "Comfortable", "Compact",
                     "Hull Signal", "Reset layout"]:
            self.assertIn(kept, visible)

    def test_header_and_composer_actions_are_icons(self):
        for bid in ["palette-open", "shortcuts-open", "side-toggle",
                    "settings-open", "steps-toggle-main",
                    "preview-toggle", "send", "modal-close"]:
            _assert_icon_button(self, WORKSPACE, bid)

    def test_context_and_file_insert_are_icons(self):
        for marker, label in [("[context] ", "+ Context"),
                              ("@file ", "@ file")]:
            m = re.search(r'<button[^>]*data-insert="%s"[^>]*>(.*?)</button>'
                          % re.escape(marker), WORKSPACE, re.S)
            self.assertIsNotNone(m, marker)
            self.assertIn('aria-label="%s"' % label, m.group(0))
            self.assertIn("data-tip=", m.group(0))
            text = re.sub(r"<svg.*?</svg>", "", m.group(1), flags=re.S)
            self.assertEqual(text.strip(), "", marker)

    def test_footer_shortcuts_is_icon(self):
        self.assertNotIn("? shortcuts</button>", WORKSPACE)
        self.assertIn('aria-label="Keyboard shortcuts"', WORKSPACE)


class SharedContractTest(unittest.TestCase):
    def test_icon_button_sizing_and_focus(self):
        for html in (EDITOR, WORKSPACE):
            self.assertIn("button:focus-visible", html)
            self.assertIn("width:36px;height:36px", html)
            self.assertIn("width:42px;height:42px", html)
            self.assertIn("width:18px;height:18px", html)

    def test_csp_hash_matches_inline_script(self):
        for name, html in [("editor", EDITOR), ("workspace", WORKSPACE)]:
            scripts = re.findall(r"<script>(.*?)</script>", html, re.S)
            digests = sorted(base64.b64encode(
                hashlib.sha256(s.encode()).digest()).decode()
                for s in scripts)
            hashes = sorted(re.findall(
                r"'sha256-([^']+)'", html.split("</head>")[0]))
            self.assertEqual(digests, hashes, name)


if __name__ == "__main__":
    unittest.main()
