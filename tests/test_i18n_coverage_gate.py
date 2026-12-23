"""i18n coverage gate (Lane B totalitas, 21 Dec 2026).

One owner only: the I18N dictionary + applyLanguage/uiText in
ui/mothership-app.js. theme.js only transports/applies the
I18N.frame dictionary inside Proof/Editor frames; it holds no
dictionary of its own. This gate counts coverage honestly:

* static app shell: 652/672 raw; the 20 uncovered strings are
  proper names, sample/command/protocol text, keyboard
  notation and theme names, pinned exactly below, so
  eligible coverage is 652/652 and any new untranslated
  shell string fails,
* toast literals: 0 (was 83); every toast goes via uiText,
* server-rendered lists/cards: labels via uiText/msg parity
  plus connector label/help/setup in I18N.connectors,
* iframe static chrome (editor/feed/index/inspector/memory/
  meter/v050/workspace): 704/747 occurrences translated via
  I18N.frame exact-match; the 43 remaining occurrences are
  the 30 proper/sample/keyboard/theme strings pinned below
  (FRAME_EXCLUDED), so eligible frame coverage is 696/696.
  Front-door lane A 22 Dec 2026 added 35 frame entries
  (index CTA/tabs, feed tabs/actions) and 4 covered app
  strings (technical-detail summaries/hints, wizard face
  tagged): 704/747 frame, 652/672 shell, uncovered sets
  unchanged. Human-language lane added 205 frame entries
  (editor Code/Preview/Team, workspace checked claims,
  memory/inspector proof face, nav Editor/Past work/Proof/
  Usage/Progress) instead of pinning the new face away.

Explicitly NOT covered (do not overclaim "full"): chat
replies, recorded/sample content, text sent by the server
(data labels, model output), and frame text generated at
runtime that does not match a static chrome string.
"""
import json
import pathlib
import re
import unittest
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "ui/app.html").read_text(encoding="utf-8")
JS = (ROOT / "ui/mothership-app.js").read_text(encoding="utf-8")
THEME = (ROOT / "ui/theme.js").read_text(encoding="utf-8")

# --- minimal JS object-literal parser (strings, numbers,
# arrays, nested objects, identifier/quoted keys, comments) ---
class _P:
    def __init__(self, s, i):
        self.s, self.i = s, i

    def ws(self):
        while self.i < len(self.s):
            if self.s[self.i] in " \t\r\n":
                self.i += 1
            elif self.s.startswith("/*", self.i):
                self.i = self.s.index("*/", self.i) + 2
            elif self.s.startswith("//", self.i):
                self.i = self.s.index("\n", self.i)
            else:
                break

    def peek(self):
        self.ws()
        return self.s[self.i]

    def string(self):
        assert self.peek() == '"'
        j = self.i + 1
        while True:
            if self.s[j] == "\\":
                j += 2
            elif self.s[j] == '"':
                break
            else:
                j += 1
        raw = self.s[self.i:j + 1]
        self.i = j + 1
        return json.loads(raw)

    def value(self):
        c = self.peek()
        if c == "{":
            return self.obj()
        if c == "[":
            self.i += 1
            out = []
            while self.peek() != "]":
                out.append(self.value())
                if self.peek() == ",":
                    self.i += 1
            self.i += 1
            return out
        if c == '"':
            out = self.string()
            while self.peek() == "+":
                self.i += 1
                out += self.string()
            return out
        m = re.match(r"-?\d+(\.\d+)?|true|false|null", self.s[self.i:])
        assert m, self.s[self.i:self.i + 40]
        self.i += len(m.group(0))
        return json.loads(m.group(0))

    def obj(self):
        assert self.peek() == "{"
        self.i += 1
        out = {}
        while self.peek() != "}":
            if self.peek() == '"':
                key = self.string()
            else:
                m = re.match(r"[A-Za-z_$][\w$]*|\d+", self.s[self.i:])
                assert m, self.s[self.i:self.i + 40]
                key = m.group(0)
                self.i += len(key)
            assert self.peek() == ":"
            self.i += 1
            out[key] = self.value()
            if self.peek() == ",":
                self.i += 1
        self.i += 1
        return out


