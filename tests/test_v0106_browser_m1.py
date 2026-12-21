"""Browser agent loop M1 (v0.10.6 lane C): single-tab
snapshot -> find -> click/fill/press by ref -> wait verify.

Unit tests run on a fake CDP that answers by expression
marker; the E2E class drives a real local Chromium over
loopback CDP against a data: fixture when a binary exists
(skip with reason otherwise, never a fake pass).
"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.browser_control import (  # noqa: E402
    BROWSER_TOOL_SCHEMA, BrowserController, BrowserError,
    cap_lines, discover_browser_binary, parse_ref)

SECRET_NAME = "api_key=sk-1234567890abcdefghij"


class FakeCDP:
    """Page with a name field, password field, submit button
    and a status line the wait probe can flip."""

    def __init__(self, url="http://127.0.0.1:9/form"):
        self._dead = None
        self.calls = []
        self.url = url
        self.title = "Form"
        self._slots = []
        self.stale_reason = None
        self.wait_hits = 0
        self.wait_after = 0  # polls before wait matches
        self.field_value = "typed-back"
        self.elements = [
            {"index": 1, "role": "textbox", "tag": "input",
             "type": "text", "name": "Your name",
             "value": "", "placeholder": "Your name",
             "href": None, "disabled": False,
             "checked": None},
            {"index": 2, "role": "textbox", "tag": "input",
             "type": "password", "name": "Password",
             "value": None, "placeholder": None,
             "href": None, "disabled": False,
             "checked": None},
            {"index": 3, "role": "button", "tag": "button",
             "type": None, "name": "Submit order",
             "value": None, "placeholder": None,
             "href": None, "disabled": False,
             "checked": None},
            {"index": 4, "role": "link", "tag": "a",
             "type": None, "name": SECRET_NAME,
             "value": None, "placeholder": None,
             "href": "http://127.0.0.1:9/x",
             "disabled": False, "checked": None},
        ]

    def call(self, method, params=None, timeout=20.0):
        params = params or {}
        self.calls.append((method, params))
        if method == "Runtime.evaluate":
            expr = params.get("expression", "")
            value = self._evaluate(expr)
            return {"result": {"value": value}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0,
                    "entries": [{"id": 1, "url": self.url}]}
        if method == "Page.navigate":
            self.url = params.get("url", self.url)
            for slot in self._slots:
                slot[1].append({"method": slot[2]})
                slot[0].set()
            return {"frameId": "f1"}
        return {}

    def _evaluate(self, expr):
        if "neugi:snapshot" in expr:
            return {"url": self.url, "title": self.title,
                    "ready": "complete",
                    "elements": [dict(e)
                                 for e in self.elements],
                    "headings": [{"level": "h1",
                                  "text": "Order form"}],
                    "text": "Order form\nStatus: waiting\n"
                            + SECRET_NAME}
        if "neugi:resolve" in expr:
            if self.stale_reason:
                return {"stale": self.stale_reason}
            index = int(expr.split("index = ")[1]
                        .split(";")[0])
            el = self.elements[index - 1]
            return {"x": 100.0, "y": 50.0,
                    "tag": el["tag"], "type": el["type"],
                    "name": el["name"],
                    "disabled": el["disabled"],
                    "url": self.url}
        if "neugi:wait" in expr:
            self.wait_hits += 1
            return self.wait_hits > self.wait_after
        if "neugi:fill-readback" in expr:
            return self.field_value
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

    def methods(self):
        return [m for m, _ in self.calls]


def make_controller(url="http://127.0.0.1:9/form"):
    tmp = tempfile.mkdtemp(prefix="ms-m1-test-")
    controller = BrowserController(tmp)
    controller._cdp = FakeCDP(url)
    controller._provider = "cdp-launched"
    controller._url = url
    controller._title = "Form"
    return controller


class RefParsingAndCaps(unittest.TestCase):
    def test_parse_ref(self):
        self.assertEqual(parse_ref("e3_12"), (3, 12))
        for bad in ("", "e0_1", "e1_0", "ref-1", "e1", None,
                    12, "e1_2_3"):
            with self.assertRaises(BrowserError) as ctx:
                parse_ref(bad)
            self.assertEqual(ctx.exception.code,
                             "browser.invalid_argument")

    def test_cap_lines_hard_caps(self):
        lines = ["x" * 100] * 50
        kept, truncated, omitted = cap_lines(lines, 500, 200)
        self.assertLessEqual(len("\n".join(kept)), 500)
        self.assertTrue(truncated)
        self.assertGreater(omitted, 0)
        kept, truncated, omitted = cap_lines(lines, 10**6, 3)
        self.assertEqual(len(kept), 3)
        self.assertTrue(truncated)
        kept, truncated, omitted = cap_lines(["a"], 500, 10)
        self.assertEqual((kept, truncated, omitted),
                         (["a"], False, 0))


class SnapshotFind(unittest.TestCase):
    def test_snapshot_refs_redaction_no_screenshot(self):
        c = make_controller()
        snap = c.snapshot()
        self.assertEqual(snap["snapshot_gen"], 1)
        refs = [e["ref"] for e in snap["elements"]]
        self.assertEqual(refs, ["e1_1", "e1_2", "e1_3",
                                "e1_4"])
        self.assertIn("[ref=e1_3]", snap["snapshot"])
        self.assertTrue(snap["untrusted"])
        self.assertNotIn("png_base64", snap)
        self.assertNotIn("screenshot", snap)
        blob = json.dumps(snap)
        self.assertNotIn("sk-1234567890", blob)
        self.assertIn("[REDACTED]", blob)
        password = snap["elements"][1]
        self.assertNotIn("value", password)

    def test_snapshot_caps(self):
        c = make_controller()
        snap = c.snapshot(max_chars=500, max_lines=10)
        self.assertLessEqual(len(snap["snapshot"]), 500)
        self.assertLessEqual(
            len(snap["snapshot"].splitlines()), 10)
        with self.assertRaises(BrowserError):
            c.snapshot(max_chars="lots")

    def test_find_uses_snapshot_refs(self):
        c = make_controller()
        found = c.find("submit")  # snapshots first itself
        self.assertEqual(found["matches"],
                         [{"ref": "e1_3", "role": "button",
                           "name": "Submit order"}])
        self.assertEqual(c.find("waiting")["text_matches"],
                         ["Status: waiting"])
        self.assertEqual(c.find("nope")["matches"], [])


class RefActions(unittest.TestCase):
    def test_click_fill_press_by_ref(self):
        c = make_controller()
        c.snapshot()
        clicked = c.click(ref="e1_3")
        self.assertEqual(clicked["clicked"]["ref"], "e1_3")
        self.assertIn("Input.dispatchMouseEvent",
                      c._cdp.methods())
        filled = c.fill_ref("e1_1", "Rangga")
        self.assertEqual(filled["field_value"], "typed-back")
        self.assertIn("Input.insertText", c._cdp.methods())
        pressed = c.press("Enter", ref="e1_1")
        self.assertEqual(pressed["pressed"], "Enter")
        log = json.dumps(c.status()["log"])
        self.assertNotIn("Rangga", log)

    def test_password_fill_never_read_back(self):
        c = make_controller()
        c._cdp.field_value = None  # page hides it
        c.snapshot()
        filled = c.fill_ref("e1_2", "hunter2-secret")
        self.assertIsNone(filled["field_value"])
        self.assertNotIn("hunter2",
                         json.dumps(c.status()["log"]))

    def test_fill_rejects_button_and_bad_key(self):
        c = make_controller()
        c.snapshot()
        with self.assertRaises(BrowserError) as ctx:
            c.press("F12")
        self.assertEqual(ctx.exception.code,
                         "browser.invalid_argument")
        with self.assertRaises(BrowserError):
            c.click(ref="e1_3", selector="#x")

    def test_stale_refs_refused(self):
        c = make_controller()
        c.snapshot()
        c.snapshot()  # generation 2 kills e1_*
        with self.assertRaises(BrowserError) as ctx:
            c.click_ref("e1_3")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")
        self.assertEqual(ctx.exception.status, 409)
        # document changed under the current generation
        c._cdp.stale_reason = "element detached"
        with self.assertRaises(BrowserError) as ctx:
            c.fill_ref("e2_1", "x")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")
        # takeover/resume also kills refs
        c._cdp.stale_reason = None
        c.takeover()
        c.resume()
        with self.assertRaises(BrowserError) as ctx:
            c.click_ref("e2_3")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")


class WaitAndTaxonomy(unittest.TestCase):
    def test_wait_matches_after_polls(self):
        c = make_controller()
        c._cdp.wait_after = 2
        out = c.wait_for("text", "done", timeout_s=5)
        self.assertTrue(out["matched"])

    def test_wait_timeout_and_invalid(self):
        c = make_controller()
        c._cdp.wait_after = 10**9
        with self.assertRaises(BrowserError) as ctx:
            c.wait_for("selector", "#never", timeout_s=0.2)
        self.assertEqual(ctx.exception.code,
                         "browser.timeout")
        self.assertEqual(ctx.exception.status, 504)
        with self.assertRaises(BrowserError) as ctx:
            c.wait_for("cookie", "x")
        self.assertEqual(ctx.exception.code,
                         "browser.invalid_argument")

    def test_not_attached_code(self):
        c = BrowserController(tempfile.mkdtemp())
        with self.assertRaises(BrowserError) as ctx:
            c.snapshot()
        self.assertEqual(ctx.exception.code,
                         "browser.not_attached")

    def test_takeover_blocks_agent_tools(self):
        c = make_controller()
        c.snapshot()
        c.takeover()
        for attempt in (
                lambda: c.snapshot(),
                lambda: c.find("submit"),
                lambda: c.wait_for("text", "x",
                                   timeout_s=0.2),
                lambda: c.click_ref("e1_3"),
                lambda: c.fill_ref("e1_1", "x"),
                lambda: c.press("Enter")):
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 409)
            self.assertEqual(ctx.exception.code,
                             "browser.takeover")
        self.assertNotIn("Input.insertText",
                         c._cdp.methods())


class ToolSchemaAndEndpoint(unittest.TestCase):
    def test_schema_one_catalogue(self):
        names = [t["name"] for t in BROWSER_TOOL_SCHEMA]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(
            {t["action"] for t in BROWSER_TOOL_SCHEMA},
            {"navigate", "snapshot", "find", "click",
             "fill", "press", "wait", "tabs", "tab_open",
             "tab_close", "tab_switch", "console",
             "network"})  # M3 expansion, same catalogue
        for tool in BROWSER_TOOL_SCHEMA:
            self.assertTrue(tool["description"])
            self.assertEqual(
                tool["parameters"]["type"], "object")

    def test_endpoint_routing_and_external_gate(self):
        from mothership_app.app_server import MotherShipApp
        tmp = tempfile.mkdtemp(prefix="ms-m1-app-")
        self.addCleanup(
            shutil.rmtree, tmp, ignore_errors=True)
        app = MotherShipApp(pathlib.Path(tmp) / "home")
        self.addCleanup(app.close)
        app.set_setting("experimental_browser_control", True)
        tools = app.browser_action({"action": "tools"})
        self.assertEqual(tools["tools"], BROWSER_TOOL_SCHEMA)
        # local page: snapshot/fill run without approval
        app._browser = make_controller()
        out = app.browser_action({"action": "snapshot"})
        self.assertEqual(out["result"]["snapshot_gen"], 1)
        out = app.browser_action(
            {"action": "fill", "ref": "e1_1",
             "text": "Rangga"})
        self.assertEqual(out["result"]["filled"], "e1_1")
        # external page: fill is held for approval, bound
        # to the exact ref+text fingerprint
        app._browser = make_controller(
            "https://example.org/form")
        app.browser_action({"action": "snapshot"})
        held = app.browser_action(
            {"action": "fill", "ref": "e1_1",
             "text": "Rangga"})
        self.assertTrue(held["needs_approval"])
        self.assertNotIn("Input.insertText",
                         app._browser._cdp.methods())
        # takeover: agent snapshot refused at the endpoint
        app.browser_action({"action": "takeover",
                            "source": "manual"})
        with self.assertRaises(Exception) as ctx:
            app.browser_action({"action": "snapshot"})
        self.assertEqual(ctx.exception.status, 409)


FIXTURE = """<!doctype html><title>Fixture</title>
<h1>Order form</h1>
<label>Your name <input id="name" placeholder="Your name">
</label>
<button id="go" onclick="
  document.getElementById('status').textContent =
    'Hello ' + document.getElementById('name').value">
  Submit order</button>
