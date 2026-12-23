"""v0.10.6 lane A guards: sample/preview text vs connected
state, and browser drawer Address editability in takeover.

Residuals (auditor v0.10.4, Windows):
1. Sample proof line visible in chat while Connected. In the
   v0.10.5 basis the static greeting line already carries
   data-still-demo, but the same symptom class survived:
   the dynamic preview reply inserted into #chat-log had no
   data-still-demo (survived connect whole), setDemoLabels
   overwrote every still-demo label text with a bare
   "Preview" (destroying the authored honest copy forever),
   #chat-mode-badge was never reset on disconnect, and the
   wizard step 2/3 badges lived inside hint paragraphs whose
   textContent swap destroyed them.
2. Drawer Address readOnly:true during takeover: theme.js
   births the drawer text inputs readonly, and the drawer
   lock owner (dis() in renderBrowser) only toggled
   disabled, never readOnly. The theme.js bridge that does
   clear readOnly only fires for disabled+title, which the
   drawer lock never sets. Go was useless.

Static guards pin the markup/mechanism; the logic test runs
the shipped setConnectedLabels / setDemoLabels /
renderBrowser code (sliced verbatim from mothership-app.js)
against a minimal DOM stub under node, with drawer initial
state parsed from the real theme.js markup strings.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP_HTML = (ROOT / "ui" / "app.html").read_text(encoding="utf-8")
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")
THEME_JS = (ROOT / "ui" / "theme.js").read_text(encoding="utf-8")


def slice_fn(src, start_marker, end_marker):
    start = src.index(start_marker)
    end = src.index(end_marker, start)
    return src[start:end]


def drawer_markup():
    """Rebuild the drawer HTML from theme.js string literals."""
    block = slice_fn(THEME_JS, "host.innerHTML =",
                     "while (host.firstChild)")
    parts = re.findall(r"'([^']*)'", block)
    return "".join(parts)


class SampleAddressStaticTest(unittest.TestCase):
    def test_sample_line_is_still_demo_and_css_hides_it(self):
        self.assertIn(
            '<div class="proof" data-still-demo '
            'data-i18n="sampleProofLine">Sample line, '
            "proof-carrying memory is not live in this preview"
            "</div>", APP_HTML)
        self.assertIn(
            "body.ms-connected [data-still-demo]{display:none}",
            APP_HTML)

    def test_preview_reply_artifact_is_still_demo(self):
        # The dynamic preview reply must hide whole on connect,
        # not leave preview text in the real conversation.
        self.assertIn(
            '<div class="msg" data-still-demo>'
            '${esc(uiText("previewReply"))}', APP_JS)
        self.assertIn(
            'previewReply:"Noted. Connect the local app to '
            'chat for real."', APP_JS)
        self.assertIn(
            'previewReplyProof:"Preview reply, local only, '
            'nothing sent."', APP_JS)

    def test_demo_labels_never_overwrite_label_text(self):
        body = slice_fn(APP_JS, "function setDemoLabels()",
                        "async function refreshConnectedState()")
        self.assertNotIn('el.textContent="Preview"', body)
        self.assertIn('el.style.display="";', body)
        # Chat badge returns to Preview on disconnect: no
        # connected claim left in the preview chat header.
        self.assertIn('chatBadgeKey="chatBadgeDemo"', body)
        # Lamp owner: setChatBadge writes dot+sr text.
        self.assertIn("setChatBadge(chatBadgeKey)", body)

    def test_wizard_badges_survive_hint_text_swap(self):
        # Badges are siblings of the hint paragraphs (step 1
        # pattern), not children destroyed by textContent=.
        for step in ("2", "3"):
            self.assertNotRegex(
                APP_HTML,
                r'id="wizard-%s-hint"><span' % step)
            self.assertIn(
                '<p class="wizard-preview-once">'
                '<span class="demo-badge" '
                'data-still-demo data-i18n="preview">'
                'Preview</span></p>\n'
                # hint carries data-i18n since the human-language
                # wizard rename; badge must stay a sibling
                '      <p class="hint" id="wizard-%s-hint" '
                'data-i18n=' % step, APP_HTML)

    def test_drawer_inputs_born_locked_with_labels(self):
        markup = drawer_markup()
        for field_id, label in (
                ("drawer-address", "Browser address"),
                ("drawer-selector", "Selector or visible text"),
                ("drawer-type-text",
                 "Text to type into the page")):
            tag = re.search(
                r'<input[^>]*id="%s"[^>]*>' % field_id, markup)
            self.assertIsNotNone(tag, field_id)
            self.assertIn("readonly", tag.group(0), field_id)
            self.assertIn('aria-disabled="true"', tag.group(0),
                          field_id)
            self.assertIn('aria-label="%s"' % label,
                          tag.group(0), field_id)
            self.assertIn("data-tip=", tag.group(0), field_id)
        # Markup tips are the unlocked purpose (restored on
        # unlock); locked wording there goes stale.
        self.assertNotIn("to unlock this control", markup)

    def test_drawer_lock_owner_clears_readonly(self):
        body = slice_fn(APP_JS, "function renderBrowser()",
                        "async function refreshBrowser()")
        self.assertIn("el.readOnly=off", body)
        self.assertIn("el.disabled=off", body)
        # Who is driving is stated on the Address field.
        self.assertIn('uiText("addressDrivingAria")', body)
        self.assertIn(
            "you are driving, type a URL", APP_JS)
        # Typed-but-unsent address is never mirror-clobbered.
        self.assertIn("dataset.mirroredUrl", body)

    def test_go_and_enter_navigate_as_human(self):
        self.assertIn(
            '{action:"navigate",source:"manual",url:url}',
            APP_JS)
        self.assertIn('browserEl("#drawer-go").click()', APP_JS)


NODE_HARNESS = r"""
"use strict";
const fs = require("fs");
const spec = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));
function makeEl(tag, text) {
  const classes = new Set();
  return {
    tagName: tag, textContent: text || "", value: "",
    disabled: false, readOnly: false, hidden: false,
    style: {}, dataset: {}, attrs: {},
    classList: {
      add: c => classes.add(c),
      remove: c => classes.delete(c),
      contains: c => classes.has(c),
      toggle: (c, f) => { if (f) classes.add(c);
        else classes.delete(c); } },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs
      ? this.attrs[k] : null; },
    removeAttribute(k) { delete this.attrs[k]; },
    focus() {} };
}
const byId = {};
function reg(id, el) { byId[id] = el; return el; }
const stillDemo = spec.stillDemo.map(t =>
  makeEl("DIV", t));
