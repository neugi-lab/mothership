"""Browser M3: multi-tab registry, per-tab refs,
takeover on all tabs, read-only console/network.

Unit tests run on a fake CDP transport (one fake session
per tab, /json/new + /json/close stubbed at the module
boundary); the E2E class drives a real local Chromium
over loopback CDP against a loopback HTTP fixture when a
binary exists (skip with reason otherwise, never a fake
pass). No second browser/manager: everything goes
through the existing BrowserController.
"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app import browser_control as bc  # noqa: E402
from mothership_app.browser_control import (  # noqa: E402
    BROWSER_TOOL_SCHEMA, BrowserController, BrowserError,
    discover_browser_binary, nav_timeout_s)

SECRET = "sk-1234567890abcdefghij"


class FakeTabCDP:
    """One tab's page: a field, a button, scripted text."""

    def __init__(self, url, title, label):
        self._dead = None
        self.calls = []
        self.url = url
        self.title = title
        self.label = label
        self._slots = []
        self.on_event = None
        self.elements = [
            {"index": 1, "role": "textbox", "tag": "input",
             "type": "text", "name": f"{label} field",
             "value": "", "placeholder": None, "href": None,
             "disabled": False, "checked": None},
            {"index": 2, "role": "button", "tag": "button",
             "type": None, "name": f"{label} submit",
             "value": None, "placeholder": None,
             "href": None, "disabled": False,
             "checked": None},
        ]

    def call(self, method, params=None, timeout=20.0):
        params = params or {}
        self.calls.append((method, params))
        if method == "Runtime.evaluate":
            return {"result": {
                "value": self._evaluate(
                    params.get("expression", ""))}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0, "entries": [
                {"id": 1, "url": self.url}]}
        if method == "Page.captureScreenshot":
            return {"data": "aGk="}
        if method in ("Page.reload",
                      "Page.navigateToHistoryEntry"):
            for slot in self._slots:
                slot[1].append({"method": slot[2]})
                slot[0].set()
            return {}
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
                    "headings": [],
                    "text": f"{self.label} page body"}
        if "neugi:resolve" in expr:
            index = int(expr.split("index = ")[1]
                        .split(";")[0])
            el = self.elements[index - 1]
            return {"x": 10.0, "y": 10.0, "tag": el["tag"],
                    "type": el["type"], "name": el["name"],
                    "disabled": False, "url": self.url}
        if "neugi:wait" in expr:
            return self.label in expr or "page" in expr
        if "neugi:fill-readback" in expr:
            return "filled-back"
        if "getBoundingClientRect" in expr:
            return {"x": 5.0, "y": 5.0, "tag": "BUTTON",
                    "label": self.label}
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

    def emit(self, method, params):
        assert self.on_event is not None
        self.on_event(method, params)


class FakeTransport:
    """Stubs bc._http_json + bc._CDP for tab create/close."""

    def __init__(self):
        self.seq = 1
        self.pages = {}   # ws url -> FakeTabCDP
        self.closed = []

    def http_json(self, url, method="GET", timeout=3.0):
        if "/json/new" in url:
            self.seq += 1
            target = f"target-{self.seq}"
            ws = f"ws://127.0.0.1/{target}"
            self.pages[ws] = FakeTabCDP(
                "about:blank", "", f"Tab{self.seq}")
            return {"id": target, "webSocketDebuggerUrl": ws}
        if "/json/close/" in url:
            self.closed.append(url.rsplit("/", 1)[-1])
            return {}
        raise AssertionError(url)

    def cdp(self, ws_url, on_event=None):
        page = self.pages[ws_url]
        page.on_event = on_event
        return page

    def patch(self):
        return mock.patch.multiple(
            bc, _http_json=self.http_json, _CDP=self.cdp)


