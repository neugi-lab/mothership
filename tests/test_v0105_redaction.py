"""v0.10.5 redaction regression: code and model names survive.

Live v0.10.3/v0.10.4 chat destroyed generated code: CSS
declarations (display:flex, font-size, border-radius,
transition), Python TestCase/assertTrue/racecar, and model
names (SubQ Savant) became [REDACTED], and Thoughts were
full of REDACTED. Roots: the chunk-carrier pass reads a CSS
declaration list as split secret chunks, propagation then
eats neighbouring prose, and the streaming holdback tail
lost its opening fence so code was judged as prose.

Fix pinned here: fenced code blocks run specific secret
patterns only (provider keys, labelled assignments,
Authorization/Bearer, PEM, bare high-entropy tokens), prose
keeps the full pipeline with model/product and code
vocabulary whitelisted, and the holdback tracks fence
state across releases. Real secrets in code and prose must
still die. All secrets are dummies assembled at runtime so
the shipped tree carries no secret-shaped literal.
"""
import json
import pathlib
import sys
import unittest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

import injection_defense
import mothership_compaction
from mothership_app import chat_transport
from mothership_coding import _common


def _j(*parts):
    return "".join(parts)


def _lanes(text):
    return (injection_defense.redact_secrets(text),
            mothership_compaction.redact_secrets(text)[0],
            _common.redact_secrets(text),
            chat_transport.redact_text(text))


CSS_ANSWER = """Here is the card style from SubQ Savant:

```css
.card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 16px;
  line-height: 1.5;
  color: #222222;
  background-color: #ffffff;
  border: 1px solid #dddddd;
  border-radius: 8px;
  padding: 16px 20px;
  margin: 0 auto;
  max-width: 640px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.08);
  transition: all 0.2s ease-in-out;
}
.card:hover {
  transform: translateY(-2px);
  box-shadow: 0 6px 16px rgba(0, 0, 0, 0.12);
}
```

That gives a clean card.
"""

CSS_COMPACT = (
    "```css\n.card{display:flex;font-size:16px;"
    "border-radius:8px;transition:all .2s;background:#fff;"
    "padding:16px;margin:0 auto}\n```")

PYTHON_ANSWER = """```python
import unittest

def is_palindrome(s):
    cleaned = [ch.lower() for ch in s if ch.isalnum()]
    return cleaned == cleaned[::-1]

class TestPalindrome(unittest.TestCase):
    def test_racecar(self):
        self.assertTrue(is_palindrome('racecar'))
    def test_hello(self):
        self.assertFalse(is_palindrome('hello'))
    def test_phrase(self):
        self.assertTrue(
            is_palindrome('A man, a plan, a canal: Panama'))

if __name__ == '__main__':
    unittest.main()
```
"""


class CodeBlockSurvives(unittest.TestCase):
    def test_css_code_block_intact_all_lanes(self):
        for out in _lanes(CSS_ANSWER):
            self.assertEqual(out, CSS_ANSWER)

    def test_compact_css_intact(self):
        for out in _lanes(CSS_COMPACT):
            self.assertEqual(out, CSS_COMPACT)

    def test_python_testcase_intact_all_lanes(self):
        for out in _lanes(PYTHON_ANSWER):
            self.assertEqual(out, PYTHON_ANSWER)

    def test_env_expression_assignment_survives(self):
        text = ("```python\n"
                "import os, getpass\n"
                "api_key = os.environ[\"SUBQ_API_KEY\"]\n"
                "token = fetch_token()\n"
                "password = getpass.getpass()\n"
                "```")
        for out in _lanes(text):
            self.assertEqual(out, text)

    def test_unclosed_fence_still_code(self):
        # Streaming window: opening fence, no close yet.
        text = "```css\n.card {\n  display: flex;\n" \
               "  font-size: 16px;\n  border-radius: 8px;\n"
        for out in _lanes(text):
            self.assertEqual(out, text)


class ModelNamesSurvive(unittest.TestCase):
    def test_model_name_prose_intact(self):
        for text in (
                "SubQ Savant is the model, Snap is the reflex.",
                "model: SubQ Savant",
                "model=SubQ Savant",
                "the brain is Savant, reflex is Snap",
                "token budget for Savant is large",
                "Savant token usage",
                "CSS display flex font size border radius "
                "transition",
                "card style from SubQ Savant"):
            with self.subTest(text=text):
                for out in _lanes(text):
                    self.assertEqual(out, text)