def i18n():
    start = JS.index("const I18N={") + len("const I18N=")
    return _P(JS, start).value()


I18N = i18n()
ID = I18N["Bahasa Indonesia"]
EN = I18N["English"]
IDENTICAL_OK = {"detailLabel", "modelLabel", "modeLabel",
                "editorAria", "tabKey", "backspace", "videoTitle"}
PROPER_CHOICES = {"English", "Bahasa Indonesia", "SubQ Savant",
                  "Telegram", "WhatsApp", "Slack"}


class DictionaryParity(unittest.TestCase):
    def test_one_owner_default_english_logo_intact(self):
        self.assertEqual(JS.count("const I18N={"), 1)
        self.assertEqual(JS.count("function applyLanguage(){"), 1)
        self.assertEqual(JS.count("function uiText("), 1)
        self.assertIn('settings:{language:"English"', JS)
        self.assertIn("header-logo-video", HTML)
        self.assertIn("header-logo-static", HTML)
        self.assertIn('alt="MotherShip"', HTML)

    def test_headings_parity_and_tagged_keys_resolve(self):
        self.assertEqual(set(ID["headings"]), set(EN["headings"]))
        self.assertGreaterEqual(len(ID["headings"]), 240)
        tagged = re.findall(r'data-i18n(?:-[a-z]+)?="(\w+)"', HTML)
        self.assertGreaterEqual(len(tagged), 290)
        self.assertGreaterEqual(len(set(tagged)), 240)
        for key in set(tagged):
            self.assertIn(key, ID["headings"], key)
            self.assertIn(key, EN["headings"], key)
        for key, text in ID["headings"].items():
            self.assertTrue(text.strip(), key)
            self.assertTrue(EN["headings"][key].strip(), key)
            if key not in IDENTICAL_OK:
                self.assertNotEqual(text, EN["headings"][key], key)
        # No orphan headings except the editor-state key, which
        # is applied via data-state-key + uiText, not data-i18n.
        orphans = set(ID["headings"]) - set(tagged)
        self.assertLessEqual(orphans, {
            "editorStateUnmodified",
            # module-gate dynamic strings, applied via uiText
            "modulesEmpty", "moduleOutcomes", "moduleOpenPanel",
            # floating panel chrome, applied via uiText
            "floatMin", "floatDock", "floatRestore",
            "floatClose", "floatResize",
            # module install-consent dynamic strings (lane D),
            # applied via uiText, not data-i18n
            "moduleInstallTitle", "moduleInstallHint",
            "moduleManifestLabel", "moduleYourNameLabel",
            "modulePreviewBtn", "moduleInstallBtn",
            "moduleConsentRead", "moduleConsentWrite",
            "moduleConsentHuman", "moduleConsentOrigin",
            "moduleConsentHash", "moduleProbeWarning",
            "moduleNameFirst", "modulePreviewFailed",
            "moduleInstallFailed", "moduleInstalled",
            "moduleReloadBtn", "modulePanelTitle",
            "lessonCandidate", "lessonPromoted",
            # UX shell dynamic strings, applied via uiText
            "paletteRecent", "paletteActions", "paletteChat",
            "paletteSettings", "paletteMemory", "paletteEmpty",
            "checklistConnect", "checklistProject",
            "checklistOrganism", "checklistChat",
            "checklistPalette", "checklistDone",
            "activityOn", "activityOff", "activityAttention",
            "approvalNone", "approvalSome",
            "emptyApprovals", "emptyApprovalsAction",
            "emptyMemory", "emptyMemoryAction",
            "emptySessions", "emptySessionsAction",
            "uxApplied", "layoutReset",
            # visual-iteration rail/checklist dynamic strings,
            # applied via uiText in uxRenderRailSummary and
            # uxRenderChecklist, not data-i18n
            "checklistShortConnect", "checklistShortProject",
            "checklistShortOrganism", "checklistShortChat",
            "checklistShortPalette", "checklistExpand",
            "railNextConnect", "railNextApproval",
            "railNextChat", "railNextChatAction",
            "railSavedSessions", "railMessages",
            "railMemorySaved", "railMemoryNone",
            "railMemoryPreview", "railHelperOnSub",
            "railHelperOffSub", "railApprovalNoneSub",
            "railApprovalSomeSub", "railConnected",
            "railNotConnected", "railDrawerOpen",
            "railDrawerClosed", "railCheckpointSummary",
            "railCheckpointNone"})
        self.assertIn('data-state-key="editorStateUnmodified"', HTML)

    def test_dictionary_orientation_not_swapped(self):
        # Regression (integrator, 21 Dec 2026): the lane
        # transform wrote (English, Indonesian) tuples into
        # the ID/EN blocks swapped, so headings/msg/state/ide
        # showed English under Bahasa Indonesia and Indonesian
        # under English while parity still passed. Anchors pin
        # orientation per section, and every tagged static
        # string must equal its English headings entry exactly
        # (the authored shell copy is English).
        self.assertEqual(ID["headings"]["chatTitle"], "Obrolan")
        self.assertEqual(EN["headings"]["chatTitle"], "Chat")
        self.assertEqual(ID["headings"]["tabApproval"],
                         "Persetujuan")
        self.assertEqual(EN["headings"]["tabApproval"],
                         "Approval")
        self.assertTrue(ID["msg"]["savedMachine"]
                        .startswith("Tersimpan"))
        self.assertTrue(EN["msg"]["savedMachine"]
                        .startswith("Saved"))
        self.assertEqual(ID["state"]["wizReconnect"],
                         "Sambungkan lagi")
        self.assertEqual(EN["state"]["wizReconnect"],
                         "Reconnect")
        self.assertTrue(ID["ide"]["files"]["title"]
                        .startswith("Berkas"))
        self.assertTrue(EN["ide"]["files"]["title"]
                        .startswith("Files"))
        src = re.sub(r"<style.*?</style>", "", HTML, flags=re.S)
        src = re.sub(r"<script.*?</script>", "", src, flags=re.S)
        src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
        rows = []

        class P(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.stack = []

            def handle_starttag(self, tag, attrs):
                el = [tag, dict(attrs), ""]
                if tag in ("br", "input", "img", "link",
                           "meta", "source", "hr"):
                    rows.append(el)
                else:
                    self.stack.append(el)

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == tag:
                        rows.append(self.stack[i])
                        del self.stack[i:]
                        break

            def handle_data(self, data):
                if self.stack:
                    self.stack[-1][2] += data

        P().feed(src)
        attr_map = {"data-i18n": None,
                    "data-i18n-aria": "aria-label",
                    "data-i18n-placeholder": "placeholder",
                    "data-i18n-tip": "data-tip",
                    "data-i18n-title": "title"}
        checked = 0
        for _tag, attrs, text in rows:
            for data_attr, attr in attr_map.items():
                if data_attr not in attrs:
                    continue
                key = attrs[data_attr]
                value = " ".join(
                    (text if attr is None
                     else attrs.get(attr, "")).split())
                self.assertEqual(
                    value,
                    " ".join(EN["headings"][key].split()), key)
                checked += 1
        self.assertGreaterEqual(checked, 300)

    def test_apply_language_handles_all_tag_kinds(self):
        body = JS.split("function applyLanguage(){", 1)[1]
        body = body.split("const SETTINGS=[", 1)[0]
        for sel in ("[data-i18n]", "[data-i18n-aria]",
                    "[data-i18n-placeholder]", "[data-i18n-tip]",
                    "[data-i18n-title]"):
            self.assertIn(sel, body)
        self.assertIn("applyStateLabels();", body)
        self.assertIn("renderSettings();", body)

    def test_no_tagged_parent_with_element_children(self):
        # applyLanguage sets textContent on [data-i18n]; a tagged
        # parent with element children would destroy nested
        # controls/badges on language switch.
        bad = []

        class P(HTMLParser):
            def __init__(self):
                super().__init__()
                self.stack = []

            def handle_starttag(self, tag, attrs):
                if self.stack:
                    self.stack[-1][2] += 1
                if tag not in ("br", "input", "img", "link",
                               "meta", "source", "hr"):
                    self.stack.append([tag, dict(attrs), 0])

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i][0] == tag:
                        el = self.stack[i]
                        del self.stack[i:]
                        if "data-i18n" in el[1] and el[2]:
                            bad.append(el[1]["data-i18n"])
                        break

        P().feed(HTML)
        self.assertEqual(bad, [])


