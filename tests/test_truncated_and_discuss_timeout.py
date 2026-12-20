"""Auditor deep-dive v0.10.12 P1 #2/#3/#5 (21 Dec 2026).

#2 Chat empty reply when the output cap is hit: partial
   text must be visible with an honest truncated marker,
   and reasoning-only at the cap (after the one automatic
   retry) surfaces its reasoning labelled, never empty.
#3 Thoughts over-redacted: verified closed in this base --
   ordinary words survive, real secret shapes do not.
#5 Discuss first call died on the UI's 5 s fetch timeout:
   generous discuss timeout + one timeout-only retry with
   a request_id the server dedupes (exactly one model run,
   one option set); HTTP errors incl. 429 never retry.
"""
import json
import pathlib
import sys
import tempfile
import threading
import unittest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import chat_transport
from mothership_app.discuss_flow import DiscussFlow

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _sse(delta, finish=None):
    choice = {"delta": delta}
    if finish:
        choice["finish_reason"] = finish
    return ("data: " + json.dumps(
        {"model": "test-model", "choices": [choice]})
        + "\n").encode()


DONE = b"data: [DONE]\n"


class _Handle:
    def __init__(self, host):
        self.host = host

    def request(self, egress, method=None, path=None,
                headers=None, body=None):
        return egress({"host": self.host, "path": path,
                       "method": method, "headers": headers,
                       "body": body})


class _Catalog:
    def use_secret_stream(self, connector, host, purpose,
                          callback, scope=None,
                          operation=None):
        return callback(_Handle(host))


def _events(transport, persona=None):
    return list(chat_transport.stream_chat_events(
        "buat todo app", persona=persona,
        snap_client=chat_transport.DummySnapClient(),
        transport=transport, catalog=_Catalog(),
        mode="live"))


def _joined(events, kind):
    return "".join(e["text"] for e in events
                   if e["type"] == kind)


def _done(events):
    return [e for e in events if e["type"] == "done"][0]


class TruncatedPartial(unittest.TestCase):
    def test_partial_at_cap_visible_with_marker(self):
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 200, "lines": iter([
                _sse({"content": "def main():\n    print('hal"}),
                _sse({}, finish="length"), DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 1)  # no extra call spent
        answer = _joined(events, "token")
        self.assertIn("def main():", answer)
        self.assertIn("[Truncated:", answer)
        self.assertIn("incomplete", answer)
        self.assertFalse(
            [e for e in events if e["type"] == "error"])
        done = _done(events)
        self.assertTrue(done["truncated"])
        self.assertFalse(done["surfaced_reasoning"])
        self.assertEqual(done["finish_reason"], "length")

    def test_partial_at_cap_marker_indonesian(self):
        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"content": "sebagian jawaban"}),
                _sse({}, finish="max_tokens"), DONE])}

        events = _events(transport,
                         persona={"language": "id"})
        self.assertIn("[Terpotong:",
                      _joined(events, "token"))
        self.assertTrue(_done(events)["truncated"])

    def test_clean_stop_has_no_marker(self):
        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"content": "Jawaban lengkap."}),
                _sse({}, finish="stop"), DONE])}

        events = _events(transport)
        self.assertEqual(_joined(events, "token"),
                         "Jawaban lengkap.")
        self.assertFalse(_done(events)["truncated"])

    def test_retry_partial_at_cap_also_marked(self):
        calls = []

        def transport(request):
            calls.append(1)
            if len(calls) == 1:
                return {"status": 200, "lines": iter([
                    _sse({"reasoning_content": "rencana. "}),
                    _sse({}, finish="length"), DONE])}
            return {"status": 200, "lines": iter([
                _sse({"content": "kode sebagian"}),
                _sse({}, finish="length"), DONE])}

        events = _events(transport)
        answer = _joined(events, "token")
        self.assertIn("kode sebagian", answer)
        self.assertIn("[Truncated:", answer)
        self.assertTrue(_done(events)["truncated"])
        self.assertEqual(_done(events)["empty_reply_retries"], 1)