class SecretsStillDie(unittest.TestCase):
    def test_api_key_in_code_block_redacted(self):
        secret = _j("sk-", "proj-dummy1234567890",
                    "abcdefghijklmnopqrstuv")
        text = ("```python\napi_key = \"" + secret
                + "\"\nprint('ok')\n```")
        for out in _lanes(text):
            self.assertNotIn(secret, out)
            self.assertIn("print('ok')", out)

    def test_bearer_and_password_literal_in_code(self):
        bearer = _j("dummy", "token1234567890abcdef")
        password = _j("hunter2", "dummyvalue")
        text = ("```\nAuthorization: Bearer " + bearer
                + "\npassword = \"" + password + "\"\n```")
        for out in _lanes(text):
            self.assertNotIn(bearer, out)
            self.assertNotIn(password, out)

    def test_private_key_block_in_code(self):
        body = _j("dummybase64", "material0123456789")
        text = ("```\n" + _j("-----BEGIN ", "PRIVATE KEY-----")
                + "\n" + body + "\n"
                + _j("-----END ", "PRIVATE KEY-----")
                + "\n```")
        for out in _lanes(text):
            self.assertNotIn(body, out)

    def test_yaml_unquoted_secret_in_code(self):
        # A long digit-bearing value is not a placeholder
        # even when it starts with a placeholder word.
        secret = _j("dummyclient", "secret123456")
        text = "```yaml\nclient_secret: " + secret + "\n```"
        for out in _lanes(text):
            self.assertNotIn(secret, out)

    def test_bare_high_entropy_token_in_code(self):
        secret = _j("aB3dE5gH", "7jK9mN2pQ4rS6tU8vW0")
        text = "```python\nx = \"" + secret + "\"\n```"
        for out in _lanes(text):
            self.assertNotIn(secret, out)

    def test_secret_in_prose_still_redacted(self):
        secret = _j("hunter2", "secretvalue")
        for text in ("password is " + secret,
                     "the password " + secret + " works",
                     "api_key=" + _j("sk-", "dummy1234567890",
                                      "abcdefghijklmnop")):
            with self.subTest(text=text[:30]):
                for out in _lanes(text):
                    self.assertNotIn(secret, out)
                    self.assertIn("[REDACTED]", out)

    def test_label_anchor_before_fence_redacts_value(self):
        secret = _j("hunter2", "secretvalue")
        text = "password:\n```\n" + secret + "\n```"
        for out in _lanes(text):
            self.assertNotIn(secret, out)

    def test_model_name_in_label_value_position_dies(self):
        # Same rule as MotherShip: a public name used as a
        # labelled secret value is still a value.
        out = injection_defense.redact_secrets(
            "password: Savant")
        self.assertNotIn("Savant", out)


def _sse(delta):
    payload = {"model": "test-model",
               "choices": [{"delta": delta}]}
    return ("data: " + json.dumps(payload) + "\n").encode()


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

    def use_secret_via_transport(self, connector, host,
                                 purpose, transport,
                                 **kwargs):
        return {"status": 200, "body": None}


def _live_joined(lines, kind):
    def transport(request):
        return {"status": 200, "lines": iter(lines)}

    events = list(chat_transport.stream_chat_events(
        "halo", snap_client=chat_transport.DummySnapClient(),
        transport=transport, catalog=_Catalog(),
        mode="live"))
    return "".join(e["text"] for e in events
                   if e["type"] == kind)


class StreamingHoldbackFence(unittest.TestCase):
    def test_streamed_css_answer_intact(self):
        # Small deltas force several holdback releases whose
        # retained tails start inside the fence.
        lines = [_sse({"content": CSS_ANSWER[i:i + 17]})
                 for i in range(0, len(CSS_ANSWER), 17)]
        lines.append(b"data: [DONE]\n")
        self.assertEqual(_live_joined(lines, "token"),
                         CSS_ANSWER)

    def test_streamed_thought_code_and_model_intact(self):
        thought = (
            "SubQ Savant plan: use display flex, font-size, "
            "border-radius and a transition for the card. "
            + CSS_ANSWER)
        lines = [_sse({"reasoning_content":
                       thought[i:i + 13]})
                 for i in range(0, len(thought), 13)]
        lines.append(_sse({"content": "Done."}))
        lines.append(b"data: [DONE]\n")
        self.assertEqual(_live_joined(lines, "thought"),
                         thought)

    def test_streamed_secret_in_code_still_dies(self):
        secret = _j("sk-", "proj-dummy1234567890",
                    "abcdefghijklmnopqrstuv")
        answer = (CSS_ANSWER + "\n```python\napi_key = \""
                  + secret + "\"\n```\n")
        lines = [_sse({"content": answer[i:i + 19]})
                 for i in range(0, len(answer), 19)]
        lines.append(b"data: [DONE]\n")
        joined = _live_joined(lines, "token")
        self.assertNotIn(secret, joined)
        self.assertIn("display: flex", joined)


if __name__ == "__main__":
    unittest.main()