class SettingsCoverage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        block = JS.split("const SETTINGS=[", 1)[1]
        cls.block = block.split("function renderSettings()", 1)[0]
        cls.keys = re.findall(r'\{key:"(\w+)"', cls.block)
        cls.choices = []
        for group in re.findall(r"choices:\[([^\]]+)\]", cls.block):
            cls.choices += re.findall(r'"([^"]+)"', group)

    def test_wired_detail_covers_every_setting(self):
        self.assertGreaterEqual(len(self.keys), 17)
        self.assertEqual(set(ID["wired"]), set(self.keys))
        for key in self.keys:
            self.assertGreater(len(ID["wired"][key]), 40, key)
            for section in ("labels", "badges", "help"):
                self.assertIn(key, ID[section], (section, key))
                self.assertTrue(ID[section][key].strip())
        # The old honesty claim must be gone now that wired
        # detail is translated.
        self.assertNotIn("stays in English. It does not change",
                         self.block)
        self.assertIn("dict.wired", JS)

    def test_choice_labels_cover_choices_values_unchanged(self):
        for choice in self.choices:
            if choice not in PROPER_CHOICES:
                self.assertIn(choice, ID["choices"], choice)
        self.assertLessEqual(set(ID["choices"]), set(self.choices))
        # Display label translates, stored value does not.
        self.assertIn('value="${esc(c)}"', JS)
        self.assertIn("dict.choices", JS)


