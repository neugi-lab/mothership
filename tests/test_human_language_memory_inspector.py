"""Human-language face for Memory + Evidence/approvals.

22 Dec 2026 (Rangga): little text on the face, human words;
technical terms (seed export, decay, superseded, verbatim,
blackboard, planner/reviewer/critic, payload, consensus,
ex-ante/ex-post, hindsight leakage, token counts in the
millions) live in closed <details> or data-tip tooltips.
Recorded/sample honesty stays, short. Function, ids, data
values and APIs are unchanged: only display labels moved.

EN face strings below are the frame-dictionary keys the
integrator adds to I18N.frame in mothership-app.js (one
dictionary owner; these pages hold no second dictionary).
ID pairs are pinned in ID_FACE so the dictionary lane can
copy them verbatim; until then ID falls back to the EN face
for the new strings, while reused keys (Memory, Proof,
Evidence, At a glance) already translate.
"""
import base64
import hashlib
import pathlib
import re
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MEMORY = (ROOT / "ui/memory.html").read_text(encoding="utf-8")
INSPECTOR = (ROOT / "ui/inspector.html").read_text(
    encoding="utf-8")

# EN face -> ID face for the integrator's I18N.frame entries.
# Memory itself stays on the existing Memory -> Memori entry;
# renaming that value to Ingatan is an app-wide dictionary
# decision, not a per-page label.
ID_FACE = {
    "Evidence and approvals": "Bukti dan persetujuan",
    "Sample data": "Data contoh",
    "Sample data until you refresh from this machine.":
        "Data contoh sampai kamu segarkan dari mesin ini.",
    "Sample memories from 13 Dec 2026, not yours. "
    "Versions inside are sample history, not the current "
    "version. Read-only.":
        "Memori contoh dari 13 Des 2026, bukan milikmu. "
        "Versi di dalam adalah sejarah contoh, bukan versi "
        "sekarang. Hanya-baca.",
    "Memories in use": "Memori yang dipakai",
    "Replaced memories": "Memori yang digantikan",
    "Technical details": "Detail teknis",
    "Live, from this machine": "Live, dari mesin ini",
    "Recorded past run below until you refresh.":
        "Run lalu terekam di bawah sampai kamu segarkan.",
    "Who did what": "Siapa mengerjakan apa",
    "Checked points, tap one for proof":
        "Poin yang diperiksa, ketuk satu untuk buktinya",
    "Earlier decision, checked again":
        "Keputusan lama, diperiksa lagi",
    "Facts that mattered most, tap for the exact quote":
        "Fakta paling menentukan, ketuk untuk kutipan persisnya",
    "Facts learned later": "Fakta yang diketahui belakangan",
    "What changed, before and after":
        "Yang berubah, sebelum dan sesudah",
    "search memories\u2026": "cari memori\u2026",
    "Pick a memory to see the exact words behind it.":
        "Pilih memori untuk melihat kata persis di baliknya.",
    "Tap a memory to see the exact words it came from. "
    "Replaced and archived memories stay visible. Nothing "
    "is quietly overwritten or deleted.":
        "Ketuk memori untuk melihat kata persis asalnya. "
        "Memori yang digantikan dan terarsip tetap terlihat. "
        "Tidak ada yang ditimpa atau dihapus diam-diam.",
    "NeuGI MotherShip v0.10.24. Sample data, honestly "
    "labelled.":
        "NeuGI MotherShip v0.10.24. Data contoh, berlabel jujur.",
    "Sample data (seed export, 2026-12-13), not your "
    "memories. Replaced means superseded; decay is how fresh "
    "a memory still is; proof quotes are verbatim. Refresh "
    "the sample with":
        "Data contoh (seed export, 2026-12-13), bukan memorimu. "
        "Digantikan berarti superseded; decay adalah seberapa "
        "segar memori itu; kutipan bukti bersifat verbatim. "
        "Segarkan contohnya dengan",
    "Agreement: loading\u2026": "Kesepakatan: memuat\u2026",
    "Past run: loading\u2026": "Run lalu: memuat\u2026",
    "Loading\u2026": "Memuat\u2026",
    "Checked points": "Poin yang diperiksa",
    "Filter checked points": "Saring poin yang diperiksa",
    "Connect in the App, then refresh. Your real approvals "
    "and tasks appear here. Below stays a recorded past run.":
        "Sambungkan di Aplikasi, lalu segarkan. Persetujuan "
        "dan tugas aslimu muncul di sini. Di bawah tetap run "
        "lalu terekam.",
    "Pick a point to see the exact words behind it.":
        "Pilih poin untuk melihat kata persis di baliknya.",
    "Pick a fact to see its exact quote and source.":
        "Pilih fakta untuk melihat kutipan dan sumber persisnya.",
    "What changed": "Yang berubah",
    "NeuGI MotherShip v0.10.24. Recorded past run. Accepting "
    "a change here applies nothing.":
        "NeuGI MotherShip v0.10.24. Run lalu terekam. "
        "Menerima perubahan di sini tidak menerapkan apa pun.",
}

