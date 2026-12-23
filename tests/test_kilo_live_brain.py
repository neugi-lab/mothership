"""Kilo keyless live brain: explicit opt-in only, no key.

Mock transport only; no external network, no spend. Savant
stays the default core brain.
"""
import json
import pathlib
import sys
import unittest

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import byok_drive, chat_transport
from mothership_efficiency import routing


def _sse_transport(seen):
    def transport(request):
        seen.append(request)
        lines = [
            "data: " + json.dumps({
                "model": "served-free-model",
                "choices": [{"delta": {
                    "content": "Kilo live answer."}}]}) + "\n\n",
            "data: [DONE]\n\n"]
        return {"status": 200, "lines": iter(
            [line.encode() for line in lines])}
    return transport


class KiloLiveBrainTests(unittest.TestCase):
    def test_config_pinned_keyless(self):
        cfg = byok_drive.kilo_config()
        self.assertEqual(cfg["host"], "ai-gateway.kilo.ai")
        self.assertEqual(cfg["model"], "kilo-auto/free")
        self.assertEqual(
            routing.PROVIDERS["kilo"]["key_env"], None)
        self.assertEqual(
            routing.DEFAULT_CONFIG["core_provider"], "savant")

    def test_stream_no_auth_header(self):
        seen = []
        chunks = list(byok_drive.live_kilo_stream(
            byok_drive.kilo_config(),
            [{"role": "user", "content": "hi"}],
            transport=_sse_transport(seen)))
        text = "".join(c.get("text", "") for c in chunks)
        self.assertIn("Kilo live answer.", text)
        self.assertEqual(seen[0]["host"], "ai-gateway.kilo.ai")
        self.assertNotIn("Authorization", seen[0]["headers"])
        payload = json.loads(seen[0]["body"])
        self.assertEqual(payload["model"], "kilo-auto/free")

    def test_chat_mode_kilo_done_label(self):
        seen = []
        events = list(chat_transport.stream_chat_events(
            "hello", mode="kilo",
            snap_client=chat_transport.DummySnapClient(),
            kilo_transport=_sse_transport(seen)))
        done = [e for e in events if e["type"] == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["mode"], "kilo")
        self.assertEqual(done[0]["model"], "served-free-model")
        self.assertIn("Mock Kilo", done[0]["label"])

    def test_429_hard_stop(self):
        def transport(request):
            return {"status": 429, "body": b"rate limited"}
        with self.assertRaises(chat_transport.ChatError):
            list(byok_drive.live_kilo_stream(
                byok_drive.kilo_config(),
                [{"role": "user", "content": "hi"}],
                transport=transport))


if __name__ == "__main__":
    unittest.main()
