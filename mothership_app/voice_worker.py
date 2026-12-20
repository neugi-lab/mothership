#!/usr/bin/env python3
"""SWARAI Duplex Nano System worker (subprocess, JSON lines).

Run by a Python that has the local voice stack; the app
itself stays stdlib-only. Nothing here needs a key or the
network:

- TTS: SWARAI Nano TTS ONNX from a local install on this machine
  (model + g2p code are read in place, never bundled or
  copied into MotherShip). Locked inference config: fp16
  step-86000 model preferred, noise_scale_w 0.4, en_id
  phonemisation, variant-D number phrasing (no word boundary
  inside a number phrase, comma after "rupiah" dropped),
  approved length_scale per voice (1.25 for voice 3, 1.0
  for the rest; unapproved tempo recommendations are NOT
  defaults).
- STT: SWARAI ASR Nano (based on Whisper tiny by OpenAI,
  MIT; ggml conversion via whisper.cpp, MIT; NeuGI did
  not train the ASR weights) via the ggml voice pack, or
  faster-whisper from the local model cache with
  local_files_only=True, so it can never silently download.

Protocol: one JSON object per stdin line
{"id": n, "op": "ping|tts|stt", ...}; one JSON reply per
stdout line. Audio travels as files under the app home
(paths in the request), never as argv.
"""
import json
import sys
import time
import wave
from pathlib import Path

SR = 24000
# Anonymous synthetic voices; internal codes stay internal.
SPEAKERS = [
    {"id": "voice-1", "label": "Synthetic voice 1 (female)",
     "index": 0, "length_scale": 1.0},
    {"id": "voice-2", "label": "Synthetic voice 2 (female)",
     "index": 1, "length_scale": 1.0},
    {"id": "voice-3", "label": "Synthetic voice 3 (female)",
     "index": 2, "length_scale": 1.25},
    {"id": "voice-4", "label": "Synthetic voice 4 (male)",
     "index": 3, "length_scale": 1.0},
    {"id": "voice-5", "label": "Synthetic voice 5 (male)",
     "index": 4, "length_scale": 1.0},
    {"id": "voice-6", "label": "Synthetic voice 6 (male)",
     "index": 5, "length_scale": 1.0},
]
NUM_WORDS = ["nol", "satu", "dua", "tiga", "empat", "lima",
             "enam", "tujuh", "delapan", "sembilan", "sepuluh",
             "sebelas", "belas", "puluh", "ratus", "seratus",
             "ribu", "seribu", "juta", "miliar", "triliun",
             "koma", "rupiah", "persen"]