def make_controller():
    tmp = tempfile.mkdtemp(prefix="ms-m3-test-")
    controller = BrowserController(tmp)
    first = FakeTabCDP("http://127.0.0.1:9/a", "A", "Alpha")
    controller._cdp = first          # registers t1
    controller._target_id = "target-1"
    controller._url = first.url
    controller._title = "A"
    controller._base = "http://127.0.0.1:9999"
    controller._provider = "cdp-launched"
    transport = FakeTransport()
    return controller, first, transport


def open_second(controller, transport, url=None):
    with transport.patch():
        return controller.open_tab(url=url, source="agent")


class Registry(unittest.TestCase):
    def test_open_list_switch_close_ids_never_reused(self):
        c, first, transport = make_controller()
        self.assertEqual(c.status()["active_tab_id"], "t1")
        opened = open_second(c, transport,
                             "http://127.0.0.1:9/b")
        self.assertEqual(opened["tab_id"], "t2")
        self.assertEqual(c.status()["active_tab_id"], "t2")
        listed = c.list_tabs()
        self.assertEqual(
            [t["tab_id"] for t in listed["tabs"]],
            ["t1", "t2"])
        self.assertEqual(listed["active_tab_id"], "t2")
        self.assertTrue(listed["tabs"][1]["active"])
        # scoped action on t1 does not steal active tab
        snap = c.snapshot(tab_id="t1")
        self.assertEqual(snap["tab_id"], "t1")
        self.assertEqual(c.status()["active_tab_id"], "t2")
        switched = c.switch_tab("t1")
        self.assertEqual(switched["active_tab_id"], "t1")
        with transport.patch():
            closed = c.close_tab("t1")
        self.assertEqual(closed["closed_tab_id"], "t1")
        self.assertEqual(closed["active_tab_id"], "t2")
        self.assertEqual(transport.closed, ["target-1"])
        # next tab is t3: ids are never reused
        opened = open_second(c, transport)
        self.assertEqual(opened["tab_id"], "t3")

    def test_close_last_and_unknown_tab(self):
        c, first, transport = make_controller()
        with self.assertRaises(BrowserError) as ctx:
            c.close_tab("t1")
        self.assertEqual(ctx.exception.status, 409)
        for attempt in (
                lambda: c.snapshot(tab_id="t99"),
                lambda: c.switch_tab("t99"),
                lambda: c.close_tab("t99"),
                lambda: c.console_entries(tab_id="t99")):
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 404)
            self.assertEqual(ctx.exception.code,
                             "browser.not_found")
        with self.assertRaises(BrowserError) as ctx:
            c.snapshot(tab_id=42)
        self.assertEqual(ctx.exception.code,
                         "browser.invalid_argument")

    def test_open_without_activate_and_attach_no_adopt(self):
        c, first, transport = make_controller()
        with transport.patch():
            opened = c.open_tab(source="agent",
                                activate=False)
        self.assertEqual(opened["tab_id"], "t2")
        self.assertEqual(c.status()["active_tab_id"], "t1")
        # attach mode: list_tabs must not probe/adopt the
        # user's other tabs (transport raises if probed)
        c._launched = False
        c._provider = "cdp-attach"
        with transport.patch():
            listed = c.list_tabs()
        self.assertEqual(len(listed["tabs"]), 2)

    def _launched_pair(self):
        c, first, transport = make_controller()
        open_second(c, transport)
        c._launched = True
        return c, first, transport

    def test_lagging_probe_never_wipes_registry(self):
        # v0.10.7 stress reaudit: tabs returned [] right
        # after two tab_open calls. A lagging /json/list
        # omitted every target while the sockets died
        # during the probe window, and the sync drop
        # phase wiped the whole registry in one call.
        c, first, transport = self._launched_pair()

        def lagging(url, method="GET", timeout=3.0):
            assert "/json/list" in url
            for tab in c._tabs.values():
                tab.cdp._dead = OSError("died mid-probe")
            return []

        with mock.patch.object(bc, "_http_json", lagging):
            listed = c.list_tabs()
        self.assertEqual(
            [t["tab_id"] for t in listed["tabs"]],
            ["t1", "t2"])

    def test_probe_omitting_live_tab_drops_nothing(self):
        # Registration lag: the just-opened tab is not in
        # /json/list yet, so the probe is provably stale
        # and must not declare the dead tab gone either.
        c, first, transport = self._launched_pair()
        first._dead = OSError("closed before probe")

        def lagging(url, method="GET", timeout=3.0):
            assert "/json/list" in url
            return []

        with mock.patch.object(bc, "_http_json", lagging):
            listed = c.list_tabs()
        self.assertEqual(
            [t["tab_id"] for t in listed["tabs"]],
            ["t1", "t2"])

    def test_complete_probe_still_drops_closed_tab(self):
        # Cleanup still works: a complete probe that
        # lists every live tab and omits a tab whose
        # socket was dead before the probe drops it.
        c, first, transport = self._launched_pair()
        first._dead = OSError("closed before probe")

        def complete(url, method="GET", timeout=3.0):
            assert "/json/list" in url
            return [{"id": "target-2", "type": "page",
                     "webSocketDebuggerUrl":
                         "ws://127.0.0.1/target-2",
                     "url": "about:blank", "title": ""}]

        with mock.patch.object(bc, "_http_json", complete):
            listed = c.list_tabs()
        self.assertEqual(
            [t["tab_id"] for t in listed["tabs"]], ["t2"])
        self.assertEqual(listed["active_tab_id"], "t2")

    def test_tab_limit(self):
        c, first, transport = make_controller()
        with mock.patch.object(bc, "MAX_TABS", 2):
            open_second(c, transport)
            with transport.patch():
                with self.assertRaises(BrowserError) as ctx:
                    c.open_tab(source="agent")
            self.assertEqual(ctx.exception.status, 409)