class DynamicCoverage(unittest.TestCase):
    def test_msg_state_ide_parity_and_calls_resolve(self):
        for section in ("msg", "state"):
            self.assertEqual(set(ID[section]), set(EN[section]),
                             section)
            self.assertGreaterEqual(len(ID[section]), 40, section)
            for key, text in ID[section].items():
                self.assertTrue(text.strip(), (section, key))
                self.assertTrue(EN[section][key].strip(),
                                (section, key))
        self.assertEqual(set(ID["ide"]), {"files", "editor",
                                          "terminal"})
        self.assertEqual(set(ID["ide"]), set(EN["ide"]))
        for mode in ID["ide"]:
            for field in ("title", "hint"):
                self.assertTrue(ID["ide"][mode][field].strip())
                self.assertNotEqual(ID["ide"][mode][field],
                                    EN["ide"][mode][field])
        known = set(ID["msg"]) | set(ID["state"]) | \
            set(ID["headings"])
        called = set(re.findall(r'uiText\("(\w+)"\s*[,)]', JS))
        self.assertGreaterEqual(len(called), 120)
        self.assertLessEqual(called, known)
        # Every msg/state key is reachable: literal uiText /
        # state-label / badge-key reference, except voice-pill
        # labels built as "voice"+State in syncVoicePill.
        dynamic = {"voiceOff", "voiceListening", "voiceSpeaking",
                   "voiceThinking"}
        for section in ("msg", "state"):
            for key in ID[section]:
                if key in dynamic:
                    continue
                self.assertGreaterEqual(
                    JS.count(f'"{key}"'), 1, (section, key))
        self.assertIn('"voice"+stateName', JS)

    def test_toast_literal_ceiling_only_shrinks(self):
        literal = len(re.findall(r'\btoast\("', JS))
        via_dict = len(re.findall(r'\btoast\(uiText\(', JS))
        self.assertGreaterEqual(via_dict, 140)
        # Was 83 literal toast() strings; now zero.
        self.assertEqual(literal, 0)


CHROME_IDS = {"skip-link", "hdr-state", "about-open",
              "drawer-open", "about-title", "about-close",
              "wizard-progress", "welcome-title",
              "wizard-2-title", "wizard-3-title",
              "settings-title", "proof-title", "proof-hint",
              "proof-expand", "proof-loading-text",
              "app-footer-text", "sidebar-toggle",
              "sidebar-toggle-text", "nav-more"}
