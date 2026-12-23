"""Lane F: chat browser function-calling + proposal diff +
disconnect sample restore.

1. Chat consumes the one BROWSER_TOOL_SCHEMA: the prompt
   catalogue is generated from it, model mothership-tool
   blocks are validated strictly against it (unknown tool /
   argument, wrong type, broken JSON execute nothing), valid
   calls run through the existing browser_action owner (one
   controller, takeover + approval gates), results return
   to the model and to chat, stale_ref/takeover errors are
   forwarded honestly. Providers here stream text only, so
   the protocol is structured text, not native FC.
2. File proposals carry a unified diff (existing or
   new-file) on the approval card API + UI; approve writes
   exactly the proposed content pinned to the diff base,
   reject writes nothing, escape/secret paths still refuse.
3. Disconnect restores authored sample text exactly and
   keeps the chat view (wizard does not replace it);
   connected shows zero still-demo labels. Proven through
   the real disconnect entry point (markTokenStale) under
   node, plus a real-Chromium e2e in e2e_browser_smoke.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

from mothership_app import chat_actions, chat_transport
from mothership_app.app_server import MotherShipApp
from mothership_app.browser_control import BROWSER_TOOL_SCHEMA
from tests.test_v0106_browser_m1 import make_controller

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")
APP_HTML = (ROOT / "ui" / "app.html").read_text(
    encoding="utf-8")


def tool_block(name, arguments):
    return ("```mothership-tool\n"
            + json.dumps({"name": name,
                          "arguments": arguments})
            + "\n```")


class ToolCallValidationTest(unittest.TestCase):
    def parse(self, answer):
        return chat_actions.parse_browser_tool_calls(
            answer, BROWSER_TOOL_SCHEMA)

    def test_valid_calls_for_every_schema_tool(self):
        samples = {
            "browser_navigate": {"url": "https://x.example/"},
            "browser_snapshot": {},
            "browser_find": {"query": "submit"},
            "browser_click": {"ref": "e1_3"},
            "browser_fill": {"ref": "e1_1", "text": ""},
            "browser_press": {"key": "Enter"},
            "browser_wait": {"condition": "text",
                             "value": "done",
                             "timeout_s": 2.5},
            # Lane D tab tools ride the same schema and
            # the same chat whitelist/gates (integration).
            "browser_tabs": {},
            "browser_tab_open": {"url": "https://x.example/",
                                 "activate": False},
            "browser_tab_close": {"tab_id": "t2"},
            "browser_tab_switch": {"tab_id": "t1"},
            "browser_console": {"tab_id": "t1",
                                "max_entries": 5},
            "browser_network": {"max_entries": 5},
        }
        self.assertEqual(
            set(samples),
            {t["name"] for t in BROWSER_TOOL_SCHEMA})
        for name, arguments in samples.items():
            calls, refused = self.parse(
                tool_block(name, arguments))
            self.assertEqual(refused, [], name)
            self.assertEqual(calls[0]["name"], name)
            self.assertEqual(calls[0]["arguments"], arguments)
            action = next(t["action"]
                          for t in BROWSER_TOOL_SCHEMA
                          if t["name"] == name)
            self.assertEqual(calls[0]["action"], action)

    def test_broken_or_unknown_executes_nothing(self):
        bad = [
            "```mothership-tool\n{not json}\n```",
            "```mothership-tool\n[1,2]\n```",
            tool_block("browser_evaluate", {"code": "1"}),
            tool_block("browser_snapshot", {"bogus": 1}),
            tool_block("browser_snapshot",
                       {"max_chars": "lots"}),
            tool_block("browser_snapshot",
                       {"max_chars": True}),
            tool_block("browser_snapshot",
                       {"max_chars": 10}),
            tool_block("browser_navigate", {}),
            tool_block("browser_navigate", {"url": "  "}),
            tool_block("browser_wait",
                       {"condition": "cookie", "value": "x"}),
            tool_block("browser_click", {}),
            tool_block("browser_click",
                       {"ref": "e1_1", "selector": "#x"}),
            tool_block("browser_fill",
                       {"ref": "e1_1", "text": "x",
                        "submit": "yes"}),
            # redacted secret value must never be typed
            "```mothership-tool\n{\"name\": \"browser_fill\","
            " \"arguments\": {\"ref\": \"e1_1\", \"text\":"
            " \"[redacted]\"}}\n```",
            # two blocks: dependent calls must round-trip
            tool_block("browser_snapshot", {})
            + tool_block("browser_click", {"ref": "e1_1"}),
            "```mothership-tool\n{\"name\":"
            " \"browser_snapshot\", \"arguments\": {},"
            " \"extra\": 1}\n```",
        ]
        for answer in bad:
            calls, refused = self.parse(answer)
            self.assertEqual(calls, [], answer)
            self.assertEqual(len(refused), 1, answer)
            self.assertTrue(refused[0]["reason"], answer)

    def test_no_block_is_plain_answer(self):
        self.assertEqual(self.parse("halo saja"), ([], []))

    def test_prompt_catalogue_generated_from_schema(self):
        custom = [dict(BROWSER_TOOL_SCHEMA[1],
                       name="browser_look",
                       description="Look at the page.")]
        messages = chat_transport.build_messages(
            {}, [], [], "lihat", browser_tools=custom)
        prompt = messages[0]["content"]
        self.assertIn("browser_look", prompt)
        self.assertIn("Look at the page.", prompt)
        self.assertIn("mothership-tool", prompt)
        # Real schema: every tool name reaches the prompt.
        prompt = chat_transport.build_messages(
            {}, [], [], "lihat",
            browser_tools=BROWSER_TOOL_SCHEMA)[0]["content"]
        for tool in BROWSER_TOOL_SCHEMA:
            self.assertIn(tool["name"], prompt)
        # Discuss/plan never get the protocol.
        for mode in ("discuss", "plan"):
            prompt = chat_transport.build_messages(
                {}, [], [], "lihat", composer_mode=mode,
                browser_tools=BROWSER_TOOL_SCHEMA
                )[0]["content"]
            self.assertIn("not available in this turn",
                          prompt, mode)


class ChatToolLoopTest(unittest.TestCase):
    def make_app(self, transport, browser_on=True,
                 controller=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = pathlib.Path(tmp.name) / "ws"
        ws.mkdir()
        app = MotherShipApp(
            str(pathlib.Path(tmp.name) / "home"),
            workspace_root=str(ws),
            chat_transport_seam=transport)
        self.addCleanup(app.close)
        if browser_on:
            app.set_setting(
                "experimental_browser_control", True)
        if controller is not None:
            app._browser = controller
        return app, ws

    def test_snapshot_result_returns_to_model_and_chat(self):
        seen = []

        def transport(messages):
            seen.append(messages)
            system = messages[0]["content"]
            assert "browser_snapshot" in system
            if len(seen) == 1:
                yield ("Saya lihat halamannya.\n"
                       + tool_block("browser_snapshot", {}))
            else:
                # Tool result came back as data carrying the
                # real snapshot refs, untrusted-labelled.
                last = messages[-1]["content"]
                assert "Tool result (data" in last
                assert "e1_3" in last
                assert "Submit order" in last
                yield "Ada tombol Submit order (e1_3)."

        app, _ws = self.make_app(
            transport, controller=make_controller())
        events = list(app.chat_events({
            "message": "apa isi halaman ini?",
            "history": [], "request_id": "req-tool-1"}))
        tools = [e for e in events if e["type"] == "tool"]
        self.assertEqual(len(tools), 1)
        self.assertEqual(tools[0]["status"], "ok")
        self.assertIn("e1_3",
                      tools[0]["result"]["snapshot"])
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("Browser tool browser_snapshot ran",
                      text)
        self.assertIn("Submit order (e1_3)", text)
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(events[-1]["tool_rounds"], 1)
        self.assertEqual(len(seen), 2)
        # Replay executes nothing twice.
        replay = list(app.chat_events({
            "message": "apa isi halaman ini?",
            "history": [], "request_id": "req-tool-1"}))
        self.assertEqual(
            [e for e in replay if e["type"] == "tool"],
            tools)
        self.assertEqual(len(seen), 2)

    def test_stale_ref_forwarded_then_resnapshot(self):
        answers = iter([
            tool_block("browser_click", {"ref": "e7_3"}),
            tool_block("browser_snapshot", {}),
            "Ref basi, snapshot ulang selesai.",
        ])
        payloads = []

        def transport(messages):
            if "Tool result" in messages[-1]["content"]:
                payloads.append(messages[-1]["content"])
            yield next(answers)

        controller = make_controller()
        controller.snapshot()  # generation 1; e7_* is stale
        app, _ws = self.make_app(
            transport, controller=controller)
        events = list(app.chat_events(
            {"message": "klik submit", "history": []}))
        tools = [e for e in events if e["type"] == "tool"]
        self.assertEqual(tools[0]["status"], "error")
        self.assertEqual(tools[0]["code"],
                         "browser.stale_ref")
        self.assertEqual(tools[1]["status"], "ok")
        self.assertIn("browser.stale_ref", payloads[0])
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("browser_click failed", text)
        self.assertIn("[browser.stale_ref]", text)
        self.assertEqual(events[-1]["tool_rounds"], 2)

    def test_takeover_forwarded_honestly(self):
        answers = iter([
            tool_block("browser_snapshot", {}),
            "Kamu sedang mengambil alih browser; saya "
            "berhenti sampai kamu resume.",
        ])

        def transport(messages):
            yield next(answers)

        controller = make_controller()
        controller.takeover()
        app, _ws = self.make_app(
            transport, controller=controller)
        events = list(app.chat_events(
            {"message": "lihat halaman", "history": []}))
        tools = [e for e in events if e["type"] == "tool"]
        self.assertEqual(tools[0]["status"], "error")
        self.assertEqual(tools[0]["code"],
                         "browser.takeover")
        self.assertNotIn("Input.insertText",
                         controller._cdp.methods())

    def test_external_action_waits_for_approval_card(self):
        def transport(messages):
            yield tool_block(
                "browser_navigate",
                {"url": "https://example.org/form"})

        controller = make_controller(
            "https://example.org/form")
        app, _ws = self.make_app(
            transport, controller=controller)
        events = list(app.chat_events(
            {"message": "buka example", "history": []}))
        approvals = [e for e in events
                     if e["type"] == "approval"]
        self.assertEqual(len(approvals), 1)
        card = approvals[0]["card"]
        self.assertEqual(card["scope"], "browser:external")
        self.assertEqual(
            approvals[0]["browser_tool"]["name"],
            "browser_navigate")
        # Nothing navigated before approval.
        self.assertNotIn("Page.navigate",
                         controller._cdp.methods())
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("held for your approval", text)
        # Reject: still nothing runs, card consumed.
        app.resolve_decision(card["id"], "reject")
        self.assertNotIn("Page.navigate",
                         controller._cdp.methods())

    def test_approved_external_action_runs_once(self):
        def transport(messages):
            yield tool_block(
                "browser_fill",
                {"ref": "e1_1", "text": "Rangga"})

        controller = make_controller(
            "https://example.org/form")
        controller.snapshot()
        app, _ws = self.make_app(
            transport, controller=controller)
        events = list(app.chat_events(
            {"message": "isi nama", "history": []}))
        approval = [e for e in events
                    if e["type"] == "approval"][0]
        card = approval["card"]
        self.assertNotIn("Input.insertText",
                         controller._cdp.methods())
        # Approving runs the exact stored action once
        # through the same browser_action owner (lane B:
        # approval from Proof/chat/drawer all execute; no
        # surface needs to hold the payload any more).
        view = app.resolve_decision(card["id"], "approve")
        self.assertEqual(view["status"], "consumed")
        self.assertEqual(view["outcome_state"], "succeeded")
        self.assertEqual(
            view["agent_result"]["filled"], "e1_1")
        # Card is consumed: a second run is refused.
        with self.assertRaises(Exception):
            app.browser_action({
                "action": "fill", "source": "agent",
                "approval_id": card["id"],
                "ref": "e1_1", "text": "Rangga"})

    def test_tool_block_refused_when_browser_off(self):
        def transport(messages):
            assert "not available in this turn" in \
                messages[0]["content"]
            yield tool_block("browser_snapshot", {})

        controller = make_controller()
        app, _ws = self.make_app(
            transport, browser_on=False,
            controller=controller)
        events = list(app.chat_events(
            {"message": "lihat", "history": []}))
        self.assertEqual(
            [e for e in events if e["type"] == "tool"], [])
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("was not run", text)
        self.assertIn("Nothing was executed", text)

    def test_broken_tool_block_refused_in_chat(self):
        def transport(messages):
            yield "```mothership-tool\n{rusak}\n```"

        app, _ws = self.make_app(
            transport, controller=make_controller())
        events = list(app.chat_events(
            {"message": "lihat", "history": []}))
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("Browser tool call refused", text)
        self.assertIn("not valid JSON", text)
        self.assertEqual(events[-1]["tool_rounds"], 0)

    def test_round_cap_stops_model_loop(self):
        def transport(messages):
            yield tool_block("browser_snapshot", {})

        app, _ws = self.make_app(
            transport, controller=make_controller())
        events = list(app.chat_events(
            {"message": "loop terus", "history": []}))
        tools = [e for e in events if e["type"] == "tool"]
        self.assertEqual(len(tools), 4)
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("round limit (4)", text)
        self.assertEqual(events[-1]["tool_rounds"], 4)


class ProposalDiffTest(unittest.TestCase):
    def make_app(self, answers):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = pathlib.Path(tmp.name) / "ws"
        ws.mkdir()
        queue = iter(answers)

        def transport(messages):
            yield next(queue)

        app = MotherShipApp(
            str(pathlib.Path(tmp.name) / "home"),
            workspace_root=str(ws),
            chat_transport_seam=transport)
        self.addCleanup(app.close)
        return app, ws

    def propose(self, app, path, content):
        events = list(app.chat_events(
            {"message": "tulis", "history": []}))
        approvals = [e for e in events
                     if e["type"] == "approval"]
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        return approvals, text

    def test_existing_file_diff_and_exact_approve(self):
        app, ws = self.make_app([
            "```mothership-file path=notes/a.md\n"
            "satu\nDUA\ntiga\n```"])
        target = ws / "notes" / "a.md"
        target.parent.mkdir()
        target.write_text("satu\ndua\ntiga\n")
        approvals, _text = self.propose(
            app, "notes/a.md", None)
        card = approvals[0]["card"]
        fw = card["file_write"]
        self.assertFalse(fw["is_new"])
        self.assertEqual(
            (fw["additions"], fw["deletions"]), (1, 1))
        self.assertIn("--- a/notes/a.md", fw["diff"])
        self.assertIn("-dua", fw["diff"])
        self.assertIn("+DUA", fw["diff"])
        self.assertNotIn("content", fw)
        # Review aggregate carries the same diff card.
        review = app.review_state()
        item = [i for i in review["items"]
                if i["id"] == card["id"]][0]
        self.assertEqual(
            item["card"]["file_write"]["diff"], fw["diff"])
        resolved = app.resolve_decision(card["id"],
                                        "approve")
        self.assertTrue(resolved["agent_result"]["saved"])
        self.assertEqual(target.read_text(encoding="utf-8"),
                         "satu\nDUA\ntiga\n")

    def test_new_file_diff_and_reject_writes_nothing(self):
        app, ws = self.make_app([
            "```mothership-file path=baru.txt\n"
            "halo\n```"])
        approvals, _text = self.propose(app, "baru.txt",
                                        None)
        fw = approvals[0]["card"]["file_write"]
        self.assertTrue(fw["is_new"])
        self.assertIn("--- /dev/null", fw["diff"])
        self.assertIn("+halo", fw["diff"])
        app.resolve_decision(approvals[0]["card"]["id"],
                             "reject")
        self.assertFalse((ws / "baru.txt").exists())

    def test_stale_diff_refuses_write(self):
        app, ws = self.make_app([
            "```mothership-file path=a.txt\nbaru\n```",
            "```mothership-file path=b.txt\nbaru\n```"])
        (ws / "a.txt").write_text("lama\n")
        approvals, _ = self.propose(app, "a.txt", None)
        card = approvals[0]["card"]
        (ws / "a.txt").write_text("diubah orang lain\n")
        resolved = app.resolve_decision(card["id"],
                                        "approve")
        self.assertFalse(resolved["agent_result"]["saved"])
        self.assertEqual((ws / "a.txt").read_text(encoding="utf-8"),
                         "diubah orang lain\n")
        # New-file proposal whose path appears meanwhile
        # also refuses instead of overwriting blind.
        approvals, _ = self.propose(app, "b.txt", None)
        card = approvals[0]["card"]
        (ws / "b.txt").write_text("sudah ada\n")
        resolved = app.resolve_decision(card["id"],
                                        "approve")
        self.assertFalse(resolved["agent_result"]["saved"])
        self.assertEqual((ws / "b.txt").read_text(encoding="utf-8"),
                         "sudah ada\n")

    def test_escape_secret_and_binary_still_refused(self):
        app, ws = self.make_app([
            "```mothership-file path=../evil.md\nisi\n```",
            "```mothership-file path=.env\nisi\n```",
            "```mothership-file path=bin.dat\nisi\n```",
        ])
        (ws / "bin.dat").write_bytes(b"\x00\x01\x02")
        for _ in range(3):
            approvals, text = self.propose(app, "x", None)
            self.assertEqual(approvals, [])
            self.assertIn("Nothing was written", text)
        self.assertFalse((ws.parent / "evil.md").exists())
        self.assertFalse((ws / ".env").exists())
        self.assertEqual((ws / "bin.dat").read_bytes(),
                         b"\x00\x01\x02")

    def test_diff_unit_edges(self):
        same = chat_actions.proposal_diff(
            "a.txt", "x\n", "x\n")
        self.assertTrue(same["unchanged"])
        self.assertEqual(same["diff"], "")
        newline = chat_actions.proposal_diff(
            "a.txt", "x", "x\n")
        self.assertFalse(newline["unchanged"])
        self.assertIn("final newline", newline["diff"])
        big = chat_actions.proposal_diff(
            "a.txt", None, "baris\n" * 5000)
        self.assertTrue(big["truncated"])
        self.assertEqual(big["additions"], 5000)
        self.assertLessEqual(
            len(big["diff"]), chat_actions.MAX_DIFF_CHARS)

    def test_ui_renders_diff_and_browser_approval(self):
        # Both approval surfaces show the diff; chat card
        # retries the exact browser action after approval.
        # One shared diff renderer for decision card,
        # Proof review list and approval history (lane B).
        self.assertIn("diffDetailsHtml(d.file_write)", APP_JS)
        self.assertIn("diffDetailsHtml(card.file_write)",
                      APP_JS)
        self.assertIn("fw.diff", APP_JS)
        self.assertIn("proposal-diff", APP_JS)
        self.assertIn("Approve browser action", APP_JS)
        self.assertIn('api("/api/browser"', APP_JS)
        self.assertIn("approval_id:card.id", APP_JS)
        self.assertIn('event.type==="tool"', APP_JS)
        self.assertIn("event.browser_tool", APP_JS)


def slice_fn(src, start, end):
    return src[src.index(start):src.index(end,
                                           src.index(start))]


NODE_DISCONNECT = r"""
"use strict";
const fs = require("fs");
const spec = JSON.parse(
  fs.readFileSync(process.argv[2], "utf8"));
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
const stillDemo = spec.stillDemo.map(t => makeEl("DIV", t));
const views = ["welcome", "chat", "settings"].map(name => {
  const el = makeEl("SECTION");
  el.id = "view-" + name;
  if (name === "chat") el.classList.add("active");
  return el; });
