"""Playwright browser E2E smoke (auditor roadmap lane 1).

The reaudit proved install/auto-connect/embedded IDE by hand;
this turns that walk into a CI gate. Against a real loopback
MotherShipApp server (ephemeral port, throwaway home) in a
real Chromium:

1. every ui/*.html surface opens 200 with its title and zero
   CSP violations / page errors;
2. app.html#token=... auto-connects, scrubs the fragment, and
   the token appears nowhere in URL or page text;
3. one chat round-trip streams a labelled dummy reply (no key,
   no model, no spend -- honest dummy, asserted as such);
4. the Workspace IDE embeds in the shell (editor.html iframe
   loads same-origin, framed by the shell);
5. one approval card is created and approved once, and the
   card leaves the pending list (single-use, live held);
6. the Settings MCP card lists the built-in evidence server,
   and Test shows per-tool descriptor hash + scope without
   calling a tool;
7. a stale fragment token (server restarted) lands in honest
   Not connected preview, scrubbed from URL and page text,
   never a Connected badge over 401s;
8. disconnect after a real connection (server token rotates,
   polling hits 401) restores the authored sample text in
   the chat view the user is already on: the wizard does not
   replace chat, connected showed zero sample labels.

Skip honesty: without Playwright or a browser binary this
skips locally with the reason. CI sets MOTHERSHIP_E2E_REQUIRED=1
so a missing browser is a FAILURE there, never a silent skip.
MOTHERSHIP_CHROMIUM_PATH may point at a specific Chromium
executable (local caches); CI uses `playwright install`.

Run: python -m unittest tests.e2e_browser_smoke -v
     (or discover: the file is importable but named e2e_* so
     plain `unittest discover -s tests` does not require
     Playwright on every matrix OS; the CI `browser` job runs
     it explicitly.)
"""
import os
import secrets
import pathlib
import sys
import time
import tempfile
import threading
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SURFACES = ["index.html", "app.html", "feed.html", "editor.html",
            "workspace.html", "inspector.html", "memory.html",
            "meter.html", "v050.html"]
REQUIRED = os.environ.get("MOTHERSHIP_E2E_REQUIRED") == "1"

try:
    from playwright.sync_api import sync_playwright
    _PW_ERROR = None
except Exception as exc:  # ImportError or broken install
    sync_playwright = None
    _PW_ERROR = exc


def _unavailable(reason):
    if REQUIRED:
        raise AssertionError(
            f"MOTHERSHIP_E2E_REQUIRED=1 but {reason}")
    raise unittest.SkipTest(reason)


class BrowserSmokeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if sync_playwright is None:
            _unavailable(f"playwright not importable: "
                         f"{_PW_ERROR}")
        from mothership_app.app_server import (
            MotherShipApp, make_server)
        cls._tmp = tempfile.TemporaryDirectory(
            prefix="mothership-e2e-")
        home = pathlib.Path(cls._tmp.name) / "home"
        workspace = pathlib.Path(cls._tmp.name) / "workspace"
        workspace.mkdir(parents=True)
        (workspace / "hello.txt").write_text(
            "e2e workspace file\n", encoding="utf-8")
        cls.app = MotherShipApp(str(home),
                                workspace_root=str(workspace))
        cls.server = make_server(cls.app, port=0)
        cls.port = cls.server.server_address[1]
        cls.base = f"http://127.0.0.1:{cls.port}"
        cls._thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls._thread.start()
        cls._pw = sync_playwright().start()
        launch = {"headless": True}
        exe = os.environ.get("MOTHERSHIP_CHROMIUM_PATH")
        if exe:
            launch["executable_path"] = exe
        try:
            cls.browser = cls._pw.chromium.launch(**launch)
        except Exception as exc:
            cls.server.shutdown()
            cls.server.server_close()
            cls.app.close()
            cls._pw.stop()
            cls._tmp.cleanup()
            _unavailable(f"chromium launch failed: {exc}")

    @classmethod
    def tearDownClass(cls):
        if getattr(cls, "browser", None):
            cls.browser.close()
        if getattr(cls, "_pw", None):
            cls._pw.stop()
        if getattr(cls, "server", None):
            cls.server.shutdown()
            cls.server.server_close()
        if getattr(cls, "app", None):
            # Before tmp cleanup: open chat-memory blocks
            # deleting the home on Windows (WinError 32).
            cls.app.close()
        if getattr(cls, "_tmp", None):
            cls._tmp.cleanup()

    def _page(self):
        """Fresh context+page with CSP/pageerror collectors."""
        context = self.browser.new_context()
        self.addCleanup(context.close)
        page = context.new_page()
        problems = []

        def on_console(msg):
            if msg.type == "error" and (
                    "Content Security Policy" in msg.text
                    or "Refused to" in msg.text):
                problems.append(f"CSP: {msg.text}")

        page.on("console", on_console)
        page.on("pageerror",
                lambda err: problems.append(f"pageerror: {err}"))
        return page, problems

    def _connected_page(self):
        page, problems = self._page()
        page.goto(f"{self.base}/app.html"
                  f"#connect={self.app.mint_connect_code()}")
        page.wait_for_selector("body.ms-connected",
                               timeout=15000)
        return page, problems

    def _wait_until(self, fn, timeout=30.0):
        """Poll a Python-side condition (CSP blocks page eval,
        and frame.url / streamed text commit asynchronously)."""
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            last = fn()
            if last:
                return last
            time.sleep(0.25)
        return last

    def test_every_surface_opens_without_csp_errors(self):
        for name in SURFACES:
            with self.subTest(surface=name):
                page, problems = self._page()
                resp = page.goto(f"{self.base}/{name}")
                self.assertIsNotNone(resp, name)
                self.assertEqual(resp.status, 200, name)
                self.assertIn("NeuGI MotherShip", page.title(),
                              name)
                page.wait_for_load_state("domcontentloaded",
                                         timeout=15000)
                self.assertEqual(problems, [],
                                 f"{name}: {problems}")
                page.close()

    def test_header_logo_animates_every_surface(self):
        # Mandatory branding gate (20 Dec 2026 logo audit):
        # the animated WebM, not the static fallback, is the
        # visible header logo on every surface, and its
        # clock actually advances.
        for name in SURFACES:
            with self.subTest(surface=name):
                page, problems = self._page()
                page.goto(f"{self.base}/{name}")
                video = page.locator("video.header-logo-video")
                video.wait_for(state="visible", timeout=15000)
                self.assertFalse(
                    page.locator(
                        "img.header-logo-static").is_visible(),
                    name)
                t0 = video.evaluate("v => v.currentTime")
                page.wait_for_timeout(700)
                t1 = video.evaluate("v => v.currentTime")
                paused = video.evaluate("v => v.paused")
                self.assertFalse(paused, name)
                self.assertNotEqual(t0, t1, name)
                self.assertEqual(problems, [], name)
                page.close()

    def test_logo_forced_colors_and_webm_404_fallback(self):
        # Lane B residual audit (20 Dec 2026): forced-colors
        # monogram swap and WebM 404 static fallback, the
        # two states the Windows reaudit could not simulate.
        # Explicit motion "on" must not defeat forced
        # colours (screen-blended WebM vanished on forced
        # white), and a 404 WebM must land on the visible
        # static logo, never a frozen poster or blank.
        for scheme, monogram in (
                ("light", "mothership-black-monogram"),
                ("dark", "mothership-white-monogram")):
            with self.subTest(forced=scheme):
                page, problems = self._page()
                page.emulate_media(
                    forced_colors="active", color_scheme=scheme)
                page.add_init_script(
                    "localStorage.setItem("
                    "'ms-logo-motion', 'on')")
                page.goto(f"{self.base}/app.html")
                static = page.locator("img.header-logo-static")
                static.wait_for(state="visible", timeout=15000)
                self.assertFalse(page.locator(
                    "video.header-logo-video").is_visible())
                content = static.evaluate(
                    "el => getComputedStyle(el).content")
                self.assertIn(monogram, content)
                self.assertTrue(page.locator(
                    "video.header-logo-video").evaluate(
                        "v => v.paused"))
                self.assertEqual(problems, [])
                page.close()
        for name in SURFACES:
            with self.subTest(webm404=name):
                page, problems = self._page()
                page.route(
                    "**/mothership-header-dot-pixel.webm",
                    lambda route: route.fulfill(
                        status=404, body="not found"))
                page.goto(f"{self.base}/{name}")
                static = page.locator("img.header-logo-static")
                static.wait_for(state="visible", timeout=15000)
                self.assertFalse(page.locator(
                    "video.header-logo-video").is_visible(), name)
                self.assertGreater(static.evaluate(
                    "el => el.naturalWidth"), 0, name)
                self.assertEqual(problems, [], name)
                page.close()

    def test_auto_connect_scrubs_token(self):
        page, problems = self._connected_page()
        self.assertNotIn(self.app.token, page.url)
        self.assertNotIn("#", page.url)
        state = page.text_content("#wizard-connect-state")
        self.assertIn("Connected to the local MotherShip",
                      state)
        self.assertNotIn(self.app.token,
                         page.text_content("body"))
        # No demo badge survives a real connection.
        visible = page.locator(
            "[data-still-demo]:visible").count()
        self.assertEqual(visible, 0)
        self.assertEqual(problems, [])

    def test_one_chat_round_trip_dummy_labelled(self):
        page, problems = self._connected_page()
        # Auto-connect lands on the chat view.
        page.fill("#composer-text", "hello e2e smoke")
        page.click("#composer button[type=submit]")
        page.wait_for_selector(
            "#chat-log .msg:has-text('hello e2e smoke')",
            timeout=15000)
        # Keyless reply must arrive AND stay honestly dummy.
        # (Locator waits, not wait_for_function: the page CSP
        # script-src 'self' rightly blocks string eval.)
        page.wait_for_selector("#chat-log .msg >> nth=1",
                               timeout=30000)
        self._wait_until(
            lambda: "dummy" in (
                page.text_content("#chat-log") or "").lower())
        log = page.text_content("#chat-log").lower()
        self.assertIn("dummy", log)
        self.assertEqual(problems, [])

    def test_embedded_ide_loads_in_shell(self):
        page, problems = self._connected_page()
        page.click('[data-view-link="files"]')
        page.wait_for_selector(
            "#view-ide iframe[src*='editor.html']",
            timeout=15000)
        # Re-query after src is set: an element handle captured
        # before the lazy src lands points at about:blank.
        frame_el = page.query_selector(
            "#view-ide iframe[src*='editor.html']")
        frame = frame_el.content_frame()
        self.assertIsNotNone(frame)
        frame.wait_for_load_state("domcontentloaded",
                                  timeout=15000)
        self._wait_until(
            lambda: "editor.html" in frame.url, timeout=15.0)
        self.assertIn("editor.html", frame.url)
        self.assertIn("NeuGI MotherShip", frame.title())
        self.assertEqual(problems, [])

    def test_approve_one_action_single_use(self):
        page, problems = self._connected_page()
        # Approval cards live in the chat rail Approval tab.
        page.click('button[data-view-link="chat"]')
        page.click("#rail-tab-approval")
        page.wait_for_selector("#decision-action",
                               state="visible", timeout=15000)
        page.fill("#decision-action", "E2E smoke action")
        page.fill("#decision-detail", "approve me once")
        page.fill("#decision-scope", "read:e2e")
        page.click("#decision-create")
        approve = page.wait_for_selector(
            "#decision-list [data-decision-approve]",
            timeout=15000)
        card = page.text_content("#decision-list")
        self.assertIn("E2E smoke action", card)
        approve.click()
        # Single-use: the pending card leaves the list and no
        # approve button for it remains.
        page.wait_for_selector(
            "#decision-list [data-decision-approve]",
            state="detached", timeout=15000)
        self.assertEqual(problems, [])

    def test_mcp_card_lists_builtin_and_tool_hash_scope(self):
        page, problems = self._connected_page()
        page.click('[data-view-link="settings"]')
        page.wait_for_selector(
            "#mcp-list:has-text('MotherShip Evidence')",
            timeout=15000)
        # Test = initialize + tools/list only; the card then
        # shows each tool's descriptor hash, pin status, and
        # least-privilege scope toggle.
        page.click("#mcp-list [data-mcp-action='test']")
        page.wait_for_selector(
            "#mcp-list:has-text('sha256:')", timeout=30000)
        card = page.text_content("#mcp-list")
        self.assertIn("unpinned", card)
        self.assertIn("scope on", card)  # read tools default on
        self.assertGreater(
            page.locator("#mcp-list [data-mcp-scope]").count(), 0)
        self.assertNotIn(self.app.token,
                         page.text_content("body"))
        self.assertEqual(problems, [])

    def test_disconnect_restores_sample_in_chat(self):
        page, problems = self._connected_page()
        # Auto-connect lands on chat; zero sample labels.
        self.assertEqual(
            page.locator(
                "#view-chat.active").count(), 1)
        self.assertEqual(
            page.locator(
                "[data-still-demo]:visible").count(), 0)
        authored = (
            "Sample line, proof-carrying memory is not "
            "live in this preview")
        # Server restart: token rotates, live polling 401s,
        # markTokenStale drops to preview in place.
        real_token = self.app.token
        self.app.token = secrets.token_hex(16)
        try:
            page.wait_for_selector(
                "#chat-log [data-still-demo]:visible",
                timeout=30000)
            self._wait_until(lambda: page.locator(
                "body.ms-connected").count() == 0)
            # Still on chat (wizard did not replace it), the
            # authored sample text is back exactly, badge is
            # Preview again, example card restored.
            self.assertEqual(
                page.locator(
                    "#view-chat.active").count(), 1)
            self.assertEqual(
                page.locator(
                    "#view-welcome.active").count(), 0)
            sample = page.text_content(
                "#chat-log [data-still-demo]")
            self.assertEqual(sample.strip(), authored)
            self.assertEqual(
                page.text_content(
                    "#chat-mode-badge").strip(), "Preview")
            # Example card lives in a closed details in the
            # rail Approval pane; restored means unhidden
            # there and visible once the details opens.
            self.assertFalse(page.evaluate(
                "document.querySelector('#decision-card')"
                ".hidden"))
            page.click('button[data-view-link="chat"]')
            page.click("#rail-tab-approval")
            page.evaluate(
                "document.querySelector('#decision-card')"
                ".closest('details').open=true")
            page.wait_for_selector(
                "#decision-card:visible", timeout=15000)
            self.assertGreater(
                page.locator(
                    "[data-still-demo]:visible").count(), 0)
        finally:
            self.app.token = real_token
        self.assertEqual(problems, [])

    def test_stale_token_lands_not_connected(self):
        page, problems = self._page()
        stale = "stale-token-0123456789abcdef"
        page.goto(f"{self.base}/app.html#token={stale}")
        page.wait_for_selector(
            "#wizard-connect-state:has-text('Not connected')",
            timeout=15000)
        self.assertNotIn(stale, page.url)
        self.assertNotIn(stale, page.text_content("body"))
        connected = page.locator("body.ms-connected").count()
        self.assertEqual(connected, 0)
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