# Status paragraphs re-rendered by applyStateLabels / uiText
# dynamic owners in mothership-app.js.
STATE_IDS = {"demo-badge", "demo-detail", "wizard-1-copy",
             "wizard-2-hint", "wizard-3-hint", "wizard-connect",
             "wizard-connect-state", "wizard-organism-state",
             "decision-expiry",
             "decision-mode", "chat-mode-badge", "chat-hint",
             "voice-pill", "voice-pill-text", "fleet-label",
             "ide-title", "ide-hint", "editor-state",
             "artifacts-badge", "artifacts-hint", "roles-badge",
             "live-state", "run-state", "settings-mode",
             "connect-state", "persona-state", "connectors-hint",
             "mcp-mode", "egress-mode", "egress-status",
             "skills-mode", "channels-hint", "raw-config-hint",
             "memory-hint",
             # Composer human labels: option/lane text is
             # relabelled by syncComposerLane via uiText
             # msg keys (composerMode*/composerEffort*/
             # lane*), values stay exact API strings.
             "composer-mode", "composer-effort",
             "composer-lane"}


class StaticCoverageCount(unittest.TestCase):
    def test_static_shell_coverage_floor(self):
        src = re.sub(r"<style.*?</style>", "", HTML, flags=re.S)
        src = re.sub(r"<script.*?</script>", "", src, flags=re.S)
        src = re.sub(r"<!--.*?-->", "", src, flags=re.S)
        rows = []

        class P(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.stack = []

            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                el = {"tag": tag, "attrs": d,
                      "parent": self.stack[-1] if self.stack
                      else None}
                if tag not in ("br", "input", "img", "link",
                               "meta", "source", "hr"):
                    self.stack.append(el)
                for attr in ("placeholder", "aria-label", "title",
                             "data-tip"):
                    if d.get(attr, "").strip():
                        rows.append((el, attr, d[attr].strip()))

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i]["tag"] == tag:
                        del self.stack[i:]
                        break

            def handle_data(self, data):
                text = " ".join(data.split())
                if text and self.stack:
                    rows.append((self.stack[-1], "text", text))

        P().feed(src)

        def chain(el):
            while el:
                yield el
                el = el["parent"]

        def excluded(el, kind, text):
            tags = [e["tag"] for e in chain(el)]
            if any(t in ("script", "style", "code", "pre",
                         "title", "svg", "noscript")
                   for t in tags):
                return True
            if kind == "text" and "textarea" in tags:
                return True
            if el["tag"] == "option" and \
                    "value" not in el["attrs"]:
                return True
            if text in ("NeuGI MotherShip", "MotherShip"):
                return True
            if re.fullmatch(r"v\d+\.\d+\.\d+", text):
                return True
            return not re.search(r"[A-Za-z]{2,}", text)

        tag_attr = {"text": "data-i18n",
                    "placeholder": "data-i18n-placeholder",
                    "aria-label": "data-i18n-aria",
                    "data-tip": "data-i18n-tip",
                    "title": "data-i18n-title"}

        def covered(el, kind):
            if tag_attr[kind] in el["attrs"]:
                return True
            for e in chain(el):
                if e["attrs"].get("id") in CHROME_IDS | STATE_IDS:
                    return True
                if e["attrs"].get("id") == "thumb":
                    return True
                if "surfaces" in e["attrs"].get(
                        "class", "").split():
                    return True
                if "about-tagline" in e["attrs"].get(
                        "class", "").split():
                    return True
                if "data-nav-label" in e["attrs"] or \
                        "data-proof" in e["attrs"]:
                    return True
                if e["attrs"].get("id") == "view-welcome" and (
                        "data-wizard" in el["attrs"] or
                        "data-view-link" in el["attrs"]):
                    return True
            return False

        candidates = [r for r in rows if not excluded(*r)]
        hit = [r for r in candidates if covered(r[0], r[1])]
        # Before Lane B: 426/458 = 93.0%. Lane B: 441/458 raw.
        # Integration adds the 3 page-egress mode options
        # (lane C), all data-i18n covered: 444/461 raw; the
        # 17 uncovered are proper/sample/command/protocol/theme
        # strings, pinned exactly so new English fails here.
        # Update arrow adds 9 covered strings: 453/470 raw.
        # Chat sessions panel adds 6 covered strings and
        # checkpoint timeline adds 7 covered strings:
        # 466/483 raw, uncovered set unchanged (17 pinned).
        # Auditor UI overhaul adds 16 covered strings
        # (folder picker, settings search/groups, proof
        # panel): 482/499 raw, uncovered set unchanged.
        # First-run organism opt-in adds 5 covered strings
        # (title, hint, dynamic state, both choices):
        # 487/504 raw, uncovered set unchanged.
        # Checkpoint right panel adds 4 covered strings
        # (open aria/tip, close aria, panel title):
        # 491/508 raw, uncovered set unchanged.
        # Checkpoint rollback confirm adds 3 covered strings
        # (title, cancel, roll back): 494/511 raw.
        # Module gate card adds 3 covered static strings
        # (title, hint, connect): 497/514 raw.
        # UX shipping-grade shell adds 45 covered static
        # strings (palette, right panel, checklist,
        # appearance, shortcuts) plus keyboard-notation
        # strings pinned below: 542/564 raw.
        # Chat toolbar (lamp/sticky tab/session popup) +
        # organism kill icons add 23 covered static
        # strings: 565/587 raw, uncovered set unchanged.
        # Icon simplification v0.10.24 adds 28 covered
        # aria/tip strings, 1 uncovered keyboard string
        # pinned below: 594/615 raw.
        # P0 rail overhaul adds 23 covered strings (rail
        # tabs/panes, details summaries, About update,
        # project manage): 617/638 raw, uncovered unchanged.
        # Visual iteration adds 20 covered strings (rail
        # summary tiles/next step/facts, checklist toggle,
        # project icon popover): 637/658 raw.
        # Integration adds 1 covered string (rail next-step
        # CTA static default label, data-i18n
        # checklistConnect): 638/659 raw.
        # Human composer/app-chrome lane: HYBRID face became
        # Chat + build / Plan only / Build (asks first) /
        # Chat only plus effort labels (Normal/Quick/Deep/
        # Deepest thinking); all 9 strings are relabelled
        # by syncComposerLane via uiText msg keys with
        # ID/EN parity (STATE_IDS owner ids above), and
        # the checkpoint
        # empty CTA adds 1 covered string: 648/668 raw.
        # Uncovered shrinks 21 -> 20 (HYBRID gone); the rest
        # is proper/sample/protocol/keyboard/theme only.
        # Front-door lane A: +4 covered strings (2 technical
        # summaries, 2 technical hints; wizard face tagged).
        # All-pages QA 23 Dec: rail next-step CTA lost its
        # static data-i18n (it overwrote the dynamic label,
        # Connected showed Connect); label stays i18n via
        # uiText step.action, covered 663 -> 662.
        # Custom-apps preview example 23 Dec: +4 covered
        # static strings (example title/hint/badge/button).
        self.assertEqual(len(candidates), 686)
        self.assertEqual(len(hit), 665)
        uncovered = {r[2] for r in candidates
                     if not covered(r[0], r[1])}
        self.assertEqual(uncovered, {
            # dynamic rail CTA default; runtime label via
            # uiText step.action (all-pages QA 23 Dec)
            "Connect this machine",
            "Drone", "Wingman", "notes.md",
            "mothership>",
            "help Commands: help \u00b7 status \u00b7 roles "
            "\u00b7 clear", "help", "path/to/report.md",
            "ai, lokal", "Hull Signal", "Graphite Deck",
            "Daylight Manifest", "Beacon Contrast",
            "Black Monogram", "stdio", "http",
            'Steps JSON, e.g. [{"tool":"browser_navigate",'
            '"arguments":{"url":"https://example.com/"}}]',
            "Ctrl/\u2318 K", "Alt 1-5",
            "Enter", "Esc",
        })
        # State/dynamic ids counted above must have a JS owner.
        for sid in STATE_IDS:
            self.assertIn(f'"#{sid}"', JS, sid)



