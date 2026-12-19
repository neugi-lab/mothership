"""AEC-first barge-in: browser echo cancellation before
the server EnergyVAD, monotonic turn_id with stale-frame
drops, heard marker on barge-in, self-interruption guard.

Synthetic fixtures only. Physical ear gate (real speaker
echo into a real mic, AEC quality per browser) is NOT
proven here and stays an open residual.
"""
import base64
import os
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app.voice_duplex import DuplexSession, EnergyVAD
from mothership_app.voice_keyless import VoiceError, VoiceKeyless

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _pcm_b64(amplitude, ms, rate=16000):
    count = rate * ms // 1000
    return base64.b64encode(struct.pack(
        "<%dh" % count, *([amplitude] * count))).decode()


def _pcm(amplitude, ms, rate=16000):
    count = rate * ms // 1000
    return struct.pack("<%dh" % count, *([amplitude] * count))


class TurnMonotonic(unittest.TestCase):
    def test_turn_only_moves_forward(self):
        session = DuplexSession()
        self.assertEqual(session.turn_id, 0)
        session.begin_speaking("halo dunia")
        first = session.turn_id
        self.assertGreater(first, 0)
        # adopting an older/equal turn never rewinds
        self.assertEqual(session.note_turn(first - 1), first)
        self.assertEqual(session.note_turn(first), first)
        self.assertEqual(session.note_turn(first + 5),
                         first + 5)
        result = session.barge_in(turn_id=first + 5)
        self.assertGreater(result["turn_id"], first + 5)
        self.assertEqual(result["interrupted_turn_id"],
                         first + 5)
        before = session.turn_id
        session.cancel()
        self.assertGreater(session.turn_id, before)
        before = session.turn_id
        session.plan("rencana berikutnya")
        self.assertGreater(session.turn_id, before)

    def test_bad_turn_values_rejected(self):
        session = DuplexSession()
        for bad in (-1, True, 1.5, "3"):
            with self.assertRaises(ValueError):
                session.note_turn(bad)
            with self.assertRaises(ValueError):
                session.barge_in(turn_id=bad)
            with self.assertRaises(ValueError):
                session.barge_in(heard_chars=bad)


class BargeInDuringTts(unittest.TestCase):
    def test_barge_in_cancels_and_records_heard(self):
        session = DuplexSession()
        gen = session.begin_speaking(
            "satu dua tiga empat lima enam")
        turn = session.turn_id
        result = session.barge_in(turn_id=turn,
                                  heard_chars=9)
        self.assertTrue(result["tts_cancelled"])
        self.assertFalse(result["stale"])
        self.assertEqual(session.state, "listening")
        self.assertFalse(session.chunk_current(gen))
        # spoken marker truncated to the heard point
        self.assertEqual(result["heard_chars"], 9)
        self.assertEqual(result["heard_text"], "satu dua ")
        self.assertEqual(
            result["spoken_chars"],
            len("satu dua tiga empat lima enam"))
        self.assertEqual(
            result["unheard_chars"],
            result["spoken_chars"] - 9)
        # stale finish from the killed generation is inert
        session.finish(gen)
        self.assertEqual(session.state, "listening")

    def test_heard_chars_clamped_to_spoken(self):
        session = DuplexSession()
        session.begin_speaking("pendek")
        result = session.barge_in(heard_chars=9999)
        self.assertEqual(result["heard_chars"], len("pendek"))
        self.assertEqual(result["unheard_chars"], 0)

    def test_stale_barge_in_does_not_cancel_newer_turn(self):
        session = DuplexSession()
        session.begin_speaking("jawaban lama")
        old_turn = session.turn_id
        gen = session.begin_speaking("jawaban baru")
        result = session.barge_in(turn_id=old_turn,
                                  heard_chars=3)
        self.assertTrue(result["stale"])
        self.assertFalse(result["tts_cancelled"])
        self.assertEqual(session.state, "speaking")
        self.assertTrue(session.chunk_current(gen))