class TabScopedActions(unittest.TestCase):
    def setUp(self):
        self.c, self.first, self.transport = \
            make_controller()
        open_second(self.c, self.transport,
                    "http://127.0.0.1:9/b")
        self.second = self.transport.pages[
            "ws://127.0.0.1/target-2"]

    def test_refs_are_per_tab_stale_elsewhere(self):
        c = self.c
        snap_a = c.snapshot(tab_id="t1")
        snap_b = c.snapshot(tab_id="t2")
        self.assertNotEqual(snap_a["snapshot_gen"],
                            snap_b["snapshot_gen"])
        ref_a = snap_a["elements"][1]["ref"]
        ref_b = snap_b["elements"][1]["ref"]
        # ref from t1 used on t2: stale, names the owner
        with self.assertRaises(BrowserError) as ctx:
            c.click_ref(ref_a, tab_id="t2")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")
        self.assertIn("t1", str(ctx.exception))
        with self.assertRaises(BrowserError) as ctx:
            c.fill_ref(ref_b, "x", tab_id="t1")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")
        # correct tab works, other tab untouched
        clicked = c.click_ref(ref_a, tab_id="t1")
        self.assertEqual(clicked["tab_id"], "t1")
        self.assertIn("Input.dispatchMouseEvent",
                      self.first.methods())
        self.assertNotIn("Input.dispatchMouseEvent",
                         self.second.methods())
        filled = c.fill_ref(ref_b, "hello", tab_id="t2")
        self.assertEqual(filled["field_value"], "filled-back")
        self.assertIn("Input.insertText",
                      self.second.methods())
        pressed = c.press("Enter", ref=ref_a, tab_id="t1")
        self.assertEqual(pressed["tab_id"], "t1")

    def test_find_wait_navigate_scoped(self):
        c = self.c
        c.snapshot(tab_id="t1")
        found = c.find("Alpha submit", tab_id="t1")
        self.assertEqual(len(found["matches"]), 1)
        self.assertEqual(c.find("Alpha", tab_id="t2")
                         ["matches"], [])
        out = c.wait_for("text", "Alpha", timeout_s=2,
                         tab_id="t1")
        self.assertTrue(out["matched"])
        self.assertEqual(out["tab_id"], "t1")
        # navigating t2 leaves t1 url + snapshot alive
        ref_a = c.snapshot(tab_id="t1")["elements"][1]["ref"]
        c.navigate("http://127.0.0.1:9/b2", tab_id="t2")
        self.assertEqual(self.first.url,
                         "http://127.0.0.1:9/a")
        c.click_ref(ref_a, tab_id="t1")  # still valid
        # navigating t1 kills its own refs
        c.navigate("http://127.0.0.1:9/a2", tab_id="t1")
        with self.assertRaises(BrowserError) as ctx:
            c.click_ref(ref_a, tab_id="t1")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")

    def test_click_type_history_screenshot_scoped(self):
        c = self.c
        clicked = c.click(selector="#go", tab_id="t2")
        self.assertEqual(clicked["tab_id"], "t2")
        self.assertIn("Input.dispatchMouseEvent",
                      self.second.methods())
        typed = c.type_text("hi", tab_id="t1")
        self.assertEqual(typed["tab_id"], "t1")
        self.assertIn("Input.insertText",
                      self.first.methods())
        hist = c.history("reload", tab_id="t2")
        self.assertEqual(hist["tab_id"], "t2")
        self.assertIn("Page.reload", self.second.methods())
        shot = c.screenshot(tab_id="t1")
        self.assertEqual(shot["tab_id"], "t1")
        state = c.page_state(tab_id="t2")
        self.assertEqual(state["tab_id"], "t2")
        self.assertEqual(state["title"], "")

    def test_no_tab_id_is_active_tab_m1(self):
        c = self.c  # t2 active after open
        snap = c.snapshot()
        self.assertEqual(snap["tab_id"], "t2")
        self.assertIn("Tab2", snap["snapshot"])
        c.switch_tab("t1")
        snap = c.snapshot()
        self.assertEqual(snap["tab_id"], "t1")
        self.assertIn("Alpha", snap["snapshot"])


