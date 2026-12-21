"""Browser Go/takeover reliability (lane B, 20 Dec 2026).

Root cause of the v0.9.7 Windows Go failure: the CDP
websocket kept its 10s handshake timeout, so any page
slower than 10s without CDP traffic (or an idle drawer)
killed the reader thread and reported "CDP connection
lost" while the browser was fine. Around it: event
waiters were not woken on socket death and leaked after
timeouts, navigate could return the OLD page as success,
start() could leave a half-live session, and reconnect
could adopt the wrong tab without proving it alive.

Unit tests pin the races with a fake CDP; the integration
test drives the real local Chromium against a loopback
HTTP server (no internet) end to end. Windows physical
hardware remains PARTIAL/unproven.
"""
import base64
import os
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from mothership_app import browser_control as bc
from mothership_app.browser_control import (
    BrowserController, BrowserError, discover_browser_binary)


def bare_cdp():
    cdp = bc._CDP.__new__(bc._CDP)
    cdp.ws = mock.Mock()
    cdp._next_id = 0
    cdp._lock = threading.Lock()
    cdp._pending = {}
    cdp._event_waiters = {}
    cdp._dead = None
    return cdp


class CdpRaceUnits(unittest.TestCase):
    def test_death_wakes_event_waiter_immediately(self):
        cdp = bare_cdp()
        slot = cdp.expect_event("Page.loadEventFired")
        started = time.monotonic()
        cdp._fail(TimeoutError("timed out"))
        self.assertFalse(cdp.wait_event(slot, timeout=10))
        self.assertLess(time.monotonic() - started, 1.0)
        self.assertEqual(cdp._event_waiters, {})

    def test_wait_timeout_unregisters_slot(self):
        # A leaked waiter would swallow the NEXT page's
        # load event and could end a later Go early.
        cdp = bare_cdp()
        slot = cdp.expect_event("Page.loadEventFired")
        self.assertFalse(cdp.wait_event(slot, timeout=0.05))
        self.assertEqual(cdp._event_waiters, {})

    def test_send_failure_marks_dead_no_pending_leak(self):
        cdp = bare_cdp()
        cdp.ws.send_text.side_effect = BrokenPipeError("gone")
        with self.assertRaises(BrowserError) as ctx:
            cdp.call("Page.navigate", {"url": "http://x/"})
        self.assertEqual(ctx.exception.status, 502)
        self.assertIsNotNone(cdp._dead)
        self.assertEqual(cdp._pending, {})
        # Next call fails fast as dead, not one by one.
        with self.assertRaises(BrowserError):
            cdp.call("Page.reload")

    def test_expect_event_after_death_does_not_block(self):
        cdp = bare_cdp()
        cdp._fail(OSError("closed"))
        slot = cdp.expect_event("Page.loadEventFired")
        self.assertFalse(cdp.wait_event(slot, timeout=5))


class FakeNavCDP:
    """Page state scripted per test; load never fires
    unless the test fires it."""

    def __init__(self, states):
        self._dead = None
        self.states = list(states)
        self.calls = []
        self._slots = []

    def call(self, method, params=None, timeout=20.0):
        self.calls.append((method, params or {}))
        if method == "Runtime.evaluate":
            state = self.states.pop(0) if len(
                self.states) > 1 else self.states[0]
            return {"result": {"value": state}}
        if method == "Page.getNavigationHistory":
            return {"currentIndex": 0, "entries": [
                {"id": 1, "url": "http://127.0.0.1/a"}]}
        return {}

    def expect_event(self, method):
        slot = [threading.Event(), [], method]
        self._slots.append(slot)
        return slot

    def event_fired(self, slot):
        return bool(slot and slot[1])

    def discard_event(self, slot):
        if slot in self._slots:
            self._slots.remove(slot)


def nav_controller(states):
    controller = BrowserController(
        tempfile.mkdtemp(prefix="ms-go-test-"))
    controller._cdp = FakeNavCDP(states)
    controller._provider = "cdp-launched"
    return controller


OLD = {"url": "http://127.0.0.1/a", "title": "A",
       "ready": "complete"}