const body = makeEl("BODY");
global.document = { body, activeElement: null };
global.location = { protocol: "http:" };
function $(sel) {
  if (!byId[sel]) byId[sel] = makeEl("DIV");
  return byId[sel]; }
function $$(sel) {
  if (sel === "[data-still-demo]") return stillDemo.slice();
  if (sel === ".view") return views.slice();
  return []; }
let localConnected = true;
let connectedVersion = "";
let stateLabelsApplied = false;
let chatBadgeKey = "chatBadgeDemo";
const state = { settings: { language: "English" } };
let localToken = "tab-token";
let connectorServer = {}, vaultKeys = ["x"];
function storeToken(v) { localToken = v; }
function renderCards() {}
function renderDemoDynamic() {
  $("#decision-card").hidden = false; }
function renderBrowser() {}
function toast() {}
function load(code, name) {
  eval(code + "\nglobalThis." + name + "=" + name + ";"); }
load(spec.i18n, "I18N");
load(spec.uiText, "uiText");
function setChatBadge(k) { chatBadgeKey = k;
  $("#chat-mode-badge").textContent = uiText(k); }
load(spec.setConnectedLabels, "setConnectedLabels");
load(spec.setDemoLabels, "setDemoLabels");
load(spec.markTokenStale, "markTokenStale");
const snap = () => ({
  bodyConnected: body.classList.contains("ms-connected"),
  stillVisible: stillDemo.filter(
    e => e.style.display !== "none").length,
  stillTexts: stillDemo.map(e => e.textContent),
  chatBadge: $("#chat-mode-badge").textContent,
  hdr: $("#hdr-state").textContent,
  decisionCardHidden: $("#decision-card").hidden,
  activeView: views.filter(
    v => v.classList.contains("active"))
    .map(v => v.id),
  localConnected: localConnected });
