"""Lane F2 (audit sisa 20 Dec 2026): prose redaction, docs
references, Snap/voice honesty, placeholder connector seam,
sample cards, a11y/i18n leftovers. PARTIAL, no push."""
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


def _j(*parts):
    return "".join(parts)


class ProseRedaction(unittest.TestCase):
    BENIGN = [
        "claude-sonnet-4-5", "claude-opus-4", "qwen3-235b",
        "qwen3-235b-a22b-instruct",
        "model: claude-sonnet-4-5 is fast",
        "tokens: 1000", "tokens: 1,000",
        "input tokens: 500 output tokens: 200",
        "auth token expires tomorrow",
        "token expires in 5 minutes",
        "the auth token expired",
    ]

    def test_benign_prose_survives_all_wrappers(self):
        from injection_defense import redact_secrets as r1
        from mothership_compaction import redact_secrets as r2
        from mothership_coding._common import (
            redact_secrets as r3)
        for s in self.BENIGN:
            self.assertEqual(r1(s), s, s)
            self.assertEqual(r2(s)[0], s, s)
            self.assertEqual(r3(s), s, s)

    def test_real_secrets_still_die(self):
        from injection_defense import redact_secrets as r
        secret = _j("sk-", "dummy1234567890abcdefghij")
        cases = [
            ("api_key=" + secret, secret),
            # Model name in secret-label value position dies.
            ("api_key = claude-sonnet-4-5",
             "claude-sonnet-4-5"),
            ("token=claude-opus-4", "claude-opus-4"),
            ("tokens: " + _j("abcdef1234567890", "abcdef1234"),
             "abcdef1234567890"),
            ("auth token: " + _j("abcdef1234567890", "abcdef"),
             "abcdef1234567890"),
            (_j("pass", "word: correct horse battery staple"),
             "correct horse"),
        ]
        for text, needle in cases:
            self.assertNotIn(needle, r(text), text)

    def test_mixed_line_both_directions(self):
        from injection_defense import redact_secrets as r
        secret = _j("sk-", "dummy1234567890abcdefghij")
        out = r("model claude-sonnet-4-5 api_key=" + secret
                + " tokens: 1000, auth token expires tomorrow")
        self.assertIn("claude-sonnet-4-5", out)
        self.assertIn("tokens: 1000", out)
        self.assertIn("auth token expires tomorrow", out)
        self.assertNotIn(secret, out)


class DocsReferences(unittest.TestCase):
    # User-file / format names, not shipped docs.
    GENERIC = {"AGENTS.md", "CLAUDE.md", "GEMINI.md",
               "SKILL.md"}
    # Recorded sample diff data, not a docs reference.
    SAMPLE = {"docs/example.md"}

    def _refs(self):
        pat = re.compile(
            r"(?:docs/[A-Za-z0-9_./-]+\.md"
            r"|[A-Z][A-Z0-9_-]+\.md"
            r"|executor\.md)")
        shipped = []
        for p in ROOT.rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith(("tests/", "examples/")):
                continue
            shipped.append(p)
        shipped += list((ROOT / "ui").glob("*.html"))
        # Recorded sample data (*-data.js, data.js) names
        # files from the recorded run, not shipped docs.
        shipped += [p for p in (ROOT / "ui").glob("*.js")
                    if not p.name.endswith("-data.js")
                    and p.name != "data.js"]
        shipped += [ROOT / "README.md"]
        shipped += list((ROOT / "docs").glob("*.md"))
        for p in shipped:
            text = p.read_text(encoding="utf-8",
                               errors="replace")
            for ref in pat.findall(text):
                yield p, ref

    def test_every_docs_reference_exists(self):
        missing = []
        for p, ref in self._refs():
            if ref in self.GENERIC or ref in self.SAMPLE:
                continue
            candidates = [ROOT / ref, ROOT / "docs" / ref,
                          p.parent / ref]
            if not any(c.is_file() for c in candidates):
                missing.append(
                    f"{p.relative_to(ROOT)}: {ref}")
        self.assertEqual(missing, [])

    def test_experimental_doc_matches_registry(self):
        from mothership_gateway.settings import (
            SETTINGS_SCHEMA)
        doc = read("docs/EXPERIMENTAL-FEATURES.md")
        for key, spec in SETTINGS_SCHEMA.items():
            if key.startswith("experimental_"):
                self.assertIn(key, doc)
                self.assertIn(spec["label"], doc)
                self.assertTrue(spec["wired"] in doc, key)