class NavigateEvidence(unittest.TestCase):
    def test_never_commits_is_504_not_old_page_success(self):
        c = nav_controller([OLD])
        loaded = c._cdp.expect_event("Page.loadEventFired")
        with self.assertRaises(BrowserError) as ctx:
            c._await_navigation(
                loaded, OLD["url"], "http://127.0.0.1/slow",
                timeout=0.6)
        self.assertEqual(ctx.exception.status, 504)
        self.assertEqual(c._cdp._slots, [])  # no leak

    def test_committed_still_loading_returns_honestly(self):
        loading = {"url": "http://127.0.0.1/b", "title": "",
                   "ready": "loading"}
        c = nav_controller([loading])
        loaded = c._cdp.expect_event("Page.loadEventFired")
        state = c._await_navigation(
            loaded, OLD["url"], "http://127.0.0.1/b",
            timeout=0.6)
        self.assertEqual(state["ready"], "loading")
        self.assertEqual(state["url"], "http://127.0.0.1/b")

    def test_same_url_reload_needs_load_event(self):
        c = nav_controller([OLD])
        loaded = c._cdp.expect_event("Page.loadEventFired")
        loaded[1].append({"method": "Page.loadEventFired"})
        loaded[0].set()
        state = c._await_navigation(
            loaded, OLD["url"], OLD["url"], timeout=2)
        self.assertEqual(state["ready"], "complete")

    def test_slow_navigate_ack_recovers_on_commit(self):
        # Windows reaudit v0.10.7: Chrome ack >20s on a
        # slow machine failed a navigation that landed.
        # Ack timeout now falls through to commit
        # evidence inside one budget.
        new = {"url": "http://127.0.0.1/b", "title": "B",
               "ready": "complete"}
        c = nav_controller([OLD, new])
        real_call = c._cdp.call

        def slow_ack(method, params=None, timeout=20.0):
            if method == "Page.navigate":
                raise BrowserError(
                    "CDP Page.navigate timed out after "
                    f"{timeout}s", 504)
            return real_call(method, params, timeout)

        c._cdp.call = slow_ack
        with mock.patch.dict(os.environ, {
                "NEUGI_BROWSER_NAV_TIMEOUT_S": "10"}):
            nav = c._navigate("http://127.0.0.1/b")
        self.assertEqual(nav["url"], "http://127.0.0.1/b")
        self.assertEqual(nav["title"], "B")
        self.assertEqual(c._cdp._slots, [])

    def test_slow_ack_never_commits_still_504(self):
        c = nav_controller([OLD])
        real_call = c._cdp.call

        def slow_ack(method, params=None, timeout=20.0):
            if method == "Page.navigate":
                raise BrowserError(
                    "CDP Page.navigate timed out", 504)
            return real_call(method, params, timeout)

        c._cdp.call = slow_ack
        with mock.patch.dict(os.environ, {
                "NEUGI_BROWSER_NAV_TIMEOUT_S": "5"}):
            # Shrink the await leg too: budget is the
            # env value, so patch monotonic-free by
            # asserting only the honest 504 + no leak.
            with self.assertRaises(BrowserError) as ctx:
                c._navigate("http://127.0.0.1/b")
        self.assertEqual(ctx.exception.status, 504)
        self.assertEqual(c._cdp._slots, [])

    def test_nav_timeout_env_clamped(self):
        cases = {"": 45.0, "abc": 45.0, "1": 5.0,
                 "9999": 180.0, "60": 60.0}
        for raw, want in cases.items():
            with mock.patch.dict(os.environ, {
                    "NEUGI_BROWSER_NAV_TIMEOUT_S": raw}):
                self.assertEqual(bc.nav_timeout_s(), want)

    def test_ack_timeout_earns_fresh_commit_budget(self):
        # Reaudit v0.10.14: ack burned ~22s of the shared
        # 45s, commit died at "within 23s" on a live page.
        new = {"url": "http://127.0.0.1/b", "title": "B",
               "ready": "complete"}
        c = nav_controller([OLD, new])
        real_call = c._cdp.call

        def slow_ack(method, params=None, timeout=20.0):
            if method == "Page.navigate":
                raise BrowserError(
                    "CDP Page.navigate timed out", 504)
            return real_call(method, params, timeout)

        c._cdp.call = slow_ack
        seen = {}
        real_await = c._await_navigation

        def capture(loaded, before, target, timeout=20.0):
            seen["timeout"] = timeout
            return real_await(
                loaded, before, target, timeout=timeout)

        c._await_navigation = capture
        with mock.patch.dict(os.environ, {
                "NEUGI_BROWSER_NAV_TIMEOUT_S": "45"}):
            nav = c._navigate("http://127.0.0.1/b")
        self.assertEqual(nav["url"], "http://127.0.0.1/b")
        # Fresh full budget, not the shared remainder.
        self.assertEqual(seen["timeout"], 45.0)

    def test_prompt_ack_keeps_shared_budget(self):
        self.assertEqual(
            bc._commit_timeout_s(45.0, time.monotonic(),
                                 False) <= 45.0, True)
        self.assertEqual(
            bc._commit_timeout_s(
                45.0, time.monotonic() - 100.0, False),
            1.0)
        self.assertEqual(
            bc._commit_timeout_s(
                45.0, time.monotonic() - 100.0, True),
            45.0)

    def test_settle_after_input_uses_nav_budget(self):
        loading = {"url": "http://127.0.0.1/b", "title": "",
                   "ready": "loading"}
        c = nav_controller([loading])
        seen = {}

        def capture(loaded, before, target, timeout=20.0):
            seen["timeout"] = timeout
            return loading

        c._await_navigation = capture
        loaded = c._cdp.expect_event("Page.loadEventFired")
        with mock.patch.dict(os.environ, {
                "NEUGI_BROWSER_NAV_TIMEOUT_S": "33"}):
            c._settle_after_input(loaded, OLD["url"])
        self.assertEqual(seen["timeout"], 33.0)

    def test_poll_evaluate_timeout_backs_off(self):
        self.assertEqual(
            [bc._poll_evaluate_timeout_s(n)
             for n in (0, 1, 2, 3, 9)],
            [2.5, 5.0, 10.0, 10.0, 10.0])
        # And the await loop actually uses the backoff:
        # two failing evaluates, then commit evidence.
        new = {"url": "http://127.0.0.1/b", "title": "B",
               "ready": "complete"}
        c = nav_controller([new])
        real_call = c._cdp.call
        timeouts = []
        failures = [2]

        def flaky(method, params=None, timeout=20.0):
            if method == "Runtime.evaluate":
                timeouts.append(timeout)
                if failures[0]:
                    failures[0] -= 1
                    raise BrowserError(
                        "evaluate timed out", 504)
            return real_call(method, params, timeout)

        c._cdp.call = flaky
        loaded = c._cdp.expect_event("Page.loadEventFired")
        state = c._await_navigation(
            loaded, OLD["url"], "http://127.0.0.1/b",
            timeout=10)
        self.assertEqual(state["ready"], "complete")
        self.assertEqual(timeouts, [2.5, 5.0, 10.0])

    def test_refused_history_leaks_no_waiter(self):
        c = nav_controller([OLD])
        with self.assertRaises(BrowserError) as ctx:
            c.history("back")
        self.assertEqual(ctx.exception.status, 409)
        self.assertEqual(c._cdp._slots, [])


