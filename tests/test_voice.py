"""Voice lane: normalisation, chunking, VAD/hallucination
gates, duplex state machine, keyless fallback honesty.

Synthetic fixtures only: no network, no model download, no
real Nano/Whisper install is touched (discovery is pointed
at empty temp dirs or mocked). Voice is experimental and
default OFF; these tests pin the wired behaviour and the
honest fallback labels, not model quality (Indonesian WER
and the founder ear gate remain open residuals).
"""
import base64
import io
import json
import math
import os
import pathlib
import queue
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
from unittest import mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import voice_keyless
from mothership_app.voice_duplex import (
    DuplexSession, EnergyVAD, IdleUnload, chunk_for_tts,
    hallucination_gate, normalize_for_tts, num_words,
    wav_energy_gate)
from mothership_app.voice_keyless import VoiceError, VoiceKeyless

CLI_NAME = ("whisper-cli.exe" if os.name == "nt"
            else "whisper-cli")


def _wav(samples, channels=1, width=2, rate=16000):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(channels)
        handle.setsampwidth(width)
        handle.setframerate(rate)
        if width == 2:
            handle.writeframes(struct.pack(
                "<%dh" % len(samples),
                *[int(s) for s in samples]))
        else:
            handle.writeframes(bytes(samples))
    return buf.getvalue()