class VoiceWorker:
    def __init__(self):
        self._tts = None       # (session, g2p module, stoi)
        self._stt = None       # (model, model_name)
        self.load_ms = {}

    def _load_tts(self, nano_dir, model_path):
        # Cache keyed by install+model: a changed env/model
        # must reload, not silently keep the old voice.
        if self._tts is not None and \
                self._tts[3] == (str(nano_dir),
                                 str(model_path)):
            return self._tts
        started = time.monotonic()
        import numpy as np  # noqa: F401  (checked early)
        import onnxruntime as ort
        code_dir = str(Path(nano_dir) / "code")
        if code_dir not in sys.path:
            sys.path.insert(0, code_dir)
        import g2p
        symbols = ["_"] + list(g2p.PHONEMES) + ["|"]
        stoi = {s: i for i, s in enumerate(symbols)}
        session = ort.InferenceSession(
            str(model_path), providers=["CPUExecutionProvider"])
        self._tts = (session, g2p, stoi,
                     (str(nano_dir), str(model_path)))
        self.load_ms["tts"] = round(
            (time.monotonic() - started) * 1000)
        return self._tts

    def tts(self, req):
        # Validate the speaker before importing numpy: a
        # bad request must say so even where the optional
        # voice-pack dependencies are not installed.
        speaker = next(
            (s for s in SPEAKERS
             if s["id"] == req.get("speaker")), None)
        if speaker is None:
            raise ValueError(
                f"unknown speaker {req.get('speaker')!r}")
        import numpy as np
        session, g2p, stoi, _key = self._load_tts(
            req["nano_dir"], req["model_path"])
        text = req["text"]
        words = g2p.normalize(text).replace(
            ",", " ,").replace(".", " .").split()
        toks = g2p.phonemize(text, en_id=True).split()
        groups, cur = [], []
        for tok in toks:
            if tok == "|":
                groups.append(cur)
                cur = []
            else:
                cur.append(tok)
        if cur:
            groups.append(cur)
        if len(groups) != len(words):
            raise ValueError(
                "phonemisation did not align with the text; "
                "try shorter plain sentences")
        pairs = list(zip(words, groups))
        pairs = [p for i, p in enumerate(pairs)
                 if not (p[0] == "," and i
                         and pairs[i - 1][0] == "rupiah")]
        seq = []
        for i, (word, phones) in enumerate(pairs):
            if i:
                prev = pairs[i - 1][0]
                if not (prev in NUM_WORDS
                        and word in NUM_WORDS):
                    seq.append("|")
            seq += phones
        ids = [0]
        for tok in seq:
            ids += [stoi[tok], 0]
        rng = np.random.default_rng(1234)
        started = time.monotonic()
        wav, _dur = session.run(None, {
            "phoneme_ids": np.array([ids], dtype=np.int64),
            "phoneme_lengths": np.array(
                [len(ids)], dtype=np.int64),
            "speaker_id": np.array(
                [speaker["index"]], dtype=np.int64),
            "noise_dur": rng.standard_normal(
                (1, 2, len(ids))).astype(np.float16),
            "noise_prior": rng.standard_normal(
                (1, 160, 4096)).astype(np.float16),
            "noise_scale": np.array([0.667], dtype=np.float16),
            "noise_scale_w": np.array([0.4], dtype=np.float16),
            "length_scale": np.array(
                [speaker["length_scale"]], dtype=np.float16),
        })
        synth_ms = round((time.monotonic() - started) * 1000)
        pcm = np.clip(
            wav.astype(np.float32).ravel(), -1, 1)
        out = Path(req["out_path"])
        out.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(out), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SR)
            handle.writeframes(
                (pcm * 32767).astype(np.int16).tobytes())
        return {"speaker": speaker["id"],
                "speaker_label": speaker["label"],
                "sample_rate": SR,
                "duration_s": round(len(pcm) / SR, 3),
                "synth_ms": synth_ms,
                "load_ms": self.load_ms.get("tts"),
                "bytes": out.stat().st_size}

    def _load_stt(self, model_name):
        if self._stt is not None and (
                self._stt[1] == model_name):
            return self._stt[0]
        started = time.monotonic()
        from faster_whisper import WhisperModel
        model = WhisperModel(
            model_name, device="cpu", compute_type="int8",
            local_files_only=True)
        self._stt = (model, model_name)
        self.load_ms["stt"] = round(
            (time.monotonic() - started) * 1000)
        return model

    def stt(self, req):
        if req.get("ggml_cli") and req.get("ggml_model"):
            return self._stt_ggml(req)
        model = self._load_stt(req.get("model") or "tiny")
        started = time.monotonic()
        segments, info = model.transcribe(
            req["audio_path"],
            language=req.get("language") or None,  # auto
            beam_size=5, vad_filter=False,
            condition_on_previous_text=False)
        parts, segs = [], []
        for segment in segments:  # segment-stream partials
            parts.append(segment.text.strip())
            segs.append({"start": round(segment.start, 2),
                         "end": round(segment.end, 2),
                         "text": segment.text.strip(),
                         "no_speech_prob": round(float(
                             getattr(segment,
                                     "no_speech_prob", 0)), 3),
                         "avg_logprob": round(float(
                             getattr(segment,
                                     "avg_logprob", 0)), 3),
                         "compression_ratio": round(float(
                             getattr(segment,
                                     "compression_ratio", 0)), 3)})
        return {"text": " ".join(p for p in parts if p),
                "language": getattr(info, "language", None),
                "language_probability": round(
                    float(getattr(
                        info, "language_probability", 0)), 3),
                "duration_s": round(
                    float(getattr(info, "duration", 0)), 3),
                "transcribe_ms": round(
                    (time.monotonic() - started) * 1000),
                "load_ms": self.load_ms.get("stt"),
                "segments": segs}


    def _stt_ggml(self, req):
        """SWARAI ASR Nano ggml q5_1 via whisper.cpp
        (based on Whisper tiny, MIT; voice-pack
        binary+model). Process per call:
        model reloads each utterance, labelled in load_ms."""
        import subprocess, tempfile, os
        started = time.monotonic()
        with tempfile.TemporaryDirectory() as td:
            out = os.path.join(td, "out")
            done = subprocess.run(
                [req["ggml_cli"], "-m", req["ggml_model"],
                 "-f", req["audio_path"], "-l",
                 req.get("language") or "auto", "-bs", "5",
                 "-t", "2", "-oj", "-of", out, "-np"],
                capture_output=True, text=True, timeout=180,
                    encoding="utf-8", errors="replace")
            if done.returncode != 0:
                raise ValueError(
                    "whisper-cli failed: "
                    + done.stderr.strip()[-300:])
            data = json.loads(
                Path(out + ".json").read_text(encoding="utf-8"))
        segs = [{"start": round(
                    t["offsets"]["from"] / 1000, 2),
                 "end": round(t["offsets"]["to"] / 1000, 2),
                 "text": t["text"].strip()}
                for t in data.get("transcription", [])]
        return {"text": " ".join(
                    x["text"] for x in segs if x["text"]),
                "language": data.get("result", {}).get(
                    "language"),
                "language_probability": None,
                "duration_s": segs[-1]["end"] if segs else 0,
                "transcribe_ms": round(
                    (time.monotonic() - started) * 1000),
                "load_ms": None, "segments": segs,
                "engine": "SWARAI ASR Nano (whisper.cpp "
                          "ggml tiny q5_1, based on "
                          "Whisper tiny, MIT)"}


def main():
    worker = VoiceWorker()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = {}
        try:
            req = json.loads(line)
            op = req.get("op")
            if op == "ping":
                result = {"pong": True,
                          "speakers": [
                              {"id": s["id"],
                               "label": s["label"]}
                              for s in SPEAKERS]}
            elif op == "tts":
                result = worker.tts(req)
            elif op == "stt":
                result = worker.stt(req)
            elif op == "unload":
                worker._tts = worker._stt = None
                worker.load_ms = {}
                result = {"unloaded": True}
            else:
                raise ValueError(f"unknown op {op!r}")
            reply = {"id": req.get("id"), "ok": True,
                     "result": result}
        except Exception as exc:
            reply = {"id": req.get("id"), "ok": False,
                     "error": f"{type(exc).__name__}: {exc}"}
        sys.stdout.write(json.dumps(reply) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()