class LifecycleUnits(unittest.TestCase):
    def test_start_partial_failure_cleans_up(self):
        c = BrowserController(
            tempfile.mkdtemp(prefix="ms-go-test-"))

        def fake_launch():
            c._cdp = FakeNavCDP([OLD])
            c._cdp.close = lambda: None
            c._launched = True
            c._provider = "cdp-launched"

        c._launch = fake_launch
        c._enable_page = mock.Mock(
            side_effect=BrowserError("enable failed", 502))
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(BrowserError):
                c.start()
        self.assertIsNone(c._cdp)
        self.assertFalse(c.running)

    def test_reconnect_prefers_same_target(self):
        c = BrowserController(
            tempfile.mkdtemp(prefix="ms-go-test-"))
        c._base = "http://127.0.0.1:9999"
        c._target_id = "mine"
        c._cdp = FakeNavCDP([OLD])
        c._cdp._dead = OSError("dropped")
        c._cdp.close = lambda: None
        targets = [
            {"type": "page", "id": "other",
             "webSocketDebuggerUrl": "ws://127.0.0.1/other"},
            {"type": "page", "id": "mine",
             "webSocketDebuggerUrl": "ws://127.0.0.1/mine"},
        ]
        made = {}

        def fake_cdp(url):
            made["url"] = url
            fake = FakeNavCDP([OLD])
            fake.close = lambda: None
            return fake

        with mock.patch.object(
                bc, "_http_json", return_value=targets), \
                mock.patch.object(bc, "_CDP", fake_cdp):
            self.assertTrue(c._reconnect())
        self.assertEqual(made["url"], "ws://127.0.0.1/mine")
        self.assertEqual(c._target_id, "mine")


