"""M4 page-egress interception + M4/M5 Settings UI.

Policy decisions for paused page requests, controller Fetch
plumbing on a fake CDP (enqueue from the event recorder,
worker continues/fails, takeover never blocked, decider
failure fails closed for the agent), the page-mode route,
and the static UI contract for the two Settings cards.
Real-Chromium coverage lives in the lane e2e script; the
Fetch domain behaviour itself was spiked on Chromium
(Document/XHR/redirect/POST/worker pause, WebSocket and
service-worker do not, disable/disconnect release).
"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.browser_control import (  # noqa: E402
    BrowserController, BrowserError)
from mothership_app.browser_policy import (  # noqa: E402
    BrowserPolicy, BrowserPolicyError)
from mothership_app.app_server import (  # noqa: E402
    MotherShipApp, make_server)


class PageEgressPolicyUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-m4-page-")
        self.policy = BrowserPolicy(self.tmp)

    def decide(self, url, method="GET", rtype="XHR",
               redirected=False, source="agent"):
        return self.policy.page_egress_decide(
            url, method, rtype, redirected, source=source)

    def test_born_off_and_mode_validation(self):
        self.assertEqual(self.policy.page_egress_mode(),
                         "off")
        self.assertEqual(
            self.decide("https://tracker.example/x.js")
            ["decision"], "continue")
        with self.assertRaises(BrowserPolicyError):
            self.policy.set_page_egress_mode(
                {"mode": "allow_list"})
        with self.assertRaises(BrowserPolicyError):
            self.policy.set_page_egress_mode(
                {"mode": "off", "extra": 1})
        self.policy.set_page_egress_mode(
            {"mode": "deny_list"})
        again = BrowserPolicy(self.tmp)
        self.assertEqual(again.page_egress_mode(),
                         "deny_list")
        self.assertEqual(
            again.egress_view()["page_egress"], "deny_list")

    def test_legacy_egress_file_without_page_key(self):
        path = pathlib.Path(self.tmp) / "browser-egress.json"
        path.write_text(json.dumps({
            "version": 1, "default": "approval",
            "rules": []}), encoding="utf-8")
        self.assertEqual(self.policy.page_egress_mode(),
                         "off")

    def test_deny_rule_blocks_page_egress_by_method(self):
        self.policy.set_page_egress_mode(
            {"mode": "deny_list"})
        self.policy.add_egress_rule({
            "effect": "deny", "host": "*.tracker.example",
            "methods": ["GET"]})
        blocked = self.decide(
            "https://ads.tracker.example/x.js?u=1")
        self.assertEqual(blocked["decision"], "block")
        self.assertEqual(blocked["reason"], "deny_rule")
        self.assertTrue(blocked["rule_id"])
        # INTERACT not in the rule: form post continues.
        self.assertEqual(self.decide(
            "https://ads.tracker.example/collect",
            method="POST")["decision"], "continue")
        # Apex does not match the wildcard.
        self.assertEqual(self.decide(
            "https://tracker.example/x.js")["decision"],
            "continue")
        # Allow rules and the default never block a page
        # subresource; only explicit deny does.
        self.policy.set_egress_default({"default": "deny"})
        self.assertEqual(self.decide(
            "https://cdn.example/lib.js")["decision"],
            "continue")

    def test_private_and_numeric_literal_guard(self):
        self.policy.set_page_egress_mode(
            {"mode": "deny_list"})
        for url, reason in (
                ("http://169.254.169.254/latest/meta-data/",
                 "private_literal"),
                ("http://10.0.0.5/admin", "private_literal"),
                ("http://[::ffff:127.0.0.1]/x",
                 "private_literal"),
                ("http://2130706433/admin", "numeric_host"),
                ("http://127.1/admin", "numeric_host")):
            decision = self.decide(url)
            self.assertEqual(decision["decision"], "block",
                             url)
            self.assertEqual(decision["reason"], reason,
                             url)
        # Public literal and public IPv6 continue.
        self.assertEqual(self.decide(
            "http://8.8.8.8/x")["decision"], "continue")
        self.assertEqual(self.decide(
            "http://[2606:4700:4700::1111]/x")["decision"],
            "continue")
        # Direct main-frame navigation to a private literal
        # was already approval/takeover gated: continue.
        # The same literal as a redirect hop blocks.
        self.assertEqual(self.decide(
            "http://192.168.1.1/", rtype="Document")
            ["decision"], "continue")
        self.assertEqual(self.decide(
            "http://192.168.1.1/", rtype="Document",
            redirected=True)["decision"], "block")
        # Loopback and non-http are outside the policy.
        self.assertEqual(self.decide(
            "http://127.0.0.1:9/x")["decision"],
            "not_external")
        self.assertEqual(self.decide(
            "data:text/plain,hi", rtype="Other")
            ["decision"], "not_external")

    def test_manual_never_blocked_would_be_audited(self):
        self.policy.set_page_egress_mode(
            {"mode": "deny_list"})
        self.policy.add_egress_rule({
            "effect": "deny", "host": "tracker.example",
            "methods": ["*"]})
        decision = self.decide(
            "https://tracker.example/x.js", source="manual")
        self.assertEqual(decision["decision"], "continue")
        self.assertEqual(decision["would_be"], "block")
        self.policy.audit_page_decision(
            decision, "GET", "Script", "manual", tab_id="t1")
        tail = self.policy.audit_tail(5)
        self.assertTrue(any(
            e["event"] == "page_egress_decision"
            and e["host"] == "tracker.example"
            and "would_be_block" in e.get("detail", "")
            for e in tail))
        # Continued agent requests are not audited (the
        # bounded log must not flood per subresource).
        before = len(self.policy.audit_tail(50))
        self.policy.audit_page_decision(
            self.decide("https://cdn.example/lib.js"),
            "GET", "Script", "agent")
        self.assertEqual(len(self.policy.audit_tail(50)),
                         before)


class FakeFetchCDP:
    def __init__(self, fail_fetch_enable=False):
        self._dead = None
        self.calls = []
        self.fail_fetch_enable = fail_fetch_enable
        self.on_event = None

    def call(self, method, params=None, timeout=20.0):
        self.calls.append((method, params or {}))
        if method == "Fetch.enable" \
                and self.fail_fetch_enable:
            raise BrowserError("Fetch.enable refused", 502)
        return {}

    def methods(self):
        return [m for m, _ in self.calls]


def wait_for(predicate, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return predicate()


class FetchPlumbing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-m4-fetch-")
        self.controller = BrowserController(self.tmp)
        self.fake = FakeFetchCDP()
        self.controller._cdp = self.fake
        self.controller._target_id = "target-1"
        self.controller._base = "http://127.0.0.1:9999"
        self.controller._provider = "cdp-launched"
        self.policy = BrowserPolicy(self.tmp)
        self.policy.set_page_egress_mode(
            {"mode": "deny_list"})
        self.policy.add_egress_rule({
            "effect": "deny", "host": "tracker.example",
            "methods": ["*"]})

        def decider(url, method, rtype, redirected,
                    source, tab_id):
            decision = self.policy.page_egress_decide(
                url, method, rtype, redirected,
                source=source)
            self.policy.audit_page_decision(
                decision, method, rtype, source,
                tab_id=tab_id)
            return decision
        self.decider = decider
        self.controller.set_page_egress(
            "deny_list", decider)

    def pause(self, url, method="GET", rtype="Script",
              rid="r1"):
        tab = self.controller._active_tab()
        self.controller._record_event(tab, "Fetch.requestPaused", {
            "requestId": rid,
            "request": {"url": url, "method": method},
            "resourceType": rtype})

    def test_enable_on_live_tab_and_worker_decides(self):
        self.assertIn("Fetch.enable", self.fake.methods())
        tab = self.controller._active_tab()
        self.assertTrue(tab.fetch_enabled)
        self.pause("https://tracker.example/x.js", rid="r1")
        self.pause("https://cdn.example/lib.js", rid="r2")
        self.assertTrue(wait_for(
            lambda: "Fetch.failRequest" in self.fake.methods()
            and "Fetch.continueRequest"
            in self.fake.methods()))
        status = self.controller.page_egress_status()
        self.assertEqual(status["mode"], "deny_list")
        self.assertEqual(status["intercepted_tabs"], 1)
        self.assertEqual(status["blocked"], 1)
        self.assertEqual(status["continued"], 1)
        fail = [p for m, p in self.fake.calls
                if m == "Fetch.failRequest"][0]
        self.assertEqual(fail["requestId"], "r1")
        self.assertEqual(fail["errorReason"],
                         "BlockedByClient")

    def test_takeover_continues_would_be_block(self):
        self.controller.mode = "takeover"
        self.pause("https://tracker.example/x.js", rid="r9")
        self.assertTrue(wait_for(
            lambda: "Fetch.continueRequest"
            in self.fake.methods()))
        self.assertNotIn("Fetch.failRequest",
                         self.fake.methods())

    def test_decider_failure_fails_closed_agent_only(self):
        def broken(*args):
            raise BrowserPolicyError("corrupt", status=500)
        self.controller.set_page_egress("deny_list", broken)
        self.pause("https://cdn.example/lib.js", rid="r3")
        self.assertTrue(wait_for(
            lambda: "Fetch.failRequest" in self.fake.methods()))
        self.controller.mode = "takeover"
        self.pause("https://cdn.example/lib.js", rid="r4")
        self.assertTrue(wait_for(
            lambda: "Fetch.continueRequest"
            in self.fake.methods()))

    def test_disable_releases_and_reports(self):
        result = self.controller.set_page_egress(
            "off", self.decider)
        self.assertIn("Fetch.disable", self.fake.methods())
        self.assertFalse(result["tabs"][0]["fetch_enabled"])
        self.assertEqual(
            self.controller.page_egress_status()["mode"],
            "off")

    def test_strict_enable_failure_refuses_tab(self):
        controller = BrowserController(self.tmp)
        fake = FakeFetchCDP(fail_fetch_enable=True)
        controller._cdp = fake
        controller.set_page_egress("deny_list", self.decider)
        tab = controller._active_tab()
        with self.assertRaises(BrowserError) as ctx:
            controller._enable_page(tab=tab, timeout=5,
                                    strict_fetch=True)
        self.assertEqual(ctx.exception.code,
                         "browser.page_egress_unavailable")
        # Non-strict (adopted popup) keeps the tab, honest
        # fetch_enabled=False.
        controller._enable_page(tab=tab, timeout=5)
        self.assertFalse(tab.fetch_enabled)


class PageModeRoute(unittest.TestCase):
    def test_page_mode_route_and_status(self):
        tmp = tempfile.mkdtemp(prefix="ms-m4-route-")
        self.addCleanup(
            shutil.rmtree, tmp, ignore_errors=True)
        app = MotherShipApp(pathlib.Path(tmp) / "home")
        self.addCleanup(app.close)
        server = make_server(app, port=0)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            token = app.token if hasattr(app, "token") \
                else None
            headers = {"Content-Type": "application/json"}
            if token:
                headers["X-Neugi-Token"] = token
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}"
                "/api/browser/egress/page-mode",
                data=json.dumps(
                    {"mode": "deny_list"}).encode(),
                headers=headers, method="POST")
            try:
                with urllib.request.urlopen(
                        req, timeout=5) as resp:
                    payload = json.load(resp)
            except urllib.error.HTTPError as exc:
                payload = json.load(exc)
                self.fail(f"route refused: {payload}")
            self.assertEqual(payload["page_egress"],
                             "deny_list")
            self.assertEqual(
                app.browser_status()["egress"]
                ["page_egress"], "deny_list")
            self.assertEqual(
                app.browser_status()["page_egress"]["mode"],
                "deny_list")
        finally:
            server.shutdown()
            server.server_close()


class SettingsUiContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html = (ROOT / "ui" / "app.html").read_text(
            encoding="utf-8")
        cls.js = (ROOT / "ui" / "mothership-app.js") \
            .read_text(encoding="utf-8")
        cls.css = (ROOT / "ui" / "app-shell.css").read_text(
            encoding="utf-8")

    def test_cards_exist_in_settings(self):
        settings = self.html.split(
            'id="view-settings"', 1)[1]
        for marker in ('id="egress-card"',
                       'id="skills-card"',
                       'id="egress-list"',
                       'id="egress-form"',
                       'id="egress-page-mode"',
                       'id="egress-default"',
                       'id="skills-list"',
                       'id="skill-form"',
                       'id="skill-run-status"'):
            self.assertIn(marker, settings)
        # Honest limits are on the surface, not buried.
        self.assertIn("WebSocket, service-worker and "
                      "WebRTC", settings)
        self.assertIn("DNS answers are not", settings)
        self.assertIn("born disabled", settings)

    def test_js_owner_endpoints_and_textcontent(self):
        for marker in ("/api/browser/egress",
                       "/api/browser/egress/rules",
                       "/api/browser/egress/default",
                       "/api/browser/egress/page-mode",
                       "/api/browser/skills",
                       "function loadEgress()",
                       "function loadSkills()",
                       "function renderEgressPreview()",
                       "function renderSkillsPreview()",
                       "skillRunHeld"):
            self.assertIn(marker, self.js)
        section = self.js.split(
            "Browser egress (M4) + skills (M5) cards", 1)[1]
        section = section.split("let voiceStatusCache", 1)[0]
        self.assertNotIn(".innerHTML", section)

    def test_css_for_forms(self):
        self.assertIn(".bp-form", self.css)
        self.assertIn(".bp-skill-form", self.css)


if __name__ == "__main__":
    unittest.main()
