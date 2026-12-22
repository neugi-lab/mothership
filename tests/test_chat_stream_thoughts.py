"""Chat streaming thoughts + earlier redaction release.

Provider reasoning (reasoning_content / reasoning / thinking
delta fields, or <think>...</think> inside content) must
surface as separate thought events: never inside the answer,
never in answer_chars, redacted like answer text. The
redaction holdback releases past 384 pending chars (was
1024) while keeping the 256-char tail that catches secrets
split across chunks. No reasoning from the provider means no
thought events and thought_chars 0, never fabricated.
"""
import json
import pathlib
import sys
import unittest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import byok_drive, chat_transport

# Filler that survives redact_text + scrub_chunk unchanged.
FILLER = "kata "


def _sse(delta, model="test-model", usage=None):
    payload = {"model": model,
               "choices": [{"delta": delta}]}
    if usage is not None:
        payload["usage"] = usage
    return ("data: " + json.dumps(payload) + "\n").encode()


DONE_LINE = b"data: [DONE]\n"


class _Handle:
    """Vault handle stand-in: hands the request to egress."""

    def __init__(self, host):
        self.host = host

    def request(self, egress, method=None, path=None,
                headers=None, body=None):
        return egress({"host": self.host, "path": path,
                       "method": method, "headers": headers,
                       "body": body})


class _Catalog:
    """Pass-through vault gate (holdback is vault-tested
    elsewhere); records that the stream went through it."""

    def __init__(self, body=None):
        self.body = body
        self.stream_calls = 0

    def use_secret_stream(self, connector, host, purpose,
                          callback, scope=None, operation=None):
        self.stream_calls += 1
        return callback(_Handle(host))

    def use_secret_via_transport(self, connector, host,
                                 purpose, transport, **kwargs):
        return {"status": 200, "body": self.body}


def _live_events(lines, catalog=None):
    catalog = catalog or _Catalog()

    def transport(request):
        return {"status": 200, "lines": iter(lines)}

    events = list(chat_transport.stream_chat_events(
        "halo", snap_client=chat_transport.DummySnapClient(),
        transport=transport, catalog=catalog, mode="live"))
    return events, catalog


def _by_type(events, kind):
    return [e for e in events if e["type"] == kind]


def _joined(events, kind):
    return "".join(e["text"] for e in _by_type(events, kind))


class ReasoningDeltaParsing(unittest.TestCase):
    def test_reasoning_content_becomes_thought(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"reasoning_content": "plan step one. "}),
            _sse({"content": "Final answer."}),
            DONE_LINE]))
        self.assertEqual(
            chunks[0], {"thought": "plan step one. "})
        self.assertEqual(chunks[1], {"text": "Final answer."})
        self.assertEqual(chunks[2]["model"], "test-model")

    def test_reasoning_and_thinking_field_variants(self):
        for field in ("reasoning", "thinking"):
            chunks = list(chat_transport._sse_delta_events([
                _sse({field: "quiet plan"}),
                _sse({"content": "Final answer."}),
                DONE_LINE]))
            self.assertEqual(chunks[0],
                             {"thought": "quiet plan"}, field)

    def test_mirrored_reasoning_fields_not_doubled(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"reasoning_content": "same plan",
                  "reasoning": "same plan"}),
            _sse({"content": "Final answer."}),
            DONE_LINE]))
        thoughts = [c["thought"] for c in chunks
                    if "thought" in c]
        self.assertEqual(thoughts, ["same plan"])

    def test_non_string_reasoning_ignored(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"reasoning": {"summary": "nested"},
                  "content": "Final answer."}),
            DONE_LINE]))
        self.assertEqual(
            [c for c in chunks if "thought" in c], [])


class ThinkTagSplitting(unittest.TestCase):
    def test_tag_split_across_chunks_never_leaks(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"content": "<thi"}),
            _sse({"content": "nk>hidden plan</thi"}),
            _sse({"content": "nk>Final answer."}),
            DONE_LINE]))
        thought = "".join(c["thought"] for c in chunks
                          if "thought" in c)
        answer = "".join(c["text"] for c in chunks
                         if "text" in c)
        self.assertEqual(thought, "hidden plan")
        self.assertEqual(answer, "Final answer.")
        self.assertNotIn("think", thought + answer)

    def test_unclosed_think_stays_thought(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"content": "Final answer. <think>trailing"}),
            DONE_LINE]))
        self.assertEqual(
            "".join(c["text"] for c in chunks if "text" in c),
            "Final answer. ")
        self.assertEqual(
            "".join(c["thought"] for c in chunks
                    if "thought" in c),
            "trailing")

    def test_partial_tag_at_eof_is_literal_answer(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"content": "about the <thi"}),
            DONE_LINE]))
        self.assertEqual(
            "".join(c["text"] for c in chunks if "text" in c),
            "about the <thi")

    def test_stray_close_tag_is_literal_answer(self):
        chunks = list(chat_transport._sse_delta_events([
            _sse({"content": "the </think> tag"}),
            DONE_LINE]))
        self.assertEqual(
            "".join(c["text"] for c in chunks if "text" in c),
            "the </think> tag")