class TakeoverAllTabs(unittest.TestCase):
    def test_agent_blocked_everywhere_until_resume(self):
        c, first, transport = make_controller()
        open_second(c, transport, "http://127.0.0.1:9/b")
        snap = c.snapshot(tab_id="t1")
        ref = snap["elements"][1]["ref"]
        c.takeover()
        attempts = [
            lambda: c.snapshot(tab_id="t1"),
            lambda: c.snapshot(tab_id="t2"),
            lambda: c.snapshot(),
            lambda: c.find("Alpha", tab_id="t1"),
            lambda: c.click_ref(ref, tab_id="t1"),
            lambda: c.fill_ref(ref, "x", tab_id="t1"),
            lambda: c.press("Enter", tab_id="t2"),
            lambda: c.wait_for("text", "x", timeout_s=0.2,
                               tab_id="t2"),
            lambda: c.navigate("http://127.0.0.1:9/x",
                               tab_id="t2"),
            lambda: c.list_tabs(),
            lambda: c.open_tab(source="agent"),
            lambda: c.close_tab("t2"),
            lambda: c.switch_tab("t1"),
            lambda: c.console_entries(tab_id="t1"),
            lambda: c.network_entries(tab_id="t2"),
        ]
        for attempt in attempts:
            with self.assertRaises(BrowserError) as ctx:
                attempt()
            self.assertEqual(ctx.exception.status, 409)
            self.assertEqual(ctx.exception.code,
                             "browser.takeover")
        # human may still manage tabs inside takeover
        self.assertEqual(
            c.list_tabs(source="manual")["active_tab_id"],
            "t2")
        c.switch_tab("t1", source="manual")
        c.resume()
        # refs from before takeover are dead on their tab
        with self.assertRaises(BrowserError) as ctx:
            c.click_ref(ref, tab_id="t1")
        self.assertEqual(ctx.exception.code,
                         "browser.stale_ref")
        # agent works again on both tabs
        self.assertEqual(c.snapshot(tab_id="t2")["tab_id"],
                         "t2")
        self.assertEqual(len(c.list_tabs()["tabs"]), 2)


