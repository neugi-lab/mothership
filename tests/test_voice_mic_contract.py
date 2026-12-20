"""Mic-click contract, backend side: every voice state has
an honest response and a next step, no dead click/dead end.

Synthetic fixtures only (generated PCM16 16 kHz WAV/frames).
Physical mic, speaker echo and the founder ear gate are NOT
proven here and stay open residuals. The browser half of
the contract (permission dialog, device errors, pill) is
UI-owned; these tests pin the backend it relies on.
"""
import base64
import io
import math
import os
import pathlib
import struct
import sys
import tempfile
import unittest
import wave
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import voice_keyless
from mothership_app.voice_duplex import (DuplexSession,
                                         EnergyVAD,
                                         wav_energy_gate)
from mothership_app.voice_keyless import (MAX_TTS_CHARS,
                                          VoiceError,
                                          VoiceKeyless)

RATE = 16000


def _tone(amplitude, ms, freq=220):
    count = RATE * ms // 1000
    return [int(amplitude * math.sin(
        2 * math.pi * freq * i / RATE))
        for i in range(count)]


def _wav_b64(samples):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(struct.pack(
            "<%dh" % len(samples), *samples))
    return base64.b64encode(buf.getvalue()).decode()


def _pcm_b64(amplitude, ms):
    count = RATE * ms // 1000
    return base64.b64encode(struct.pack(
        "<%dh" % count, *([amplitude] * count))).decode()