class ParseCompatibility(unittest.TestCase):
    def test_parse_sse_body_answer_only(self):
        body = b"".join([
            _sse({"reasoning_content": "hidden plan"}),
            _sse({"content": "<think>more plan</think>"
                             "Final answer."},
                 usage={"total_tokens": 7}),
            DONE_LINE])
        chunks, usage, model = chat_transport.parse_sse_body(
            body)
        self.assertEqual("".join(chunks), "Final answer.")
        self.assertEqual(usage, {"total_tokens": 7})
        self.assertEqual(model, "test-model")

    def test_parse_plain_json_answer_only(self):
        body = json.dumps({
            "model": "test-model",
            "usage": {"total_tokens": 3},
            "choices": [{"message": {
                "reasoning_content": "hidden plan",
                "content": "<think>more</think>"
                           "Final answer."}}]})
        chunks, usage, _model = chat_transport.parse_sse_body(
            body)
        self.assertEqual(chunks, ["Final answer."])
        self.assertEqual(usage, {"total_tokens": 3})

    def test_reasoning_only_reply_is_empty(self):
        body = b"".join([
            _sse({"reasoning_content": "only thinking"}),
            DONE_LINE])
        with self.assertRaises(chat_transport.ChatError) as ctx:
            chat_transport.parse_sse_body(body)
        self.assertEqual(ctx.exception.code, "empty_reply")

    def test_live_savant_chunks_answer_only(self):
        body = b"".join([
            _sse({"reasoning_content": "hidden plan"}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        chunks, _usage, model = \
            chat_transport.live_savant_chunks(
                _Catalog(body=body), [])
        self.assertEqual(chunks, ["Final answer."])
        self.assertEqual(model, "test-model")


class StreamThoughtEvents(unittest.TestCase):
    def test_thought_event_separate_from_answer(self):
        events, catalog = _live_events([
            _sse({"reasoning_content": "plan step one. "}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        self.assertEqual(catalog.stream_calls, 1)
        self.assertEqual(_joined(events, "thought"),
                         "plan step one. ")
        self.assertEqual(_joined(events, "token"),
                         "Final answer.")
        types = [e["type"] for e in events]
        self.assertLess(types.index("thought"),
                        types.index("token"))
        done = _by_type(events, "done")[0]
        self.assertEqual(done["thought_chars"],
                         len("plan step one. "))
        self.assertEqual(done["answer_chars"],
                         len("Final answer."))
        self.assertIsNotNone(done["first_token_ms"])

    def test_no_reasoning_no_thought_events(self):
        events, _catalog = _live_events([
            _sse({"content": "Final answer."}), DONE_LINE])
        self.assertEqual(_by_type(events, "thought"), [])
        done = _by_type(events, "done")[0]
        self.assertEqual(done["thought_chars"], 0)

    def test_think_tag_answer_clean_end_to_end(self):
        events, _catalog = _live_events([
            _sse({"content": "<thi"}),
            _sse({"content": "nk>hidden plan</thi"}),
            _sse({"content": "nk>Final answer."}),
            DONE_LINE])
        self.assertEqual(_joined(events, "thought"),
                         "hidden plan")
        self.assertEqual(_joined(events, "token"),
                         "Final answer.")

    def test_secret_in_thought_redacted(self):
        events, _catalog = _live_events([
            _sse({"reasoning_content":
                  "checking password=supersecretvalue "
                  "and sk-1234567890abcdef done. "}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        thought = _joined(events, "thought")
        self.assertNotIn("supersecretvalue", thought)
        self.assertNotIn("sk-1234567890abcdef", thought)
        self.assertIn("redacted", thought.lower())
        self.assertEqual(_joined(events, "token"),
                         "Final answer.")

    def test_secret_split_across_thought_chunks(self):
        events, _catalog = _live_events([
            _sse({"reasoning_content":
                  FILLER * 76 + "password=super"}),
            _sse({"reasoning_content":
                  "secretvalue " + FILLER * 20}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        thought = _joined(events, "thought")
        self.assertNotIn("supersecretvalue", thought)
        self.assertNotIn("secretvalue", thought)
        self.assertIn("redacted", thought.lower())

    def test_secret_split_across_answer_chunks(self):
        events, _catalog = _live_events([
            _sse({"content": FILLER * 76 + "password=super"}),
            _sse({"content": "secretvalue " + FILLER * 20}),
            DONE_LINE])
        answer = _joined(events, "token")
        self.assertNotIn("supersecretvalue", answer)
        self.assertNotIn("secretvalue", answer)
        self.assertIn("redacted", answer.lower())


class OpaqueThoughts(unittest.TestCase):
    def test_alphanumeric_reasoning_withheld(self):
        opaque = "aB3dE6gH9jK2mN5pQ8sT1vW4yZ7bC0eF3hJ6kM9nP2qS5uX8zA1cD4fG7"
        events, _catalog = _live_events([
            _sse({"reasoning_content": opaque}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        self.assertEqual(_joined(events, "thought"), "")
        self.assertNotIn(opaque, str(events))
        self.assertTrue(any(e.get("opaque")
                            for e in _by_type(events, "thought")))
        done = _by_type(events, "done")[0]
        self.assertEqual(done["thought_chars"], 0)
        self.assertTrue(done["thought_opaque"])
        self.assertEqual(_joined(events, "token"),
                         "Final answer.")

    def test_base64_blocks_withheld(self):
        opaque = ("QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVphYmNkZWZnaGlqa2xt"
                  " bm9wcXJzdHV2d3h5ejAxMjM0NTY3ODkwQUJDREVGR0g=")
        events, _catalog = _live_events([
            _sse({"reasoning_content": opaque}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        self.assertEqual(_joined(events, "thought"), "")
        self.assertNotIn("QUJDREVG", str(events))

    def test_readable_prose_still_shown(self):
        prose = "First check the input, then compare the result carefully. "
        events, _catalog = _live_events([
            _sse({"reasoning_content": prose}),
            _sse({"content": "Final answer."}),
            DONE_LINE])
        self.assertEqual(_joined(events, "thought"), prose)
        self.assertFalse(_by_type(events, "done")[0]
                         ["thought_opaque"])


class EarlierRelease(unittest.TestCase):
    def test_500_char_chunk_emits_before_stream_ends(self):
        consumed = []

        def lines():
            consumed.append(1)
            yield _sse({"content": FILLER * 100})  # 500 chars
            consumed.append(2)
            yield _sse({"content": "Final answer."})
            consumed.append(3)
            yield DONE_LINE

        def transport(request):
            return {"status": 200, "lines": lines()}

        events = chat_transport.stream_chat_events(
            "halo",
            snap_client=chat_transport.DummySnapClient(),
            transport=transport, catalog=_Catalog(),
            mode="live")
        try:
            token = None
            for _ in range(10):
                event = next(events)
                if event["type"] == "token":
                    token = event
                    break
            self.assertIsNotNone(token)
            # Released from the first 500-char chunk alone:
            # upstream has not been asked for line 2 yet, and
            # the release kept only the 256-char tail back.
            self.assertEqual(consumed, [1])
            self.assertGreaterEqual(len(token["text"]), 200)
        finally:
            events.close()


class MockAndDummyThoughts(unittest.TestCase):
    def test_mock_thought_dict_supported(self):
        def mock(messages):
            yield {"thought": "thinking aloud"}
            yield {"text": "Final answer."}
            yield {"usage": {"total_tokens": 5}}

        events = list(chat_transport.stream_chat_events(
            "halo",
            snap_client=chat_transport.DummySnapClient(),
            transport=mock, mode="mock"))
        self.assertEqual(_joined(events, "thought"),
                         "thinking aloud")
        self.assertEqual(_joined(events, "token"),
                         "Final answer.")
        done = _by_type(events, "done")[0]
        self.assertEqual(done["thought_chars"], 14)
        self.assertEqual(done["answer_chars"], 13)
        self.assertEqual(done["usage"], {"total_tokens": 5})

    def test_dummy_has_no_fabricated_thoughts(self):
        events = list(chat_transport.stream_chat_events(
            "halo",
            snap_client=chat_transport.DummySnapClient(),
            mode="dummy"))
        self.assertEqual(_by_type(events, "thought"), [])
        done = _by_type(events, "done")[0]
        self.assertEqual(done["thought_chars"], 0)
        self.assertGreater(done["answer_chars"], 0)


class ClosePropagation(unittest.TestCase):
    def test_close_reaches_upstream_lines(self):
        closed = []

        def lines():
            try:
                yield _sse({"content": "Final answer."})
                yield DONE_LINE
            finally:
                closed.append(True)

        chunks = chat_transport._decode_typed_chunks(
            chat_transport._encode_typed_chunks(
                chat_transport._sse_delta_events(lines())))
        self.assertEqual(next(chunks),
                         {"text": "Final answer."})
        chunks.close()
        self.assertEqual(closed, [True])


class ByokThoughts(unittest.TestCase):
    def test_live_byok_stream_typed_chunks(self):
        config = byok_drive.validate_byok(
            "https://api.deepseek.com", "deepseek-reasoner")

        def transport(request):
            return {"status": 200, "lines": iter([
                _sse({"reasoning_content": "plan step one. "}),
                _sse({"content": "Final answer."}),
                DONE_LINE])}

        chunks = list(byok_drive.live_byok_stream(
            _Catalog(), config, [], transport=transport))
        # Gate piece boundaries are arbitrary; channels and
        # joined text are the contract.
        thought = "".join(c["thought"] for c in chunks
                          if "thought" in c)
        answer = "".join(c["text"] for c in chunks
                         if "text" in c)
        self.assertEqual(thought.strip(), "plan step one.")
        self.assertEqual(answer, "Final answer.")
        self.assertIn("usage", chunks[-1])


if __name__ == "__main__":
    unittest.main()
