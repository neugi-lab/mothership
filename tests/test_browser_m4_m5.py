"""Browser M4 egress policy + M5 skill registry.

Unit/integration tests on a fake CDP transport through the
real MotherShipApp.browser_action owner: deny beats allow
beats default-approval, manual takeover is recorded and
never blocked, audit carries host/method only, skills are
born disabled, pinned by descriptor hash, scoped by tool
and host, and every step re-enters takeover/approval/egress.
"""
import json
import pathlib
import secrets
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.browser_control import (  # noqa: E402
    BrowserController)
from mothership_app.browser_policy import (  # noqa: E402
    BrowserPolicy, BrowserPolicyError)
from mothership_app.app_server import (  # noqa: E402
    AppServerError, MotherShipApp, make_server)

SECRET = "sk-" + secrets.token_hex(16)


class FakeCDP:
    def __init__(self, url="http://127.0.0.1:9/a"):
        self._dead = None
        self.calls = []
        self.url = url
        self.title = "Page"
        self._slots = []
        self.on_event = None
        self.elements = [
            {"index": 1, "role": "textbox", "tag": "input",
             "type": "text", "name": "Search field",
             "value": "", "placeholder": None, "href": None,
             "disabled": False, "checked": None},
            {"index": 2, "role": "button", "tag": "button",
             "type": None, "name": "Go button",
             "value": None, "placeholder": None,
             "href": None, "disabled": False,
             "checked": None},
        ]

    def call(self, method, params=None, timeout=20.0):
        params = params or {}
        self.calls.append((method, params))
        if method == "Runtime.evaluate":
            return {"result": {"value": self._evaluate(
                params.get("expression", ""))}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0, "entries": [
                {"id": 1, "url": self.url}]}
        if method == "Page.navigate":
            self.url = params.get("url", self.url)
            for slot in self._slots:
                slot[1].append({"method": slot[2]})
                slot[0].set()
            return {"frameId": "f1"}
        if method in ("Page.reload",
                      "Page.navigateToHistoryEntry"):
            for slot in self._slots:
                slot[1].append({"method": slot[2]})
                slot[0].set()
            return {}
        return {}

    def _evaluate(self, expr):
        if "neugi:snapshot" in expr:
            return {"url": self.url, "title": self.title,
                    "ready": "complete",
                    "elements": [dict(e)
                                 for e in self.elements],
                    "headings": [], "text": "page body"}
        if "neugi:resolve" in expr:
            index = int(expr.split("index = ")[1]
                        .split(";")[0])
            el = self.elements[index - 1]
            return {"x": 10.0, "y": 10.0, "tag": el["tag"],
                    "type": el["type"], "name": el["name"],
                    "disabled": False, "url": self.url}
        if "neugi:wait" in expr:
            return True
        if "neugi:fill-readback" in expr:
            return "filled-back"
        if "getBoundingClientRect" in expr:
            return {"x": 5.0, "y": 5.0, "tag": "BUTTON",
                    "label": "Go"}
        if "location.href" in expr:
            return {"url": self.url, "title": self.title,
                    "ready": "complete"}
        return True

    def expect_event(self, method):
        slot = [threading.Event(), [], method]
        self._slots.append(slot)
        return slot

    def event_fired(self, slot):
        return bool(slot and slot[1])

    def discard_event(self, slot):
        if slot in self._slots:
            self._slots.remove(slot)

    def close(self):
        self._dead = OSError("closed")

    def methods(self):
        return [m for m, _ in self.calls]


def make_app(url="http://127.0.0.1:9/a", testcase=None):
    tmp = tempfile.mkdtemp(prefix="ms-m4m5-")
    home = pathlib.Path(tmp) / "home"
    app = MotherShipApp(home)
    if testcase is not None:
        # WinError 32 hygiene: close chat-memory before
        # removing the home (addCleanup is LIFO).
        testcase.addCleanup(
            shutil.rmtree, tmp, ignore_errors=True)
        testcase.addCleanup(app.close)
    app.set_setting("experimental_browser_control", True)
    controller = BrowserController(home)
    fake = FakeCDP(url)
    controller._cdp = fake
    controller._target_id = "target-1"
    controller._url = fake.url
    controller._title = fake.title
    controller._base = "http://127.0.0.1:9999"
    controller._provider = "cdp-launched"
    app._browser = controller
    return app, controller, fake, home


