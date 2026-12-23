"""Drawer tab strip: backend tab registry rendered in the
browser drawer, manual switch/close/new in takeover only.

One owner: theme.js births the strip shell (the drawer
markup owner), mothership-app.js renders browserState.tabs
from /api/browser and sends tabs/tab_open/tab_switch/
tab_close back to that same endpoint. No second tab state.
"""
import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def read(p):
    return (ROOT / p).read_text(encoding="utf-8")


THEME = read("ui/theme.js")
APP = read("ui/mothership-app.js")
CSS = read("ui/styles.css")
SERVER = read("mothership_app/app_server.py")
CONTROL = read("mothership_app/browser_control.py")


class StripShell(unittest.TestCase):
    def test_shell_in_drawer_owner_born_hidden_locked(self):
        self.assertIn('id="drawer-tabs" hidden', THEME)
        self.assertIn('role="tablist"', THEME)
        self.assertIn('aria-label="Browser tabs"', THEME)
        self.assertIn('id="drawer-tab-new"', THEME)
        self.assertIn('aria-label="New tab"', THEME)
        self.assertIn('data-tip="New tab"', THEME)
        # Strip sits above the address field, like a browser.
        self.assertLess(THEME.index('id="drawer-tabs"'),
                        THEME.index('id="drawer-address"'))

    def test_css_scrolls_instead_of_overflowing(self):
        self.assertIn(".drawer-tab-strip", CSS)
        self.assertIn("overflow-x:auto", CSS)
        self.assertIn(".drawer-tabs[hidden]{display:none}",
                      CSS)
        self.assertIn(".drawer-tab.is-active", CSS)
        self.assertIn("text-overflow:ellipsis", CSS)
        # Tokens only, no literal palette in the strip block.
        block = CSS[CSS.index(".drawer-tabs{"):
                    CSS.index("@media(min-width:1100px)")]
        self.assertNotIn("#", block.replace(
            "drawer-tab", ""))