class ConsoleNetwork(unittest.TestCase):
    def setUp(self):
        self.c, self.first, self.transport = \
            make_controller()
        open_second(self.c, self.transport,
                    "http://127.0.0.1:9/b")
        self.second = self.transport.pages[
            "ws://127.0.0.1/target-2"]
        # wire recorder into first tab like start() would
        tab1 = self.c._tabs["t1"]
        self.first.on_event = self.c._event_recorder(tab1)
        tab1.console_enabled = tab1.network_enabled = True

    def test_console_redacted_capped_untrusted(self):
        for i in range(250):
            self.second.emit("Runtime.consoleAPICalled", {
                "type": "log",
                "args": [{"value": f"line {i} api_key="
                                   + SECRET}]})
        out = self.c.console_entries(tab_id="t2")
        self.assertTrue(out["untrusted"])
        self.assertTrue(out["enabled"])
        self.assertEqual(out["total_buffered"], 200)
        self.assertEqual(out["dropped"], 50)
        self.assertTrue(out["truncated"])
        self.assertEqual(out["count"], 50)  # default cap
        blob = json.dumps(out)
        self.assertNotIn(SECRET, blob)
        self.assertIn("[REDACTED]", blob)
        # per-tab isolation
        self.assertEqual(
            self.c.console_entries(tab_id="t1")["count"], 0)
        out = self.c.console_entries(tab_id="t2",
                                     max_entries=500)
        self.assertEqual(out["count"], 200)  # clamped
        with self.assertRaises(BrowserError):
            self.c.console_entries(tab_id="t2",
                                   max_entries="lots")

    def test_network_no_headers_or_body_redacted_url(self):
        self.second.emit("Network.requestWillBeSent", {
            "requestId": "r1", "type": "Fetch",
            "request": {
                "method": "POST",
                "url": "http://127.0.0.1:9/api?api_key="
                       + SECRET,
                "headers": {"Authorization":
                            "Bearer " + SECRET},
                "postData": "password=" + SECRET}})
        self.second.emit("Network.responseReceived", {
            "requestId": "r1",
            "response": {"status": 200,
                         "mimeType": "application/json",
                         "headers": {"Set-Cookie": SECRET}}})
        self.second.emit("Network.loadingFinished", {
            "requestId": "r1", "encodedDataLength": 123})
        out = self.c.network_entries(tab_id="t2")
        self.assertTrue(out["untrusted"])
        entry = out["network"][0]
        self.assertEqual(entry["method"], "POST")
        self.assertEqual(entry["status"], 200)
        self.assertEqual(entry["encoded_bytes"], 123)
        blob = json.dumps(out)
        self.assertNotIn(SECRET, blob)
        self.assertNotIn("Authorization", blob)
        self.assertNotIn("postData", blob)
        self.assertEqual(
            self.c.network_entries(tab_id="t1")["count"], 0)


