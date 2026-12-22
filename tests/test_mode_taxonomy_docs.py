"""Mode taxonomy glossary + workspace mode switch (21 Dec 2026).

Auditor finding: three taxonomies (chat/TUI intent modes,
editor/workspace interface modes, fleet Drone/Wingman) read as
one confusing switch. The canonical glossary lives in the
existing owner doc docs/USAGE.md (no duplicate page); these
tests pin its coverage, keep every docs reference it makes
pointing at a shipped file (same gate pattern as
test_laneF2_product_docs_ui.DocsReferences), and pin the
workspace.html mode switch sublabel/arrow-key contract.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


def flat(p):
    return " ".join(read(p).split())


class GlossaryCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.usage = flat("docs/USAGE.md")

    def test_one_canonical_glossary_in_owner_doc(self):
        self.assertIn("## Modes: one glossary", read("docs/USAGE.md"))
        # Pointers, not copies, from the other docs.
        for f in ("README.md", "docs/ARCHITECTURE.md"):
            self.assertIn("USAGE.md#modes-one-glossary", read(f), f)

    def test_all_three_taxonomies_mapped(self):
        for term in ("hybrid", "plan", "build", "discuss",
                     "Cruiser", "Frigate", "MotherShip",
                     "Drone", "Wingman"):
            self.assertIn(term, self.usage, term)
        for phrase in ("Intent mode", "Interface mode", "Fleet",
                       "changing one never changes another",
                       "not modes"):
            self.assertIn(phrase, self.usage, phrase)

    def test_same_term_same_meaning_bounds(self):
        # discuss executes/proposes nothing; plan claims nothing
        # executed; build still approval-gated; interface mode
        # is layout only, not a stronger brain.
        for phrase in ("executes and proposes nothing",
                       "claim nothing executed",
                       "never execute silently",
                       "not a stronger brain",
                       "hash-bound and single-use in every layout",
                       "recorded claims and a recorded terminal, "
                       "not your files",
                       "It edits no file for you"):
            self.assertIn(phrase, self.usage, phrase)

    def test_decision_guide_and_continuity(self):
        for phrase in ("Frigate, chat, or `fix`: which one?",
                       "Mode continuity: what sticks, what resets",
                       "Page reload returns to `hybrid`",
                       "stays on `build`",
                       "separate saved layout per mode",
                       "has no mode hash of its own"):
            self.assertIn(phrase, self.usage, phrase)

    def test_shortcuts_and_hashes(self):
        for phrase in ("Ctrl+Enter or Cmd+Enter",
                       "Ctrl+Shift+M", "Ctrl+Alt+1, 2, 3",
                       "Alt+M", "Arrow keys, Home, End",
                       "editor.html#cruiser", "#frigate",
                       "#mothership",
                       "does not rewrite the URL hash"):
            self.assertIn(phrase, self.usage, phrase)

    def test_wingman_claim_matches_code(self):
        # Provider pin, not a per-lane vault key (wingman.py).
        for f in ("docs/USAGE.md", "docs/ARCHITECTURE.md",
                  "README.md"):
            self.assertNotIn("own key from the", flat(f), f)
            self.assertNotIn("model, and vault key", flat(f), f)


class DocsReferenceGate(unittest.TestCase):
    """Every docs file referenced by the glossary surfaces
    must exist in the shipped tree."""

    def test_referenced_docs_exist(self):
        pat = re.compile(r"(?:docs/[A-Za-z0-9_./-]+\.md"
                         r"|[A-Z][A-Z0-9_-]+\.md|executor\.md)")
        missing = []
        for rel in ("README.md", "docs/USAGE.md",
                    "docs/ARCHITECTURE.md"):
            p = ROOT / rel
            for ref in pat.findall(p.read_text(encoding="utf-8")):
                candidates = [ROOT / ref, ROOT / "docs" / ref,
                              p.parent / ref]
                if not any(c.is_file() for c in candidates):
                    missing.append(f"{rel}: {ref}")
        self.assertEqual(missing, [])


class WorkspaceModeSwitch(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ws = read("ui/workspace.html")

    def test_visible_sublabels(self):
        # One human name on every face (22 Des 2026 visual
        # QA): workspace matches the editor switch exactly.
        for name, sub, aria in (
                ("Code", "edit files",
                 "Code mode, edit files yourself"),
                ("Preview", "describe it",
                 "Preview mode, describe a change and see it"),
                ("Team", "agents help",
                 "Team mode, agents help and you approve")):
            self.assertIn(
                f'<span class="mode-name">{name}</span>'
                f'<small class="mode-sub">{sub}</small>',
                self.ws, name)
            self.assertIn(f'aria-label="{aria}"',
                          self.ws, name)

    def test_narrow_keeps_text_not_icons(self):
        # Final narrow block wins over the icon-only rules:
        # full-width row, text kept, icons hidden instead.
        tail = self.ws.split("Mode taxonomy UX", 1)[1]
        self.assertIn(".mode-switch{order:8;flex:1 1 100%",
                      tail)
        self.assertIn(".mode-switch button svg{display:none}",
                      tail)
        self.assertIn("min-height:44px", tail)
        self.assertNotIn("font-size:0", tail)

    def test_arrow_keys_and_roving_tabindex(self):
        for needle in ('"ArrowRight","ArrowLeft","Home","End"',
                       "b.tabIndex=on?0:-1",
                       "setMode(next.dataset.mode);next.focus()",
                       'tabindex="0"', 'tabindex="-1"',
                       "Arrow keys on mode switch"):
            self.assertIn(needle, self.ws, needle)

    def test_editor_human_face_workspace_taxonomy_names(self):
        # 22 Dec 2026 visual QA: editor and workspace share
        # one face name set, Code/Preview/Team (what you do).
        # The docs glossary keeps the taxonomy names for the
        # URL hashes and history; no face shows them.
        editor = read("ui/editor.html")
        for label in ("Code mode, edit files yourself",
                      "Preview mode, describe a change and see it",
                      "Team mode, agents help and you approve"):
            self.assertIn(f'aria-label="{label}"', editor, label)
            self.assertIn(f'aria-label="{label}"', self.ws, label)
        for name in ("Cruiser", "Frigate", "Orchestrate",
                     "Explorer"):
            self.assertNotIn(name, self.ws, name)
        self.assertIn('const MODE_LABEL={developer:"Code",',
                      self.ws)


if __name__ == "__main__":
    unittest.main()