for (const d of spec.drawer) {
  const el = makeEl(d.tag, d.text);
  el.readOnly = !!d.readonly;
  if (d.ariaLabel) el.attrs["aria-label"] = d.ariaLabel;
  if (d.tip) el.dataset.tip = d.tip;
  if (d.ariaDisabled) el.attrs["aria-disabled"] = "true";
  reg("#" + d.id, el);
}
const body = makeEl("BODY");
global.document = { body, activeElement: null };
global.location = { protocol: "http:" };
function $(sel) {
  if (!byId[sel]) byId[sel] = makeEl("DIV");
  return byId[sel]; }
function $$(sel) {
  return sel === "[data-still-demo]" ? stillDemo.slice() : []; }
function browserEl(id) { return $(id); }
function placeHumanInputBox() {}
const state = { settings:
  { experimental_browser_control: true,
    language: "English" } };
let localConnected = false;
let connectedVersion = "";
let stateLabelsApplied = false;
let chatBadgeKey = "chatBadgeDemo";
let browserState = null;
function load(code, name) {
  eval(code + "\nglobalThis." + name + "=" + name + ";"); }
load(spec.i18n, "I18N");
load(spec.uiText, "uiText");
function setChatBadge(k) { chatBadgeKey = k;
  $("#chat-mode-badge").textContent = uiText(k); }
load(spec.setLabel, "setLabel");
load(spec.setConnectedLabels, "setConnectedLabels");
load(spec.setDemoLabels, "setDemoLabels");
load(spec.renderBrowser, "renderBrowser");
const out = {};
const addr = () => byId["#drawer-address"];
const snap = () => ({
  bodyConnected: body.classList.contains("ms-connected"),
  stillVisible: stillDemo.filter(
    e => e.style.display !== "none").length,
  stillTexts: stillDemo.map(e => e.textContent),
  chatBadge: byId["#chat-mode-badge"].textContent,
  hdr: byId["#hdr-state"].textContent });
setConnectedLabels("0.10.6", []);
out.connected = snap();
setDemoLabels();
out.demoAfter = snap();
setConnectedLabels("0.10.6", []);
out.reconnected = snap();
// Drawer: takeover, agent paused, human drives.
localConnected = true;
browserState = { running: true, takeover: true,
  url: "https://example.org/", title: "Example",
  can_back: true, can_forward: false };
renderBrowser();
out.takeover = {
  addrDisabled: addr().disabled,
  addrReadOnly: addr().readOnly,
  addrAria: addr().getAttribute("aria-label"),
  addrTip: addr().dataset.tip || "",
  addrValue: addr().value,
  goAriaDisabled:
    byId["#drawer-go"].getAttribute("aria-disabled"),
  selectorReadOnly: byId["#drawer-selector"].readOnly,
  typeReadOnly: byId["#drawer-type-text"].readOnly,
  badge: byId["#drawer-mode-badge"].textContent };
// Typed-but-unsent address survives a re-render mirror.
addr().value = "https://typed.example/path";
browserState.url = "https://example.org/other";
renderBrowser();
out.typedPreserved = addr().value;
// Agent driving again: locked, reason on the field.
browserState = { running: true, takeover: false,
  url: "https://example.org/", title: "Example",
  can_back: false, can_forward: false };
renderBrowser();
out.agentDriving = {
  addrDisabled: addr().disabled,
  addrReadOnly: addr().readOnly,
  addrAria: addr().getAttribute("aria-label"),
  goAriaDisabled:
    byId["#drawer-go"].getAttribute("aria-disabled"),
  badge: byId["#drawer-mode-badge"].textContent };