FRAME_PAGES = ["editor", "feed", "index", "inspector",
               "memory", "meter", "v050", "workspace"]
# The only frame strings allowed untranslated: proper names
# (MotherShip/Git, theme names), keyboard
# notation, shell prompt/path samples, and recorded/sample
# content (feed/inspector example text, never chrome).
# Human-language lane 22 Dec 2026 dropped the stale
# "NeuGI MotherShip Workspace IDE", planner-chain,
# "Python LSP" and ls-serve sample pins: those strings no
# longer exist on any face.
FRAME_EXCLUDED = {
    # proper names + theme names
    "MotherShip", "NeuGI MotherShip",
    "NeuGI MotherShip / workspace",
    "Git", "Hull Signal", "Graphite Deck",
    "Daylight Manifest", "Beacon Contrast", "Black Monogram",
    # keyboard notation + shell prompt samples
    "Ctrl P", "Ctrl K", "Ctrl B", "Ctrl J", "Ctrl ,", "Esc",
    "/ workspace", "workspace $",
    # recorded/sample content, not chrome
    "\"Local news and things worth my time, every morning.\"",
    "Sample edition",
    "Sample story: market opens in the morning",
    "Example only, not today's news. A real feed replaces "
    "this with your own sources.",
    "Proof: \"the market opens in the morning\", "
    "sample-note.md",
    "Sample story: library hours",
    "Example only. Times here are sample text, never a "
    "schedule to rely on.",
    "Proof: \"the library keeps morning hours\", "
    "sample-note.md",
    "Morning brief",
    "A one-page summary of your day, ready before breakfast.",
    "Book the nine o'clock train?", "Yes, book it", "Not yet",
    "Pay for a train ticket?",
}