class StaleFrameDrop(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(
            os.environ, {"NEUGI_VOICE_IDLE_S": "3600"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    def test_stale_chunk_dropped_whole_with_count(self):
        # current turn is 5 (adopted from the client)
        out = self.voice.vad_feed(
            "s1", _pcm_b64(0, 200), reset=True, turn_id=5)
        self.assertFalse(out["stale"])
        self.assertEqual(out["turn_id"], 5)
        self.assertEqual(out["dropped_stale_frames"], 0)
        # 500 ms of loud audio from turn 4: dropped whole,
        # no speech_start leaks into the current turn
        out = self.voice.vad_feed(
            "s1", _pcm_b64(10000, 500), turn_id=4)
        self.assertTrue(out["stale"])
        self.assertEqual(out["events"], [])
        self.assertFalse(out["endpoint"])
        self.assertFalse(out["barge_in"])
        self.assertEqual(out["dropped_stale_frames"], 25)
        self.assertEqual(
            out["dropped_stale_frames_total"], 25)
        self.assertEqual(out["turn_id"], 5)
        # the same audio tagged current is judged normally
        out = self.voice.vad_feed(
            "s1", _pcm_b64(10000, 500), turn_id=5)
        self.assertFalse(out["stale"])
        self.assertIn("speech_start",
                      [e["event"] for e in out["events"]])

    def test_barge_in_makes_inflight_frames_stale(self):
        plan = self.voice.tts_plan(
            "Jawaban panjang yang sedang dibacakan "
            "untuk pengguna sekarang.")
        turn = plan["turn_id"]
        out = self.voice.vad_feed(
            "s2", _pcm_b64(0, 200), speaking_tts=True,
            reset=True, turn_id=turn)
        self.assertFalse(out["stale"])
        result = self.voice.barge_in(turn_id=turn,
                                     heard_chars=10)
        self.assertTrue(result["tts_cancelled"])
        self.assertEqual(result["heard_chars"], 10)
        self.assertGreater(result["turn_id"], turn)
        # a chunk captured before the barge-in arrives late
        out = self.voice.vad_feed(
            "s2", _pcm_b64(10000, 500), speaking_tts=True,
            turn_id=turn)
        self.assertTrue(out["stale"])
        self.assertEqual(out["dropped_stale_frames"], 25)
        self.assertFalse(out["barge_in"])

    def test_legacy_untagged_and_bad_turn(self):
        out = self.voice.vad_feed(
            "s3", _pcm_b64(10000, 500), reset=True)
        self.assertFalse(out["stale"])
        self.assertIn("speech_start",
                      [e["event"] for e in out["events"]])
        for bad in (-1, True, "2"):
            with self.assertRaises(VoiceError):
                self.voice.vad_feed(
                    "s3", _pcm_b64(0, 20), turn_id=bad)
            with self.assertRaises(VoiceError):
                self.voice.barge_in(turn_id=bad)


class SelfInterruptionGuard(unittest.TestCase):
    """AEC is first; the EnergyVAD while-speaking guard is
    second: +8 dB threshold and a longer onset (180 ms vs
    120 ms), so the TTS echo of its own voice does not
    barge in on itself."""

    def test_threshold_stricter_while_speaking(self):
        idle, speaking = EnergyVAD(), EnergyVAD()
        speaking.speaking_tts = True
        self.assertEqual(
            speaking.threshold_db() - idle.threshold_db(),
            8.0)
        # -44 dBFS: above the idle threshold (-48), below
        # the while-speaking one (-40). Speech when idle,
        # silence (own echo) while TTS speaks.
        quiet_speech = _pcm(207, 500)
        events = [e for e, _ in idle.feed(quiet_speech)]
        self.assertIn("speech_start", events)
        events = [e for e, _ in speaking.feed(quiet_speech)]
        self.assertNotIn("barge_in", events)
        self.assertEqual(speaking.state, "silence")

    def test_onset_longer_while_speaking(self):
        # 120 ms of loud audio starts speech when idle but
        # must not barge in; 180 ms+ of it does.
        idle = EnergyVAD()
        events = [e for e, _ in idle.feed(_pcm(10000, 120))]
        self.assertIn("speech_start", events)
        speaking = EnergyVAD()
        speaking.speaking_tts = True
        events = [e for e, _ in
                  speaking.feed(_pcm(10000, 120))]
        self.assertNotIn("barge_in", events)
        events = [e for e, _ in
                  speaking.feed(_pcm(10000, 200))]
        self.assertIn("barge_in", events)


class JsAecStaticGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.js = (ROOT / "ui" / "mothership-app.js").read_text(encoding="utf-8")

    def test_aec_constraints_requested_first(self):
        self.assertIn("echoCancellation:true", self.js)
        self.assertIn("noiseSuppression:true", self.js)
        self.assertIn("autoGainControl:true", self.js)
        self.assertIn("openMicStreamAecFirst", self.js)
        # plain-audio fallback only on constraints errors
        self.assertIn("OverconstrainedError", self.js)
        self.assertIn(".getUserMedia({audio:true})", self.js)
        # no other raw mic open bypasses AEC-first
        self.assertEqual(
            self.js.count("getUserMedia("), 2)

    def test_applied_settings_reported_honestly(self):
        self.assertIn("getSettings()", self.js)
        self.assertIn("aecStatusText()", self.js)
        self.assertIn("fallback_plain_audio", self.js)
        self.assertIn('"unknown"', self.js)

    def test_turn_tagging_and_heard_marker(self):
        self.assertIn("turn_id:turnId", self.js)
        self.assertIn("turn_id:interruptedTurn", self.js)
        self.assertIn("heard_chars:heard", self.js)
        self.assertIn("adoptVoiceTurn", self.js)
        self.assertIn("voiceSpoken.heard_chars", self.js)


if __name__ == "__main__":
    unittest.main()