class SchemaAndEndpoint(unittest.TestCase):
    def test_schema_tab_tools(self):
        by_action = {t["action"]: t
                     for t in BROWSER_TOOL_SCHEMA}
        for action in ("tabs", "tab_open", "tab_close",
                       "tab_switch", "console", "network"):
            self.assertIn(action, by_action)
        for action in ("navigate", "snapshot", "find",
                       "click", "fill", "press", "wait",
                       "tab_close", "console", "network"):
            self.assertIn(
                "tab_id",
                by_action[action]["parameters"]["properties"])

    def test_endpoint_routing_and_per_tab_gate(self):
        from mothership_app.app_server import MotherShipApp
        tmp = tempfile.mkdtemp(prefix="ms-m3-app-")
        self.addCleanup(
            shutil.rmtree, tmp, ignore_errors=True)
        app = MotherShipApp(pathlib.Path(tmp) / "home")
        self.addCleanup(app.close)
        app.set_setting("experimental_browser_control", True)
        c, first, transport = make_controller()
        app._browser = c
        # Loopback tab_open needs approval (audit v0.10.23).
        held = app.browser_action(
            {"action": "tab_open",
             "url": "http://127.0.0.1:9/b"})
        self.assertTrue(held["needs_approval"])
        with transport.patch():
            out = app.browser_action(
                {"action": "tab_open", "url": "about:blank"})
        self.assertEqual(out["result"]["tab_id"], "t2")
        out = app.browser_action({"action": "tabs"})
        self.assertEqual(
            len(out["result"]["tabs"]), 2)
        out = app.browser_action(
            {"action": "snapshot", "tabId": "t1"})
        self.assertEqual(out["result"]["tab_id"], "t1")
        ref = out["result"]["elements"][0]["ref"]
        out = app.browser_action(
            {"action": "console", "tab_id": "t1"})
        self.assertTrue(out["result"]["untrusted"])
        out = app.browser_action(
            {"action": "network", "tab_id": "t1"})
        self.assertEqual(out["result"]["count"], 0)
        # external tab_open is held, no tab created
        held = app.browser_action(
            {"action": "tab_open",
             "url": "https://example.org/x"})
        self.assertTrue(held["needs_approval"])
        self.assertEqual(len(c.list_tabs()["tabs"]), 2)
        # gate judged per target tab: make t2 external,
        # active t1 local; fill on t2 held, fill on t1 not
        second = transport.pages["ws://127.0.0.1/target-2"]
        second.url = "https://example.org/form"
        c._tabs["t2"].url = second.url
        c.switch_tab("t1")
        snap_b = c.snapshot(tab_id="t2")
        ref_b = snap_b["elements"][0]["ref"]
        held = app.browser_action(
            {"action": "fill", "ref": ref_b, "text": "x",
             "tab_id": "t2"})
        self.assertTrue(held["needs_approval"])
        self.assertNotIn("Input.insertText",
                         second.methods())
        out = app.browser_action(
            {"action": "fill", "ref": ref, "text": "x",
             "tab_id": "t1"})
        self.assertEqual(out["result"]["tab_id"], "t1")
        # takeover blocks agent tab/console tools at endpoint
        app.browser_action({"action": "takeover",
                            "source": "manual"})
        for body in ({"action": "tabs"},
                     {"action": "console", "tab_id": "t1"},
                     {"action": "tab_switch",
                      "tab_id": "t2"}):
            with self.assertRaises(Exception) as ctx:
                app.browser_action(body)
            self.assertEqual(ctx.exception.status, 409)
        app.browser_action({"action": "resume",
                            "source": "manual"})
        with transport.patch():
            out = app.browser_action(
                {"action": "tab_close", "tab_id": "t2"})
        self.assertEqual(out["result"]["closed_tab_id"],
                         "t2")