class LaunchBudgetUnits(unittest.TestCase):
    """Windows reaudit v0.10.10 flaky: full suite 683
    tests, 1 error 'within 20s', browser module alone
    green. Root: _launch hardcoded 20s per attempt and
    killed a live slow Chromium, then relaunched cold,
    so a 25s cold start could never succeed. One total
    budget now; retry only an exited process."""

    def run_launch(self, specs, env=None):
        # specs: [(ready_delay_s or None, exit_code or
        # None), ...] per Popen; fake clock, no real wait.
        clock = {"t": 0.0}
        fake_time = types.SimpleNamespace(
            monotonic=lambda: clock["t"],
            sleep=lambda s: clock.__setitem__(
                "t", clock["t"] + s),
            time=lambda: clock["t"])
        launches = []

        class FakeProc:
            def __init__(self, *args, **kwargs):
                delay, code = specs[min(
                    len(launches), len(specs) - 1)]
                self.ready_at = (
                    None if delay is None
                    else clock["t"] + delay)
                self.code = code
                launches.append(self)

            def poll(self):
                return self.code

            def terminate(self):
                if self.code is None:
                    self.code = 1

            def kill(self):
                self.terminate()

            def wait(self, timeout=None):
                return self.code

        def fake_http(url, timeout=5.0, method="GET"):
            proc = launches[-1]
            if url.endswith("/json/version"):
                if proc.ready_at is not None \
                        and clock["t"] >= proc.ready_at \
                        and proc.code is None:
                    return {"Browser": "Chromium/fake"}
                raise OSError("not up yet")
            if url.endswith("/json/list"):
                return [{"type": "page", "id": "p1",
                         "webSocketDebuggerUrl":
                         "ws://127.0.0.1/devtools/page/p1"}]
            raise AssertionError(url)

        c = BrowserController(
            tempfile.mkdtemp(prefix="ms-launch-test-"))
        c._connect_cdp = lambda url, tab: mock.Mock()
        clean_env = {
            k: v for k, v in os.environ.items()
            if k != "NEUGI_BROWSER_LAUNCH_TIMEOUT_S"}
        clean_env.update(env or {})
        error = None
        with mock.patch.dict(os.environ, clean_env,
                             clear=True), \
                mock.patch.object(
                    bc, "discover_browser_binary",
                    return_value="/fake/chrome"), \
                mock.patch.object(bc, "time", fake_time), \
                mock.patch.object(
                    bc.subprocess, "Popen", FakeProc), \
                mock.patch.object(bc, "_http_json",
                                  fake_http):
            try:
                c._launch()
            except BrowserError as exc:
                error = exc
        return c, launches, clock["t"], error

    def test_slow_live_chromium_not_killed_at_20s(self):
        c, launches, elapsed, error = self.run_launch(
            [(25.0, None)])
        self.assertIsNone(error)
        self.assertEqual(len(launches), 1)
        self.assertGreaterEqual(elapsed, 25.0)
        self.assertLess(elapsed, 26.0)
        self.assertEqual(c._provider, "cdp-launched")

    def test_exited_process_earns_retry_within_budget(self):
        c, launches, elapsed, error = self.run_launch(
            [(None, 7), (2.0, None)])
        self.assertIsNone(error)
        self.assertEqual(len(launches), 2)
        self.assertLess(elapsed, 5.0)
        self.assertEqual(c._provider, "cdp-launched")

    def test_live_never_ready_one_launch_full_budget(self):
        c, launches, elapsed, error = self.run_launch(
            [(None, None)],
            env={"NEUGI_BROWSER_LAUNCH_TIMEOUT_S": "5"})
        self.assertIsNotNone(error)
        self.assertEqual(error.status, 504)
        self.assertIn("within 5s", str(error))
        # No cold relaunch of a live slow process.
        self.assertEqual(len(launches), 1)
        self.assertGreaterEqual(elapsed, 5.0)
        self.assertLess(elapsed, 6.0)
        self.assertIsNotNone(launches[0].code)

    def test_exited_twice_fails_fast_honest_code(self):
        # Two sandboxed exits earn exactly one --no-sandbox
        # fallback attempt; if that exits too, the honest
        # code is the fallback's. Sandbox is never skipped
        # without the two proven exits first.
        c, launches, elapsed, error = self.run_launch(
            [(None, 7), (None, 9), (None, 11)])
        self.assertIsNotNone(error)
        self.assertEqual(error.status, 504)
        self.assertIn("exited code 11", str(error))
        self.assertIn("no-sandbox fallback", str(error))
        self.assertEqual(len(launches), 3)
        self.assertLess(elapsed, 5.0)

    def test_launch_timeout_env_clamped(self):
        cases = {"": 45.0, "abc": 45.0, "1": 5.0,
                 "9999": 180.0, "60": 60.0}
        for raw, want in cases.items():
            with mock.patch.dict(os.environ, {
                    "NEUGI_BROWSER_LAUNCH_TIMEOUT_S": raw}):
                self.assertEqual(bc.launch_timeout_s(), want)


