"""Settings fold + proof canon (Rangga all-pages verdict).

Settings non-daily cards fold closed, search lifts the
matching card/key field; proof pages share one surface
vocabulary; wizard step 2 folds Later; editor mobile
sheets never cover the header. PARTIAL, not pushed.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"


def read(name):
    return (UI / name).read_text(encoding="utf-8")


class SettingsFoldTest(unittest.TestCase):
    def test_cards_fold_closed_daily_stays_open(self):
        js = read("mothership-app.js")
        self.assertIn("function foldSettingsCards()", js)
        self.assertIn('det.className="settings-fold"', js)
        self.assertIn("if(i===0)", js)
        self.assertNotIn("det.open=true;\n    card.before", js)
        css = read("app-shell.css")
        self.assertIn(".settings-fold>summary", css)
        self.assertIn("min-height:44px", css)

    def test_search_lifts_card_and_key_field(self):
        js = read("mothership-app.js")
        # Folded cards stay findable via textContent.
        self.assertIn("card.textContent.toLowerCase()", js)
        self.assertIn("settingsLiftTimer", js)
        self.assertIn("[data-vault-key]", js)
        self.assertIn('scrollIntoView({block:"center"', js)
        self.assertIn("search-lift", read("app-shell.css"))

    def test_jump_chips_open_fold(self):
        js = read("mothership-app.js")
        self.assertIn('closest(".settings-fold")', js)
        self.assertIn("fold.open=true", js)


class ProofCanonTest(unittest.TestCase):
    def test_one_surface_vocabulary(self):
        js = read("mothership-app.js")
        for name in ('"editor.html":"Editor"',
                     '"workspace.html":"Past work"',
                     '"inspector.html":"Proof"',
                     '"meter.html":"Usage"',
                     '"v050.html":"Progress"'):
            self.assertIn(name, js)
        for stale in ('"editor.html":"Workspace IDE"',
                      '"inspector.html":"Evidence inspector"',
                      '"meter.html":"Meter"',
                      '"v050.html":"Measured leaps"'):
            self.assertNotIn(stale, js)

    def test_meter_human_and_honest_cost(self):
        meter = read("meter.html")
        self.assertNotIn("Run meter", meter)
        self.assertNotIn("call(s)", meter)
        self.assertIn("cost known for", meter)
        self.assertIn("Every call (", meter)

    def test_progress_folds_walls_minority_open(self):
        v050 = read("v050.html")
        self.assertIn("never collapsed", v050)
        self.assertIn('id="ledger-fold"', v050)
        self.assertIn('id="contested-fold"', v050)
        self.assertIn("Memories that replace older ones", v050)
        self.assertNotIn("Measured leaps", v050)

    def test_in_frame_no_double_chrome(self):
        self.assertIn("in-frame", read("theme.js"))
        self.assertIn("html.in-frame .ms-proof-header",
                      read("styles.css"))


class WizardEditorTest(unittest.TestCase):
    def test_wizard_step2_later_fold(self):
        js = read("mothership-app.js")
        self.assertIn("wizardLaterSummary", js)
        self.assertIn('class="wizard-later"', js)
        self.assertIn("wizardReady", js)

    def test_editor_mobile_sheets_below_header(self):
        editor = read("editor.html")
        self.assertIn("body.side-open .side{top:96px", editor)
        self.assertIn("body.panel-open .panel{top:96px", editor)
        self.assertIn(".brand{max-width:52vw", editor)


if __name__ == "__main__":
    unittest.main()