<p id="status">Status: waiting</p>"""


@unittest.skipUnless(discover_browser_binary(),
                     "no local Chromium binary for E2E")
class RealChromiumLoop(unittest.TestCase):
    def test_snapshot_fill_click_verify(self):
        tmp = tempfile.mkdtemp(prefix="ms-m1-e2e-")
        c = BrowserController(tmp)
        try:
            c.start(source="agent")
            c.navigate("data:text/html,"
                       + urllib.parse.quote(FIXTURE),
                       source="agent")
            snap = c.snapshot(source="agent")
            by_name = {e["name"]: e["ref"]
                       for e in snap["elements"]}
            self.assertIn("Submit order", by_name)
            name_ref = next(
                e["ref"] for e in snap["elements"]
                if e["role"] == "textbox")
            filled = c.fill_ref(name_ref, "Rangga",
                                source="agent")
            self.assertEqual(filled["field_value"], "Rangga")
            c.click_ref(by_name["Submit order"],
                        source="agent")
            out = c.wait_for("text", "Hello Rangga",
                             timeout_s=5, source="agent")
            self.assertTrue(out["matched"])
            # navigation kills refs honestly
            c.navigate("about:blank", source="agent")
            with self.assertRaises(BrowserError) as ctx:
                c.click_ref(by_name["Submit order"],
                            source="agent")
            self.assertEqual(ctx.exception.code,
                             "browser.stale_ref")
        finally:
            c.close(source="agent")


if __name__ == "__main__":
    unittest.main()