FORM = """<title>Form</title>
<input id="i" style="position:absolute;left:100px;top:100px;
width:300px;height:40px">
<button id="go" onclick="location='/done'">Go done</button>"""
PAGES = {
    "/form": (200, FORM),
    "/done": (200, "<title>Done</title><h1>done</h1>"),
}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path.startswith("/slow"):
            # >10s with no CDP traffic: the exact shape
            # that killed Go before the socket fix.
            time.sleep(11)
            body = b"<title>Slow</title>slow done"
            code = 200
        elif self.path.startswith("/redir"):
            self.send_response(302)
            self.send_header("Location", "/done")
            self.end_headers()
            return
        else:
            code, text = PAGES.get(
                self.path.split("?")[0].split("#")[0],
                (404, "<title>404</title>"))
            body = text.encode()
        self.send_response(code)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(discover_browser_binary(),
                     "no local Chromium binary")
class RealChromiumGoTakeover(unittest.TestCase):
    def test_go_takeover_resume_persist_reconnect_slow(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(
            target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        c = BrowserController(
            tempfile.mkdtemp(prefix="ms-go-real-"))
        timings = {}
        try:
            t = time.monotonic()
            status = c.start()
            timings["start"] = time.monotonic() - t
            self.assertTrue(status["running"])
            # Handshake timeout released for the session.
            self.assertIsNone(c._cdp.ws.sock.gettimeout())

            t = time.monotonic()
            nav = c.navigate(base + "/form")
            timings["go_form"] = time.monotonic() - t
            self.assertEqual(nav["title"], "Form")
            self.assertEqual(nav["ready"], "complete")

            shot = c.screenshot()
            self.assertTrue(base64.b64decode(
                shot["png_base64"]).startswith(b"\x89PNG"))
            self.assertGreater(shot["bytes"], 1000)

            # Takeover: agent refused, human click+type land
            # in the same page, resume needs no renavigation.
            rect = c._evaluate(
                "(() => { const r = document"
                ".querySelector('#i').getBoundingClientRect();"
                " return {x: (r.left + r.width / 2) / innerWidth,"
                " y: (r.top + r.height / 2) / innerHeight};"
                " })()")
            c.takeover()
            with self.assertRaises(BrowserError) as ctx:
                c.navigate(base + "/done")
            self.assertEqual(ctx.exception.status, 409)
            t = time.monotonic()
            c.human_click(rect["x"], rect["y"])
            c.human_type("human-was-here")
            c.human_key("Tab")
            timings["takeover_input"] = time.monotonic() - t
            self.assertEqual(
                c._evaluate("document.querySelector('#i').value"),
                "human-was-here")
            self.assertNotIn(
                "human-was-here",
                str(c.status()["log"]))
            c.resume()
            self.assertEqual(c.page_state()["url"],
                             base + "/form")

            # Agent continues where the human left off.
            t = time.monotonic()
            clicked = c.click(selector="#go")
            timings["agent_click_nav"] = time.monotonic() - t
            self.assertEqual(clicked["url"], base + "/done")
            self.assertEqual(clicked["title"], "Done")

            self.assertEqual(
                c.history("back")["url"], base + "/form")
            self.assertEqual(
                c.history("forward")["url"], base + "/done")
            self.assertEqual(
                c.history("reload")["url"], base + "/done")
            self.assertEqual(
                c.navigate(base + "/redir")["url"],
                base + "/done")

            # Panel close/open at controller level: start()
            # on the live session keeps page and target.
            target = c._target_id
            again = c.start()
            self.assertTrue(again["running"])
            self.assertEqual(again["url"], base + "/done")
            self.assertEqual(c._target_id, target)

            # Dropped socket: next action reattaches to the
            # same target/page, session kept.
            c._cdp.ws.close()  # shutdown+close, like a drop
            deadline = time.monotonic() + 5
            while c.running and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(c.running)
            state = c.page_state()
            self.assertEqual(state["url"], base + "/done")
            self.assertEqual(c._target_id, target)

            # Slow Go: 11s server delay, no CDP traffic.
            t = time.monotonic()
            nav = c.navigate(base + "/slow")
            timings["go_slow_11s"] = time.monotonic() - t
            self.assertEqual(nav["title"], "Slow")
            self.assertEqual(nav["ready"], "complete")
            self.assertGreaterEqual(nav["latency_ms"], 11000)
            print("laneB timings:", {
                k: round(v, 2) for k, v in timings.items()})
        finally:
            c.close()
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