class NoPackMachine(unittest.TestCase):
    """Voice ON, no voice pack: status and transcribe say
    what is missing and what to do next; silence is gated
    locally without any provider at all."""

    def setUp(self):
        env = {"NEUGI_SWARAI_NANO_DIR": "/nonexistent-voice",
               "HF_HOME": tempfile.mkdtemp(),
               "NEUGI_STT_MODEL": "",
               "NEUGI_VOICE_PACK_DIR": tempfile.mkdtemp(),
               "NEUGI_WHISPER_CLI": "",
               "NEUGI_WHISPER_MODEL": "",
               "NEUGI_SWARAI_ASR_NANO_MODEL": "",
               "PATH": tempfile.mkdtemp(),
               "NEUGI_VOICE_IDLE_S": "3600"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        ggml = mock.patch.object(
            voice_keyless, "_ggml_stt",
            return_value=(None, None))
        ggml.start()
        self.addCleanup(ggml.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    def test_status_names_missing_pack_and_next_step(self):
        status = self.voice.status(probe=False)
        self.assertFalse(status["stt"]["available"])
        self.assertIn("download-swarai-asr-nano",
                      status["stt"]["label"])
        self.assertIn("browser",
                      status["stt"]["label"].lower())
        pack = status["voice_pack_status"]
        self.assertFalse(pack["ready"])
        self.assertTrue(pack["next_steps"])

    def test_speech_wav_without_provider_is_503_with_step(self):
        speech = _tone(9000, 600) + [0] * (RATE // 2)
        with self.assertRaises(VoiceError) as ctx:
            self.voice.transcribe(
                _wav_b64(speech), mime="audio/wav")
        self.assertEqual(ctx.exception.status, 503)
        self.assertIn("fallback", str(ctx.exception))

    def test_silence_wav_gated_without_provider(self):
        result = self.voice.transcribe(
            _wav_b64([0] * RATE), mime="audio/wav")
        self.assertEqual(result["text"], "")
        self.assertTrue(result["vad"]["is_silence"])
        self.assertFalse(result["gate"]["auto_dispatch"])

    def test_status_duplex_exposes_turn_for_resync(self):
        plan = self.voice.tts_plan("Halo dunia, ini tes.")
        duplex = self.voice.status(probe=False)["duplex"]
        self.assertEqual(duplex["turn_id"], plan["turn_id"])
        self.assertEqual(duplex["state"], "idle")
        self.assertEqual(duplex["dropped_stale_frames"], 0)
        self.assertIn("heard_chars", duplex)
        self.assertIn("spoken_chars", duplex)


class StaleResetDeadEnd(unittest.TestCase):
    """Regression: a stale first chunk carrying reset=True
    used to swallow the reset. The previous capture's VAD
    stayed in "speech", the new capture never fired
    speech_start, and the recording died unheard."""

    def setUp(self):
        patcher = mock.patch.dict(
            os.environ, {"NEUGI_VOICE_IDLE_S": "3600"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    def test_stale_chunk_applies_reset(self):
        out = self.voice.vad_feed(
            "s", _pcm_b64(10000, 500), reset=True, turn_id=1)
        self.assertEqual(out["state"], "speech")
        self.voice.tts_plan("jawaban lain sekarang")
        self.voice.tts_plan("jawaban lain lagi sekarang")
        # new capture, first chunk tagged with an old turn
        out = self.voice.vad_feed(
            "s", _pcm_b64(0, 200), reset=True, turn_id=2)
        self.assertTrue(out["stale"])
        self.assertTrue(out["reset_applied"])
        self.assertEqual(out["state"], "silence")
        self.assertEqual(out["dropped_stale_frames"], 10)
        # client adopts the server turn and keeps talking:
        # speech_start must fire in the new capture
        turn = out["turn_id"]
        out = self.voice.vad_feed(
            "s", _pcm_b64(10000, 500), turn_id=turn)
        self.assertIn("speech_start",
                      [e["event"] for e in out["events"]])
        out = self.voice.vad_feed(
            "s", _pcm_b64(0, 1000), turn_id=turn)
        self.assertTrue(out["endpoint"])

    def test_stale_threshold_quotes_current_chunk(self):
        self.voice.vad_feed(
            "s", _pcm_b64(0, 200), reset=True, turn_id=5)
        # stale chunk while TTS speaks: threshold must be
        # the stricter while-speaking one, not the last
        # fed chunk's idle threshold
        out = self.voice.vad_feed(
            "s", _pcm_b64(0, 200), speaking_tts=True,
            turn_id=4)
        self.assertTrue(out["stale"])
        self.assertFalse(out["reset_applied"])
        self.assertEqual(out["threshold_db"], -40.0)


class VadMeasured(unittest.TestCase):
    """Endpointing and barge-in flush, measured on
    generated audio: event times are acoustic edges."""

    def setUp(self):
        patcher = mock.patch.dict(
            os.environ, {"NEUGI_VOICE_IDLE_S": "3600"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    def test_endpoint_times_measured(self):
        # 200 ms silence, 600 ms speech, then silence in
        # 100 ms chunks: endpoint fires only after the
        # 700 ms endpoint silence, speech_end points at
        # the acoustic end (800 ms), not detection time.
        self.voice.vad_feed("m", _pcm_b64(0, 200), reset=True)
        out = self.voice.vad_feed("m", _pcm_b64(10000, 600))
        starts = [e for e in out["events"]
                  if e["event"] == "speech_start"]
        self.assertEqual(starts[0]["t_ms"], 200)
        fired_at = None
        for i in range(10):
            out = self.voice.vad_feed("m", _pcm_b64(0, 100))
            if out["endpoint"]:
                fired_at = (i + 1) * 100
                end = [e for e in out["events"]
                       if e["event"] == "speech_end"][0]
                self.assertEqual(end["t_ms"], 800)
                break
        self.assertEqual(fired_at, 700)

    def test_barge_in_flush_measured(self):
        plan = self.voice.tts_plan(
            "Jawaban panjang yang sedang dibacakan "
            "untuk pengguna sekarang ini.")
        turn = plan["turn_id"]
        # user talks over TTS: barge-in event from the VAD
        out = self.voice.vad_feed(
            "b", _pcm_b64(10000, 400), speaking_tts=True,
            reset=True, turn_id=turn)
        self.assertTrue(out["barge_in"])
        result = self.voice.barge_in(
            turn_id=turn, heard_chars=12)
        self.assertTrue(result["tts_cancelled"])
        self.assertEqual(result["state"], "listening")
        self.assertEqual(result["heard_chars"], 12)
        self.assertGreater(result["turn_id"], turn)
        # in-flight frames from the interrupted turn drop
        out = self.voice.vad_feed(
            "b", _pcm_b64(10000, 400), speaking_tts=True,
            turn_id=turn)
        self.assertTrue(out["stale"])
        self.assertEqual(out["dropped_stale_frames"], 20)
        self.assertFalse(out["barge_in"])

    def test_wav_gate_on_generated_wav(self):
        speech = _tone(9000, 800) + [0] * (RATE // 4)
        gate = wav_energy_gate(base64.b64decode(
            _wav_b64(speech)))
        self.assertEqual(gate["verdict"], "speech")
        self.assertFalse(gate["is_silence"])
        gate = wav_energy_gate(base64.b64decode(
            _wav_b64([0] * RATE)))
        self.assertTrue(gate["is_silence"])


class StateMachine(unittest.TestCase):
    def test_full_transition_cycle(self):
        session = DuplexSession()
        self.assertEqual(session.state, "idle")
        gen = session.begin_speaking("satu dua tiga")
        self.assertEqual(session.state, "speaking")
        self.assertTrue(session.chunk_current(gen))
        result = session.barge_in(heard_chars=4)
        self.assertEqual(session.state, "listening")
        self.assertFalse(session.chunk_current(gen))
        session.finish(gen)  # stale finish is inert
        self.assertEqual(session.state, "listening")
        session.cancel()
        self.assertEqual(session.state, "idle")
        # plan reserves a turn without claiming to speak
        turn = session.turn_id
        session.plan("rencana")
        self.assertEqual(session.state, "idle")
        self.assertGreater(session.turn_id, turn)

    def test_reset_clears_speaking_tts(self):
        vad = EnergyVAD()
        vad.speaking_tts = True
        vad.feed(struct.pack(
            "<8000h", *([10000] * 8000)))
        vad.reset()
        self.assertFalse(vad.speaking_tts)
        self.assertEqual(vad.threshold_db(), -48.0)
        events = vad.feed(struct.pack(
            "<8000h", *([10000] * 8000)))
        self.assertEqual([e for e, _ in events],
                         ["speech_start"])

    def test_heard_chars_never_exceeds_spoken(self):
        session = DuplexSession()
        result = session.barge_in(heard_chars=9999)
        self.assertEqual(result["spoken_chars"], 0)
        self.assertEqual(result["heard_chars"], 0)
        self.assertEqual(result["heard_text"], "")
        self.assertEqual(session.snapshot()["heard_chars"], 0)


class RefusalsDoNotDisturb(unittest.TestCase):
    """A refused voice call is a 400 with a reason, never a
    TypeError 500, and never cancels a speaking reply or
    advances the turn."""

    def setUp(self):
        patcher = mock.patch.dict(
            os.environ, {"NEUGI_VOICE_IDLE_S": "3600"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    def test_plan_cap_and_type(self):
        turn = self.voice.duplex.turn_id
        with self.assertRaises(VoiceError):
            self.voice.tts_plan("halo dunia. " * 1000)
        with self.assertRaises(VoiceError):
            self.voice.tts_plan(123)
        with self.assertRaises(VoiceError):
            self.voice.tts_plan("x" * (MAX_TTS_CHARS + 100))
        self.assertEqual(self.voice.duplex.turn_id, turn)

    def test_bad_speaker_does_not_cancel_speaking(self):
        gen = self.voice.duplex.begin_speaking(
            "sedang bicara sekarang")
        turn = self.voice.duplex.turn_id
        with self.assertRaises(VoiceError):
            self.voice.synthesize_chunks(
                "halo dunia", speaker="voice-99")
        with self.assertRaises(VoiceError):
            self.voice.synthesize_chunks(123)
        self.assertTrue(self.voice.duplex.chunk_current(gen))
        self.assertEqual(self.voice.duplex.turn_id, turn)
        self.assertEqual(self.voice.duplex.state, "speaking")

    def test_unhashable_and_wrong_type_inputs(self):
        with self.assertRaises(VoiceError):
            self.voice.synthesize("halo", speaker=["voice-1"])
        with self.assertRaises(VoiceError):
            self.voice.transcribe(
                _wav_b64(_tone(9000, 400)), mime=123)


if __name__ == "__main__":
    unittest.main()
