"""Redaction behaviour of the three public entry points.

The adversarial engine lives once in mothership_security_core;
injection_defense, mothership_compaction and
mothership_coding._common re-export it and keep their own
wrappers. These tests pin the wrapper contracts (signatures,
return shapes, non-str handling) and that secrets actually die
while benign text survives. All secrets here are dummies.
"""
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

import injection_defense
import mothership_compaction
import mothership_security_core as core
from mothership_coding import _common

def _j(*parts):
    # Dummy fixtures assembled at runtime so the shipped tree
    # carries no secret-shaped literal for secret_scan to flag.
    return "".join(parts)


SECRET_SAMPLES = [
    (_j("pass", "word=hunter2dummyvalue please rotate"),
     "hunter2dummyvalue"),
    (_j("API", "_KEY=sk-", "dummy1234567890abcdefghijklmnopqrstuv"),
     _j("sk-", "dummy1234567890abcdefghijklmnopqrstuv")),
    (_j("Authorization: Bea", "rer dummy-token-1234567890abcdef"),
     "dummy-token-1234567890abcdef"),
    (_j('{"api', '_key": "dummysecretvalue123", "user": "rangga"}'),
     "dummysecretvalue123"),
    (_j("https://user:", "dummypassword123@example.com/path"),
     "dummypassword123"),
    ("kata sandi saya adalah rahasia12345 jangan disebar",
     "rahasia12345"),
    ("card 4111 1111 1111 1111 expires soon",
     "4111 1111 1111 1111"),
    (_j("github token gh", "p_dummy1234567890abcdefghijklmnopqrst"),
     _j("gh", "p_dummy1234567890abcdefghijklmnopqrst")),
    (_j("mysql://root:", "dummydbpass123@localhost:3306/db"),
     "dummydbpass123"),
    (_j("client", "_secret: dummyclientsecret123456"),
     "dummyclientsecret123456"),
]

BENIGN_SAMPLES = [
    "plain benign sentence about the weather in Jakarta today",
    "passwords should be long and unique per site",
    "the meeting password discussion is documented in the wiki",
    "version v0.9.3 is out now",
    "order id 1234567890123456 shipped yesterday",
    "fix the parser crash in the morning build",
    "budget planning meeting moved to friday afternoon",
]


class RedactionEntryPoints(unittest.TestCase):
    def test_secrets_redacted_in_all_three_lanes(self):
        for text, secret in SECRET_SAMPLES:
            with self.subTest(text=text[:40]):
                self.assertNotIn(
                    secret, injection_defense.redact_secrets(text))
                comp, count = mothership_compaction.redact_secrets(text)
                self.assertNotIn(secret, comp)
                self.assertGreaterEqual(count, 1)
                self.assertNotIn(secret, _common.redact_secrets(text))

    def test_benign_text_survives(self):
        for text in BENIGN_SAMPLES:
            with self.subTest(text=text[:40]):
                self.assertEqual(
                    injection_defense.redact_secrets(text), text)
                self.assertEqual(_common.redact_secrets(text), text)
                comp, _count = mothership_compaction.redact_secrets(text)
                self.assertEqual(comp, text)

    def test_known_secret_values_redacted_by_injection_lane(self):
        out = injection_defense.redact_secrets(
            "the launch code is xyzzy-dummy-42 today",
            secrets=("xyzzy-dummy-42",))
        self.assertNotIn("xyzzy-dummy-42", out)
        self.assertIn("[REDACTED]", out)

    def test_wrapper_return_shapes_differ_per_lane(self):
        text = _j("pass", "word=dummy123456")
        self.assertIsInstance(
            injection_defense.redact_secrets(text), str)
        self.assertIsInstance(_common.redact_secrets(text), str)
        comp = mothership_compaction.redact_secrets(text)
        self.assertIsInstance(comp, tuple)
        self.assertEqual(len(comp), 2)
        self.assertIsInstance(comp[0], str)
        self.assertIsInstance(comp[1], int)

    def test_non_str_handling_per_lane(self):
        # Each lane's historical contract, pinned.
        self.assertEqual(injection_defense.redact_secrets(None), "")
        self.assertIsNone(_common.redact_secrets(None))
        self.assertEqual(
            mothership_compaction.redact_secrets(None), ("None", 0))

    def test_engine_is_one_canonical_copy(self):
        for name in ("_v090_label_value_pass", "_adversarial_redact",
                     "_SECRET_PATTERNS", "_v093_wrap"):
            canonical = getattr(core, name)
            self.assertIs(getattr(injection_defense, name), canonical)
            self.assertIs(getattr(mothership_compaction, name),
                          canonical)
            self.assertIs(getattr(_common, name), canonical)

    def test_divergent_estimate_tokens_kept(self):
        # estimate_tokens genuinely differs per lane (floor of 1
        # in the coding lane); dedup must not force-merge it.
        self.assertEqual(mothership_compaction.estimate_tokens(""), 0)
        self.assertEqual(_common.estimate_tokens(""), 1)
        self.assertEqual(
            mothership_compaction.estimate_tokens("12345678"), 2)
        self.assertEqual(_common.estimate_tokens("12345678"), 2)


if __name__ == "__main__":
    unittest.main()
