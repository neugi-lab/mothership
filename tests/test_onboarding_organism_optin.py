"""First-run organism opt-in (v0.10.22): explicit, born OFF.

The wizard asks once; Settings keeps the same toggle. No
pre-ticked consent, preview never claims a saved choice.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class OnboardingOrganismOptin(unittest.TestCase):
    def test_wizard_asks_explicitly_with_both_choices(self):
        html = read("ui/app.html")
        for needle in ('id="wizard-organism-on"',
                       'id="wizard-organism-off"',
                       'id="wizard-organism-state"',
                       # Lane A 22 Dec: human label, same opt-in.
                       "Keep watch between chats?",
                       "Turn on background helper",
                       "Keep it off",
                       "quietly check for things worth your "
                       "attention between chats",
                       "starts OFF",
                       "Settings, Background helper"):
            self.assertIn(needle, html)
        # Born OFF: off choice pressed, on choice not.
        self.assertIn('id="wizard-organism-on" '
                      'aria-pressed="false"', html)
        self.assertIn('id="wizard-organism-off" '
                      'aria-pressed="true"', html)

    def test_default_off_everywhere_and_settings_kept(self):
        from mothership_gateway.settings import (
            SETTINGS_SCHEMA as SETTINGS)
        self.assertIs(
            SETTINGS["proactive_daemon"]["default"], False)
        js = read("ui/mothership-app.js")
        self.assertIn("proactive_daemon:false", js)
        self.assertNotIn("proactive_daemon:true", js)
        # Settings toggle remains the same one setting.
        # Lane A 22 Dec: jargon dropped from the label face.
        self.assertIn(
            '{key:"proactive_daemon",label:"Background '
            'helper"', js)

    def test_choice_persists_same_setting_preview_honest(self):
        js = read("ui/mothership-app.js")
        self.assertIn("async function chooseOrganism(on)", js)
        self.assertIn(
            'persistSetting("proactive_daemon")', js)
        self.assertIn("wizardOrganismPreviewState", js)
        self.assertIn("chooseOrganism(true)", js)
        self.assertIn("chooseOrganism(false)", js)
        # Failed save reverts; demo resets to OFF.
        self.assertIn(
            "state.settings.proactive_daemon=prev", js)
        self.assertIn(
            "state.settings.proactive_daemon=false", js)

    def test_i18n_both_languages(self):
        js = read("ui/mothership-app.js")
        for key in ("wizardOrganismTitle",
                    "wizardOrganismHint",
                    "wizardOrganismOn",
                    "wizardOrganismOff",
                    "wizardOrganismOnState",
                    "wizardOrganismOffState",
                    "wizardOrganismPreviewState"):
            self.assertGreaterEqual(js.count(key), 2, key)
        self.assertIn("Berjaga di antara obrolan?", js)
        self.assertIn("Biarkan mati", js)


if __name__ == "__main__":
    unittest.main()