def skill_body(**overrides):
    body = {
        "name": "search-example",
        "description": "Open example search and fill it",
        "steps": [
            {"tool": "browser_navigate",
             "arguments": {
                 "url": "https://example.org/search"}},
            {"tool": "browser_fill",
             "arguments": {
                 "ref": "$snapshot:Search field",
                 "text": "neugi"}},
        ],
        "scope": {
            "tools": ["browser_fill", "browser_navigate"],
            "hosts": ["example.org"],
            "max_steps": 2},
    }
    body.update(overrides)
    return body


class EgressPolicyUnit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-m4-unit-")
        self.policy = BrowserPolicy(self.tmp)

    def test_default_is_approval_and_allow_default_refused(self):
        decision = self.policy.egress_decide(
            "https://example.org/x?token=" + SECRET,
            "navigate")
        self.assertEqual(decision["decision"], "approval")
        self.assertEqual(decision["host"], "example.org")
        self.assertEqual(decision["method"], "GET")
        with self.assertRaises(BrowserPolicyError):
            self.policy.set_egress_default(
                {"default": "allow"})

    def test_deny_beats_allow_wildcard_subdomain_only(self):
        # Unit test: DNS verdict stubbed public; the real
        # unresolved-host downgrade is covered elsewhere
        # and www.example.org does not resolve in CI.
        self.policy._dns_verdict = lambda host: "public"
        self.policy.add_egress_rule({
            "effect": "allow", "host": "*.example.org",
            "methods": ["*"]})
        self.policy.add_egress_rule({
            "effect": "deny", "host": "bad.example.org",
            "methods": ["INTERACT"]})
        self.assertEqual(self.policy.egress_decide(
            "https://www.example.org/", "navigate")
            ["decision"], "allow")
        # apex does not match *.example.org
        self.assertEqual(self.policy.egress_decide(
            "https://example.org/", "navigate")
            ["decision"], "approval")
        self.assertEqual(self.policy.egress_decide(
            "https://bad.example.org/", "click")
            ["decision"], "deny")
        self.assertEqual(self.policy.egress_decide(
            "https://bad.example.org/", "navigate")
            ["decision"], "allow")

    def test_rule_validation_and_numeric_spelling(self):
        for body in (
                {"effect": "allow", "host": "127.0.0.1",
                 "methods": ["GET"]},
                {"effect": "allow",
                 "host": "https://example.org/x",
                 "methods": ["GET"]},
                {"effect": "allow", "host": "example.org:443",
                 "methods": ["GET"]},
                {"effect": "maybe", "host": "example.org",
                 "methods": ["GET"]},
                {"effect": "allow", "host": "example.org",
                 "methods": ["POST"]},
                {"effect": "allow", "host": "example.org",
                 "methods": ["GET"], "note": "x"}):
            with self.assertRaises(BrowserPolicyError):
                self.policy.add_egress_rule(body)
        self.policy.add_egress_rule({
            "effect": "allow", "host": "2130706433",
            "methods": ["GET"]})
        # Numeric spelling of loopback: denied outright for
        # the agent, an allow rule cannot rescue it.
        self.assertEqual(self.policy.egress_decide(
            "http://2130706433/", "navigate")["decision"],
            "deny")

    def test_default_deny_and_persistence(self):
        self.policy.set_egress_default({"default": "deny"})
        again = BrowserPolicy(self.tmp)
        self.assertEqual(again.egress_decide(
            "https://example.org/", "navigate")["decision"],
            "deny")
        self.assertEqual(
            again.egress_decide(
                "http://127.0.0.1:9/", "navigate")
            ["decision"], "not_external")

    def test_corrupt_policy_fails_closed_unoverwritten(self):
        path = pathlib.Path(self.tmp) / "browser-egress.json"
        path.write_text("{broken", encoding="utf-8")
        with self.assertRaises(BrowserPolicyError):
            self.policy.egress_decide(
                "https://example.org/", "navigate")
        with self.assertRaises(BrowserPolicyError):
            self.policy.add_egress_rule({
                "effect": "allow", "host": "example.org",
                "methods": ["GET"]})
        self.assertEqual(path.read_text(encoding="utf-8"),
                         "{broken")


