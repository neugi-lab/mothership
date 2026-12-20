"""Browser takeover human-input (same drawer/session).

Fake CDP only: exclusivity (one input owner), ratio scaling,
human content never logged/returned, resume continuity on
the same page with no renavigation.
"""
import json
import pathlib
import threading
import tempfile
import unittest

from mothership_app.browser_control import (
    BrowserController, BrowserError)

ROOT = pathlib.Path(__file__).resolve().parent.parent
SECRET = "hunter2-do-not-log-me"


class FakeCDP:
    """Records every CDP call; answers evaluate by shape."""

    def __init__(self, viewport=(1000, 500)):
        self._dead = None
        self.calls = []
        self.viewport = viewport
        self.url = "https://example.org/login"
        self.title = "Login"
        self._slots = []

    def call(self, method, params=None, timeout=20.0):
        params = params or {}
        self.calls.append((method, params))
        if method == "Runtime.evaluate":
            expr = params.get("expression", "")
            if "innerWidth" in expr:
                value = {"w": self.viewport[0],
                         "h": self.viewport[1]}
            elif "location.href" in expr:
                value = {"url": self.url,
                         "title": self.title,
                         "ready": "complete"}
            elif "activeElement" in expr:
                value = SECRET  # field readback bait
            else:
                value = None
            return {"result": {"value": value}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0,
                    "entries": [{"id": 1, "url": self.url}]}
        if method == "Page.captureScreenshot":
            return {"data": "aGk="}
        if method == "Page.navigate":
            self.url = params.get("url", self.url)
            self._fire_load()
            return {"frameId": "f1"}
        if method in ("Page.reload",
                      "Page.navigateToHistoryEntry"):
            self._fire_load()
            return {}
        return {}

    def _fire_load(self):
        for slot in self._slots:
            slot[1].append({"method": slot[2]})
            slot[0].set()

    def expect_event(self, method):
        slot = [threading.Event(), [], method]
        self._slots.append(slot)
        return slot

    def event_fired(self, slot):
        return bool(slot and slot[1])

    def discard_event(self, slot):
        if slot in self._slots:
            self._slots.remove(slot)

    def wait_event(self, slot, timeout):
        slot[0].wait(timeout)
        self.discard_event(slot)
        return bool(slot[1])

    def methods(self):
        return [m for m, _ in self.calls]

    def params_for(self, method):
        return [p for m, p in self.calls if m == method]


def make_controller(viewport=(1000, 500)):
    tmp = tempfile.mkdtemp(prefix="ms-takeover-test-")
    controller = BrowserController(tmp)
    controller._cdp = FakeCDP(viewport)
    controller._provider = "cdp-launched"
    controller._url = controller._cdp.url
    controller._title = controller._cdp.title
    return controller


class Exclusivity(unittest.TestCase):
    def test_human_input_refused_until_takeover(self):
        c = make_controller()
        for attempt in (
                lambda: c.human_click(0.5, 0.5),
                lambda: c.human_type("hello"),
                lambda: c.human_key("Enter")):
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 409)
        self.assertNotIn("Input.insertText", c._cdp.methods())
        self.assertNotIn("Input.dispatchMouseEvent",
                         c._cdp.methods())
        self.assertNotIn("Input.dispatchKeyEvent",
                         c._cdp.methods())

    def test_agent_refused_during_takeover(self):
        c = make_controller()
        c.takeover()
        for attempt in (
                lambda: c.navigate("https://example.org/x"),
                lambda: c.click(x=10, y=10),
                lambda: c.type_text("agent text"),
                lambda: c.history("reload")):
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 409)
        # Nothing reached the page at all.
        self.assertEqual(c._cdp.calls, [])

    def test_manual_driving_refused_before_takeover(self):
        c = make_controller()
        for attempt in (
                lambda: c.navigate(
                    "https://example.org/x", source="manual"),
                lambda: c.click(x=1, y=1, source="manual"),
                lambda: c.type_text("x", source="manual"),
                lambda: c.history("back", source="manual")):
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(c._cdp.calls, [])

    def test_unknown_source_refused(self):
        c = make_controller()
        with self.assertRaises(BrowserError):
            c.click(x=1, y=1, source="system")


