"""UX shipping-grade shell (Rangga gaspol, 22 Dec 2026).

Static wiring gate for the 12 ideas: palette/global search,
organism status, empty states, skeleton + undo toast, density/
font/contrast, keyboard map, one right-panel tab container,
onboarding checklist, motion tokens, actionable badges only,
drag-resize layout per project. Behaviour is proven in the
Chromium visual QA, not by these string pins alone.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
CSS = (ROOT / "ui/app-shell.css").read_text(encoding="utf-8")
THEME = (ROOT / "ui/theme.js").read_text(encoding="utf-8")


class UxShippingGradeTest(unittest.TestCase):
    def test_palette_fuzzy_recent_global_search(self):
        # One palette canon: theme.js ms-palette, enhanced.
        self.assertNotIn('id="palette"', HTML)
        for needle in ("ms-palette", "function fuzzy",
                       "ms-palette-recent", "searchItems",
                       "paletteChat", "paletteSettings",
                       "paletteMemory", "ms-palette-kind"):
            self.assertIn(needle, THEME + CSS)

    def test_organism_status_and_actionable_badges(self):
        for needle in ('id="organism-open"', 'id="organism-dot"',
                       "uxPendingApprovals", "activityAttention",
                       "b.hidden=!pending"):
            self.assertIn(needle, HTML + JS)

    def test_empty_states_skeleton_undo(self):
        for needle in ("uxEmptyTargets", "empty-state",
                       "msSkeleton", "skeleton-row",
                       'id="toast-undo"', "toastUndoFn",
                       "toastUndoFn?5000:6000"):
            self.assertIn(needle, HTML + JS + CSS + THEME)

    def test_density_font_contrast(self):
        for needle in ('id="density-picker"',
                       'id="fontscale-picker"',
                       'id="contrast-picker"', "uxSetPref",
                       'data-density="compact"',
                       'data-contrast="high"'):
            self.assertIn(needle, HTML + JS + CSS + THEME)

    def test_keyboard_map_and_focus(self):
        for needle in ('id="shortcuts"', 'e.key==="?"',
                       '"Alt+1"', ":focus-visible",
                       'id="skip-link"'):
            self.assertIn(needle, HTML + JS + CSS + THEME)

    def test_right_panel_one_container_tabs_resize(self):
        for tab in ("activity", "approval", "checkpoint",
                    "browser"):
            self.assertIn(f'data-right-tab="{tab}"', HTML)
        for needle in ('id="right-panel"', 'id="right-resize"',
                       "right-checkpoint-host", "uxProjectKey",
                       "ms-layout-", "pointermove"):
            self.assertIn(needle, HTML + JS)

    def test_checklist_motion_reduced(self):
        for needle in ('id="onboarding-checklist"',
                       "uxRenderChecklist", "checklist-skip",
                       "--motion-med", "prefers-reduced-motion"):
            self.assertIn(needle, HTML + JS + CSS + THEME)


if __name__ == "__main__":
    unittest.main()
