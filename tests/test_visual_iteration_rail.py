"""Visual iteration pins (22 Dec 2026 screenshot verdict).

Rail full height beside chat with real summary sections,
viewport-fit chat/composer, icon-chip collapsible
checklist, readable phone logo + project icon popover.
Behaviour is proven in Chromium visual QA; these pins keep
the wiring from silently regressing.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
CSS = (ROOT / "ui/app-shell.css").read_text(encoding="utf-8")


class VisualIterationRailTest(unittest.TestCase):
    def test_rail_summary_real_sections_one_action(self):
        for needle in ('id="rail-session-value"',
                       'id="rail-memory-value"',
                       'id="rail-helper-value"',
                       'id="rail-approval-value"',
                       'id="rail-next-action"',
                       'id="rail-approval-summary"',
                       'id="rail-checkpoint-summary"',
                       'id="rail-browser-connection"',
                       "uxRenderRailSummary", "uxCountReal"):
            self.assertIn(needle, HTML + JS)
        # Approval stays one surface: the rail pane.
        self.assertEqual(HTML.count('id="decision-live"'), 1)

    def test_viewport_fit_and_full_height_rail(self):
        self.assertIn("height:calc(100dvh - 123px)", CSS)
        self.assertIn("align-items:stretch", CSS)
        self.assertIn("body.app-shell .chat-rail{position:sticky",
                      CSS)
        self.assertIn("height:100%;max-height:calc(100dvh - 24px)",
                      CSS)
        # 2/3-1/3 split with safe minimums (drawer canon
        # 23 Dec 2026: chat and rail never gepeng).
        self.assertIn(
            "grid-template-columns:minmax(560px,2fr) "
            "minmax(360px,1fr)", CSS)

    def test_checklist_icon_chips_collapsible(self):
        for needle in ('id="checklist-toggle"',
                       "checklistShortConnect",
                       "checklistShortPalette",
                       "ms-checklist-collapsed",
                       "checklist-chip-icon"):
            self.assertIn(needle, HTML + JS + CSS)
        # Short labels exist in both languages.
        self.assertIn('checklistShortConnect:"Connect"', JS)
        self.assertIn('checklistShortConnect:"Sambungkan"', JS)
        self.assertIn('railNextTitle:"Next step"', JS)
        self.assertIn('railNextTitle:"Langkah berikut"', JS)

    def test_mobile_header_logo_and_project_popover(self):
        self.assertIn('id="project-open"', HTML)
        self.assertIn('id="project-switcher-mobile"', HTML)
        self.assertIn("syncProjectMirror", JS)
        self.assertIn("width:min(152px,calc(100vw - 242px))",
                      CSS)
        self.assertIn("body.app-shell .project-switcher"
                      "{display:none}", CSS)
        # Desktop header keeps five icon buttons; the project
        # icon is phone-only.
        self.assertIn("body.app-shell .project-open"
                      "{display:none}", CSS)


if __name__ == "__main__":
    unittest.main()
