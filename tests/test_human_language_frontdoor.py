"""Human-language front door (lane A, 22 Dec 2026).

Index is a human front door (one sentence, one main CTA to the
App), the wizard/settings face uses plain words, and research
jargon lives only in closed technical-detail blocks. The
background-helper opt-in stays born OFF with no pre-checked
consent, and the stop control stays findable by name.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def visible(html):
    """Rough visible text: drop scripts/styles/closed details."""
    html = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    html = re.sub(r"<style.*?</style>", " ", html, flags=re.S)
    html = re.sub(r"<details.*?</details>", " ", html, flags=re.S)
    html = re.sub(r"<[^>]+>", " ", html)
    return " ".join(html.split())


JARGON = ("blackboard", "consensus", "executor diff", "organism",
          "daemon", "connector consent", "scopes and hosts",
          "GoalStore", "IdeaStore", "FeedStore", "tick")


class IndexFrontDoor(unittest.TestCase):
    def test_one_sentence_and_one_main_cta(self):
        html = read("ui/index.html")
        self.assertIn("MotherShip is your AI helper on this",
                      html)
        self.assertIn('class="front-cta-main" href="app.html"',
                      html)
        self.assertIn(">Open the app</a>", html)
        # Exactly one primary CTA on the face.
        self.assertEqual(html.count("front-cta-main"), 1)

    def test_nav_labels_match_other_pages(self):
        html = read("ui/index.html")
        for label in ("Overview", "App", "Feed", "Editor",
                      "Past work", "Proof", "Memory", "Usage",
                      "Progress"):
            self.assertIn(f">{label}</a>", html, label)

    def test_jargon_off_the_face(self):
        face = visible(read("ui/index.html")).lower()
        for term in JARGON:
            self.assertNotIn(term.lower(), face, term)
        # Technical names still exist, in closed detail only.
        self.assertIn("Technical names", read("ui/index.html"))

    def test_section_tabs_icon_plus_word(self):
        html = read("ui/index.html")
        for word in ("At a glance", "Shared notes", "Agreement",
                     "File changes"):
            self.assertIn(
                f'<span class="seg-label">{word}</span>', html)


class AppWizardFace(unittest.TestCase):
    def test_wizard_plain_words(self):
        html = read("ui/app.html")
        for needle in ("Choose what MotherShip may use",
                       "Review, chat channels, background helper",
                       "Keep watch between chats?",
                       "Nothing is on yet"):
            self.assertIn(needle, html)
        face = visible(html).lower()
        for term in ("wake the organism", "connector consent:",
                     "granted scopes", "proactive daemon",
                     "tick now", "re-arm"):
            self.assertNotIn(term, face, term)

    def test_optin_born_off_no_prechecked(self):
        html = read("ui/app.html")
        self.assertIn('id="wizard-organism-on" '
                      'aria-pressed="false"', html)
        self.assertIn('id="wizard-organism-off" '
                      'aria-pressed="true"', html)
        self.assertIn("starts OFF", html)
        self.assertIn("Background helper is OFF", html)
        js = read("ui/mothership-app.js")
        self.assertIn("proactive_daemon:false", js)
        self.assertNotIn("proactive_daemon:true", js)

    def test_stop_control_findable_with_word(self):
        html = read("ui/app.html")
        self.assertIn('id="proactive-kill"', html)
        self.assertIn("Stop background helper now (kill switch)",
                      html)
        self.assertIn(">Stop now</span>", html)
        self.assertIn(">Check now</span>", html)
        self.assertIn(">Allow again</span>", html)

    def test_i18n_id_for_new_face_strings(self):
        js = read("ui/mothership-app.js")
        for needle in ('wizardOrganismTitle:"Berjaga di antara '
                       'obrolan?"',
                       'proactiveTitle:"Pembantu latar"',
                       'tickNow:"Periksa sekarang"',
                       'organismKillShort:"Hentikan sekarang"',
                       'organismRearmShort:"Izinkan lagi"',
                       'blackboardTitle:"Catatan bersama"',
                       'organismKillShort:"Stop now"',
                       'organismRearmShort:"Allow again"'):
            self.assertIn(needle, js, needle)


class FeedFace(unittest.TestCase):
    def test_tabs_and_actions_carry_words(self):
        html = read("ui/feed.html")
        for word in ("Feed", "Ideas", "Decide", "More"):
            self.assertIn(
                f'<span class="seg-label">{word}</span>', html)
        for word in ("Proof", "Useful", "Save"):
            self.assertIn(
                f'<span class="btn-label">{word}</span>', html)

    def test_hint_matches_button_and_empty_state_acts(self):
        html = read("ui/feed.html")
        self.assertIn("Tap <strong>Proof</strong>", html)
        self.assertIn('id="saved-empty"', html)
        self.assertIn("Nothing saved yet", html)


if __name__ == "__main__":
    unittest.main()