class StripWiring(unittest.TestCase):
    def test_actions_go_to_existing_endpoint_manual(self):
        for action in ('action:"tabs"', 'action:"tab_open"',
                       'action:"tab_switch"',
                       'action:"tab_close"'):
            self.assertIn(action, APP)
        self.assertEqual(
            APP.count('source:"manual",tab_id:tabId'), 2)
        # Backend really serves these actions.
        for action in ('"tabs"', '"tab_open"',
                       '"tab_close"', '"tab_switch"'):
            self.assertIn(action, SERVER)

    def test_state_comes_from_backend_not_ui_guess(self):
        self.assertIn("browserState.tabs", APP)
        self.assertIn("browserState.active_tab_id", APP)
        self.assertIn("data.result.tabs", APP)
        # No persisted or parallel tab registry in the UI.
        self.assertNotIn("ms-drawer-tabs", APP)
        self.assertNotIn("drawerTabs =", APP)

    def test_lock_owner_and_reason_shared_with_drive(self):
        self.assertIn('dis("#drawer-tab-new",drive)', APP)
        self.assertIn("renderBrowserTabs(drive,why)", APP)
        self.assertIn("to unlock this control", APP)

    def test_refresh_after_lifecycle_actions(self):
        # start, takeover/resume, navigate, history, drawer
        # reopen, approved retry, tab action itself.
        self.assertGreaterEqual(
            APP.count("refreshBrowserTabs()"), 7)
        self.assertIn("await refreshBrowserTabs();", APP)

    def test_close_last_reason_surfaces_verbatim(self):
        # Backend refusal text is shown, not swallowed or
        # pre-empted by hiding the close button.
        self.assertIn("cannot close the last tab", CONTROL)
        self.assertIn(
            'toast(uiText("browserError",{error:err.message}))',
            APP)
        self.assertIn('browserError:"Browser: {error}"', APP)
        self.assertIn("status.textContent=err.message", APP)
        self.assertIn("data-tab-close", APP)

    def test_keyboard_contract(self):
        for token in ('role="tab"', "aria-selected",
                      'aria-keyshortcuts="Delete"',
                      '"ArrowRight"', '"ArrowLeft"',
                      '"Home"', '"End"', '"Delete"'):
            self.assertIn(token, APP)

    def test_js_syntax(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        for f in ("ui/mothership-app.js", "ui/theme.js"):
            proc = subprocess.run(
                [node, "--check", str(ROOT / f)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            self.assertEqual(proc.returncode, 0,
                             f + ": " + proc.stderr)


NODE_PROBE = r"""
const fs = require("fs");
const spec = JSON.parse(fs.readFileSync(process.argv[2],
  "utf8"));
const esc = v => String(v == null ? "" : v)
  .replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",
    ">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const state = {settings:{language:"English"}};
eval(spec.i18n.replace("const I18N=", "globalThis.I18N="));
eval(spec.uiText.replace("function uiText(",
  "globalThis.uiText=function("));
eval(spec.helpers);
const tabs = [
  {tab_id:"t1", title:"Example <script>alert(1)</script>",
   url:"https://example.org/deep/path?q=secret"},
  {tab_id:"t2", title:null, url:"about:blank"},
  {tab_id:"t3", title:"Docs",
   url:"http://127.0.0.1:8765/docs"}];
const open = browserTabStripHtml(tabs, "t2", false,
  "Take over first");
const locked = browserTabStripHtml(tabs, "t2", true,
  "Take over first");
const noActive = browserTabStripHtml(tabs, "t99", false,
  "Take over first");
console.log(JSON.stringify({
  short: [shortTabUrl("https://example.org/a/b?x=1"),
    shortTabUrl("about:blank"), shortTabUrl(null),
    shortTabUrl("https://example.org/")],
  open, locked, noActive}));
"""


class StripRenderProbe(unittest.TestCase):
    def test_render_html_contract(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        start = APP.index("function shortTabUrl(")
        end = APP.index("function renderBrowserTabs(")
        def slice_fn(start_marker, end_marker):
            return APP[APP.index(start_marker):
                       APP.index(end_marker,
                                 APP.index(start_marker))]
        spec = {"helpers": APP[start:end],
                "i18n": slice_fn(
                    "const I18N={",
                    "/* One lookup for dynamic strings"),
                "uiText": slice_fn(
                    "function uiText(",
                    "/* Re-render connected/demo")}
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = pathlib.Path(tmp) / "spec.json"
            harness = pathlib.Path(tmp) / "harness.cjs"
            spec_path.write_text(json.dumps(spec),
                                 encoding="utf-8")
            harness.write_text(NODE_PROBE, encoding="utf-8")
            proc = subprocess.run(
                [node, str(harness), str(spec_path)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["short"], [
            "example.org/a/b", "about:blank", "",
            "example.org"])
        html = out["open"]
        # Untrusted title is escaped, query string dropped.
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("q=secret", html)
        # Active tab selected + roving tabindex.
        self.assertEqual(html.count('aria-selected="true"'), 1)
        self.assertIn('data-tab-id="t2" aria-selected="true"',
                      html)
        self.assertEqual(html.count('tabindex="0"'), 1)
        self.assertIn("Blank page", html)
        self.assertIn("Current tab: Blank page", html)
        # One close button per tab, labelled, Delete hinted.
        self.assertEqual(html.count("data-tab-close="), 3)
        self.assertIn("Close tab: Docs", html)
        self.assertIn("Delete closes this tab", html)
        self.assertIn('aria-disabled="false"', html)
        locked = out["locked"]
        self.assertNotIn('aria-disabled="false"', locked)
        self.assertIn(
            "Take over first to unlock this control", locked)
        # Unknown active id: nothing selected, first tab
        # still keyboard-reachable.
        self.assertNotIn('aria-selected="true"',
                         out["noActive"])
        self.assertEqual(out["noActive"].count(
            'tabindex="0"'), 1)


if __name__ == "__main__":
    unittest.main()
