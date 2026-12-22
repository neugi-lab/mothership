"""Human-language app chrome pins (Rangga, 22 Dec 2026).

Rail icons keep a small visible label (no tooltip-only guessing
on touch), composer values read as human words while the API
strings stay exact, getting started disappears for good after
skip or completion, and the browser/checkpoint panes offer one
clear action when empty. Behaviour is proven in Chromium QA;
these pins keep the wiring from silently regressing.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")


class HumanLanguageChromeTest(unittest.TestCase):
    def test_rail_labels_visible_collapsed_and_mobile(self):
        # Collapsed desktop rail: label under the icon, not hidden.
        self.assertIn(
            "body.app-shell.sidebar-collapsed nav.thumb .nav-text{",
            HTML)
        self.assertIn("opacity:1;transform:none;position:static",
                      HTML)
        self.assertIn("font-size:.6rem", HTML)
        # Visual QA 22 Dec 2026: Workspace (longest label)
        # shrinks alone so it fits the 60px collapsed rail
        # whole; the other labels keep .6rem above.
        self.assertIn(
            'button[data-nav-key="workspace"] .nav-text{',
            HTML)
        self.assertIn("font-size:.52rem;letter-spacing:-.04em",
                      HTML)
        # Phones (no hover): bottom-bar labels stay visible.
        self.assertIn("body.app-shell nav.thumb .nav-text{display:block",
                      HTML)
        # Every rail destination still carries its word + aria.
        for word in ("Chat", "Workspace", "Artifacts", "Roles",
                     "Settings", "Proof"):
            self.assertIn(f'<span class="nav-text">{word}</span>',
                          HTML)
        # Right-panel tabs read as words too, not sr-only icons.
        for tab in ("activity", "approval", "checkpoint", "browser"):
            self.assertIn(f'id="right-tab-{tab}"', HTML)
        # (The header browser icon keeps its sr-only word; the
        # panel tabs are the guessing surface being fixed.)
        panel = HTML.split('id="right-panel"', 1)[1]
        self.assertNotIn(
            '<span class="sr-only" data-i18n="tabBrowser">', panel)
        self.assertIn(
            '<span class="rail-tab-label" data-i18n="tabBrowser">'
            "Browser</span>", HTML)

    def test_composer_human_words_values_unchanged(self):
        # Static options: human label, exact API value.
        for needle in (
                '<option value="hybrid">Chat + build (asks first)'
                "</option>",
                '<option value="plan">Plan only</option>',
                '<option value="build">Build (asks first)</option>',
                '<option value="discuss">Chat only</option>',
                '<option value="default">Normal thinking</option>',
                '<option value="low">Quick answer</option>',
                '<option value="high">Deep thinking</option>',
                '<option value="max">Deepest thinking</option>',
                'data-i18n="modelDefault">Default model</option>',
                'id="composer-lane">Chat + build</span>'):
            self.assertIn(needle, HTML)
        # No cryptic chrome left in the composer row.
        self.assertNotIn(">HYBRID<", HTML)
        self.assertNotIn("<option>hybrid</option>", HTML)
        self.assertNotIn("<option>default</option>", HTML)
        # Server-filled options are relabelled by the one owner;
        # values (the POST /api/chat contract) are never touched.
        self.assertIn('relabel("#composer-mode"', JS)
        self.assertIn('relabel("#composer-effort"', JS)
        self.assertIn('relabel("#composer-model"', JS)
        self.assertIn("composer_mode:mode", JS)
        # Both languages carry the human words.
        for needle in (
                'composerModeHybrid:"Chat + build (asks first)"',
                'composerModeHybrid:"Ngobrol + bangun (tanya dulu)"',
                'composerEffortMax:"Deepest thinking"',
                'composerEffortMax:"Berpikir paling dalam"',
                'modelDefault:"Default model"',
                'modelDefault:"Model bawaan"',
                'laneHybrid:"Chat + build"',
                'laneHybrid:"Ngobrol + bangun"'):
            self.assertIn(needle, JS)
        self.assertNotIn('laneHybrid:"HYBRID"', JS)
        self.assertNotIn('laneHybrid:"HIBRIDA"', JS)

    def test_getting_started_gone_for_good(self):
        # Skip was already persistent; completion now is too.
        self.assertIn('uxStore.set("ms-checklist-skipped",true)', JS)
        self.assertIn('uxStore.set("ms-checklist-done",true)', JS)
        self.assertIn('uxStore.get("ms-checklist-done",false)', JS)
        # The strip says what skip does, in both languages.
        self.assertIn('checklistSkip:"Hide for good"', JS)
        self.assertIn('checklistSkip:"Sembunyikan selamanya"', JS)
        self.assertIn('data-i18n="checklistSkip">Hide for good<',
                      HTML)
        # Only the explicit panel button reopens it.
        self.assertIn('uxStore.set("ms-checklist-done",false)', JS)

    def test_browser_checkpoint_empty_one_action(self):
        # Browser pane: human empty text + visible action word.
        self.assertIn("No page is shown here yet. Open the browser",
                      HTML)
        self.assertIn(
            '<span data-i18n="browserJump">Open browser</span>',
            HTML)
        self.assertIn('browserJump:"Open browser"', JS)
        self.assertIn('browserJump:"Buka peramban"', JS)
        # Checkpoint: every empty branch offers one clear action.
        for needle in (
                'emptyState("checkpointConnect",',
                '"checkpointConnectAction","connect"',
                'emptyState("checkpointNoProject",',
                '"checkpointNoProjectAction","project"',
                'emptyState("checkpointEmpty",',
                '"checkpointEmptyAction","snapshot"',
                'data-checkpoint-empty-action="connect"',
                'checkpointEmptyAction:"Take the first snapshot"',
                'checkpointEmptyAction:"Ambil cuplikan pertama"',
                'checkpointConnectAction:"Connect this machine"',
                'checkpointNoProjectAction:"Tambah proyek"'):
            self.assertIn(needle, HTML + JS)
        # The action is wired, not decorative.
        self.assertIn("[data-checkpoint-empty-action]", JS)
        self.assertIn('if(act==="connect")show("welcome")', JS)


if __name__ == "__main__":
    unittest.main()
