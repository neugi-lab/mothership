"""UI residual contract + feature-evidence scan (no key)."""
import importlib.util
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


def load_evidence():
    spec = importlib.util.spec_from_file_location(
        "feature_evidence", ROOT / "tools" / "feature_evidence.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FeatureEvidenceUi(unittest.TestCase):
    def test_ui_scan_all_ok(self):
        rows = load_evidence().ui_scan()
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(r["ok"] for r in rows), rows)

    def test_rgba_only_in_theme_tokens(self):
        for name in ("ui/styles.css", "ui/app-shell.css",
                     "ui/app.html", "ui/editor.html",
                     "ui/workspace.html", "ui/inspector.html"):
            self.assertIsNone(re.search(r"rgba?\(", read(name)),
                              name)

    def test_shadow_scrim_tokens_defined_once(self):
        theme = read("ui/theme.css")
        for tok in ("--shadow-lg:", "--shadow-pop:",
                    "--shadow-side:", "--scrim:",
                    "--scrim-strong:", "--warn-tint:",
                    "--bad-tint:", "--ok-tint:"):
            self.assertEqual(theme.count(tok), 1, tok)

    def test_focus_replacement_and_coarse_residual(self):
        theme = read("ui/theme.css")
        for needle in (".drawer-url-row:focus-within",
                       ".ms-palette-card:focus-within",
                       ".search:focus-within",
                       "#code:focus-visible",
                       "html body.app-shell .hdr-update",
                       "html body .project-tab-close",
                       "html body .switch::before"):
            self.assertIn(needle, theme)

    def test_mono_stack_tokenised(self):
        for name in ("ui/styles.css", "ui/app-shell.css",
                     "ui/workspace.html", "ui/inspector.html",
                     "ui/app.html"):
            self.assertNotIn("ui-monospace", read(name), name)


if __name__ == "__main__":
    unittest.main()