class EgressGateIntegration(unittest.TestCase):
    def test_allow_skips_card_deny_refuses_with_card(self):
        app, controller, fake, home = make_app(testcase=self)
        app.browser_egress_add_rule({
            "effect": "allow", "host": "example.org",
            "methods": ["GET"]})
        out = app.browser_action({
            "action": "navigate",
            "url": "https://example.org/a?api_key=" + SECRET})
        self.assertEqual(out["egress"]["decision"], "allow")
        self.assertIn("Page.navigate", fake.methods())
        # INTERACT on same host still asks (method-scoped)
        held = app.browser_action({
            "action": "click", "text": "Go button"})
        self.assertTrue(held["needs_approval"])
        self.assertIn("Egress policy: INTERACT on "
                      "example.org", held["card"]["detail"])
        card_id = held["card"]["id"]
        # Deny added after minting, before approval, beats
        # the card: approving runs the exact action through
        # the same gate, which now refuses it.
        app.browser_egress_add_rule({
            "effect": "deny", "host": "example.org",
            "methods": ["INTERACT"]})
        view = app.resolve_decision(card_id, "approve")
        self.assertNotEqual(view["outcome_state"],
                            "succeeded")
        self.assertNotIn("Input.dispatchMouseEvent",
                         fake.methods())
        with self.assertRaises(AppServerError) as ctx:
            app.browser_action({
                "action": "click", "text": "Go button",
                "approval_id": card_id})
        self.assertEqual(ctx.exception.code,
                         "browser.egress_denied")
        self.assertNotIn("Input.dispatchMouseEvent",
                         fake.methods())
        audit = (home / "browser-audit.jsonl").read_text(
            encoding="utf-8")
        self.assertNotIn(SECRET, audit)
        self.assertNotIn("api_key", audit)
        decisions = [json.loads(line)["decision"]
                     for line in audit.splitlines()
                     if '"egress_decision"' in line]
        self.assertEqual(
            decisions, ["allow", "approval", "deny",
                        "deny"])

    def test_manual_takeover_recorded_never_blocked(self):
        app, controller, fake, home = make_app(
            "https://example.org/form", testcase=self)
        app.browser_egress_set_default({"default": "deny"})
        app.browser_action({"action": "takeover",
                            "source": "manual"})
        out = app.browser_action({
            "action": "navigate", "source": "manual",
            "url": "https://example.org/other"})
        self.assertEqual(out["egress_audit"], "recorded")
        self.assertIn("Page.navigate", fake.methods())
        out = app.browser_action({
            "action": "human_type", "source": "manual",
            "text": SECRET})
        self.assertEqual(out["egress_audit"], "recorded")
        audit = (home / "browser-audit.jsonl").read_text(
            encoding="utf-8")
        self.assertNotIn(SECRET, audit)
        manual = [json.loads(line)
                  for line in audit.splitlines()
                  if '"manual"' in line]
        self.assertEqual(len(manual), 2)
        self.assertTrue(all(
            entry["detail"].endswith("would_be:deny")
            for entry in manual))
        # Agent still denied by default after resume.
        app.browser_action({"action": "resume",
                            "source": "manual"})
        with self.assertRaises(AppServerError) as ctx:
            app.browser_action({
                "action": "navigate",
                "url": "https://example.org/x"})
        self.assertEqual(ctx.exception.code,
                         "browser.egress_denied")