// Preview: locked with connect reason.
localConnected = false;
renderBrowser();
out.preview = {
  addrReadOnly: addr().readOnly,
  addrAria: addr().getAttribute("aria-label"),
  badge: byId["#drawer-mode-badge"].textContent };
console.log(JSON.stringify(out));
"""


class SampleAddressLogicTest(unittest.TestCase):
    def test_state_transitions(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        still = re.findall(r"data-still-demo[^>]*>([^<]+)<", APP_HTML)
        # Lane F2 removed the custom-connector demo
        # badge together with its button: 8 -> 7.
        self.assertGreaterEqual(len(still), 7)
        markup = drawer_markup()
        drawer = []
        for m in re.finditer(
                r'<(input|button)[^>]*id="(drawer-[^"]+)"'
                r'([^>]*)>([^<]*)', markup):
            tag, fid, rest, text = m.groups()
            whole = m.group(0)
            aria = re.search(r'aria-label="([^"]*)"', whole)
            tip = re.search(r'data-tip="([^"]*)"', whole)
            drawer.append({
                "tag": tag.upper(), "id": fid,
                "text": text.strip(),
                "readonly": "readonly" in whole,
                "ariaDisabled":
                    'aria-disabled="true"' in whole,
                "ariaLabel": aria.group(1) if aria else "",
                "tip": tip.group(1) if tip else ""})
        ids = {d["id"] for d in drawer}
        for needed in ("drawer-address", "drawer-go",
                       "drawer-selector", "drawer-type-text",
                       "drawer-takeover"):
            self.assertIn(needed, ids)
        spec = {
            "stillDemo": still,
            "drawer": drawer,
            "i18n": slice_fn(
                APP_JS, "const I18N={",
                "/* One lookup for dynamic strings"),
            "uiText": slice_fn(
                APP_JS, "function uiText(",
                "/* Re-render connected/demo"),
            "setLabel": slice_fn(
                APP_JS, "function setLabel(",
                "const state ="),
            "setConnectedLabels": slice_fn(
                APP_JS, "function setConnectedLabels(",
                "function setDemoLabels()"),
            "setDemoLabels": slice_fn(
                APP_JS, "function setDemoLabels()",
                "async function refreshConnectedState()"),
            "renderBrowser": slice_fn(
                APP_JS, "function renderBrowser()",
                "async function refreshBrowser()"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = Path(tmp) / "spec.json"
            harness_path = Path(tmp) / "harness.cjs"
            spec_path.write_text(json.dumps(spec),
                                 encoding="utf-8")
            harness_path.write_text(NODE_HARNESS,
                                    encoding="utf-8")
            proc = subprocess.run(
                [node, str(harness_path), str(spec_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)

        # Connected: no still-demo element visible, header and
        # chat badge carry no preview claim.
        self.assertTrue(out["connected"]["bodyConnected"])
        self.assertEqual(out["connected"]["stillVisible"], 0)
        self.assertEqual(out["connected"]["hdr"], "Connected")
        self.assertNotIn("Preview",
                         out["connected"]["chatBadge"])
        # Disconnect: labels back, authored text intact
        # (sample line wording survives), badge Preview.
        self.assertFalse(out["demoAfter"]["bodyConnected"])
        self.assertEqual(out["demoAfter"]["stillVisible"],
                         len(still))
        self.assertEqual(out["demoAfter"]["stillTexts"], still)
        self.assertTrue(any(
            t.startswith("Sample line")
            for t in out["demoAfter"]["stillTexts"]))
        self.assertEqual(out["demoAfter"]["chatBadge"],
                         "Preview")
        self.assertEqual(out["demoAfter"]["hdr"], "Preview")
        # Reconnect hides everything again.
        self.assertEqual(out["reconnected"]["stillVisible"], 0)

        # Takeover: Address (and selector/type) editable,
        # driver stated on the field, Go unlocked, live URL
        # mirrored into the empty field.
        tk = out["takeover"]
        self.assertFalse(tk["addrDisabled"])
        self.assertFalse(tk["addrReadOnly"])
        self.assertFalse(tk["selectorReadOnly"])
        self.assertFalse(tk["typeReadOnly"])
        self.assertIn("you are driving", tk["addrAria"])
        self.assertIn("Enter or Go", tk["addrAria"])
        self.assertIn("agent stays paused", tk["addrTip"])
        self.assertEqual(tk["goAriaDisabled"], "false")
        self.assertEqual(tk["addrValue"],
                         "https://example.org/")
        self.assertIn("taken over", tk["badge"])
        self.assertEqual(out["typedPreserved"],
                         "https://typed.example/path")

        # Agent driving / preview: locked again with reason.
        ag = out["agentDriving"]
        self.assertTrue(ag["addrDisabled"])
        self.assertTrue(ag["addrReadOnly"])
        self.assertIn("Take over first", ag["addrAria"])
        self.assertEqual(ag["goAriaDisabled"], "true")
        self.assertIn("Agent driving", ag["badge"])
        pv = out["preview"]
        self.assertTrue(pv["addrReadOnly"])
        self.assertIn("Connect the local app first",
                      pv["addrAria"])
        self.assertIn("Preview", pv["badge"])


if __name__ == "__main__":
    unittest.main()