class HumanInput(unittest.TestCase):
    def test_ratio_scaling_to_live_viewport(self):
        c = make_controller(viewport=(1000, 500))
        c.takeover()
        result = c.human_click(0.5, 0.25)
        events = c._cdp.params_for("Input.dispatchMouseEvent")
        self.assertEqual(
            [e["type"] for e in events],
            ["mouseMoved", "mousePressed", "mouseReleased"])
        for event in events:
            self.assertEqual(event["x"], 500.0)
            self.assertEqual(event["y"], 125.0)
        self.assertEqual(events[1]["button"], "left")
        self.assertTrue(result["ok"])

    def test_ratio_edges_and_validation(self):
        c = make_controller(viewport=(1280, 800))
        c.takeover()
        c.human_click(0, 1)
        pressed = c._cdp.params_for(
            "Input.dispatchMouseEvent")[1]
        self.assertEqual((pressed["x"], pressed["y"]),
                         (0.0, 800.0))
        for bad in ((-0.1, 0.5), (0.5, 1.1), (True, 0.5),
                    ("0.5", 0.5), (float("nan"), 0.5),
                    (float("inf"), 0.5), (None, 0.5)):
            with self.assertRaises(BrowserError):
                c.human_click(*bad)

    def test_human_type_and_key_reach_page(self):
        c = make_controller()
        c.takeover()
        result = c.human_type(SECRET)
        self.assertEqual(
            c._cdp.params_for("Input.insertText"),
            [{"text": SECRET}])
        self.assertEqual(result["typed_chars"], len(SECRET))
        c.human_key("Enter")
        keys = c._cdp.params_for("Input.dispatchKeyEvent")
        self.assertEqual([k["type"] for k in keys],
                         ["keyDown", "keyUp"])
        self.assertEqual(keys[0]["key"], "Enter")
        self.assertEqual(keys[0]["windowsVirtualKeyCode"], 13)
        c.human_key("Tab")
        self.assertEqual(
            c._cdp.params_for("Input.dispatchKeyEvent")[-1]
            ["key"], "Tab")

    def test_human_key_allowlist(self):
        c = make_controller()
        c.takeover()
        for bad in ("a", "F5", "Control", "", None, 13):
            with self.assertRaises(BrowserError):
                c.human_key(bad)
        self.assertNotIn("Input.dispatchKeyEvent",
                         c._cdp.methods())

    def test_human_content_never_logged_or_returned(self):
        c = make_controller()
        c.takeover()
        results = [c.human_click(0.123, 0.987),
                   c.human_type(SECRET),
                   c.human_key("Enter")]
        status = c.status()
        blob = json.dumps({"status": status,
                           "results": results})
        self.assertNotIn(SECRET, blob)
        self.assertNotIn("0.123", blob)
        self.assertNotIn("field_value", blob)
        self.assertEqual(status["human_input_counts"],
                         {"click": 1, "type": 1, "key": 1})
        human_log = [e for e in status["log"]
                     if e["action"] == "human_input"]
        self.assertEqual(
            [e["detail"] for e in human_log],
            ["human input: click #1",
             "human input: type #1",
             "human input: key #1"])
        # No field readback was even attempted.
        evaluates = [p["expression"] for p in
                     c._cdp.params_for("Runtime.evaluate")]
        self.assertFalse(any("activeElement" in e
                             for e in evaluates))


class ResumeContinuity(unittest.TestCase):
    def test_resume_same_page_no_renavigation(self):
        c = make_controller()
        cdp_before = c._cdp
        c.navigate("https://example.org/login")
        c.takeover()
        c.human_click(0.5, 0.5)
        c.human_type(SECRET)
        c.human_key("Enter")
        c.resume()
        self.assertEqual(c.mode, "agent")
        self.assertIs(c._cdp, cdp_before)
        # Agent acts again on the page the human left.
        result = c.click(x=10, y=20)
        self.assertEqual(result["url"],
                         "https://example.org/login")
        self.assertEqual(
            c._cdp.methods().count("Page.navigate"), 1)
        # And human input is refused again after resume.
        with self.assertRaises(BrowserError):
            c.human_type("too late")

    def test_manual_navigate_still_works_in_takeover(self):
        c = make_controller()
        c.takeover()
        c.navigate("https://example.org/next",
                   source="manual")
        self.assertIn("Page.navigate", c._cdp.methods())


class DrawerUiWiring(unittest.TestCase):
    def test_takeover_box_markup_and_handlers(self):
        html = (ROOT / "ui" / "app.html").read_text(
            encoding="utf-8")
        self.assertIn('id="drawer-human" hidden', html)
        self.assertIn('id="drawer-human-text"', html)
        self.assertIn('type="password"', html)
        self.assertIn("not logged", html)
        js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")
        for needle in ('action:"human_click"',
                       'action:"human_type"',
                       'action:"human_key"',
                       "x_ratio", "y_ratio",
                       "placeHumanInputBox",
                       "human.hidden=!humanOn",
                       "You are driving this page"):
            self.assertIn(needle, js)


if __name__ == "__main__":
    unittest.main()
