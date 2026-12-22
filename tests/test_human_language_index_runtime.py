"""Human-language index runtime cards (lane E, 22 Dec 2026).

The static index face went plain in lane A; this pins the
runtime-rendered face from ui/app.js + ui/data.js: summary
cards, role cards, the recorded-run label, shared-note list
and detail, agreement cards/table badges, and file-change
rows. Technical names survive only in closed detail blocks
and tooltips; the recorded data itself stays verbatim, so
the honest saved-example label and numbers never drift.
"""
import json
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Jargon that must not appear in a face string literal.
JARGON = ("consensus", "blackboard", "executor",
          "proof-carrying", "tier", "planner", "reviewer",
          "critic", "region", "citation", "verbatim",
          "quarantined", "multimodal", "prompt tokens")

# Literals allowed to carry jargon: internal ids/view names
# (never shown) and the closed technical-detail line.
ALLOWED = {
    "planner", "reviewer", "critic", "executor",
    "blackboard", "consensus",
    "consensus-summary", "#consensus-table tbody",
    " · tier ", " · citation ", " · region ",
    "region-box",
}


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def literals(js):
    return re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', js)


class RuntimeFaceStrings(unittest.TestCase):
    def test_no_jargon_in_face_literals(self):
        for lit in literals(read("ui/app.js")):
            if lit in ALLOWED:
                continue
            low = lit.lower()
            for term in JARGON:
                self.assertNotIn(
                    term, low,
                    f"{term!r} on the face in {lit!r}")

    def test_summary_cards_human(self):
        js = read("ui/app.js")
        for needle in ("tokens used by the three helpers",
                       "steps the helpers agreed on",
                       " kept / ",
                       " turned away",
                       "shared notes, each with proof",
                       "notes that point to part of a picture",
                       "shared notes kept",
                       "shared notes turned away"):
            self.assertIn(needle, js, needle)

    def test_role_cards_human_names(self):
        js = read("ui/app.js")
        for needle in ('planner: "Planned it"',
                       'reviewer: "Checked it"',
                       'critic: "Questioned it"',
                       'executor: "Did the work"',
                       '"Show the file changes"',
                       '"Show shared notes: "',
                       # technical name kept, tooltip only
                       '"Technical name: " + role.name'):
            self.assertIn(needle, js, needle)

    def test_saved_example_label_honest_and_short(self):
        js = read("ui/app.js")
        self.assertIn("Saved example: a recorded run with ",
                      js)
        self.assertIn("made-up test data", js)
        self.assertIn("No account or key needed.", js)
        # Full recorded label stays, closed detail only.
        self.assertIn('"About this recorded run"', js)
        self.assertIn("data.label.replace", js)

    def test_notes_and_detail_human(self):
        js = read("ui/app.js")
        for needle in ("No notes match. Clear the search or "
                       "pick another helper.",
                       "points to part of a picture",
                       "from the source text",
                       "quote matches the source exactly",
                       "The exact quote it rests on:",
                       "Where it sits in the source "
                       "(highlighted):",
                       "The picture, with the part it "
                       "points to highlighted:",
                       '"Technical details"'):
            self.assertIn(needle, js, needle)

    def test_agreement_and_diff_badges_human(self):
        js = read("ui/app.js")
        for needle in ('confirm: "Confirmed"',
                       '"Agreed" : "Not agreed"',
                       '"Written to files" : "Held back"',
                       '"(nothing yet)"'):
            self.assertIn(needle, js, needle)


class RecordedDataUntouched(unittest.TestCase):
    def data(self):
        m = re.search(r"=\s*(\{.*\})\s*;?\s*$",
                      read("ui/data.js"), re.S)
        return json.loads(m.group(1))

    def test_numbers_and_label_verbatim(self):
        d = self.data()
        self.assertEqual(d["consensus"]["approved"], 40)
        self.assertEqual(d["consensus"]["total"], 40)
        self.assertEqual(
            d["consensus"]["blackboard_accepted"], 80)
        self.assertEqual(
            d["consensus"]["blackboard_rejected"], 0)
        self.assertEqual(
            d["consensus"]["blackboard_region_entries"], 56)
        self.assertIn("Recorded live run", d["label"])
        self.assertIn("Synthetic", d["label"])
        self.assertEqual(
            [r["name"] for r in d["roles"]],
            ["Planner", "Reviewer", "Critic", "Executor"])


if __name__ == "__main__":
    unittest.main()