class ReasoningOnlyAtCap(unittest.TestCase):
    def test_reasoning_only_twice_surfaces_reasoning(self):
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content":
                      "rencana backend: tabel todos, "
                      "endpoint CRUD, lalu frontend"}),
                _sse({}, finish="length"), DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 2)  # one auto-retry
        answer = _joined(events, "token")
        self.assertIn("[No final answer arrived:", answer)
        self.assertIn("tabel todos", answer)
        self.assertFalse(
            [e for e in events if e["type"] == "error"])
        done = _done(events)
        self.assertTrue(done["truncated"])
        self.assertTrue(done["surfaced_reasoning"])

    def test_reasoning_only_clean_stop_still_surfaces(self):
        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content": "berpikir keras"}),
                _sse({}, finish="stop"), DONE])}

        events = _events(transport)
        self.assertIn("berpikir keras",
                      _joined(events, "token"))
        done = _done(events)
        self.assertFalse(done["truncated"])
        self.assertTrue(done["surfaced_reasoning"])

    def test_truly_empty_twice_stays_honest_error(self):
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 200, "lines": iter([
                _sse({}, finish="length"), DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 2)
        errors = [e for e in events if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"], "empty_reply")
        self.assertEqual(_joined(events, "token"), "")


class ParseSseBodyTruncated(unittest.TestCase):
    def test_partial_at_cap_gets_marker(self):
        body = (_sse({"content": "partial code"})
                + _sse({}, finish="length") + DONE).decode()
        chunks, _usage, _model = \
            chat_transport.parse_sse_body(body)
        self.assertIn("partial code", "".join(chunks))
        self.assertIn("[Truncated:", "".join(chunks))

    def test_reasoning_only_at_cap_surfaces(self):
        body = (_sse({"reasoning_content": "deep plan"})
                + _sse({}, finish="length") + DONE).decode()
        chunks, _usage, _model = \
            chat_transport.parse_sse_body(body)
        self.assertIn("[No final answer arrived:",
                      "".join(chunks))
        self.assertIn("deep plan", "".join(chunks))

    def test_reasoning_only_clean_stop_still_empty(self):
        body = (_sse({"reasoning_content": "deep plan"})
                + _sse({}, finish="stop") + DONE).decode()
        with self.assertRaises(chat_transport.ChatError) as ctx:
            chat_transport.parse_sse_body(body)
        self.assertEqual(ctx.exception.code, "empty_reply")

    def test_plain_json_partial_at_cap_gets_marker(self):
        body = json.dumps({"model": "m", "choices": [{
            "message": {"content": "half an answer"},
            "finish_reason": "length"}]})
        chunks, _usage, _model = \
            chat_transport.parse_sse_body(body)
        self.assertIn("half an answer", "".join(chunks))
        self.assertIn("[Truncated:", "".join(chunks))


class ThoughtsRedactionClosed(unittest.TestCase):
    """P1 #3 verification on this base."""

    def test_ordinary_thought_words_survive_stream(self):
        thought = ("full-stack, stdlib Python saja; kata "
                   "sandi adalah hal penting dan token "
                   "kepercayaan dibangun pelan-pelan, "
                   "backend dan frontend terpisah")

        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content": thought}),
                _sse({"content": "Final."}),
                _sse({}, finish="stop"), DONE])}

        events = _events(transport)
        self.assertEqual(_joined(events, "thought"), thought)
        self.assertNotIn("[REDACTED]",
                         _joined(events, "thought"))

    def test_secret_shapes_in_thoughts_still_redacted(self):
        fixture_value = "super" + "secretvalue123"
        fixture_shape = "sk-" + "1234567890abcdefghijklmnop"

        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content":
                      f"cek password={fixture_value} dan {fixture_shape} "
                      "dulu sebelum lanjut"}),
                _sse({"content": "Final."}),
                _sse({}, finish="stop"), DONE])}

        events = _events(transport)
        thoughts = _joined(events, "thought")
        self.assertNotIn(fixture_value, thoughts)
        self.assertNotIn(fixture_shape, thoughts)
        self.assertIn("[REDACTED]", thoughts)
        self.assertIn("sebelum lanjut", thoughts)


def _flow(tmp, run_turn):
    return DiscussFlow(tmp, run_turn, lambda: None,
                       lambda a, b: {})


ANSWER = {"answer": "Ide bagus.\nOPTIONS: Gas sekarang | "
                    "Riset dulu | Tunda",
          "mode": "mock", "model": "m", "usage": {}}