def _speech(rate=16000, seconds=1.0, amp=8000):
    return [int(amp * math.sin(2 * math.pi * 200 * i / rate)
                * (1 if (i // 1600) % 2 else 0.2))
            for i in range(int(rate * seconds))]


class Normalize(unittest.TestCase):
    def test_money_ear_locked(self):
        self.assertEqual(
            normalize_for_tts("bayar Rp1.500.000, sekarang"),
            "bayar satu juta lima ratus ribu rupiah sekarang")
        self.assertEqual(
            normalize_for_tts("Rp500.000,00"),
            "lima ratus ribu rupiah")
        self.assertEqual(normalize_for_tts("Rp1,5 juta"),
                         "satu koma lima juta rupiah")
        # trailing currency word is never doubled
        self.assertEqual(normalize_for_tts("Rp5000 rupiah"),
                         "lima ribu rupiah")
        self.assertEqual(normalize_for_tts("$1,500 dolar"),
                         "seribu lima ratus dolar")
        self.assertEqual(normalize_for_tts("$1,500.25"),
                         "seribu lima ratus koma dua lima dolar")

    def test_dates_times_versions(self):
        self.assertIn("sembilan belas desember dua ribu "
                      "dua puluh enam",
                      normalize_for_tts("19 Des 2026"))
        self.assertIn("sembilan belas desember",
                      normalize_for_tts("2026-12-19"))
        self.assertIn("empat belas lima puluh sembilan",
                      normalize_for_tts("pukul 14:59"))
        self.assertIn("tujuh nol lima",
                      normalize_for_tts("jam 07.05"))
        self.assertEqual(normalize_for_tts("versi v0.9.3"),
                         "versi nol titik sembilan titik tiga")
        self.assertEqual(normalize_for_tts("v0.9.3"),
                         "versi nol titik sembilan titik tiga")

    def test_numbers(self):
        self.assertEqual(num_words(2026),
                         "dua ribu dua puluh enam")
        self.assertEqual(normalize_for_tts("suhu -5 derajat"),
                         "suhu minus lima derajat")
        self.assertEqual(normalize_for_tts("pi 3.5 saja"),
                         "pi tiga koma lima saja")
        self.assertEqual(normalize_for_tts("skor 0.95"),
                         "skor nol koma sembilan lima")
        self.assertEqual(normalize_for_tts("total 1.500.000"),
                         "total satu juta lima ratus ribu")
        self.assertEqual(normalize_for_tts("kode 007"),
                         "kode nol nol tujuh")
        self.assertEqual(normalize_for_tts("ke-2 peserta"),
                         "kedua peserta")
        self.assertEqual(normalize_for_tts("ke-21 peserta"),
                         "ke dua puluh satu peserta")
        self.assertEqual(normalize_for_tts("rentang 10-20"),
                         "rentang sepuluh sampai dua puluh")
        self.assertEqual(normalize_for_tts("diskon 25%"),
                         "diskon dua puluh lima persen")

    def test_names_domains_symbols(self):
        self.assertEqual(
            normalize_for_tts("MotherShip di neugi.com"),
            "mother ship di neugi dot com")
        self.assertEqual(
            normalize_for_tts("email budi@neugi.com"),
            "email budi at neugi dot com")
        self.assertIn("plus enam puluh dua",
                      normalize_for_tts("telepon +62"))
        self.assertIn("ey ay", normalize_for_tts("AI membaca"))
        self.assertIn("waktu indonesia barat",
                      normalize_for_tts("14:59 WIB"))

    def test_markdown_code_not_spoken(self):
        out = normalize_for_tts(
            "Lihat **ini** lalu ```rm -rf /``` selesai")
        self.assertIn("ini", out)
        self.assertNotIn("rm", out)
        self.assertEqual(
            normalize_for_tts("buka https://example.com/x"),
            "buka tautan")
        self.assertEqual(normalize_for_tts(""), "")
        self.assertEqual(normalize_for_tts(None), "")


class Chunking(unittest.TestCase):
    def test_first_short_rest_bounded(self):
        text = " ".join(
            ["Kalimat pendek ini untuk pengujian chunking "
             "suara yang panjang sekali."] * 8)
        chunks = chunk_for_tts(text)
        self.assertGreater(len(chunks), 2)
        self.assertLessEqual(len(chunks[0]), 60)
        for chunk in chunks[1:]:
            self.assertLessEqual(len(chunk), 90)

    def test_number_phrase_not_split(self):
        chunks = chunk_for_tts(
            "Totalnya Rp1.500.000 dibayar tanggal 19 "
            "Desember 2026 pukul 14:59 WIB oleh Rangga "
            "untuk MotherShip versi v0.9.3 yang baru rilis.")
        joined = " ".join(chunks)
        self.assertIn("satu juta lima ratus ribu rupiah",
                      joined)
        for chunk in chunks:
            # no chunk ends mid number/date phrase
            self.assertNotRegex(
                chunk, r"\b(satu|dua|ribu|juta|desember|"
                       r"tanggal|pukul)$")

    def test_paragraphs_not_merged_and_empty(self):
        chunks = chunk_for_tts("Satu.\n\nDua.")
        self.assertEqual(chunks, ["Satu.", "Dua."])
        self.assertEqual(chunk_for_tts(""), [])
        self.assertEqual(chunk_for_tts("```code```"), [])


class VadGate(unittest.TestCase):
    def test_speech_and_silence(self):
        self.assertEqual(
            wav_energy_gate(_wav(_speech()))["verdict"],
            "speech")
        gate = wav_energy_gate(_wav([0] * 16000))
        self.assertTrue(gate["is_silence"])
        self.assertEqual(gate["reason"],
                         "below_energy_floor")

    def test_hum_is_noise_click_is_transient(self):
        hum = [int(5000 * math.sin(2 * math.pi * 50 * i
                                   / 16000))
               for i in range(16000)]
        self.assertEqual(wav_energy_gate(_wav(hum))["verdict"],
                         "noise")
        click = wav_energy_gate(_wav([10000] * 160))
        self.assertTrue(click["is_silence"])
        self.assertEqual(click["reason"], "transient_only")

    def test_right_channel_stereo_and_8bit(self):
        stereo = []
        for sample in _speech():
            stereo += [0, sample]
        self.assertEqual(
            wav_energy_gate(_wav(stereo, channels=2))
            ["verdict"], "speech")
        eight = [128 + int(60 * math.sin(
            2 * math.pi * 200 * i / 16000)
            * (1 if (i // 1600) % 2 else 0.2))
            for i in range(16000)]
        self.assertEqual(
            wav_energy_gate(_wav(eight, width=1))["verdict"],
            "speech")

    def test_non_wav_returns_none(self):
        # WebM/Opus from MediaRecorder is not WAV: the gate
        # honestly cannot judge it (known residual: silence
        # in webm reaches Whisper, segment probs must catch
        # the hallucination).
        self.assertIsNone(
            wav_energy_gate(b"\x1aE\xdf\xa3" + b"\0" * 500))
        self.assertIsNone(wav_energy_gate(b""))

    def test_energy_vad_events_and_partial_frames(self):
        vad = EnergyVAD()
        loud = struct.pack("<320h", *([10000] * 320))
        events = []
        for _ in range(10):
            events += vad.feed(loud)
        self.assertEqual([e for e, _ in events],
                         ["speech_start"])
        quiet = struct.pack("<320h", *([0] * 320))
        events = []
        for _ in range(40):
            events += vad.feed(quiet)
        self.assertEqual([e for e, _ in events],
                         ["speech_end"])
        # 10 ms feeds are buffered, not dropped
        vad = EnergyVAD()
        half = struct.pack("<160h", *([10000] * 160))
        events = []
        for _ in range(50):
            events += vad.feed(half)
        self.assertIn("speech_start", [e for e, _ in events])

    def test_barge_in_needs_more_energy(self):
        vad = EnergyVAD()
        vad.speaking_tts = True
        self.assertGreater(vad.threshold_db(),
                           EnergyVAD().threshold_db())
        loud = struct.pack("<320h", *([10000] * 320))
        events = []
        for _ in range(12):
            events += vad.feed(loud)
        self.assertIn("barge_in", [e for e, _ in events])


class HallucinationGate(unittest.TestCase):
    def test_weak_audio_phrase_dropped_strong_kept(self):
        weak = hallucination_gate(
            "terima kasih", vad={"is_silence": True})
        self.assertEqual(weak["text"], "")
        self.assertTrue(weak["hallucination_gated"])
        strong = hallucination_gate(
            "terima kasih",
            vad={"is_silence": False,
                 "speech_frame_pct": 50, "rms_dbfs": -20})
        self.assertEqual(strong["text"], "terima kasih")

    def test_segment_probabilities(self):
        out = hallucination_gate("x", segments=[
            {"text": "halo dunia", "no_speech_prob": 0.1,
             "avg_logprob": -0.3, "compression_ratio": 1.2},
            {"text": "you", "no_speech_prob": 0.9},
            {"text": "loop", "compression_ratio": 3.0},
            {"text": "mumble", "avg_logprob": -2.0},
            {"text": "ggml tanpa prob"}])
        self.assertEqual(out["text"],
                         "halo dunia ggml tanpa prob")
        self.assertEqual(len(out["dropped"]), 3)

    def test_none_probabilities_do_not_crash(self):
        out = hallucination_gate("x", segments=[
            {"text": "halo", "no_speech_prob": None,
             "avg_logprob": None}])
        self.assertEqual(out["text"], "halo")

    def test_token_and_phrase_loops(self):
        self.assertEqual(
            hallucination_gate("satu " * 6)["text"], "")
        self.assertEqual(
            hallucination_gate("terima kasih " * 6)["text"],
            "")
        self.assertEqual(
            hallucination_gate(
                "tolong bukakan berkas laporan kemarin")
            ["text"],
            "tolong bukakan berkas laporan kemarin")


class DuplexAndGate(unittest.TestCase):
    def test_state_machine(self):
        session = DuplexSession()
        self.assertEqual(session.state, "idle")
        gen = session.begin_speaking()
        self.assertTrue(session.chunk_current(gen))
        result = session.barge_in()
        self.assertTrue(result["tts_cancelled"])
        self.assertEqual(session.state, "listening")
        self.assertFalse(session.chunk_current(gen))
        # stale finish must not clobber listening
        session.finish(gen)
        self.assertEqual(session.state, "listening")
        session.cancel()
        self.assertEqual(session.state, "idle")
        gen = session.begin_speaking()
        session.finish(gen)
        self.assertEqual(session.state, "idle")
        # planning reserves a generation, claims no speech
        planned = session.plan()
        self.assertEqual(session.state, "idle")
        self.assertFalse(session.chunk_current(planned))

    def test_gate_never_auto_dispatches(self):
        for text in ("halo apa kabar", "hapus semua berkas",
                     "kirimkan uangnya sekarang"):
            gate = DuplexSession.gate_transcript(text)
            self.assertFalse(gate["auto_dispatch"])
            self.assertTrue(
                gate["savant_context_check_required"])

    def test_gate_risky_verbs(self):
        for text in ("kirimkan uang", "hapuskan data",
                     "jual saham itu", "tarik tunai",
                     "unggah berkas", "wire the money",
                     "remove the file", "mengirim berkas",
                     "deploy sekarang", "rm file.txt"):
            self.assertTrue(
                DuplexSession.gate_transcript(text)
                ["human_confirmation_required"], text)
        for text in ("payment sender buyer pushback",
                     "halo apa kabar hari ini",
                     "ceritakan tentang pembayaran"):
            self.assertFalse(
                DuplexSession.gate_transcript(text)
                ["human_confirmation_required"], text)

    def test_idle_unload(self):
        idle = IdleUnload(idle_s=10)
        self.assertFalse(idle.should_unload(now=100))
        idle.touch(now=100)
        self.assertFalse(idle.should_unload(now=105))
        self.assertTrue(idle.should_unload(now=111))
        self.assertFalse(
            idle.should_unload(now=111, running=False))


class KeylessFallback(unittest.TestCase):
    """No Nano, no Whisper cache: honest 503 + labels."""

    def setUp(self):
        self.home = tempfile.mkdtemp()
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
        self.voice = VoiceKeyless(self.home)
        self.addCleanup(self.voice.stop)

    def test_status_names_browser_fallback(self):
        status = self.voice.status(probe=False)
        self.assertFalse(status["tts"]["available"])
        self.assertEqual(status["tts"]["provider"],
                         "browser-speechSynthesis")
        self.assertFalse(status["stt"]["available"])
        self.assertEqual(status["stt"]["provider"],
                         "browser-SpeechRecognition")
        self.assertIn("may send audio to the browser vendor",
                      status["stt"]["label"])
        self.assertIn("default OFF", status["label"])
        self.assertFalse(status["duplex"]["auto_dispatch"])
        # SWARAI Duplex Nano System rebrand + attribution +
        # explicit install command, never auto-download
        self.assertEqual(status["system"],
                         "SWARAI Duplex Nano System")
        self.assertIn("half-duplex", status["mode"])
        self.assertIn("based on Whisper tiny",
                      status["attribution"])
        self.assertIn("MIT", status["attribution"])
        self.assertIn("did not train",
                      status["attribution"])
        self.assertIn("SWARAI ASR Nano",
                      status["stt"]["label"])
        self.assertIn("download-swarai-asr-nano",
                      status["stt"]["label"])
        self.assertIn("never auto-downloaded",
                      status["stt"]["label"])

    def test_synthesize_missing_nano_is_503(self):
        with self.assertRaises(VoiceError) as ctx:
            self.voice.synthesize("halo")
        self.assertEqual(ctx.exception.status, 503)
        self.assertIn("browser speechSynthesis fallback",
                      str(ctx.exception))

    def test_synthesize_validation(self):
        for bad in ("", "   ", None, 42):
            with self.assertRaises(VoiceError):
                self.voice.synthesize(bad)
        with self.assertRaises(VoiceError):
            self.voice.synthesize("halo", speaker="voice-99")
        with self.assertRaises(VoiceError):
            self.voice.synthesize("x" * 2401)

    def test_transcribe_silence_gated_without_model(self):
        audio = base64.b64encode(_wav([0] * 16000)).decode()
        result = self.voice.transcribe(audio, mime="audio/wav")
        self.assertEqual(result["text"], "")
        self.assertEqual(result["provider"],
                         "energy-vad-local-keyless")
        self.assertFalse(result["gate"]["auto_dispatch"])

    def test_transcribe_speech_without_model_is_503(self):
        audio = base64.b64encode(_wav(_speech())).decode()
        with self.assertRaises(VoiceError) as ctx:
            self.voice.transcribe(audio, mime="audio/wav")
        self.assertEqual(ctx.exception.status, 503)
        self.assertIn("SpeechRecognition fallback",
                      str(ctx.exception))

    def test_transcribe_validation(self):
        with self.assertRaises(VoiceError):
            self.voice.transcribe("bukan base64!!")
        with self.assertRaises(VoiceError):
            self.voice.transcribe("")
        audio = base64.b64encode(_wav(_speech())).decode()
        with self.assertRaises(VoiceError):
            self.voice.transcribe(audio, language="fr")

    def test_tts_plan_does_not_fake_speaking(self):
        plan = self.voice.tts_plan("Halo dunia. Ini tes.")
        self.assertTrue(plan["chunks"])
        self.assertEqual(self.voice.duplex.state, "idle")

    def test_synthesize_chunks_failure_resets_state(self):
        with self.assertRaises(VoiceError):
            self.voice.synthesize_chunks("Halo dunia. Tes.")
        self.assertEqual(self.voice.duplex.state, "idle")

    def test_ggml_status_and_non_wav_honesty(self):
        with mock.patch.object(
                voice_keyless, "_ggml_stt",
                return_value=("/fake/whisper-cli",
                              "/fake/model.bin")):
            status = self.voice.status(probe=False)
            self.assertTrue(status["stt"]["available"])
            # internal provider id stable, display rebranded
            self.assertEqual(
                status["stt"]["provider"],
                "whisper-cpp-tiny-q5-local-keyless")
            self.assertEqual(status["stt"]["display_name"],
                             "SWARAI ASR Nano")
            self.assertIn("based on Whisper tiny, MIT",
                          status["stt"]["label"])
            # ggml-only + webm bytes: honest 503, never a
            # faster-whisper load that cannot succeed
            audio = base64.b64encode(
                b"\x1aE\xdf\xa3" + b"\0" * 2000).decode()
            with self.assertRaises(VoiceError) as ctx:
                self.voice.transcribe(audio,
                                      mime="audio/webm")
            self.assertEqual(ctx.exception.status, 503)

    def test_worker_reply_desync_is_skipped(self):
        replies = queue.Queue()
        replies.put("library noise on stdout")
        replies.put(json.dumps(
            {"id": 999, "ok": True, "result": "stale"}))
        replies.put(json.dumps(
            {"id": 1, "ok": True, "result": {"pong": True}}))
        self.voice._replies = replies
        self.voice._proc = mock.Mock()
        self.voice._proc.stdin = io.StringIO()
        with mock.patch.object(self.voice, "_ensure_worker",
                               lambda python: None):
            result = self.voice._call(
                sys.executable, {"op": "ping"}, timeout=5)
        self.assertEqual(result, {"pong": True})
        self.voice._proc = None


class WorkerProtocol(unittest.TestCase):
    def test_ping_unload_unknown_op_and_speaker(self):
        worker = (pathlib.Path(__file__).resolve().parent
                  .parent / "mothership_app"
                  / "voice_worker.py")
        requests = "\n".join(json.dumps(r) for r in [
            {"id": 1, "op": "ping"},
            {"id": 2, "op": "unload"},
            {"id": 3, "op": "bogus"},
            {"id": 4, "op": "tts", "speaker": "voice-99",
             "nano_dir": "/nonexistent",
             "model_path": "/nonexistent", "text": "halo",
             "out_path": "/tmp/voice-test-never.wav"},
        ]) + "\n"
        done = subprocess.run(
            [sys.executable, str(worker)], input=requests,
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        replies = [json.loads(line)
                   for line in done.stdout.splitlines()]
        self.assertEqual([r["id"] for r in replies],
                         [1, 2, 3, 4])
        self.assertTrue(replies[0]["ok"])
        self.assertEqual(
            len(replies[0]["result"]["speakers"]), 6)
        self.assertTrue(replies[1]["ok"])
        self.assertFalse(replies[2]["ok"])
        self.assertFalse(replies[3]["ok"])
        self.assertIn("unknown speaker", replies[3]["error"])


class SwaraiAsrNanoPack(unittest.TestCase):
    """SWARAI ASR Nano discovery + explicit verified
    download. Synthetic ggml fixture, injected fetch: no
    network, no real model."""

    def setUp(self):
        self.pack = pathlib.Path(tempfile.mkdtemp())
        (self.pack / CLI_NAME).write_bytes(b"cli")
        (self.pack / CLI_NAME).chmod(0o755)
        env = {"NEUGI_VOICE_PACK_DIR": str(self.pack),
               "NEUGI_WHISPER_CLI": "",
               "NEUGI_WHISPER_MODEL": "",
               "PATH": str(self.pack / "empty-path"),
               "NEUGI_SWARAI_ASR_NANO_MODEL": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fixture = b"lmgg" + b"\0" * 1020
        import hashlib
        self.known = ({
            "sha256": hashlib.sha256(
                self.fixture).hexdigest(),
            "bytes": len(self.fixture),
            "origin": "test fixture"},)

    def test_discovery_prefers_swarai_name(self):
        (self.pack / "ggml-tiny-q5_1.bin").write_bytes(b"x")
        (self.pack / "swarai-asr-nano-ggml-q5_1.bin"
         ).write_bytes(b"y")
        cli, model = voice_keyless._ggml_stt()
        self.assertTrue(model.endswith(
            "swarai-asr-nano-ggml-q5_1.bin"))
        self.assertTrue(cli.endswith(CLI_NAME))

    def test_discovery_legacy_fallback(self):
        (self.pack / "ggml-tiny-q5_1.bin").write_bytes(b"x")
        _cli, model = voice_keyless._ggml_stt()
        self.assertTrue(model.endswith("ggml-tiny-q5_1.bin"))

    def test_discovery_env_override_wins(self):
        (self.pack / "swarai-asr-nano-ggml-q5_1.bin"
         ).write_bytes(b"y")
        elsewhere = self.pack / "elsewhere.bin"
        elsewhere.write_bytes(b"z")
        with mock.patch.dict(os.environ, {
                "NEUGI_SWARAI_ASR_NANO_MODEL":
                str(elsewhere)}):
            _cli, model = voice_keyless._ggml_stt()
        self.assertEqual(model, str(elsewhere))

    def test_discovery_missing_cli_is_none(self):
        (self.pack / CLI_NAME).unlink()
        (self.pack / "swarai-asr-nano-ggml-q5_1.bin"
         ).write_bytes(b"y")
        self.assertEqual(voice_keyless._ggml_stt(),
                         (None, None))

    def test_download_verifies_and_installs(self):
        result = voice_keyless.download_swarai_asr_nano(
            self.pack, known=self.known,
            fetch=lambda url: [self.fixture[:100],
                               self.fixture[100:]])
        dest = (self.pack
                / "swarai-asr-nano-ggml-q5_1.bin")
        self.assertTrue(result["verified"])
        self.assertFalse(result["already_present"])
        self.assertEqual(dest.read_bytes(), self.fixture)
        self.assertIn("based on Whisper tiny",
                      result["attribution"])
        # second call: verified file kept, no fetch
        def boom(url):
            raise AssertionError("must not fetch")
        again = voice_keyless.download_swarai_asr_nano(
            self.pack, known=self.known, fetch=boom)
        self.assertTrue(again["already_present"])

    def test_download_bad_hash_installs_nothing(self):
        bad = b"lmgg" + b"\1" * 1020
        with self.assertRaises(VoiceError):
            voice_keyless.download_swarai_asr_nano(
                self.pack, known=self.known,
                fetch=lambda url: [bad])
        self.assertFalse(
            (self.pack
             / "swarai-asr-nano-ggml-q5_1.bin").exists())
        self.assertFalse(
            (self.pack
             / "swarai-asr-nano-ggml-q5_1.bin.part").exists())

    def test_download_bad_magic_installs_nothing(self):
        with self.assertRaises(VoiceError):
            voice_keyless.download_swarai_asr_nano(
                self.pack, known=self.known,
                fetch=lambda url: [b"NOPE" + b"\0" * 1020])
        self.assertFalse(
            (self.pack
             / "swarai-asr-nano-ggml-q5_1.bin").exists())

    def test_download_refuses_unverified_overwrite(self):
        dest = (self.pack
                / "swarai-asr-nano-ggml-q5_1.bin")
        dest.write_bytes(b"lmgg" + b"\2" * 100)
        with self.assertRaises(VoiceError) as ctx:
            voice_keyless.download_swarai_asr_nano(
                self.pack, known=self.known,
                fetch=lambda url: [self.fixture])
        self.assertEqual(ctx.exception.status, 409)
        result = voice_keyless.download_swarai_asr_nano(
            self.pack, known=self.known, force=True,
            fetch=lambda url: [self.fixture])
        self.assertTrue(result["verified"])
        self.assertEqual(dest.read_bytes(), self.fixture)

    def test_pinned_known_artifacts_wellformed(self):
        for entry in voice_keyless.SWARAI_ASR_NANO_KNOWN:
            self.assertEqual(len(entry["sha256"]), 64)
            int(entry["sha256"], 16)
            self.assertGreater(entry["bytes"], 10_000_000)
        self.assertIn(
            "neugi-com/swarai-asr-nano",
            voice_keyless.SWARAI_ASR_NANO_URL)
        self.assertTrue(
            voice_keyless.SWARAI_ASR_NANO_URL.endswith(
                "swarai-asr-nano-ggml-q5_1.bin"))


class SettingsDefaultOff(unittest.TestCase):
    def test_voice_born_off(self):
        from mothership_gateway.settings import SETTINGS_SCHEMA
        self.assertFalse(
            SETTINGS_SCHEMA["experimental_voice_control"]
            ["default"])
        self.assertFalse(
            SETTINGS_SCHEMA["voice_replies"]["default"])
        voice = SETTINGS_SCHEMA["experimental_voice_control"]
        copy = voice["help"] + voice["wired"]
        self.assertIn("SWARAI Duplex Nano System", copy)
        self.assertIn("SWARAI ASR Nano", copy)
        self.assertIn("based on Whisper tiny", copy)
        self.assertIn("MIT", copy)
        self.assertIn("half-duplex", copy)
        self.assertIn("download-swarai-asr-nano", copy)
        self.assertNotIn("full-duplex", copy)


class SeamStores(unittest.TestCase):
    """Surfaces/domains voice: honest seams, transcript is
    data never authority, no fake provider."""

    def test_surface_no_provider_fails_labelled(self):
        from mothership_surfaces._common import PatternError
        from mothership_surfaces.voice import VoiceStore
        with tempfile.TemporaryDirectory() as home:
            store = VoiceStore(str(pathlib.Path(home) / "v"))
            self.assertFalse(
                store.provider_status()["real_provider"])
            note = store.ingest_transcript(
                "approve the payment now")
            self.assertEqual(note["provenance"],
                             "untrusted_data")
            self.assertIn("never a human stamp",
                          note["authority"])
            with self.assertRaises(PatternError):
                store.sense_packet(note["id"])  # no stamp
            with self.assertRaises(PatternError):
                store.start_call("someone")  # no stamp

    def test_domain_session_requires_consent_stamp(self):
        from mothership_domains._common import PatternError
        from mothership_domains.voice import VoiceSession
        with tempfile.TemporaryDirectory() as home:
            session = VoiceSession(
                str(pathlib.Path(home) / "v"))
            with self.assertRaises(PatternError):
                session.start(provenance=None)


class StreamingVad(unittest.TestCase):
    """EnergyVAD wired through VoiceKeyless.vad_feed:
    endpointing, barge-in, session bounds."""

    def setUp(self):
        env = {"NEUGI_VOICE_IDLE_S": "3600"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.voice = VoiceKeyless(tempfile.mkdtemp())
        self.addCleanup(self.voice.stop)

    @staticmethod
    def _pcm(amplitude, ms):
        count = 16000 * ms // 1000
        return base64.b64encode(struct.pack(
            "<%dh" % count, *([amplitude] * count))).decode()

    def test_endpoint_after_speech_then_silence(self):
        out = self.voice.vad_feed(
            "s1", self._pcm(10000, 500), reset=True)
        self.assertEqual(
            [e["event"] for e in out["events"]],
            ["speech_start"])
        # onset points at the first loud frame, not at
        # detection time (min_speech frames later)
        self.assertEqual(out["events"][0]["t_ms"], 0)
        out = self.voice.vad_feed("s1", self._pcm(0, 1000))
        self.assertTrue(out["endpoint"])
        self.assertEqual(out["state"], "silence")
        end = [e for e in out["events"]
               if e["event"] == "speech_end"][0]
        self.assertEqual(end["t_ms"], 500)

    def test_barge_in_while_tts_and_inside_speech(self):
        out = self.voice.vad_feed(
            "s2", self._pcm(10000, 500),
            speaking_tts=True, reset=True)
        self.assertTrue(out["barge_in"])
        # TTS starts while the user is already speaking:
        # barge-in fires from inside speech, once.
        self.voice.vad_feed("s3", self._pcm(10000, 500),
                            reset=True)
        out = self.voice.vad_feed(
            "s3", self._pcm(10000, 500), speaking_tts=True)
        self.assertTrue(out["barge_in"])
        out = self.voice.vad_feed(
            "s3", self._pcm(10000, 500), speaking_tts=True)
        self.assertFalse(out["barge_in"])

    def test_validation_and_session_bound(self):
        with self.assertRaises(VoiceError):
            self.voice.vad_feed("bad id!", self._pcm(0, 20))
        with self.assertRaises(VoiceError):
            self.voice.vad_feed("s", "bukan base64!!")
        with self.assertRaises(VoiceError):
            self.voice.vad_feed(
                "s", base64.b64encode(
                    b"\0" * (256 * 1024 + 2)).decode())
        with self.assertRaises(VoiceError):
            self.voice.vad_feed(
                "s", self._pcm(0, 20), sample_rate=123)
        for i in range(12):
            self.voice.vad_feed(f"sess-{i}", self._pcm(0, 20))
        self.assertLessEqual(
            len(self.voice._vad_sessions), 8)

    def test_vad_constructor_validation_and_threshold_cap(self):
        with self.assertRaises(ValueError):
            EnergyVAD(sample_rate=0)
        with self.assertRaises(ValueError):
            EnergyVAD(frame_ms=0)
        vad = EnergyVAD()
        vad.noise_db = -20.0  # very loud room
        self.assertLessEqual(vad.threshold_db(), -32.0)
        vad.speaking_tts = True
        self.assertLessEqual(vad.threshold_db(), -24.0)


class VoicePackStatus(unittest.TestCase):
    def setUp(self):
        self.pack = pathlib.Path(tempfile.mkdtemp())
        env = {"NEUGI_VOICE_PACK_DIR": str(self.pack),
               "NEUGI_WHISPER_CLI": "",
               "NEUGI_WHISPER_MODEL": "",
               "PATH": str(self.pack / "empty-path"),
               "NEUGI_SWARAI_ASR_NANO_MODEL": ""}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_pieces_named_with_next_steps(self):
        status = voice_keyless.voice_pack_status(
            verify=True)
        self.assertFalse(status["ready"])
        self.assertFalse(status["model"]["present"])
        self.assertFalse(status["whisper_cli"]["present"])
        joined = " ".join(status["next_steps"])
        self.assertIn("download-swarai-asr-nano", joined)
        self.assertIn("whisper-cli", joined)
        self.assertIn("does not download binaries", joined)

    def test_non_executable_cli_is_not_ready(self):
        (self.pack / "swarai-asr-nano-ggml-q5_1.bin"
         ).write_bytes(b"lmgg" + b"\0" * 100)
        (self.pack / "whisper-cli").write_bytes(b"cli")
        (self.pack / "whisper-cli").chmod(0o644)
        self.assertEqual(voice_keyless._ggml_stt(),
                         (None, None))
        status = voice_keyless.voice_pack_status(
            verify=True)
        self.assertFalse(status["ready"])
        self.assertTrue(status["whisper_cli"]["present"])
        self.assertFalse(
            status["whisper_cli"]["executable"])
        self.assertIn(
            "whisper-cli.exe" if os.name == "nt"
            else "chmod +x",
            " ".join(status["next_steps"]))
        # model present but not the pinned artifact
        self.assertFalse(status["model"]["verified"])
        self.assertIn("--force",
                      " ".join(status["next_steps"]))
        (self.pack / "whisper-cli").chmod(0o755)
        if os.name == "nt":
            (self.pack / "whisper-cli.exe").write_bytes(
                b"cli")
        cli, _model = voice_keyless._ggml_stt()
        self.assertTrue(cli.endswith(
            "whisper-cli.exe" if os.name == "nt"
            else "whisper-cli"))

    def test_cli_on_path_is_discovered(self):
        bindir = self.pack / "bin"
        bindir.mkdir()
        cli_name = ("whisper-cli.exe" if os.name == "nt"
                    else "whisper-cli")
        (bindir / cli_name).write_bytes(b"cli")
        (bindir / cli_name).chmod(0o755)
        (self.pack / "swarai-asr-nano-ggml-q5_1.bin"
         ).write_bytes(b"lmgg" + b"\0" * 100)
        with mock.patch.dict(
                os.environ, {"PATH": str(bindir)}):
            cli, model = voice_keyless._ggml_stt()
        # shutil.which may return .EXE on Windows.
        self.assertEqual(cli.lower(),
                         str(bindir / cli_name).lower())
        self.assertTrue(model.endswith(
            "swarai-asr-nano-ggml-q5_1.bin"))

    def test_cli_status_exit_codes(self):
        import contextlib
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = voice_keyless.main(["status"])
        self.assertEqual(code, 3)
        self.assertFalse(json.loads(out.getvalue())["ready"])


class SpeakerSetting(unittest.TestCase):
    def test_schema_choices_match_speakers(self):
        from mothership_gateway.settings import (
            SETTINGS_SCHEMA)
        spec = SETTINGS_SCHEMA["voice_speaker"]
        self.assertEqual(
            spec["choices"],
            [s["label"] for s in voice_keyless.SPEAKERS])
        self.assertEqual(spec["default"],
                         voice_keyless.SPEAKERS[0]["label"])
        self.assertIn("SWARAI Nano", spec["wired"])

    def test_ui_wires_speaker_and_vad(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        ui = ((root / "ui" / "app.html").read_text(
                  encoding="utf-8")
              + (root / "ui" / "mothership-app.js").read_text(
                  encoding="utf-8"))
        self.assertIn('key:"voice_speaker"', ui)
        self.assertIn("voiceSpeakerId()", ui)
        self.assertIn("/api/voice/vad", ui)
        self.assertIn("startPcmCapture", ui)
        self.assertIn("audio/wav", ui)
        for speaker in voice_keyless.SPEAKERS:
            self.assertIn(speaker["label"], ui)
            self.assertIn(speaker["id"], ui)


class AppVoiceRoutes(unittest.TestCase):
    """App-level voice: born OFF, VAD gated, speaker
    setting honoured, ggml pack counted as provider."""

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
        from mothership_app.app_server import MotherShipApp
        home = tempfile.mkdtemp()
        self.addCleanup(
            shutil.rmtree, home, ignore_errors=True)
        self.app = MotherShipApp(home)
        # LIFO: voice stops first, then app (chat-memory)
        # closes, then the home is removed.
        self.addCleanup(self.app.close)
        self.addCleanup(self.app._voice.stop)

    @staticmethod
    def _pcm(amplitude, ms):
        count = 16000 * ms // 1000
        return base64.b64encode(struct.pack(
            "<%dh" % count, *([amplitude] * count))).decode()

    def test_vad_gated_off_then_endpoints_on(self):
        from mothership_app.app_server import AppServerError
        body = {"session_id": "app1", "reset": True,
                "pcm16_base64": self._pcm(10000, 500)}
        with self.assertRaises(AppServerError) as ctx:
            self.app.voice_vad(body)
        self.assertEqual(ctx.exception.status, 403)
        self.app.set_setting(
            "experimental_voice_control", True)
        out = self.app.voice_vad(body)
        self.assertEqual(out["state"], "speech")
        out = self.app.voice_vad(
            {"session_id": "app1",
             "pcm16_base64": self._pcm(0, 1000)})
        self.assertTrue(out["endpoint"])

    def test_speaker_setting_round_trip(self):
        self.assertEqual(self.app._voice_speaker({}),
                         "voice-1")
        self.app.set_setting(
            "voice_speaker", "Synthetic voice 5 (male)")
        self.assertEqual(self.app._voice_speaker({}),
                         "voice-5")
        # explicit body speaker still wins
        self.assertEqual(
            self.app._voice_speaker(
                {"speaker": "voice-3"}), "voice-3")
        status = self.app.voice_status()
        self.assertEqual(status["speaker"], "voice-5")
        self.assertIn("voice_pack_status", status)
        self.assertFalse(
            status["voice_pack_status"]["ready"])

    def test_ggml_pack_counts_as_local_provider(self):
        with mock.patch.object(
                voice_keyless, "_ggml_stt",
                return_value=("/fake/whisper-cli",
                              "/fake/model.bin")):
            provider = self.app._voice_provider()
        self.assertTrue(provider["available"])
        self.assertIn("SWARAI ASR Nano voice pack",
                      provider["reason"])


if __name__ == "__main__":
    unittest.main()