PAGES = {
    "/a": """<!doctype html><title>Page A</title>
<h1>Alpha page</h1>
<input id="name" placeholder="Alpha field">
<button>Alpha submit</button>
<script>
console.log("hello from A api_key=%s");
fetch("/api.json?api_key=%s").then(r => r.json())
  .then(d => { document.title = "Page A " + d.ok; });
</script>""" % (SECRET, SECRET),
    "/b": """<!doctype html><title>Page B</title>
<h1>Beta page</h1>
<input id="name" placeholder="Beta field">
<button>Beta submit</button>
<a href="/a" target="_blank">Open A popup</a>
<script>console.warn("hello from B");</script>""",
    "/api.json": '{"ok": true}',
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        body = PAGES.get(path)
        if body is None:
            self.send_response(404)
            self.end_headers()
            return
        data = body.encode()
        self.send_response(200)
        self.send_header(
            "Content-Type",
            "application/json" if path.endswith(".json")
            else "text/html")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@unittest.skipUnless(discover_browser_binary(),
                     "no local Chromium binary for E2E")
class RealChromiumTabs(unittest.TestCase):
    def test_two_tabs_refs_console_network_takeover(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0),
                                     Handler)
        threading.Thread(target=server.serve_forever,
                         daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        tmp = tempfile.mkdtemp(prefix="ms-m3-e2e-")
        c = BrowserController(tmp)
        try:
            c.start(source="agent")
            c.navigate(base + "/a", source="agent")
            t1 = c.status()["active_tab_id"]
            opened = c.open_tab(base + "/b", source="agent")
            t2 = opened["tab_id"]
            self.assertNotEqual(t1, t2)
            self.assertEqual(
                [t["tab_id"] for t in c.list_tabs()["tabs"]],
                [t1, t2])
            snap_a = c.snapshot(tab_id=t1, source="agent")
            snap_b = c.snapshot(tab_id=t2, source="agent")
            self.assertIn("Alpha", snap_a["snapshot"])
            self.assertIn("Beta", snap_b["snapshot"])
            ref_a = next(e["ref"] for e in snap_a["elements"]
                         if e["role"] == "textbox")
            # cross-tab ref is stale, never a guess click
            with self.assertRaises(BrowserError) as ctx:
                c.fill_ref(ref_a, "nope", tab_id=t2,
                           source="agent")
            self.assertEqual(ctx.exception.code,
                             "browser.stale_ref")
            filled = c.fill_ref(ref_a, "Rangga", tab_id=t1,
                                source="agent")
            self.assertEqual(filled["field_value"], "Rangga")
            # console + network arrive per tab, redacted
            deadline = time.monotonic() + max(8, nav_timeout_s())
            console = network = None
            while time.monotonic() < deadline:
                console = c.console_entries(tab_id=t1)
                network = c.network_entries(tab_id=t1)
                if any("hello from A" in e["text"]
                       for e in console["console"]) and any(
                        "/api.json" in (e["url"] or "")
                        and e["status"] == 200
                        for e in network["network"]):
                    break
                time.sleep(0.2)
            blob = json.dumps(console) + json.dumps(network)
            self.assertIn("hello from A", blob)
            self.assertIn("/api.json", blob)
            self.assertNotIn(SECRET, blob)
            console_b = c.console_entries(tab_id=t2)
            self.assertIn("hello from B",
                          json.dumps(console_b))
            self.assertNotIn("hello from A",
                             json.dumps(console_b))
            # page-opened popup is adopted in launched
            # mode with its own explicit tab_id
            snap_b = c.snapshot(tab_id=t2, source="agent")
            popup_ref = next(
                e["ref"] for e in snap_b["elements"]
                if "popup" in e["name"])
            c.click_ref(popup_ref, tab_id=t2, source="agent")
            deadline = time.monotonic() + max(8, nav_timeout_s())
            tabs = []
            while time.monotonic() < deadline:
                tabs = c.list_tabs()["tabs"]
                if len(tabs) == 3:
                    break
                time.sleep(0.2)
            self.assertEqual(len(tabs), 3)
            adopted = next(t["tab_id"] for t in tabs
                           if t["tab_id"] not in (t1, t2))
            c.close_tab(adopted, source="agent")
            # takeover blocks agent on every tab
            c.takeover()
            for tab_id in (t1, t2, None):
                with self.assertRaises(BrowserError) as ctx:
                    c.snapshot(tab_id=tab_id, source="agent")
                self.assertEqual(ctx.exception.code,
                                 "browser.takeover")
            c.resume()
            c.switch_tab(t1, source="agent")
            self.assertEqual(c.status()["active_tab_id"], t1)
            closed = c.close_tab(t2, source="agent")
            self.assertEqual(closed["closed_tab_id"], t2)
            self.assertEqual(
                [t["tab_id"] for t in c.list_tabs()["tabs"]],
                [t1])
        finally:
            c.close(source="agent")
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
