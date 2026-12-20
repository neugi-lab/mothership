"""Empty-reply + chat redaction regression (21 Dec 2026).

Live screenshot: thoughts were a wall of [REDACTED] and the
answer never arrived ("Savant returned an empty reply") on a
todo-app code ask. Two causes: the full prose redactor ate
ordinary words in prompt/thoughts, and a reasoning-only reply
was terminal instead of one automatic continuation.
"""
import json
import pathlib
import sys
import unittest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import chat_transport


def _sse(delta, finish=None, usage=None):
    choice = {"delta": delta}
    if finish:
        choice["finish_reason"] = finish
    payload = {"model": "test-model", "choices": [choice]}
    if usage is not None:
        payload["usage"] = usage
    return ("data: " + json.dumps(payload) + "\n").encode()


DONE = b"data: [DONE]\n"
PROMPT = ("Bangun todo app full-stack, stdlib Python saja "
          "(tanpa dependency). Mulai dari backend.py: REST "
          "API GET/POST/PUT/DELETE /api/todos dengan "
          "penyimpanan todos.json, plus serve "
          "frontend/index.html. Kasih kode backend.py "
          "lengkap dalam satu blok.")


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


def _events(transport, text=PROMPT):
    return list(chat_transport.stream_chat_events(
        text, snap_client=chat_transport.DummySnapClient(),
        transport=transport, catalog=_Catalog(),
        mode="live"))


def _joined(events, kind):
    return "".join(e["text"] for e in events
                   if e["type"] == kind)


class EmptyReplyRetry(unittest.TestCase):
    def test_reasoning_only_retries_once_and_answers(self):
        calls = []

        def transport(request):
            calls.append(json.loads(request["body"]))
            if len(calls) == 1:
                return {"status": 200, "lines": iter([
                    _sse({"reasoning_content":
                          "plan the todo backend. "}),
                    _sse({}, finish="stop", usage={
                        "prompt_tokens": 10,
                        "completion_tokens": 5,
                        "total_tokens": 15}),
                    DONE])}
            return {"status": 200, "lines": iter([
                _sse({"content": "```python\n# backend\n```"}),
                _sse({}, finish="stop", usage={
                    "prompt_tokens": 12,
                    "completion_tokens": 7,
                    "total_tokens": 19}),
                DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0]["max_tokens"], 2048)
        self.assertEqual(calls[1]["max_tokens"], 4096)
        self.assertIn("reasoning only",
                      calls[1]["messages"][-1]["content"])
        # Prompt reaches the model unmangled.
        self.assertIn("full-stack, stdlib Python",
                      calls[0]["messages"][-1]["content"])
        retries = [e for e in events if e["type"] == "retry"]
        self.assertEqual(len(retries), 1)
        self.assertEqual(retries[0]["finish_reason"], "stop")
        self.assertIn("# backend", _joined(events, "token"))
        done = [e for e in events if e["type"] == "done"][0]
        self.assertEqual(done["empty_reply_retries"], 1)
        self.assertEqual(done["finish_reason"], "stop")
        self.assertEqual(done["usage"]["total_tokens"], 34)
        self.assertEqual(
            done["composer"]["max_tokens"], 4096)

    def test_reasoning_only_twice_surfaces_reasoning(self):
        # Auditor P1 #2 supersedes the empty-reply error
        # here: reasoning exists, so it is surfaced
        # labelled instead of an empty reply. Truly empty
        # twice stays an error (see
        # test_truncated_and_discuss_timeout).
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content": "thinking. "}),
                _sse({}, finish="length"), DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 2)
        self.assertFalse(
            [e for e in events if e["type"] == "error"])
        self.assertIn("thinking.",
                      _joined(events, "token"))
        self.assertIn("[No final answer arrived:",
                      _joined(events, "token"))

    def test_429_never_retried(self):
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 429, "body": b"slow down"}

        events = _events(transport)
        self.assertEqual(len(calls), 1)
        errors = [e for e in events if e["type"] == "error"]
        self.assertEqual(errors[0]["code"], "rate_limited")

    def test_answer_first_try_no_retry(self):
        calls = []

        def transport(request):
            calls.append(1)
            return {"status": 200, "lines": iter([
                _sse({"content": "Final answer."}), DONE])}

        events = _events(transport)
        self.assertEqual(len(calls), 1)
        done = [e for e in events if e["type"] == "done"][0]
        self.assertEqual(done["empty_reply_retries"], 0)


class ChatRedaction(unittest.TestCase):
    def test_ordinary_prose_survives(self):
        self.assertEqual(chat_transport.chat_redact(PROMPT),
                         PROMPT)
        thought = ("full-stack, stdlib Python saja, plus "
                   "serve frontend/index.html")
        self.assertEqual(
            chat_transport.chat_redact(thought), thought)

    def test_secret_shapes_still_redacted(self):
        fixture_value = "super" + "secretvalue123"
        out = chat_transport.chat_redact(
            f"checking password={fixture_value} now")
        self.assertNotIn(fixture_value, out)
        self.assertIn("[REDACTED]", out)

    def test_redacted_marker_continuation_eaten(self):
        out = chat_transport.chat_redact(
            "password=[REDACTED]secretvalue kata")
        self.assertNotIn("secretvalue", out)
        self.assertIn("kata", out)
        # Spaced prose after a marker survives.
        self.assertEqual(
            chat_transport.chat_redact("[REDACTED] kata"),
            "[REDACTED] kata")

    def test_thought_prose_not_wall_of_redacted(self):
        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content":
                      "full-stack, stdlib Python saja. "}),
                _sse({"content": "Final answer."}), DONE])}

        events = _events(transport)
        self.assertEqual(_joined(events, "thought"),
                         "full-stack, stdlib Python saja. ")

    def test_budgets_cover_reasoning_plus_code(self):
        self.assertEqual(
            chat_transport.EFFORT_MAX_TOKENS,
            {"low": 512, "default": 2048,
             "high": 4096, "max": 8192})


if __name__ == "__main__":
    unittest.main()