class SkillRegistryUnit(unittest.TestCase):
    def setUp(self):
        self.app, self.controller, self.fake, self.home = \
            make_app(testcase=self)

    def test_born_disabled_pin_enable_update_reapprove(self):
        skill = self.app.browser_skill_add(skill_body())
        self.assertFalse(skill["enabled"])
        self.assertEqual(skill["pin_status"], "unpinned")
        with self.assertRaises(BrowserPolicyError):
            self.app.browser_skill_run(skill["id"], {})
        skill = self.app.browser_skill_toggle(
            skill["id"], {"enabled": True})
        self.assertTrue(skill["enabled"])
        self.assertEqual(skill["pin_status"], "pinned")
        changed = skill_body(
            description="Open the example search page and "
                        "fill the search field")
        skill = self.app.browser_skill_update(
            skill["id"], changed)
        self.assertFalse(skill["enabled"])
        self.assertEqual(skill["pin_status"],
                         "needs_reapprove")
        with self.assertRaises(BrowserPolicyError):
            self.app.browser_skill_toggle(
                skill["id"], {"enabled": True})
        skill = self.app.browser_skill_reapprove(skill["id"])
        self.assertEqual(skill["pin_status"], "pinned")
        self.assertFalse(skill["enabled"])
        skill = self.app.browser_skill_toggle(
            skill["id"], {"enabled": True})
        self.assertTrue(skill["enabled"])

    def test_descriptor_validation(self):
        bad = []
        body = skill_body()
        body["steps"] = [{"tool": "browser_evaluate",
                          "arguments": {}}]
        body["scope"] = {"tools": ["browser_evaluate"],
                         "hosts": [], "max_steps": 1}
        bad.append(body)
        body = skill_body()
        body["steps"][1]["arguments"]["ref"] = "e1_1"
        bad.append(body)
        body = skill_body()
        body["steps"][1]["arguments"]["text"] = \
            "api_key=" + SECRET
        bad.append(body)
        body = skill_body()
        body["scope"]["tools"] = ["browser_navigate"]
        bad.append(body)
        body = skill_body()
        body["scope"]["hosts"] = ["https://example.org"]
        bad.append(body)
        body = skill_body()
        body["steps"][0]["arguments"]["bogus"] = 1
        bad.append(body)
        for body in bad:
            with self.assertRaises(BrowserPolicyError):
                self.app.browser_skill_add(body)
        self.assertEqual(
            self.app.browser_skills()["skills"], [])


