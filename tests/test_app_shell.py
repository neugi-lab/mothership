"""App-shell regression tests (19 Dec 2026 follow-up).

Sidebar retracts smoothly and persists, default density is the
90% zoom equivalent, Run/Stop-class actions are icon+tooltip,
Workspace IDE embeds inside the shell, every surface shares
theme tokens + the same 9-link nav, TUI speaks one language.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
SURFACES = ["index.html", "app.html", "feed.html", "editor.html",
            "workspace.html", "inspector.html", "memory.html",
            "meter.html", "v050.html"]


class AppShellTest(unittest.TestCase):
    def test_density_sidebar_tooltip_css(self):
        css = (UI / "app-shell.css").read_text(encoding="utf-8")
        self.assertIn("font-size:14.4px", css)  # 90% zoom density
        self.assertIn("--ctl-h:38px", css)
        self.assertIn("sidebar-collapsed", css)
        self.assertIn("transition:width 230ms", css)
        self.assertNotIn("[data-tip]:hover::after", css)  # one tooltip layer: theme.js .ms-tooltip
        self.assertIn(".icon-btn", css)
        self.assertIn("prefers-reduced-motion", css)
        # Colour only from theme tokens in the shell layer.
        self.assertNotRegex(css, r"#[0-9a-fA-F]{6}")

    def test_sidebar_toggle_persisted(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        js = (UI / "mothership-app.js").read_text(encoding="utf-8")
        self.assertIn('id="sidebar-toggle"', html)
        self.assertIn('aria-controls="thumb"', html)
        self.assertIn('localStorage.setItem("ms-sidebar"', js)
        self.assertIn("setSidebar", js)
        for label, tip in (
                ("Chat", "Chat with MotherShip"),
                ("Workspace",
                 "See and change the real files on this computer"),
                ("Artifacts", "Hash-pinned files from this computer"),
                ("Roles",
                 "Who is working: planner, reviewer, critic, executor"),
                ("Settings", "Preferences saved on this computer")):
            self.assertIn(f'data-tip="{tip}"', html)
            self.assertIn(f'<span class="nav-text">{label}</span>',
                          html)

    def test_icon_tooltip_actions(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        for bid in ("composer-stop", "fleet-stop", "fleet-resume",
                    "demo-run", "proactive-tick"):
            m = re.search(rf'<button[^>]*id="{bid}"[^>]*>', html)
            self.assertIsNotNone(m, bid)
            self.assertIn("icon-btn", m.group(0), bid)
            self.assertIn("data-tip=", m.group(0), bid)
            self.assertIn("aria-label=", m.group(0), bid)
        self.assertNotIn(">Global stop</button>", html)
        self.assertNotIn(">Run Drone</button>", html)

    def test_workspace_inside_shell(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        js = (UI / "mothership-app.js").read_text(encoding="utf-8")
        self.assertIn("frame-src 'self'", html)
        # One IDE iframe, three modes (Files/Editor/Terminal
        # share #view-ide; three frames diverged in state).
        self.assertEqual(
            html.count('data-ide-src="editor.html"'), 1)
        self.assertIn('id="view-ide"', html)
        self.assertIn("iframe[data-ide-src]", js)
        self.assertNotIn("Open Workspace IDE (real", html)

    def test_all_surfaces_share_tokens_and_nav(self):
        for page in sorted(UI.glob("*.html")):
            html = page.read_text(encoding="utf-8")
            self.assertIn('href="theme.css"', html, page.name)
            self.assertIn('href="app-shell.css"', html, page.name)
            self.assertIn("style-src 'self'", html, page.name)
            for target in SURFACES:
                self.assertIn(f'href="{target}"', html,
                              f"{page.name} missing {target}")
        sw = (UI / "sw.js").read_text(encoding="utf-8")
        self.assertIn("./app-shell.css", sw)
        # Cache name carries the product version so every
        # release changes sw.js bytes and the browser
        # installs the new worker (reaudit v0.9.6 stale UI).
        import version as _v
        self.assertIn(
            f"neugi-mothership-shell-v{_v.__version__}", sw)
        self.assertIn("skipWaiting", sw)
        self.assertIn("clients.claim", sw)
        self.assertIn('cache: "reload"', sw)

    def test_tui_one_language_and_q_quits(self):
        from mothership_core_session import render_tui
        en = render_tui({"model": None, "items": [
            {"chip": "ANTRE", "lane": "discuss", "text": "hi"}]},
            ansi=False)
        self.assertIn("no model yet", en)
        self.assertIn("queued, not running", en)
        self.assertIn("enter send", en)
        self.assertNotIn("Diskusi", en)
        self.assertNotIn("belum terpasang", en)
        idn = render_tui({"model": None, "language": "id",
                          "items": []}, ansi=False)
        self.assertIn("belum dipilih", idn)
        self.assertIn("enter kirim", idn)
        cli = (ROOT / "neugi_cli.py").read_text(encoding="utf-8")
        self.assertIn('text in ("q", "quit", "exit")', cli)

    def test_embedded_ide_framing_headers(self):
        # Reaudit 0c098d2 P1: DENY blocked the shell's own
        # iframe. SAMEORIGIN + frame-ancestors 'self' lets the
        # shell frame editor.html, nobody else.
        server = (ROOT / "mothership_app" / "app_server.py"
                  ).read_text(encoding="utf-8")
        self.assertNotIn('"X-Frame-Options", "DENY"', server)
        self.assertEqual(
            server.count('"X-Frame-Options", "SAMEORIGIN"'), 2)
        # Full CSP header (v0.10.4): page policy + frame
        # ancestors, API deny-all; framing stays SAMEORIGIN.
        self.assertIn("_page_csp", server)
        self.assertIn("default-src 'none'; frame-ancestors "
                      "'self'", server)
        self.assertIn("frame-ancestors 'self'", server)

    def test_no_demo_badge_when_connected(self):
        js = (UI / "mothership-app.js").read_text(encoding="utf-8")
        html = (UI / "app.html").read_text(encoding="utf-8")
        self.assertNotIn("still demo even when connected", js)
        self.assertIn('el.style.display="none"', js)
        self.assertIn(
            "body.ms-connected [data-still-demo]{display:none}",
            html)
        # Chat status is one lamp; its honest dummy/live
        # wording lives in tooltip/aria/sr-only, not a text
        # badge eating chat width (Rangga 22 Dec 2026).
        self.assertIn('class="chat-lamp" id="chat-mode-badge"',
                      html)
        self.assertIn('id="chat-mode-text"', html)

    def test_theme_picker_and_focus_ring_parity(self):
        html = (UI / "app.html").read_text(encoding="utf-8")
        theme = (UI / "theme.js").read_text(encoding="utf-8")
        self.assertIn('id="theme-picker"', html)
        for name in ("Hull Signal", "Graphite Deck",
                     "Daylight Manifest", "Beacon Contrast",
                     "Black Monogram"):
            self.assertIn(name, html)
        self.assertIn("#theme-picker", theme)
        for page in ("app.html", "editor.html", "workspace.html",
                     "inspector.html"):
            text = (UI / page).read_text(encoding="utf-8")
            self.assertNotIn("outline:3px solid", text, page)
            self.assertNotIn("outline-offset:-2px", text, page)
        memory = (UI / "memory.html").read_text(encoding="utf-8")
        # Human face 22 Dec 2026: plain "Memory", the
        # Inspector jargon left the heading.
        self.assertIn("<h2>Memory</h2>", memory)
        self.assertNotIn("Memory Inspector", memory)

    def test_footer_alignment_compact(self):
        # Rangga 21 Dec 2026: footer stacked into 3 lines with
        # dead space right, under every view. Root cause was
        # the 68ch reading measure capping the footer
        # paragraph; it stays exempt, full main-column width,
        # balanced centred wrap, compact padding. Proof
        # footers share one .site-footer rhythm.
        shell = (UI / "app-shell.css").read_text(encoding="utf-8")
        self.assertIn(
            "body.app-shell .app-footer p{max-width:none;margin:0",
            shell)
        self.assertIn("text-align:center", shell)
        self.assertIn("text-wrap:balance", shell)
        self.assertNotIn(".app-footer{max-width:1280px", shell)
        styles = (UI / "styles.css").read_text(encoding="utf-8")
        self.assertIn(".site-footer p { margin: 0;", styles)
        self.assertNotIn("padding: 24px 20px 44px", styles)
        inspector = (UI / "inspector.html").read_text(
            encoding="utf-8")
        self.assertIn('<footer class="site-footer">', inspector)
        self.assertIn("footer.site-footer{max-width:1180px",
                      inspector)


if __name__ == "__main__":
    unittest.main()