FACE_JARGON = (
    "Seed export", "verbatim", "Superseded", "decay",
    "Blackboard", "Counterfactual", "Executor diff",
    "Payload label", "Consensus:", "Pivotal facts",
    "leakage facts", "Memory Inspector",
    "Evidence inspector</span>", "Audit summary",
)


def static_face(html):
    """Visible static text: no script/style, no closed
    details content (the summary label itself stays)."""
    face = re.sub(r"<style.*?</style>", "", html, flags=re.S)
    face = re.sub(r"<script.*?</script>", "", face, flags=re.S)
    face = re.sub(
        r"(<details[^>]*>\s*<summary>.*?</summary>).*?</details>",
        r"\1</details>", face, flags=re.S)
    return face


class MemoryFace(unittest.TestCase):
    def test_human_face_short_and_honest(self):
        face = static_face(MEMORY)
        for text in ("<h2>Memory</h2>",
                     'class="ms-status">Sample data</span>',
                     "Sample memories from 13 Dec 2026, "
                     "not yours. Versions inside are sample "
                     "history, not the current version. "
                     "Read-only.",
                     "Tap a memory to see the exact words "
                     "it came from.",
                     "Replaced and archived memories stay "
                     "visible.",
                     "<h3 id=\"summary-title\">At a glance</h3>",
                     'aria-label="Memories in use"',
                     'aria-label="Replaced memories"',
                     "Pick a memory to see the exact words "
                     "behind it.",
                     "<summary>Technical details</summary>"):
            self.assertIn(text, face)

    def test_jargon_only_in_closed_details_or_tooltip(self):
        face = static_face(MEMORY)
        for word in FACE_JARGON:
            self.assertNotIn(word, face, word)
        # The technical words still exist, behind the fold.
        details = re.search(
            r"<details>.*?</details>", MEMORY, re.S).group(0)
        for word in ("seed export", "superseded", "decay",
                      "verbatim"):
            self.assertIn(word, details)
        # Dynamic face maps status to human words; raw
        # status/kind/decay ride in data-tip / details only.
        self.assertIn(
            'STATUS_FACE = {active: "In use", '
            'superseded: "Replaced"', MEMORY)
        self.assertIn('"Technical: status "', MEMORY)
        self.assertIn("technicalDetails(technical)", MEMORY)
        self.assertNotIn('"(decay "', MEMORY)
        self.assertNotIn('"Origin session " +\n      " · stored"',
                         MEMORY.split("showProof")[1]
                         .split("technical = [")[0])

    def test_function_ids_and_data_values_unchanged(self):
        for value in ("all", "active", "superseded",
                      "archived"):
            self.assertIn(
                f'data-status-filter="{value}"', MEMORY)
        for element_id in ("summary", "summary-body",
                           "memory-search", "memories",
                           "proof", "proof-title",
                           "memory-source-label"):
            self.assertIn(f'id="{element_id}"', MEMORY)
        for hook in ("neugi-proof-live", "data-proof-refresh",
                     "data-proof-live-status",
                     "window.NEUGI_MEMORY", "mem.decay_score",
                     "mem.superseded_by", "cit.quote_sha256"):
            self.assertIn(hook, MEMORY)