class SnapVoiceHonesty(unittest.TestCase):
    def test_snap_not_claimed_local(self):
        for f in ("README.md", "docs/ARCHITECTURE.md"):
            text = read(f)
            self.assertNotIn("fast path locally", text, f)
            self.assertNotIn("fast local routing", text, f)
            self.assertTrue("docs/SNAP.md" in text, f)
        snap = " ".join(read("docs/SNAP.md").split())
        self.assertTrue("remote" in snap)
        self.assertTrue(
            "deterministic fallback for every reflex" in snap)
        self.assertTrue("api.subq.ai" in snap)

    def test_voice_pack_not_distributed(self):
        for f in ("README.md", "docs/USAGE.md",
                  "docs/ARCHITECTURE.md",
                  "docs/EXPERIMENTAL-FEATURES.md"):
            text = " ".join(read(f).split())
            self.assertTrue("not distributed" in text, f)
            self.assertTrue("browser" in text.lower(), f)
        usage = " ".join(read("docs/USAGE.md").split())
        self.assertTrue("public path today" in usage)


class PlaceholderConnectorSeam(unittest.TestCase):
    def test_backend_refuses_enable_and_asks_no_key(self):
        from mothership_gateway.settings import (
            ConnectorCatalog, SettingsError)
        with tempfile.TemporaryDirectory() as tmp:
            cat = ConnectorCatalog(pathlib.Path(tmp))
            cards = {c["name"]: c for c in cat.cards()}
            for name in ("email", "calendar",
                         "media_generation"):
                card = cards[name]
                self.assertTrue(card["placeholder"], name)
                self.assertFalse(card["needs_key"], name)
                self.assertIn("seam only", card["wiring"],
                              name)
                with self.assertRaises(SettingsError):
                    cat.enable(name)

    def test_ui_offers_no_enable_or_key_for_seam(self):
        js = read("ui/mothership-app.js")
        self.assertTrue("seam, not connected" in js)
        self.assertTrue("no key to paste" in js)
        for name in ("email", "calendar",
                     "media_generation"):
            block = js.split(f'name:"{name}"', 1)[1][:400]
            self.assertIn("placeholder:true", block, name)
            self.assertIn("needsKey:false", block, name)
        html = read("ui/app.html")
        self.assertNotIn('id="custom-connector"', html)
        self.assertIn("no build button here", html)
        self.assertTrue("custom-connector" not in js)


class SampleCardsAndA11y(unittest.TestCase):
    def test_sample_cards_hide_when_connected(self):
        css = read("ui/app-shell.css")
        self.assertIn(
            "body.ms-connected .demo-surface-card"
            "{display:none}", css)
        html = read("ui/app.html")
        self.assertEqual(
            html.count('class="card demo-surface-card"'), 3)
        self.assertNotIn("even when settings are connected",
                         html)

    def test_landmarks_and_skip_links(self):
        editor = read("ui/editor.html")
        self.assertEqual(editor.count("<h1"), 1)
        self.assertIn('class="skip skip-link" href="#main"',
                      editor)
        for f in ("ui/editor.html", "ui/workspace.html",
                  "ui/index.html", "ui/app.html"):
            text = read(f)
            # Static markup carries at most one nav; on
            # workspace/index the injected ms-rail is the
            # single nav landmark at runtime (probe-proven).
            self.assertLessEqual(text.count("<nav"), 1, f)
            self.assertIn("skip-link", text, f)
        self.assertIn("<footer", read("ui/app.html"))

    def test_touch_targets_coarse_and_density_kept(self):
        css = read("ui/app-shell.css")
        self.assertIn("@media(pointer:coarse)", css)
        self.assertIn("min-height:44px", css)
        self.assertIn("--shell-zoom:.9", css)
        self.assertIn("font-size:14.4px", css)

    def test_proof_labels_i18n(self):
        js = read("ui/mothership-app.js")
        for label in ("Ringkasan", "Umpan",
                      "Workspace terekam", "Inspektur bukti",
                      "Memori", "Meteran",
                      "Lompatan terukur", "Perluas"):
            self.assertTrue(label in js, label)
        self.assertIn("[data-proof]", js)
        self.assertIn('id="proof-hint"', read("ui/app.html"))


if __name__ == "__main__":
    unittest.main()
