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
        # honest warning: Test lists only; a tool runs only
        # behind its approval card, never from this card
        self.assertIn("Test runs the command you chose", html)
        self.assertIn("approval", html.split('id="mcp-card"')[1]
                      .split('id="mcp-list"')[0])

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
        self.assertIn('uiText(builtin?"builtinBadge"', block)
        self.assertIn(
            'builtinBadge:"Built-in \u00b7 read-only"',
            read("ui/mothership-app.js"))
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
        self.assertIn('uiText("browserPageContext"', ask)
        self.assertIn(
            'browserPageContext:"[Browser page]',
            read("ui/mothership-app.js"))
        self.assertIn('show("chat")', ask)
        # honest toast when no page is open
        self.assertIn('uiText("askPageNoPage")', ask)
        self.assertIn(
            "No page open in the browser drawer",
            read("ui/mothership-app.js"))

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

    def test_badge_reconciles_on_periodic_refresh(self):
        # Regression (badge audit, 20 Dec 2026): one failed
        # /api/review during an event refresh left the badge
        # stale forever, because refreshApprovals (periodic
        # tick, visibilitychange, float) refreshed the cards
        # but not the badge, and the event was already seen.
        js = read("ui/mothership-app.js")
        self.assertEqual(js.count("function refreshProofBadge("), 1)
        self.assertEqual(js.count("function setProofBadge("), 1)
        approvals = js.split("async function refreshApprovals(){")[1] \
            .split("}")[0]
        self.assertIn("refreshProofBadge()", approvals)
        # badge-only fetch: no review-strip re-render, so the
        # periodic tick cannot clobber plan-annotation drafts
        badge_fn = js.split("async function refreshProofBadge(){")[1] \
            .split("function setProofBadge(")[0]
        self.assertIn('api("/api/review",null)', badge_fn)
        self.assertNotIn("review-strip", badge_fn)
        self.assertNotIn("innerHTML", badge_fn)
        # sequence token: only the latest-issued review read
        # may write the badge (loadReview shares the token)
        self.assertIn("const seq=++proofBadgeSeq", badge_fn)
        self.assertIn("seq===proofBadgeSeq", badge_fn)
        review_fn = js.split("async function loadReview(){")[1] \
            .split("document.addEventListener")[0]
        self.assertIn("const badgeSeq=++proofBadgeSeq", review_fn)
        self.assertIn("badgeSeq===proofBadgeSeq", review_fn)
        # hidden at zero / preview, both placements one owner
        self.assertIn('$$(".proof-badge")', js)
        css = read("ui/app-shell.css")
        self.assertIn(".proof-badge[hidden]{display:none}", css)

    def test_badge_visible_when_sidebar_collapsed(self):
        # Regression (badge audit, 20 Dec 2026): at >=900px
        # styles.css hides #nav-more (expanded sidebar shows
        # the Proof cluster inline) while the collapsed rules
        # hide that cluster, so collapsed desktop had no
        # Proof entry and no visible pending badge at all.
        css = read("ui/app-shell.css")
        self.assertIn(
            "body.app-shell.sidebar-collapsed #nav-more"
            "{display:flex}", css)
        self.assertIn(
            "body.app-shell.sidebar-collapsed nav.thumb"
            ".proof-open", css)
        # the expanded-desktop rule it overrides still exists,
        # so expanded layout is unchanged
        styles = read("ui/styles.css")
        self.assertIn("#nav-more{display:none}", styles)

class NoRegressions(unittest.TestCase):
    def test_version_and_logo_untouched(self):
        html = read("ui/app.html")
        # Version is plain text in the header (P0 overhaul:
        # update check lives in About + palette); exact
        # version text stays, check stays reachable.
        self.assertRegex(
            html,
            r'<span[^>]*id="hdr-version"[^>]*>v0\.10\.23'
            r'</span>')
        self.assertIn('id="about-update-check"', html)
        self.assertIn("mothership-header-dot-pixel.webm", html)
    def test_composer_still_fixed(self):
        css = read("ui/app-shell.css")
        self.assertIn("body.app-shell .chat-card{display:flex",
                      css)
        self.assertIn("body.app-shell .composer-shell{flex:none}",
                      css)

if __name__ == "__main__":
    unittest.main()