class DiscussTimeoutRetry(unittest.TestCase):
    def test_retry_same_request_id_replays_one_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []

            def run_turn(prompt, mode):
                runs.append(1)
                return dict(ANSWER)

            flow = _flow(tmp, run_turn)
            first = flow.discuss("topik x",
                                 request_id="req-1")
            second = flow.discuss("topik x",
                                  request_id="req-1")
            self.assertEqual(len(runs), 1)
            self.assertEqual(
                [o["option_id"] for o in first["options"]],
                [o["option_id"] for o in second["options"]])
            self.assertEqual(len(flow._store["options"]), 3)
            self.assertEqual(flow._store["tasks"], {})

    def test_concurrent_retry_joins_inflight_call(self):
        # First attempt still running when the client
        # times out and retries: exactly one model run,
        # one option set, both callers get the result.
        with tempfile.TemporaryDirectory() as tmp:
            runs = []
            started = threading.Event()
            release = threading.Event()

            def run_turn(prompt, mode):
                runs.append(1)
                started.set()
                release.wait(timeout=10)
                return dict(ANSWER)

            flow = _flow(tmp, run_turn)
            results, errors = [], []

            def call():
                try:
                    results.append(flow.discuss(
                        "topik lambat", request_id="req-2"))
                except Exception as exc:  # noqa: BLE001
                    errors.append(exc)

            first = threading.Thread(target=call)
            first.start()
            self.assertTrue(started.wait(timeout=10))
            retry = threading.Thread(target=call)
            retry.start()
            release.set()
            first.join(timeout=10)
            retry.join(timeout=10)
            self.assertEqual(errors, [])
            self.assertEqual(len(results), 2)
            self.assertEqual(len(runs), 1)
            self.assertEqual(len(flow._store["options"]), 3)
            self.assertEqual(
                results[0]["options"][0]["option_id"],
                results[1]["options"][0]["option_id"])

    def test_different_request_id_runs_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []

            def run_turn(prompt, mode):
                runs.append(1)
                return dict(ANSWER)

            flow = _flow(tmp, run_turn)
            flow.discuss("topik x", request_id="req-a")
            flow.discuss("topik x", request_id="req-b")
            self.assertEqual(len(runs), 2)

    def test_request_id_reuse_other_topic_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            flow = _flow(tmp, lambda p, m: dict(ANSWER))
            flow.discuss("topik x", request_id="req-3")
            with self.assertRaises(ValueError):
                flow.discuss("topik lain", request_id="req-3")

    def test_persistent_timeout_errors_honestly(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []

            def run_turn(prompt, mode):
                runs.append(1)
                raise ValueError(
                    "Could not reach SubQ (timeout)")

            flow = _flow(tmp, run_turn)
            for _ in range(2):  # attempt + bounded retry
                with self.assertRaises(ValueError) as ctx:
                    flow.discuss("topik x",
                                 request_id="req-4")
                self.assertIn("timeout", str(ctx.exception))
            # No internal retry loop, no options/tasks
            # minted by failed calls.
            self.assertEqual(len(runs), 2)
            self.assertEqual(flow._store["options"], {})
            self.assertEqual(flow._store["tasks"], {})

    def test_failure_not_cached_retry_can_succeed(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []

            def run_turn(prompt, mode):
                runs.append(1)
                if len(runs) == 1:
                    raise ValueError("transient timeout")
                return dict(ANSWER)

            flow = _flow(tmp, run_turn)
            with self.assertRaises(ValueError):
                flow.discuss("topik x", request_id="req-5")
            result = flow.discuss("topik x",
                                  request_id="req-5")
            self.assertEqual(len(runs), 2)
            self.assertEqual(len(result["options"]), 3)
            self.assertEqual(len(flow._store["options"]), 3)

    def test_rate_limit_never_internally_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = []

            def run_turn(prompt, mode):
                runs.append(1)
                raise ValueError(
                    "SubQ rate limit hit (HTTP 429)")

            flow = _flow(tmp, run_turn)
            with self.assertRaises(ValueError) as ctx:
                flow.discuss("topik x", request_id="req-6")
            self.assertIn("429", str(ctx.exception))
            self.assertEqual(len(runs), 1)


class DiscussUiContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")

    def test_discuss_not_on_five_second_timeout(self):
        self.assertNotIn(
            'api("/api/discuss",{message:text})', self.js)
        self.assertIn(
            'api("/api/discuss",discussBody,null,240000)',
            self.js)
        self.assertIn("request_id:discussRequestId", self.js)

    def test_discuss_retry_only_on_timeout(self):
        self.assertIn("if(!err||!err.timeout)throw err;",
                      self.js)
        self.assertIn("timeoutError.timeout=true", self.js)

    def test_error_keeps_partial_answer(self):
        self.assertIn("renderMarkdownInto(body,answer)",
                      self.js)
        self.assertIn("event.truncated", self.js)
        self.assertIn("event.surfaced_reasoning", self.js)


if __name__ == "__main__":
    unittest.main()
