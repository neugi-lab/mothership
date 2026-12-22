"""Human-language face for ui/workspace.html (22 Des 2026).

Rangga: inner pages in human language, little text, jargon
folded away. The recorded-claims workspace keeps every id,
data value and behaviour; only face labels change. Lab detail
(caps rows, image-region coordinates) sits in closed
<details>, the face carries a one-line summary, and the
recorded/demo honesty stays short: saved example, not live.
"""
import base64
import hashlib
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui" / "workspace.html").read_text(encoding="utf-8")
STATIC = re.sub(r"<script.*?</script>", "", HTML, flags=re.S)
STATIC = re.sub(r"<style.*?</style>", "", STATIC, flags=re.S)


class HumanFaceTest(unittest.TestCase):
    def test_honesty_short_and_present(self):
        self.assertIn("Saved example, not live", HTML)
        self.assertIn("Demo example, not live", HTML)
        self.assertIn("saved example, not live", HTML)

    def test_face_labels_human(self):
        for label in ("Checked claims", "tap for proof",
                      "Who did the work", "What changed",
                      "About this example", "Past run",
                      "Plan → Check → Fix"):
            self.assertIn(label, STATIC, label)
        # Badge tiers read as outcomes; data values unchanged.
        self.assertIn(
            'BADGE_LABEL={approved:"Checked",applied:"Used",'
            'quarantined:"Held back","not approved":"Rejected"}',
            HTML)
        self.assertIn(
            'filters=["all","approved","not approved",'
            '"applied","quarantined"]', HTML)

    def test_jargon_off_the_face(self):
        for jargon in ("Blackboard", "Executor diff",
                       "Evidence log", "Shared context",
                       "click proof", "Consensus:",
                       "Payload label", "Recorded claim",
                       "Cruiser", "Frigate", "Orchestrate",
                       "Explorer"):  # data-view id stays
            self.assertNotIn(jargon, STATIC, jargon)

    def test_one_human_name_set_and_saved_example(self):
        # Visual QA 22 Dec 2026: switch matches the editor,
        # side panel is Files, footer names the Code editor,
        # and the run id face is a human summary (raw label
        # only in tooltips).
        for name, sub in (("Code", "edit files"),
                          ("Preview", "describe it"),
                          ("Team", "agents help")):
            self.assertIn(
                f'<span class="mode-name">{name}</span>'
                f'<small class="mode-sub">{sub}</small>',
                STATIC, name)
        self.assertIn('<span id="side-title">Files</span>',
                      STATIC)
        self.assertIn("Your real files are in the Code "
                      "editor.", STATIC)
        self.assertIn('crumb:"Saved example"', HTML)
        self.assertIn(
            '$("run-label").textContent="Saved example";',
            HTML)
        self.assertIn("<strong>Saved example</strong>", HTML)
        self.assertNotIn('crumb:"claim "', HTML)
        self.assertNotIn('"Past run: "+data.run_label', HTML)
        # Claim suffix off the face here too.
        self.assertIn("const claimFace=", HTML)
        self.assertIn("${esc(claimFace(c.text))}", HTML)

    def test_lab_detail_folded_closed(self):
        # Caps rows live inside a closed details; no open attr.
        m = re.search(
            r'<details class="lab-details"><summary>'
            r'How checking works</summary>'
            r'<div class="caps" id="caps"></div></details>',
            HTML)
        self.assertIsNotNone(m)
        self.assertNotIn('<details class="lab-details" open',
                         HTML)
        # Image-region coordinates folded too.
        self.assertIn(
            "'<details class=\"lab-details\"><summary>"
            "Technical details</summary>region x '", HTML)
        # One-line face summary above the fold.
        self.assertIn('<p class="face-summary" '
                      'id="caps-summary"></p>', HTML)
        self.assertIn('" claims checked"', HTML)

    def test_empty_states_one_action(self):
        for text in (
                "Pick a claim above to see its proof.",
                "Nothing matches. Clear the search to see "
                "everything.",
                "No claims here. Pick All above to see "
                "every claim.",
                "Nothing was changed in this example.",
                "No helpers in this example."):
            self.assertIn(text, HTML, text)

    def test_ids_and_wiring_kept(self):
        for el_id in ("claims", "claims-heading", "evidence",
                      "image-evidence", "diffs", "diff-file",
                      "caps", "agents", "agents-count",
                      "filters", "term", "problems",
                      "consensus-label", "data-kind",
                      "run-label", "payload-label",
                      "composer-kind", "prompt", "send"):
            self.assertIn(f'id="{el_id}"', HTML, el_id)
        self.assertIn("data-accept-for", HTML)
        self.assertIn("openedEvidence", HTML)

    def test_inline_script_matches_csp(self):
        scripts = re.findall(r"<script>(.*?)</script>",
                             HTML, re.S)
        self.assertEqual(len(scripts), 1)
        digest = base64.b64encode(hashlib.sha256(
            scripts[0].encode()).digest()).decode()
        self.assertIn(f"'sha256-{digest}'", HTML)


if __name__ == "__main__":
    unittest.main()
