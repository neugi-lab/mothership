"""v0.10.5 lane B UI guards: MCP card, companion chips,
browser co-pilot ask, voice pill, Proof badge. Static only;
backend MCP endpoints are the backend lane's contract."""
import pathlib, unittest
ROOT = pathlib.Path(__file__).resolve().parent.parent
def read(p): return (ROOT / p).read_text(encoding="utf-8")

class McpCard(unittest.TestCase):
    def test_card_markup_preview_disabled(self):
        html = read("ui/app.html")
        self.assertIn('id="mcp-card"', html)
        self.assertIn('id="mcp-list"', html)
        self.assertIn('id="mcp-form"', html)
        for fid in ("mcp-name", "mcp-transport", "mcp-target",
                    "mcp-add"):
            self.assertIn('id="%s"' % fid, html)
        # form ships disabled: preview cannot submit anything
        self.assertIn('id="mcp-name" type="text" maxlength="80"\n'
                      '        autocomplete="off" placeholder="Name" disabled',
                      html)
        self.assertIn('<option value="stdio">stdio</option>', html)
        self.assertIn('<option value="http">http</option>', html)
        # honest one-line warning, tools/call never from UI
        self.assertIn("Test runs the command you chose", html)
        self.assertIn("never calls tools/call", html)

    def test_mcp_js_contract_and_no_innerhtml(self):
        js = read("ui/mothership-app.js")
        block = js.split("/* MCP servers card")[1].split(
            "let voiceStatusCache")[0]
        self.assertIn('api("/api/mcp/servers",null)', block)
        self.assertIn('encodeURIComponent(id)+"/"+action', block)
        self.assertIn('{enabled:btn.dataset.mcpEnabled!=="1"}',
                      block)
        self.assertIn('s.kind==="default"', block)
        self.assertIn('api("/api/mcp/servers",body', block)
        self.assertIn("Built-in · read-only", block)
        # server data via DOM/textContent only
        self.assertNotIn("innerHTML", block)
        self.assertIn("textContent", block)
        # built-in rows get Test/Toggle; Remove is custom-only
        self.assertIn("if(!builtin)actions.appendChild", block)
        for action in ('"test"', '"toggle"', '"remove"'):
            self.assertIn(action, block)
        self.assertIn("aria-pressed", block)
        self.assertIn("dataset.tip", block)

class CompanionChips(unittest.TestCase):
    def test_one_chip_component_two_lists(self):
        js = read("ui/mothership-app.js")
        self.assertEqual(js.count("function renderChips("), 1)
        # Chips live in the I18N dictionary (v0.10.5):
        # English default, Indonesian gated in the id block.
        self.assertIn("starterChips()", js)
        self.assertIn("followupChips()", js)
        for label in ("Audit my workspace",
                      "Explain the browser page",
                      "Review the latest proof",
                      "Plan a task",
                      "Show the line evidence",
                      "Turn it into a plan",
                      "Run it as a Drone",
                      "Audit workspace saya",
                      "Jalankan sebagai Drone"):
            self.assertIn(label, js)
        # click fills composer + focus, never auto-sends
        self.assertIn("fillComposer(chip.fill)", js)
        self.assertIn("renderStarterChips();", js)
        self.assertIn("clearChips();", js)
        self.assertIn("renderFollowupChips();", js)
        html = read("ui/app.html")
        self.assertIn('id="chat-chips"', html)
        # chips sit above the fixed composer shell
        self.assertLess(html.index('id="chat-chips"'),
                        html.index('class="composer-shell"'))

class BrowserCopilot(unittest.TestCase):
    def test_ask_button_and_existing_state_only(self):
        theme = read("ui/theme.js")
        self.assertIn('id="drawer-ask"', theme)
        self.assertIn('aria-label="Ask about this page"', theme)
        js = read("ui/mothership-app.js")
        self.assertIn('on("#drawer-ask",askAboutPage)', js)
        ask = js.split("function askAboutPage()")[1].split(
            "/* MCP servers card")[0]
        # reuses existing state, no second endpoint/browser
        self.assertIn("browserState.url", ask)
        self.assertIn("browserState.title", ask)
        self.assertNotIn("api(", ask)
        self.assertNotIn("fetch(", ask)
        self.assertIn("[Browser page]", ask)
        self.assertIn('show("chat")', ask)
        # honest toast when no page is open
        self.assertIn("No page open in the browser drawer", ask)

class VoicePill(unittest.TestCase):
    def test_pill_markup_and_states(self):
        html = read("ui/app.html")
        self.assertIn('id="voice-pill"', html)
        self.assertIn('data-state="off"', html)
        # pill sits beside the existing mic button
        self.assertLess(html.index('id="voice-pill"'),
                        html.index('id="voice-btn"'))
        js = read("ui/mothership-app.js")
        self.assertEqual(js.count("function syncVoicePill("), 1)
        for state in ("listening", "thinking", "speaking", "off"):
            self.assertIn('"%s"' % state, js)
        # derivation over existing state, no second pipeline
        self.assertIn("voicePcmStop", js)
        self.assertIn("chatInFlight||voiceTranscribing", js)
        css = read("ui/app-shell.css")
        self.assertIn(".voice-pill", css)
        self.assertIn("prefers-reduced-motion", css)

class ProofBadge(unittest.TestCase):
    def test_badge_from_pending_count(self):
        html = read("ui/app.html")
        self.assertIn('id="proof-badge"', html)
        self.assertIn("hidden></span></button>", html)
        js = read("ui/mothership-app.js")
        self.assertIn("setProofBadge(data.pending_count)", js)
        self.assertIn("localConnected&&n>0", js)
        # refresh after approval decision + on connect
        self.assertGreaterEqual(js.count("loadReview()"), 4)
        css = read("ui/app-shell.css")
        self.assertIn(".proof-badge", css)

class NoRegressions(unittest.TestCase):
    def test_version_and_logo_untouched(self):
        html = read("ui/app.html")
        self.assertIn('id="hdr-version">v0.10.11<', html)
        self.assertIn("mothership-header-dot-pixel.webm", html)
    def test_composer_still_fixed(self):
        css = read("ui/app-shell.css")
        self.assertIn("body.app-shell .chat-card{display:flex",
                      css)
        self.assertIn("body.app-shell .composer-shell{flex:none}",
                      css)

if __name__ == "__main__":
    unittest.main()