$("#decision-card").hidden = true;  // startLivePolling did
setConnectedLabels("0.10.6", []);
const connected = snap();
// Real disconnect entry point (401 after server restart),
// not setDemoLabels called directly.
markTokenStale();
const disconnected = snap();
setConnectedLabels("0.10.6", []);
const reconnected = snap();
console.log(JSON.stringify(
  {connected, disconnected, reconnected}));
"""


class DisconnectSampleTest(unittest.TestCase):
    def test_mark_token_stale_restores_authored_sample(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        still = re.findall(r"data-still-demo[^>]*>([^<]+)<",
                           APP_HTML)
        # Lane F2 removed the custom-connector demo
        # badge together with its button: 8 -> 7.
        self.assertGreaterEqual(len(still), 7)
        spec = {
            "stillDemo": still,
            "i18n": slice_fn(
                APP_JS, "const I18N={",
                "/* One lookup for dynamic strings"),
            "uiText": slice_fn(
                APP_JS, "function uiText(",
                "/* Re-render connected/demo"),
            "setConnectedLabels": slice_fn(
                APP_JS, "function setConnectedLabels(",
                "function setDemoLabels()"),
            "setDemoLabels": slice_fn(
                APP_JS, "function setDemoLabels()",
                "async function refreshConnectedState()"),
            "markTokenStale": slice_fn(
                APP_JS, "function markTokenStale()",
                "/* Same-tab relaunch"),
        }
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = pathlib.Path(tmp) / "spec.json"
            harness = pathlib.Path(tmp) / "harness.cjs"
            spec_path.write_text(json.dumps(spec),
                                 encoding="utf-8")
            harness.write_text(NODE_DISCONNECT,
                               encoding="utf-8")
            proc = subprocess.run(
                [node, str(harness), str(spec_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        # Connected: zero sample labels visible, example
        # card hidden, chat view active.
        self.assertEqual(out["connected"]["stillVisible"],
                         0)
        self.assertTrue(
            out["connected"]["decisionCardHidden"])
        self.assertEqual(out["connected"]["activeView"],
                         ["view-chat"])
        # Disconnect via markTokenStale: authored text back
        # exactly, example card back, wizard does NOT
        # replace the chat view.
        disc = out["disconnected"]
        self.assertFalse(disc["bodyConnected"])
        self.assertFalse(disc["localConnected"])
        self.assertEqual(disc["stillVisible"], len(still))
        self.assertEqual(disc["stillTexts"], still)
        self.assertTrue(any(
            t.startswith("Sample line")
            for t in disc["stillTexts"]))
        self.assertEqual(disc["chatBadge"], "Preview")
        self.assertEqual(disc["hdr"], "Preview")
        self.assertFalse(disc["decisionCardHidden"])
        self.assertEqual(disc["activeView"], ["view-chat"])
        # Reconnect hides everything again.
        self.assertEqual(out["reconnected"]["stillVisible"],
                         0)


if __name__ == "__main__":
    unittest.main()