def frame_candidates():
    rows = []
    for page in FRAME_PAGES:
        src = (ROOT / f"ui/{page}.html").read_text(
            encoding="utf-8")
        src = re.sub(r"<style.*?</style>", "", src, flags=re.S)
        src = re.sub(r"<script.*?</script>", "", src, flags=re.S)
        src = re.sub(r"<!--.*?-->", "", src, flags=re.S)

        class P(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.stack = []

            def handle_starttag(self, tag, attrs):
                d = dict(attrs)
                el = {"tag": tag, "attrs": d,
                      "parent": self.stack[-1]
                      if self.stack else None}
                if tag not in ("br", "input", "img", "link",
                               "meta", "source", "hr"):
                    self.stack.append(el)
                for attr in ("placeholder", "aria-label",
                             "title", "data-tip"):
                    if d.get(attr, "").strip():
                        rows.append((el, attr,
                                     " ".join(d[attr].split())))

            def handle_endtag(self, tag):
                for i in range(len(self.stack) - 1, -1, -1):
                    if self.stack[i]["tag"] == tag:
                        del self.stack[i:]
                        break

            def handle_data(self, data):
                text = " ".join(data.split())
                if text and self.stack:
                    rows.append((self.stack[-1], "text", text))

        P().feed(src)

    def excluded(el, kind, text):
        tags = []
        e = el
        while e:
            tags.append(e["tag"])
            e = e["parent"]
        if any(t in ("script", "style", "code", "pre",
                     "title", "svg", "noscript") for t in tags):
            return True
        if kind == "text" and "textarea" in tags:
            return True
        if el["tag"] == "option" and "value" not in el["attrs"]:
            return True
        if re.fullmatch(r"v\d+\.\d+\.\d+", text):
            return True
        return not re.search(r"[A-Za-z]{2,}", text)

    return [r for r in rows if not excluded(*r)]


class FrameAndConnectorCoverage(unittest.TestCase):
    def test_frame_static_chrome_coverage(self):
        frame = ID["frame"]
        self.assertEqual(EN["frame"], {})
        self.assertGreaterEqual(len(frame), 440)
        for en_text, id_text in frame.items():
            self.assertTrue(id_text.strip(), en_text)
            # "Editor" is the same word in Indonesian; the
            # nav label stays Editor in both languages.
            if en_text not in ("Vibe", "Terminal", "terminal",
                               "stage, commit, push",
                               "Status", "Commit", "Push",
                               "Debugger", "Ledger",
                               "Cache", "Prompt", "Editor"):
                self.assertNotEqual(id_text, en_text, en_text)
        # Orientation anchors: ID values are Indonesian.
        # Editor and workspace panels both say "Files" now
        # (one human name, 22 Dec 2026 visual QA).
        self.assertEqual(frame["Files"], "Berkas")
        self.assertEqual(frame["files"], "berkas")
        self.assertEqual(frame["Past work"], "Kerja lalu")
        self.assertEqual(frame["Usage"], "Pemakaian")
        self.assertEqual(frame["Progress"], "Kemajuan")
        self.assertEqual(frame["Overview"], "Ringkasan")
        self.assertEqual(frame["Memory"], "Memori")
        self.assertEqual(frame["Settings"], "Pengaturan")
        candidates = frame_candidates()
        hit = [r for r in candidates if r[2] in frame]
        # Text-trim P0 v0.10.24: 666/722 raw (feed banner,
        # hint and footer shortened; new fragments translated,
        # two stale exclusions dropped).
        # Human-language lane 22 Dec 2026: +17 candidates
        # (new face strings + aligned nav on every page),
        # 205 new frame entries translate the whole new
        # face, so 690/739 raw. Visual QA same day renamed
        # the workspace switch to Code/Preview/Team and
        # Explorer to Files: 20 new frame entries, the
        # Cruiser/Frigate exclusions gone, 696/739 raw and
        # uncovered is only the 30 proper/sample/keyboard/
        # theme strings in FRAME_EXCLUDED (43 occurrences).
        # Front-door lane A: +8 candidates, all translated
        # (35 new frame entries; old jargon strings gone).
        # Settings-fold/proof-canon 23 Dec: +1 candidate
        # (folded proof summary), translated in frame dict.
        self.assertEqual(len(candidates), 751)
        self.assertEqual(len(hit), 708)
        uncovered = {r[2] for r in candidates
                     if r[2] not in frame}
        self.assertEqual(uncovered, FRAME_EXCLUDED)

    def test_frame_transport_one_owner(self):
        # Dictionary lives in mothership-app.js only; theme.js
        # applies it and must not carry translations itself.
        self.assertIn("ms-frame-language", JS)
        self.assertIn("ms-frame-language", THEME)
        self.assertIn('"ms-frame"', JS)
        self.assertIn('"ms-frame"', THEME)
        self.assertNotIn("Penjelajah", THEME)
        self.assertNotIn("Pengaturan", THEME)
        self.assertEqual(THEME.count("ms-frame-language"), 1)

    def test_frame_apply_is_idempotent_no_flicker(self):
        # 22 Dec 2026: the rail App link flickered App/Aplikasi
        # because applyText restored the stored original when
        # the translated text was not itself a dict key, and
        # the MutationObserver re-applied on its own writes,
        # oscillating every flush. Records must keep
        # {orig, applied} and recognise the applied state as
        # stable; the restore-on-unknown branch must not
        # return. Behaviour proven in Chromium: 99 characterData
        # mutations in 3 s before, 1 after.
        self.assertIn("rec.applied", THEME)
        self.assertIn("raw === rec.applied", THEME)
        self.assertNotIn("node.nodeValue = origText.get(node)",
                         THEME)
        self.assertNotIn("el.setAttribute(a, store[a])", THEME)
        # The App rail link stays a plain current-page link:
        # data-proof would load app.html inside the proof frame.
        self.assertIn(
            '<a href="app.html" aria-current="page">App</a>',
            HTML)

    def test_connector_labels_covered(self):
        block = JS.split("const CONNECTORS=[", 1)[1]
        block = block.split("const SETTINGS=[", 1)[0]
        names = set(re.findall(r'name:"([a-z_]+)"', block))
        self.assertGreaterEqual(len(names), 10)
        self.assertEqual(set(ID["connectors"]), names)
        self.assertEqual(EN["connectors"], {})
        for name, entry in ID["connectors"].items():
            self.assertTrue(entry["label"].strip(), name)
            self.assertTrue(entry["help"].strip(), name)
            self.assertTrue(entry["setup"], name)
            for step in entry["setup"]:
                self.assertTrue(step.strip(), name)

    def test_server_render_uses_dictionary(self):
        # Server-rendered rows/cards go through uiText; the
        # call count locks the Lane B surface against removal.
        self.assertGreaterEqual(
            len(re.findall(r'uiText\("', JS)), 600)
        for marker in ("connText(", "renderDecisions",
                       "renderBlackboard", "channelCard",
                       "connectorCard"):
            self.assertIn(marker, JS)


if __name__ == "__main__":
    unittest.main()