class SkillRunIntegration(unittest.TestCase):
    def setUp(self):
        self.app, self.controller, self.fake, self.home = \
            make_app(testcase=self)
        skill = self.app.browser_skill_add(skill_body())
        self.skill_id = skill["id"]
        self.app.browser_skill_toggle(
            self.skill_id, {"enabled": True})

    def test_run_held_for_approval_then_resume_no_replay(self):
        out = self.app.browser_skill_run(self.skill_id, {})
        self.assertEqual(out["status"], "needs_approval")
        self.assertEqual(out["step"], 0)
        self.assertNotIn("Page.navigate", self.fake.methods())
        self.app.resolve_decision(out["card"]["id"],
                                  "approve")
        # Fill step is INTERACT on external host: held again,
        # navigate step must not re-run on resume.
        out2 = self.app.browser_skill_run(
            self.skill_id,
            {"run_id": out["run_id"],
             "approval_id": out["card"]["id"]})
        self.assertEqual(
            self.fake.methods().count("Page.navigate"), 1)
        self.assertEqual(out2["status"], "needs_approval")
        self.assertEqual(out2["step"], 1)
        self.app.resolve_decision(out2["card"]["id"],
                                  "approve")
        out3 = self.app.browser_skill_run(
            self.skill_id,
            {"run_id": out2["run_id"],
             "approval_id": out2["card"]["id"]})
        self.assertEqual(out3["status"], "ok")
        self.assertEqual(
            [r["status"] for r in out3["results"]],
            ["ok", "ok"])
        self.assertIn("Input.insertText", self.fake.methods())
        audit = (self.home / "browser-audit.jsonl").read_text(
            encoding="utf-8")
        self.assertIn("skill_run_authorized", audit)
        self.assertNotIn("neugi", audit)

    def test_allow_rule_lets_skill_run_without_cards(self):
        self.app.browser_egress_add_rule({
            "effect": "allow", "host": "example.org",
            "methods": ["*"]})
        out = self.app.browser_skill_run(self.skill_id, {})
        self.assertEqual(out["status"], "ok")
        self.assertEqual(out["results"][0]["egress"]
                         ["decision"], "allow")

    def test_deny_rule_and_scope_and_takeover_stop_skill(self):
        self.app.browser_egress_add_rule({
            "effect": "deny", "host": "example.org",
            "methods": ["GET"]})
        out = self.app.browser_skill_run(self.skill_id, {})
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["results"][0]["code"],
                         "browser.egress_denied")
        self.assertNotIn("Page.navigate", self.fake.methods())

    def test_scope_host_blocks_outside_host(self):
        body = skill_body(name="other-host")
        body["steps"][0]["arguments"]["url"] = \
            "https://other.example.net/"
        skill = self.app.browser_skill_add(body)
        self.app.browser_skill_toggle(
            skill["id"], {"enabled": True})
        out = self.app.browser_skill_run(skill["id"], {})
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["results"][0]["code"],
                         "browser.skill_scope")
        self.assertNotIn("Page.navigate", self.fake.methods())

    def test_takeover_blocks_skill(self):
        self.app.browser_action({"action": "takeover",
                                 "source": "manual"})
        out = self.app.browser_skill_run(self.skill_id, {})
        self.assertEqual(out["status"], "error")
        self.assertEqual(out["results"][0]["code"],
                         "browser.takeover")
        self.assertNotIn("Page.navigate", self.fake.methods())

    def test_run_quota(self):
        self.app.browser_egress_add_rule({
            "effect": "allow", "host": "example.org",
            "methods": ["*"]})
        for _ in range(10):
            out = self.app.browser_skill_run(
                self.skill_id, {})
            self.assertEqual(out["status"], "ok")
        with self.assertRaises(BrowserPolicyError) as ctx:
            self.app.browser_skill_run(self.skill_id, {})
        self.assertEqual(ctx.exception.status, 429)


class HttpRoutes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = MotherShipApp(self.tmp.name)
        self.server = make_server(self.app, port=0)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.app.close()
        self.tmp.cleanup()

    def call(self, method, path, body=None, use_token=True):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            method=method,
            data=(json.dumps(body).encode()
                  if body is not None else None),
            headers={
                **({"X-Neugi-Token": self.app.token}
                   if use_token else {}),
                "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(
                    req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    def test_egress_and_skill_routes(self):
        status, _ = self.call(
            "GET", "/api/browser/egress", use_token=False)
        self.assertEqual(status, 401)
        status, payload = self.call(
            "GET", "/api/browser/egress")
        self.assertEqual(status, 200)
        self.assertEqual(payload["default"], "approval")
        status, rule = self.call(
            "POST", "/api/browser/egress/rules",
            {"effect": "deny", "host": "bad.example.org",
             "methods": ["*"]})
        self.assertEqual(status, 201)
        self.assertEqual(rule["methods"],
                         ["GET", "INTERACT"])
        status, payload = self.call(
            "POST",
            f"/api/browser/egress/rules/{rule['id']}/remove",
            {})
        self.assertEqual(status, 200)
        status, payload = self.call(
            "POST", "/api/browser/egress/default",
            {"default": "allow"})
        self.assertEqual(status, 400)
        status, skill = self.call(
            "POST", "/api/browser/skills", skill_body())
        self.assertEqual(status, 201)
        self.assertFalse(skill["enabled"])
        status, payload = self.call(
            "POST",
            f"/api/browser/skills/{skill['id']}/run", {})
        # Browser control OFF by default: honest 403.
        self.assertEqual(status, 403)
        status, payload = self.call(
            "POST", "/api/browser/skills/nope/run", {})
        self.assertEqual(status, 403)
        status, payload = self.call(
            "GET", "/api/browser/skills")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["skills"]), 1)


if __name__ == "__main__":
    unittest.main()