class InspectorFace(unittest.TestCase):
    def test_human_face_short_and_recorded_honest(self):
        face = static_face(INSPECTOR)
        for text in ("Evidence and approvals",
                     'class="ms-status">Recorded run</span>',
                     "Live, from this machine",
                     "Below stays a recorded past run.",
                     "<h2>Who did what</h2>",
                     "Checked points, tap one for proof",
                     "Earlier decision, checked again",
                     "Facts that mattered most, tap for the "
                     "exact quote",
                     "Facts learned later",
                     "What changed, before and after",
                     "<summary>Technical details</summary>",
                     "Recorded past run: accepting here "
                     "changes nothing."):
            self.assertIn(text, face if "accepting" not in text
                          else INSPECTOR)

    def test_jargon_only_in_closed_details_or_tooltip(self):
        face = static_face(INSPECTOR)
        for word in FACE_JARGON:
            self.assertNotIn(word, face, word)
        # Roles, badges and verdicts render human words;
        # planner/reviewer/critic and the raw codes stay in
        # closed details / data-tip.
        for text in ('Planner:"Planned it"',
                     'Reviewer:"Checked it"',
                     'Critic:"Questioned it"',
                     'Executor:"Did the work"',
                     'approved:"Agreed"', 'applied:"Used"',
                     'quarantined:"Held back"',
                     '"not approved":"Not agreed"',
                     'allow:"Allow"', 'deny:"Refuse"',
                     'escalate:"Ask a person"',
                     ">Later facts would change it</span>",
                     ">Fair at the time</span>",
                     '"Technical: "+String(c.text',
                     '", blackboard claim, badge "',
                     '"Technical: consensus "'):
            self.assertIn(text, INSPECTOR)
        # Claim rows drop the "(role, tier X)" suffix from
        # the face; full text rides in the row tooltip.
        self.assertIn("const claimFace=", INSPECTOR)
        self.assertIn("${esc(claimFace(c.text))}", INSPECTOR)
        self.assertIn("esc(claimFace(c.text))", INSPECTOR)
        # No repeated run/data-kind line on every row.
        self.assertNotIn("click for evidence", INSPECTOR)
        self.assertNotIn('>Run: ${esc(data.run_label)}',
                         INSPECTOR)

    def test_function_ids_and_data_values_unchanged(self):
        for element_id in ("proof-live-items", "run-label",
                           "data-kind", "consensus-label",
                           "payload-label", "roles", "filters",
                           "rows", "evidence", "hint",
                           "image-evidence", "audit-badges",
                           "audit-label", "audit-verdicts",
                           "audit-pivotal", "audit-leakage",
                           "audit-evidence", "audit-notes",
                           "diffs"):
            self.assertIn(f'id="{element_id}"', INSPECTOR)
        for hook in ("data-proof-refresh", "data-accept-for",
                     ">Accept</button>",
                     'const filters=["all","approved",'
                     '"not approved","applied","quarantined"]',
                     "normalizeAudit(raw.decision_audit)",
                     "window.MOTHERSHIP_INSPECTOR_DATA",
                     "rawMain.total_tokens"):
            self.assertIn(hook, INSPECTOR)

    def test_token_count_humanised_in_closed_details(self):
        # The millions figure never sits on the face: it is
        # appended to the closed technical-details payload,
        # humanised first, exact second.
        self.assertIn("humanTokens(rawMain.total_tokens)",
                      INSPECTOR)
        self.assertIn('" million tokens"', INSPECTOR)
        face = static_face(INSPECTOR)
        self.assertNotIn("3619221", face)
        self.assertNotIn("million tokens", face)

    @unittest.skipUnless(shutil.which("node"),
                         "node not available")
    def test_human_tokens_and_dates_execute(self):
        fn = re.search(
            r"function humanTokens\(n\)\{.*?\n\}",
            INSPECTOR, re.S).group(0)
        date_fn = re.search(
            r"function humanDate\(iso\) \{.*?\n  \}",
            MEMORY, re.S).group(0)
        script = (
            fn + "\n" + date_fn + "\n"
            "console.log([humanTokens(3619221),"
            "humanTokens(1182039),humanTokens(42000),"
            "humanTokens(7),humanTokens(undefined),"
            "humanDate('2026-12-13T02:57:13Z'),"
            "humanDate('')].join('|'));\n")
        out = subprocess.run(
            ["node", "-e", script], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=30, check=True).stdout.strip()
        self.assertEqual(
            out,
            "about 3.6 million tokens|"
            "about 1.2 million tokens|"
            "about 42 thousand tokens|7 tokens||"
            "13 Dec 2026|date unknown")


class SharedGuards(unittest.TestCase):
    def test_csp_hash_matches_inline_script(self):
        for name, html in (("memory", MEMORY),
                           ("inspector", INSPECTOR)):
            scripts = re.findall(
                r"<script>(.*?)</script>", html, re.S)
            self.assertEqual(len(scripts), 1, name)
            digest = base64.b64encode(hashlib.sha256(
                scripts[0].encode()).digest()).decode()
            self.assertIn(f"'sha256-{digest}'", html, name)

    def test_id_face_pairs_are_complete(self):
        pages = " ".join((MEMORY + INSPECTOR).split())
        for en, id_text in ID_FACE.items():
            self.assertTrue(id_text.strip(), en)
            self.assertNotEqual(en, id_text, en)
            self.assertIn(" ".join(en.split()), pages, en)


if __name__ == "__main__":
    unittest.main()
