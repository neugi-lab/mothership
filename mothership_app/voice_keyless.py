"""Keyless voice: SWARAI Duplex Nano System.

Local SWARAI Nano TTS + local SWARAI ASR Nano. SWARAI ASR
Nano is based on Whisper tiny by OpenAI (MIT), ggml
conversion via whisper.cpp (MIT); NeuGI did not train the
ASR weights.

No key, no bundled model, and no silent download: the app
discovers what already exists on this machine and drives
it through a persistent worker subprocess (voice_worker.py)
running under a Python that has onnxruntime /
faster-whisper. The one network action in this module,
download_swarai_asr_nano(), runs only when the user
explicitly invokes it (CLI: python -m
mothership_app.voice_keyless download-swarai-asr-nano)
and verifies SHA256 + size + ggml magic before installing
into ~/.neugi/voice-pack.

- TTS: SWARAI Nano install (NEUGI_SWARAI_NANO_DIR, else
  ~/workspace/swarai-nano when present) with its ONNX model
  and g2p code read in place.
- STT: SWARAI ASR Nano ggml voice pack
  (~/.neugi/voice-pack/swarai-asr-nano-ggml-q5_1.bin, or
  NEUGI_SWARAI_ASR_NANO_MODEL; legacy ggml-tiny-q5_1.bin
  still accepted) driven by a whisper.cpp whisper-cli
  binary, else a faster-whisper model already in the
  local Hugging Face cache (NEUGI_STT_MODEL, else tiny >
  base > small > medium; tiny is SWARAI ASR Nano, larger
  sizes are plain Whisper and labelled as such).
  Indonesian accuracy is limited (Whisper tiny as-is,
  owner decision 18 Dec 2026; transcript is
  context-checked before risky action). Cache loads are
  local_files_only so nothing downloads.

When a piece is missing the status says so plainly and the
UI falls back to browser speechSynthesis / SpeechRecognition
(keyless too, but recognition may send audio to the browser
vendor in some browsers; labelled as such). Kilo keyless is
a text/image sense fallback, not a voice provider, and is
not used for voice. Current mode is tap-to-talk
half-duplex; the founder ear gate is still pending.
"""
import argparse
import base64
import hashlib
import json
import os
import pathlib
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from mothership_http_transport import download_opener

from .voice_duplex import (ASR_ATTRIBUTION, ASR_DISPLAY_NAME,
                           DuplexSession, EnergyVAD,
                           IdleUnload,
                           TTS_DISPLAY_NAME,
                           VOICE_DISCLAIMER, VOICE_LABEL,
                           VOICE_PACK_LABEL,
                           VOICE_SYSTEM_NAME, chunk_for_tts,
                           hallucination_gate,
                           wav_energy_gate)

SPEAKERS = [
    {"id": "voice-1", "label": "Synthetic voice 1 (female)"},
    {"id": "voice-2", "label": "Synthetic voice 2 (female)"},
    {"id": "voice-3", "label": "Synthetic voice 3 (female)"},
    {"id": "voice-4", "label": "Synthetic voice 4 (male)"},
    {"id": "voice-5", "label": "Synthetic voice 5 (male)"},
    {"id": "voice-6", "label": "Synthetic voice 6 (male)"},
]
MAX_TTS_CHARS = 2400  # chunked, see synthesize_chunks
MAX_STT_BYTES = 6 * 1024 * 1024

# SWARAI ASR Nano voice-pack artifact (based on Whisper
# tiny, MIT; ggml via whisper.cpp, MIT). Internal provider
# ids stay stable for compatibility; display names carry
# the SWARAI branding plus attribution.
SWARAI_ASR_NANO_FILENAME = "swarai-asr-nano-ggml-q5_1.bin"
LEGACY_GGML_FILENAME = "ggml-tiny-q5_1.bin"
SWARAI_ASR_NANO_URL = (
    "https://huggingface.co/neugi-com/swarai-asr-nano"
    "/resolve/main/" + SWARAI_ASR_NANO_FILENAME)
SWARAI_ASR_NANO_INSTALL_COMMAND = (
    "python -m mothership_app.voice_keyless "
    "download-swarai-asr-nano")
# Pinned SHA256 + size: upstream ggerganov/whisper.cpp
# ggml-tiny-q5_1.bin (SHA1 2827a03e495b1ed3048ef28a6a462
# 0537db4ee51 per the whisper.cpp models table; size and
# SHA256 measured locally 19 Dec 2026 on a copy verified
# against that SHA1, and on the artifact prepared for
# neugi-com/swarai-asr-nano, which is byte-identical).
# Anything else is refused: update this pin deliberately
# when the published artifact changes, never silently.
SWARAI_ASR_NANO_KNOWN = (
    {"sha256": "818710568da3ca15689e31a743197b520"
               "007872ff9576237bda97bd1b469c3d7",
     "bytes": 32152673,
     "origin": "ggerganov/whisper.cpp ggml-tiny-q5_1.bin "
               "(Whisper tiny, MIT), republished as "
               "neugi-com/swarai-asr-nano"},
)
_GGML_MAGIC = b"lmgg"  # GGML_FILE_MAGIC, little-endian
_MAX_ASR_DOWNLOAD_BYTES = 64 * 1024 * 1024


class VoiceError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _nano_install():
    """(dir, model_path) for a local SWARAI Nano, or (None, why)."""
    env = (os.environ.get("NEUGI_SWARAI_NANO_DIR")
           or "").strip()
    candidates = []
    if env:
        candidates.append(pathlib.Path(env).expanduser())
    else:
        candidates.append(
            pathlib.Path.home() / "workspace" / "swarai-nano")
    for root in candidates:
        if not (root / "code" / "g2p.py").is_file():
            if env:
                return None, (
                    "NEUGI_SWARAI_NANO_DIR set but "
                    "code/g2p.py not found under it")
            continue
        model_env = (os.environ.get(
            "NEUGI_SWARAI_NANO_MODEL") or "").strip()
        if model_env:
            model = pathlib.Path(model_env).expanduser()
            if model.is_file():
                return root, model
            return None, (
                "NEUGI_SWARAI_NANO_MODEL set but not a file")
        preferred = (root / "models" /
                     "swarai-nano-full6-step86000-fp16.onnx")
        if preferred.is_file():
            return root, preferred
        fp16 = sorted((root / "models").glob("*fp16.onnx"))
        if fp16:
            return root, fp16[-1]
        return None, ("SWARAI Nano dir found but no fp16 "
                      "ONNX model under models/")
    return None, "no local SWARAI Nano install found"


def _stt_model():
    """Cached faster-whisper model name or (None, why)."""
    env = (os.environ.get("NEUGI_STT_MODEL") or "").strip()
    hub = (pathlib.Path(
        os.environ.get("HF_HOME")
        or pathlib.Path.home() / ".cache" / "huggingface")
        / "hub")
    # tiny first (owner decision 18 Dec 2026): Whisper
    # tiny multilingual as-is, smallest footprint;
    # NEUGI_STT_MODEL=base|small trades size for accuracy.
    names = [env] if env else ["tiny", "base", "small",
                               "medium"]
    for name in names:
        cached = hub / f"models--Systran--faster-whisper-{name}"
        if cached.is_dir():
            return name, ""
        if env and pathlib.Path(env).expanduser().is_dir():
            return str(pathlib.Path(env).expanduser()), ""
    return None, ("no faster-whisper model in the local "
                  "cache (nothing is downloaded silently)")


def _voice_pack_dir():
    env = (os.environ.get("NEUGI_VOICE_PACK_DIR")
           or "").strip()
    if env:
        return pathlib.Path(env).expanduser()
    return pathlib.Path.home() / ".neugi" / "voice-pack"


def _cli_candidates():
    """[(path, source)] whisper-cli candidates in order:
    NEUGI_WHISPER_CLI, the voice pack, then PATH (a
    whisper.cpp install via a package manager puts
    whisper-cli on PATH; ignoring it left those machines
    on the browser fallback for no reason)."""
    pack = _voice_pack_dir()
    out = []
    cli_env = (os.environ.get("NEUGI_WHISPER_CLI")
               or "").strip()
    if cli_env:
        out.append((cli_env, "NEUGI_WHISPER_CLI"))
    out.append((str(pack / "whisper-cli"), "voice-pack"))
    out.append((str(pack / "whisper-cli.exe"),
                "voice-pack"))
    on_path = shutil.which("whisper-cli")
    if on_path:
        out.append((on_path, "PATH"))
    return out


def _model_candidates():
    """[(path, source)] SWARAI ASR Nano model candidates:
    NEUGI_SWARAI_ASR_NANO_MODEL, pack SWARAI name, legacy
    NEUGI_WHISPER_MODEL, legacy pack name."""
    pack = _voice_pack_dir()
    out = []
    env_model = (os.environ.get(
        "NEUGI_SWARAI_ASR_NANO_MODEL") or "").strip()
    if env_model:
        out.append((env_model,
                    "NEUGI_SWARAI_ASR_NANO_MODEL"))
    out.append((str(pack / SWARAI_ASR_NANO_FILENAME),
                "voice-pack"))
    legacy_env = (os.environ.get("NEUGI_WHISPER_MODEL")
                  or "").strip()
    if legacy_env:
        out.append((legacy_env, "NEUGI_WHISPER_MODEL"))
    out.append((str(pack / LEGACY_GGML_FILENAME),
                "voice-pack-legacy"))
    return out


def _executable(path):
    """A whisper-cli that exists but is not executable
    (unzipped without +x) used to count as ready and
    then fail every transcription at exec time."""
    candidate = pathlib.Path(path)
    if not candidate.is_file():
        return False
    if os.name == "nt":
        # Windows has no +x bit: an extensionless file in
        # the pack cannot be launched, however readable it
        # is. Only PATHEXT-style binaries count.
        return candidate.suffix.lower() in (
            ".exe", ".com", ".bat", ".cmd")
    return os.access(candidate, os.X_OK)


def _ggml_stt():
    """(cli, model) for the SWARAI ASR Nano ggml pack.

    Model precedence: NEUGI_SWARAI_ASR_NANO_MODEL, then
    ~/.neugi/voice-pack/swarai-asr-nano-ggml-q5_1.bin,
    then legacy NEUGI_WHISPER_MODEL, then legacy
    ~/.neugi/voice-pack/ggml-tiny-q5_1.bin. CLI:
    NEUGI_WHISPER_CLI, else whisper-cli(.exe) in the
    pack, else whisper-cli on PATH; the binary must be
    executable. Process-per-utterance is slower than
    warm faster-whisper (measured 6-8s/call under load
    vs ~1s), so this path serves machines without the
    Python stack until the pack ships a persistent
    whisper server."""
    cli = next((path for path, _source in
                _cli_candidates() if _executable(path)),
               None)
    model = next((path for path, _source in
                  _model_candidates()
                  if path and pathlib.Path(path).is_file()),
                 None)
    if cli and model:
        return cli, model
    return None, None


def _sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024),
                          b""):
            digest.update(chunk)
    return digest.hexdigest()


def _known_artifact(sha256, size, known):
    for entry in known:
        if entry["sha256"] == sha256 and \
                entry["bytes"] == size:
            return entry
    return None


_VERIFY_CACHE = {}
_VERIFY_LOCK = threading.Lock()


def _verify_model(path, known=None):
    """(verified, sha256, origin) against the pinned
    artifact, cached on (path, size, mtime) so status
    polls do not re-hash 32 MB every time."""
    known = SWARAI_ASR_NANO_KNOWN if known is None else known
    candidate = pathlib.Path(path)
    try:
        stat = candidate.stat()
    except OSError:
        return False, None, None
    key = (str(candidate), stat.st_size, stat.st_mtime_ns,
           tuple(entry["sha256"] for entry in known))
    with _VERIFY_LOCK:
        cached = _VERIFY_CACHE.get(key)
    if cached is not None:
        return cached
    sha256 = _sha256_file(candidate)
    entry = _known_artifact(sha256, stat.st_size, known)
    result = (entry is not None, sha256,
              entry["origin"] if entry else None)
    with _VERIFY_LOCK:
        if len(_VERIFY_CACHE) > 16:
            _VERIFY_CACHE.clear()
        _VERIFY_CACHE[key] = result
    return result


def voice_pack_status(verify=False):
    """What the SWARAI ASR Nano voice pack actually has:
    model file, whisper-cli binary, and the exact next
    step for whatever is missing. Offline: reads local
    files only, downloads nothing. verify=True also
    checks the model against the pinned SHA256."""
    pack = _voice_pack_dir()
    model_path = next(
        (path for path, _s in _model_candidates()
         if pathlib.Path(path).is_file()), None)
    cli_path = next(
        (path for path, _s in _cli_candidates()
         if _executable(path)), None)
    cli_present = next(
        (path for path, _s in _cli_candidates()
         if pathlib.Path(path).is_file()), None)
    model = {"present": model_path is not None,
             "path": model_path,
             "bytes": (pathlib.Path(model_path).stat().st_size
                       if model_path else None),
             "verified": None, "origin": None}
    if model_path and verify:
        verified, _sha, origin = _verify_model(model_path)
        model["verified"] = verified
        model["origin"] = origin
    cli = {"present": cli_present is not None,
           "path": cli_path or cli_present,
           "executable": cli_path is not None}
    next_steps = []
    if not model_path:
        next_steps.append(
            "download the SWARAI ASR Nano model "
            "(explicit action, SHA256-verified): "
            + SWARAI_ASR_NANO_INSTALL_COMMAND)
    elif verify and model["verified"] is False:
        next_steps.append(
            "model file does not match the pinned SHA256; "
            "re-download with --force: "
            + SWARAI_ASR_NANO_INSTALL_COMMAND + " --force")
    if cli_present and not cli_path:
        fix = ("use the Windows whisper-cli.exe build"
               if os.name == "nt" else "chmod +x it")
        next_steps.append(
            f"whisper-cli at {cli_present} is not "
            f"executable; {fix} (or set "
            "NEUGI_WHISPER_CLI to an executable binary)")
    elif not cli_path:
        next_steps.append(
            "install a whisper.cpp whisper-cli binary "
            "into " + str(pack) + " or on PATH, or set "
            "NEUGI_WHISPER_CLI (MotherShip does not "
            "download binaries)")
    return {
        "dir": str(pack),
        "ready": bool(model_path and cli_path),
        "model": model,
        "whisper_cli": cli,
        "install_command": SWARAI_ASR_NANO_INSTALL_COMMAND,
        "next_steps": next_steps,
        "attribution": ASR_ATTRIBUTION,
    }


def _fetch_url(url):
    """Yield response chunks. HTTPS only; called solely
    from the explicit download action, never discovery."""
    if not url.startswith("https://"):
        raise VoiceError(
            "SWARAI ASR Nano download URL must be https")
    request = urllib.request.Request(
        url, headers={"User-Agent": "MotherShip voice-pack"})
    # No credential rides this leg and the artifact is
    # SHA-256 pinned by the caller, so CDN redirects may be
    # followed; proxy env is still ignored (one owner:
    # mothership_http_transport.download_opener).
    opener = download_opener()
    with opener.open(request, timeout=60) \
            as response:
        while True:
            chunk = response.read(1024 * 1024)
            if not chunk:
                break
            yield chunk


def download_swarai_asr_nano(dest_dir=None, *,
                             url=SWARAI_ASR_NANO_URL,
                             force=False, known=None,
                             fetch=None):
    """Explicitly download SWARAI ASR Nano into the voice
    pack. Never called automatically: discovery and status
    stay offline. Verifies ggml magic, exact size and
    pinned SHA256 (SWARAI_ASR_NANO_KNOWN) before an atomic
    install; a mismatch deletes the partial file and
    installs nothing. An existing verified file is kept
    without network; an existing unverified file is only
    replaced with force=True, after verification."""
    known = SWARAI_ASR_NANO_KNOWN if known is None else known
    fetch = _fetch_url if fetch is None else fetch
    dest_dir = (pathlib.Path(dest_dir).expanduser()
                if dest_dir is not None
                else _voice_pack_dir())
    dest = dest_dir / SWARAI_ASR_NANO_FILENAME
    if dest.is_file() and not force:
        sha256 = _sha256_file(dest)
        entry = _known_artifact(
            sha256, dest.stat().st_size, known)
        if entry is not None:
            return {"path": str(dest),
                    "bytes": dest.stat().st_size,
                    "sha256": sha256, "verified": True,
                    "already_present": True,
                    "origin": entry["origin"],
                    "attribution": ASR_ATTRIBUTION}
        raise VoiceError(
            f"{dest} exists but does not match the pinned "
            "SWARAI ASR Nano SHA256; refusing to overwrite "
            "without force", 409)
    dest_dir.mkdir(parents=True, exist_ok=True)
    # Unique per call: two concurrent downloads sharing
    # one .part path interleaved writes and both failed
    # verification (or one deleted the other's file).
    part = dest_dir / (SWARAI_ASR_NANO_FILENAME
                       + f".{uuid.uuid4().hex}.part")
    digest = hashlib.sha256()
    size = 0
    magic = b""
    try:
        with open(part, "wb") as handle:
            for chunk in fetch(url):
                if not chunk:
                    continue
                if len(magic) < 4:
                    magic = (magic + chunk)[:4]
                size += len(chunk)
                if size > _MAX_ASR_DOWNLOAD_BYTES:
                    raise VoiceError(
                        "SWARAI ASR Nano download exceeds "
                        f"{_MAX_ASR_DOWNLOAD_BYTES} bytes; "
                        "aborted, nothing installed", 502)
                digest.update(chunk)
                handle.write(chunk)
            handle.flush()
            os.fsync(handle.fileno())
        if magic != _GGML_MAGIC:
            raise VoiceError(
                "downloaded file is not a ggml model "
                "(bad magic); nothing installed", 502)
        sha256 = digest.hexdigest()
        entry = _known_artifact(sha256, size, known)
        if entry is None:
            raise VoiceError(
                "downloaded SWARAI ASR Nano does not match "
                "the pinned SHA256/size "
                f"(got sha256={sha256} bytes={size}); "
                "nothing installed. If the published "
                "artifact changed deliberately, update "
                "SWARAI_ASR_NANO_KNOWN in voice_keyless.py",
                502)
        os.replace(part, dest)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return {"path": str(dest), "bytes": size,
            "sha256": sha256, "verified": True,
            "already_present": False,
            "origin": entry["origin"],
            "attribution": ASR_ATTRIBUTION,
            "next_step": "place a whisper.cpp whisper-cli "
                         "binary in the voice pack or set "
                         "NEUGI_WHISPER_CLI; without it the "
                         "faster-whisper cache path or "
                         "browser fallback is used"}


def _python_candidates():
    seen, out = set(), []
    env = (os.environ.get("NEUGI_VOICE_PYTHON") or "").strip()
    raw = [env, sys.executable,
           str(pathlib.Path.home() / "workspace" /
               ".venv-nano" / "bin" / "python"),
           str(pathlib.Path.home() / "workspace" /
               ".venv-asr-demo" / "bin" / "python")]
    for item in raw:
        if item and item not in seen and pathlib.Path(
                item).is_file():
            seen.add(item)
            out.append(item)
    return out


_PROBE = (
    "import json\n"
    "out = {}\n"
    "for name in ('onnxruntime', 'numpy', 'faster_whisper'):\n"
    "    try:\n"
    "        mod = __import__(name)\n"
    "        out[name] = getattr(mod, '__version__', 'ok')\n"
    "    except Exception as exc:\n"
    "        out[name] = None\n"
    "print(json.dumps(out))\n")


class VoiceKeyless:
    """Discovery + persistent worker subprocess."""

    def __init__(self, home):
        self.home = pathlib.Path(home)
        self._probe_cache = {}
        self._proc = None
        self._proc_python = None
        self._replies = queue.Queue()
        self._lock = threading.RLock()
        self._next_id = 0
        self._inflight = 0
        self._inflight_lock = threading.Lock()
        self.duplex = DuplexSession()
        self._vad_sessions = {}  # id -> (EnergyVAD, touched)
        self._vad_lock = threading.Lock()
        try:
            idle_s = int(os.environ.get(
                "NEUGI_VOICE_IDLE_S", "180"))
        except ValueError:
            idle_s = 180
        self._idle = IdleUnload(idle_s)
        threading.Thread(target=self._idle_loop,
                         daemon=True).start()

    def _idle_loop(self):
        while True:
            time.sleep(5)
            with self._inflight_lock:
                busy = self._inflight > 0
            # Never unload under an in-flight call: with a
            # short NEUGI_VOICE_IDLE_S the old loop terminated
            # the worker mid-request.
            if not busy and self._idle.should_unload(
                    running=bool(
                        self._proc
                        and self._proc.poll() is None)):
                self.stop()  # lazy load again on next use

    # -- discovery -------------------------------------------
    def _probe(self, python):
        if python in self._probe_cache:
            return self._probe_cache[python]
        result = {"onnxruntime": None, "numpy": None,
                  "faster_whisper": None}
        try:
            done = subprocess.run(
                [python, "-c", _PROBE], capture_output=True,
                text=True, timeout=30, encoding="utf-8", errors="replace")
            if done.returncode == 0:
                result = json.loads(
                    done.stdout.strip().splitlines()[-1])
        except (OSError, ValueError,
                subprocess.TimeoutExpired):
            pass
        self._probe_cache[python] = result
        return result

    def _python_for(self, need):
        """First candidate python importing every module;
        current worker python first so switching TTS/STT
        never restarts the worker and drops loaded models."""
        cands = _python_candidates()
        if self._proc_python in cands:
            cands.remove(self._proc_python)
            cands.insert(0, self._proc_python)
        for python in cands:
            probe = self._probe(python)
            if all(probe.get(name) for name in need):
                return python, probe
        return None, None

    def status(self, probe=True):
        """Honest provider state. probe=False stays cheap
        (file discovery only) for frequent status polls."""
        nano_dir, model_or_why = _nano_install()
        stt_name, stt_why = _stt_model()
        ggml_cli, _ggml_model = _ggml_stt()
        tts_python = stt_python = None
        if probe:
            if nano_dir is not None:
                tts_python, _ = self._python_for(
                    ("onnxruntime", "numpy"))
            if stt_name is not None:
                stt_python, _ = self._python_for(
                    ("faster_whisper",))
        tts_ready = nano_dir is not None and (
            tts_python is not None or not probe)
        # A ggml voice pack is a real local STT provider and
        # needs no Python stack; status used to hide it, so
        # the UI never offered local transcription with it.
        stt_ready = bool(ggml_cli) or (
            stt_name is not None and (
                stt_python is not None or not probe))
        return {
            "keyless": True,
            "system": VOICE_SYSTEM_NAME,
            "attribution": ASR_ATTRIBUTION,
            "mode": "tap-to-talk half-duplex "
                    "(experimental, default OFF)",
            "tts": {
                "available": bool(tts_ready),
                "provider": ("swarai-nano-local-keyless"
                             if nano_dir is not None
                             else "browser-speechSynthesis"),
                "display_name": (TTS_DISPLAY_NAME
                                 if nano_dir is not None
                                 else "Browser speechSynthesis"),
                "model": (model_or_why.name
                          if nano_dir is not None else None),
                "speakers": SPEAKERS,
                "label": (
                    "SWARAI Nano TTS runs locally on this "
                    "machine, keyless; the model is read in "
                    "place, not bundled. Synthetic anonymous "
                    "voices."
                    + ("" if probe else
                       " (file discovery only; Python stack "
                       "not probed)")
                    if nano_dir is not None and tts_ready
                    else "SWARAI Nano install found but no "
                         "Python with onnxruntime+numpy; "
                         "set NEUGI_VOICE_PYTHON. Browser "
                         "speechSynthesis is the fallback."
                    if nano_dir is not None
                    else f"{model_or_why}; browser "
                         "speechSynthesis (keyless, browser/"
                         "OS voices) is the fallback."),
            },
            "stt": {
                "available": bool(stt_ready),
                # Provider ids are stable internal ids;
                # display_name carries the product name.
                "provider": (
                    "whisper-cpp-tiny-q5-local-keyless"
                    if ggml_cli
                    else "faster-whisper-local-keyless"
                    if stt_name is not None
                    else "browser-SpeechRecognition"),
                "display_name": (
                    ASR_DISPLAY_NAME
                    if ggml_cli or stt_name == "tiny"
                    else f"Whisper {stt_name} "
                         "(faster-whisper)"
                    if stt_name is not None
                    else "Browser SpeechRecognition"),
                "attribution": ASR_ATTRIBUTION,
                "model": "tiny-q5_1" if ggml_cli else stt_name,
                "install_command":
                    SWARAI_ASR_NANO_INSTALL_COMMAND,
                "label": (
                    "SWARAI ASR Nano (based on Whisper "
                    "tiny, MIT; ggml via whisper.cpp) "
                    "voice pack runs locally, keyless, "
                    "audio never leaves this machine "
                    "(WAV input)."
                    if ggml_cli
                    else (
                        "SWARAI ASR Nano (based on Whisper "
                        "tiny, MIT) runs locally from the "
                        "faster-whisper cache, keyless, "
                        "audio never leaves this machine."
                        if stt_name == "tiny" else
                        f"Whisper '{stt_name}' (MIT) runs "
                        "locally from the faster-whisper "
                        "cache, keyless, audio never "
                        "leaves this machine; larger than "
                        "SWARAI ASR Nano, chosen via "
                        "NEUGI_STT_MODEL.")
                    + ("" if probe else
                       " (file discovery only; Python stack "
                       "not probed)")
                    if stt_name is not None and stt_ready
                    else "faster-whisper model cached but no "
                         "Python with faster-whisper; set "
                         "NEUGI_VOICE_PYTHON. Browser "
                         "SpeechRecognition is the fallback."
                    if stt_name is not None
                    else f"{stt_why}; install SWARAI ASR "
                         "Nano explicitly (never "
                         "auto-downloaded): "
                         + SWARAI_ASR_NANO_INSTALL_COMMAND
                         + " plus a whisper.cpp whisper-cli "
                         "binary in ~/.neugi/voice-pack "
                         "(or NEUGI_WHISPER_CLI). Browser "
                         "SpeechRecognition (keyless) is the "
                         "fallback and may send audio to the "
                         "browser vendor in some browsers."),
            },
            "kilo": "Kilo keyless is a text/image sense "
                    "fallback, not a voice provider; voice "
                    "does not use it.",
            "worker_running": bool(
                self._proc and self._proc.poll() is None),
            "label": VOICE_LABEL,
            "disclaimer": VOICE_DISCLAIMER,
            "voice_pack": VOICE_PACK_LABEL,
            "voice_pack_status": voice_pack_status(
                verify=probe),
            "duplex": {**self.duplex.snapshot(),
                       "vad": "own energy VAD, streaming "
                              "via /api/voice/vad "
                              "(adaptive noise floor, "
                              "hangover, endpointing, "
                              "barge-in echo guard); "
                              "tap-to-talk starts the "
                              "mic, VAD ends the turn",
                       "idle_unload_s": self._idle.idle_s,
                       "auto_dispatch": False},
        }

    # -- worker ----------------------------------------------
    def _ensure_worker(self, python):
        if self._proc is not None and (
                self._proc.poll() is None) and (
                self._proc_python == python):
            return
        self.stop()
        worker = pathlib.Path(__file__).with_name(
            "voice_worker.py")
        self._proc = subprocess.Popen(
            [python, str(worker)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, bufsize=1,
                encoding="utf-8", errors="replace")
        self._proc_python = python
        self._replies = queue.Queue()
        replies, proc = self._replies, self._proc

        def reader():
            try:
                for line in proc.stdout:
                    replies.put(line)
            except (OSError, ValueError):
                pass
            replies.put(None)

        threading.Thread(target=reader, daemon=True).start()

    def _call(self, python, request, timeout=120):
        self._idle.touch()
        with self._inflight_lock:
            self._inflight += 1
        try:
            with self._lock:
                self._ensure_worker(python)
                self._next_id += 1
                request = dict(request, id=self._next_id)
                try:
                    self._proc.stdin.write(
                        json.dumps(request) + "\n")
                    self._proc.stdin.flush()
                except (OSError, ValueError, AttributeError):
                    self.stop()
                    raise VoiceError(
                        "voice worker died; try again", 502
                    ) from None
                # Read until OUR reply: a library printing to
                # the worker's stdout, or a stale reply, must
                # not desync every later call by one line.
                deadline = time.monotonic() + timeout
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        self.stop()
                        raise VoiceError(
                            f"voice worker timed out after "
                            f"{timeout}s and was stopped", 504)
                    try:
                        line = self._replies.get(
                            timeout=remaining)
                    except queue.Empty:
                        self.stop()
                        raise VoiceError(
                            f"voice worker timed out after "
                            f"{timeout}s and was stopped", 504
                        ) from None
                    if line is None:
                        self.stop()
                        raise VoiceError(
                            "voice worker exited; try again",
                            502)
                    try:
                        reply = json.loads(line)
                    except ValueError:
                        continue  # stray stdout noise
                    if not isinstance(reply, dict) or \
                            reply.get("id") != request["id"]:
                        continue  # stale reply, not ours
                    break
                if not reply.get("ok"):
                    raise VoiceError(
                        f"voice worker: {reply.get('error')}",
                        502)
                return reply["result"]
        finally:
            with self._inflight_lock:
                self._inflight -= 1
            self._idle.touch()  # idle counts from completion

    def stop(self):
        if self._proc is not None:
            if self._proc.poll() is None:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
            for stream in (self._proc.stdin,
                           self._proc.stdout):
                try:
                    if stream:
                        stream.close()
                except (OSError, ValueError):
                    pass
            self._proc = None
            self._proc_python = None

    # -- actions ---------------------------------------------
    def synthesize(self, text, speaker="voice-1"):
        if not isinstance(text, str) or not text.strip():
            raise VoiceError("text must be non-empty")
        text = text.strip()
        if len(text) > MAX_TTS_CHARS:
            raise VoiceError(
                f"text is too long (max {MAX_TTS_CHARS} "
                "chars for one spoken reply)")
        if not isinstance(speaker, str) or speaker not in {
                s["id"] for s in SPEAKERS}:
            raise VoiceError(
                "speaker must be one of "
                + ", ".join(s["id"] for s in SPEAKERS))
        nano_dir, model_or_why = _nano_install()
        if nano_dir is None:
            raise VoiceError(
                f"{model_or_why}; use browser "
                "speechSynthesis fallback", 503)
        python, _ = self._python_for(("onnxruntime", "numpy"))
        if python is None:
            raise VoiceError(
                "no Python with onnxruntime+numpy found; "
                "set NEUGI_VOICE_PYTHON to the SWARAI Nano "
                "venv python", 503)
        out_dir = self.home / "voice-tmp"
        out_dir.mkdir(parents=True, exist_ok=True)
        # Unique per call: pid+millisecond collided for
        # concurrent calls in the same millisecond, which
        # then read/deleted each other's audio.
        out_path = out_dir / f"tts-{uuid.uuid4().hex}.wav"
        started = time.monotonic()
        try:
            result = self._call(python, {
                "op": "tts", "text": text, "speaker": speaker,
                "nano_dir": str(nano_dir),
                "model_path": str(model_or_why),
                "out_path": str(out_path)})
            try:
                audio = out_path.read_bytes()
            except OSError:
                raise VoiceError(
                    "voice worker produced no audio file",
                    502) from None
        finally:
            out_path.unlink(missing_ok=True)
        return {
            "provider": "swarai-nano-local-keyless",
            "keyless": True,
            "model": model_or_why.name,
            "speaker": result["speaker"],
            "speaker_label": result["speaker_label"],
            "mime": "audio/wav",
            "audio_base64": base64.b64encode(audio).decode(),
            "bytes": len(audio),
            "duration_s": result["duration_s"],
            "sample_rate": result["sample_rate"],
            "synth_ms": result["synth_ms"],
            "model_load_ms": result["load_ms"],
            "latency_ms": round(
                (time.monotonic() - started) * 1000),
            "label": "Spoken by SWARAI Nano TTS locally, "
                     "keyless; synthetic anonymous voice.",
        }

    def transcribe(self, audio_base64, mime=None,
                   language=None):  # None = auto-detect
        if not isinstance(audio_base64, str) or not (
                audio_base64.strip()):
            raise VoiceError("audio_base64 must be non-empty")
        try:
            audio = base64.b64decode(
                audio_base64, validate=True)
        except ValueError:
            raise VoiceError(
                "audio_base64 is not valid base64") from None
        if not audio or len(audio) > MAX_STT_BYTES:
            raise VoiceError(
                f"audio must be 1..{MAX_STT_BYTES} bytes")
        if language not in ("id", "en", None):
            raise VoiceError("language must be id, en or null")
        if mime is not None and not isinstance(mime, str):
            raise VoiceError("mime must be a string or null")
        gate = wav_energy_gate(audio)
        if gate and gate["is_silence"]:
            # Own energy VAD: silence never reaches ASR
            # (it hallucinates 'you' on pure silence).
            return {"provider": "energy-vad-local-keyless",
                    "keyless": True, "model": None,
                    "text": "", "language": None,
                    "language_probability": 0.0,
                    "audio_duration_s": gate["duration_s"],
                    "transcribe_ms": 0, "model_load_ms": None,
                    "latency_ms": 0, "vad": gate,
                    "segments": [],
                    "gate": DuplexSession.gate_transcript(""),
                    "label": "Silence gated by local energy "
                             "VAD; SWARAI ASR Nano was not run."}
        ggml_cli, ggml_model = _ggml_stt()
        stt_name, stt_why = _stt_model()
        # ggml wants WAV: decide by content, not the claimed
        # mime (a WAV labelled webm still works; webm bytes
        # labelled wav must not reach whisper-cli). Decide
        # BEFORE the availability check, or a ggml-only
        # machine with non-WAV audio fell through to a
        # faster-whisper load that could never succeed.
        is_wav = audio[:4] == b"RIFF" and \
            audio[8:12] == b"WAVE"
        ggml_needs_wav = bool(ggml_cli) and not is_wav
        if ggml_needs_wav:
            ggml_cli = ggml_model = None
        if ggml_cli:
            stt_name = "tiny-q5_1"
        if stt_name is None:
            if ggml_needs_wav:
                raise VoiceError(
                    "SWARAI ASR Nano voice pack is ready "
                    "but whisper-cli needs WAV audio and "
                    "this recording is not WAV; record as "
                    "WAV/PCM or use browser "
                    "SpeechRecognition fallback", 503)
            raise VoiceError(
                f"{stt_why}; use browser SpeechRecognition "
                "fallback", 503)
        if ggml_cli:
            # ggml needs no deps; keep the running worker's
            # python so switching STT never drops a loaded
            # TTS model by restarting the worker.
            python = self._proc_python or sys.executable
        else:
            python, _ = self._python_for(("faster_whisper",))
            if python is None:
                raise VoiceError(
                    "faster-whisper model cached but no "
                    "Python with faster-whisper; set "
                    "NEUGI_VOICE_PYTHON or use browser "
                    "SpeechRecognition fallback", 503)
        suffix = ".wav" if is_wav else \
            ".webm" if mime and "webm" in mime else \
            ".ogg" if mime and "ogg" in mime else ".audio"
        out_dir = self.home / "voice-tmp"
        out_dir.mkdir(parents=True, exist_ok=True)
        audio_path = out_dir / (
            f"stt-{uuid.uuid4().hex}{suffix}")
        audio_path.write_bytes(audio)
        started = time.monotonic()
        try:
            result = self._call(python, {
                "op": "stt", "audio_path": str(audio_path),
                "model": stt_name, "language": language,
                "ggml_cli": ggml_cli,
                "ggml_model": ggml_model})
        finally:
            audio_path.unlink(missing_ok=True)
        post = hallucination_gate(
            result["text"], vad=gate,
            segments=result.get("segments"))
        result["text"] = post["text"]
        return {
            "provider": ("whisper-cpp-tiny-q5-local-keyless"
                     if ggml_cli else
                     "faster-whisper-local-keyless"),
            "keyless": True,
            "model": stt_name,
            "text": result["text"],
            "language": result["language"],
            "language_probability":
                result["language_probability"],
            "audio_duration_s": result["duration_s"],
            "transcribe_ms": result["transcribe_ms"],
            "model_load_ms": result["load_ms"],
            "latency_ms": round(
                (time.monotonic() - started) * 1000),
            "vad": gate,
            "segments": result.get("segments", []),
            "hallucination_gate": post,
            "gate": DuplexSession.gate_transcript(
                result["text"]),
            "display_name": (ASR_DISPLAY_NAME
                             if ggml_cli
                             or stt_name == "tiny"
                             else f"Whisper {stt_name}"),
            "attribution": ASR_ATTRIBUTION,
            "label": "Transcribed locally by "
                     + (ASR_DISPLAY_NAME
                        if ggml_cli or stt_name == "tiny"
                        else f"Whisper {stt_name}")
                     + ", keyless; audio never left this "
                     "machine and the temp file was "
                     "deleted. " + VOICE_DISCLAIMER,
        }


    # -- duplex: chunked TTS, barge-in, cancel --------------
    def synthesize_chunks(self, text, speaker="voice-1"):
        """Normalise + sentence-chunk, synth chunk by chunk.
        First chunk is short (fast first audio); a barge-in /
        cancel between chunks drops the rest (generation
        check), so stale audio is never returned."""
        if not isinstance(text, str) or not text.strip():
            raise VoiceError("text must be non-empty")
        if not isinstance(speaker, str) or speaker not in {
                s["id"] for s in SPEAKERS}:
            raise VoiceError(
                "speaker must be one of "
                + ", ".join(s["id"] for s in SPEAKERS))
        chunks = chunk_for_tts(text)
        if not chunks:
            raise VoiceError("text must be non-empty")
        if sum(len(c) for c in chunks) > MAX_TTS_CHARS:
            raise VoiceError(
                f"text is too long (max {MAX_TTS_CHARS} chars)")
        generation = self.duplex.begin_speaking(
            " ".join(chunks))
        turn_id = self.duplex.turn_id
        started = time.monotonic()
        out, first_audio_ms = [], None
        interrupted = False
        try:
            for i, chunk in enumerate(chunks):
                if not self.duplex.chunk_current(generation):
                    break
                piece = self.synthesize(
                    chunk, speaker=speaker)
                if not self.duplex.chunk_current(generation):
                    break  # barged in mid-chunk: drop it
                if first_audio_ms is None:
                    first_audio_ms = round(
                        (time.monotonic() - started) * 1000)
                out.append({"index": i, "text": chunk,
                            "audio_base64":
                                piece["audio_base64"],
                            "duration_s": piece["duration_s"],
                            "synth_ms": piece["synth_ms"],
                            "bytes": piece["bytes"]})
            # A barge-in after the last chunk appended still
            # cancelled playback; len(out) alone said False.
            interrupted = not self.duplex.chunk_current(
                generation)
        finally:
            # Success, cancel, or synth failure: never leave
            # the session stuck in "speaking". finish() is
            # generation-checked, so a barge-in's listening
            # state survives.
            self.duplex.finish(generation)
        cancelled = interrupted or len(out) < len(chunks)
        return {"provider": "swarai-nano-local-keyless",
                "keyless": True, "speaker": speaker,
                "chunks": out, "chunk_count": len(chunks),
                "cancelled": cancelled,
                "generation": generation,
                "turn_id": turn_id,
                "first_audio_ms": first_audio_ms,
                "latency_ms": round(
                    (time.monotonic() - started) * 1000),
                "label": "Spoken by SWARAI Nano TTS locally, "
                         "keyless, chunked for low first-"
                         "audio latency; synthetic "
                         "anonymous voice."}

    # -- streaming VAD (endpointing / barge-in) -------------
    def vad_feed(self, session_id, pcm16_base64,
                 sample_rate=16000, speaking_tts=False,
                 reset=False, turn_id=None):
        """Feed one PCM16 mono chunk to a per-session
        EnergyVAD and return its events. This is what
        ends a tap-to-talk turn hands-free (speech_end)
        and what detects barge-in while TTS speaks; the
        audio itself is judged locally and discarded,
        never stored. Sessions are bounded and expire.

        AEC-first: the browser cancels its own TTS echo
        (echoCancellation/noiseSuppression/autoGainControl)
        before capture, so this VAD judges cleaned audio;
        the stricter threshold while speaking_tts is the
        second guard. A chunk tagged with a turn_id older
        than the current turn is stale (it was in flight
        across a barge-in): it is dropped whole, never fed
        to the VAD, and the dropped frame count is
        returned. turn_id=None is the legacy untagged path
        and is always fed."""
        if not isinstance(session_id, str) or not (
                re.fullmatch(r"[A-Za-z0-9_-]{1,64}",
                             session_id)):
            raise VoiceError(
                "session_id must be 1..64 chars of "
                "[A-Za-z0-9_-]")
        if not isinstance(pcm16_base64, str):
            raise VoiceError("pcm16_base64 must be a string")
        try:
            pcm = base64.b64decode(pcm16_base64,
                                   validate=True)
        except ValueError:
            raise VoiceError(
                "pcm16_base64 is not valid base64") from None
        if len(pcm) > 256 * 1024:
            raise VoiceError(
                "VAD chunk too large (max 256 KiB, about "
                "8 s at 16 kHz); stream smaller chunks")
        if isinstance(sample_rate, bool) or not isinstance(
                sample_rate, int) or not (
                4000 <= sample_rate <= 96000):
            raise VoiceError(
                "sample_rate must be an int in 4000..96000")
        frame_samples = max(1, sample_rate * 20 // 1000)
        chunk_frames = -(-(len(pcm) // 2) // frame_samples)
        try:
            dropped = self.duplex.drop_stale_frames(
                turn_id, chunk_frames)
        except ValueError as exc:
            raise VoiceError(str(exc)) from None
        if dropped:
            # The audio is stale and dropped whole, but a
            # reset on that chunk is session lifecycle, not
            # audio: swallowing it left the previous
            # capture's VAD in "speech" state, so the new
            # capture never fired speech_start, its
            # speech_end was ignored as unheard, and the
            # recording died on the no-speech timer. Apply
            # the reset, report it, and quote the threshold
            # for this chunk's speaking_tts, not the last
            # fed chunk's.
            with self._vad_lock:
                entry = self._vad_sessions.get(session_id)
                vad = entry[0] if entry else None
                reset_applied = False
                if reset:
                    if vad is None and len(
                            self._vad_sessions) >= 8:
                        oldest = min(
                            self._vad_sessions,
                            key=lambda k:
                            self._vad_sessions[k][1])
                        del self._vad_sessions[oldest]
                    vad = EnergyVAD(
                        sample_rate=sample_rate)
                    self._vad_sessions[session_id] = (
                        vad, time.monotonic())
                    reset_applied = True
                return {
                    "session_id": session_id,
                    "events": [],
                    "state": vad.state if vad else "silence",
                    "threshold_db": round(
                        vad.threshold_db(
                            speaking_tts=bool(speaking_tts))
                        if vad else
                        -48.0 + (8.0 if speaking_tts
                                 else 0.0), 1),
                    "noise_db": round(
                        vad.noise_db if vad else -60.0, 1),
                    "endpoint": False,
                    "barge_in": False,
                    "stale": True,
                    "reset_applied": reset_applied,
                    "turn_id": self.duplex.turn_id,
                    "dropped_stale_frames": dropped,
                    "dropped_stale_frames_total":
                        self.duplex.dropped_stale_frames,
                }
        now = time.monotonic()
        with self._vad_lock:
            expired = [key for key, (_vad, touched)
                       in self._vad_sessions.items()
                       if now - touched > 120]
            for key in expired:
                del self._vad_sessions[key]
            entry = self._vad_sessions.get(session_id)
            reset_applied = bool(
                reset or entry is None
                or entry[0].sr != sample_rate)
            if reset_applied:
                if entry is None and len(
                        self._vad_sessions) >= 8:
                    oldest = min(
                        self._vad_sessions,
                        key=lambda k:
                        self._vad_sessions[k][1])
                    del self._vad_sessions[oldest]
                try:
                    vad = EnergyVAD(
                        sample_rate=sample_rate)
                except ValueError as exc:
                    raise VoiceError(str(exc)) from None
                entry = (vad, now)
            vad = entry[0]
            vad.speaking_tts = bool(speaking_tts)
            events = vad.feed(pcm)
            self._vad_sessions[session_id] = (vad, now)
            return {
                "session_id": session_id,
                "events": [{"event": name, "t_ms": t_ms}
                           for name, t_ms in events],
                "state": vad.state,
                "threshold_db": round(
                    vad.threshold_db(), 1),
                "noise_db": round(vad.noise_db, 1),
                "endpoint": any(
                    name == "speech_end"
                    for name, _t in events),
                "barge_in": any(
                    name == "barge_in"
                    for name, _t in events),
                "stale": False,
                "reset_applied": reset_applied,
                "turn_id": self.duplex.turn_id,
                "dropped_stale_frames": 0,
                "dropped_stale_frames_total":
                    self.duplex.dropped_stale_frames,
            }

    def barge_in(self, turn_id=None, heard_chars=None):
        """Barge-in: cancel the TTS generation, advance
        the turn (late VAD frames from the interrupted
        turn drop as stale), and record how much of the
        reply was actually heard. A stale-tagged barge-in
        does not cancel a newer turn."""
        try:
            return self.duplex.barge_in(
                turn_id=turn_id, heard_chars=heard_chars)
        except ValueError as exc:
            raise VoiceError(str(exc)) from None

    def cancel_voice(self):
        return self.duplex.cancel()


    def tts_plan(self, text):
        """Chunk texts only, so the client can synth chunk
        by chunk and prefetch the next while playing."""
        if not isinstance(text, str) or not text.strip():
            raise VoiceError("text must be non-empty")
        chunks = chunk_for_tts(text)
        if not chunks:
            raise VoiceError("text must be non-empty")
        if sum(len(c) for c in chunks) > MAX_TTS_CHARS:
            raise VoiceError(
                f"text is too long (max {MAX_TTS_CHARS} chars)")
        # Planning is not speaking: the old begin_speaking()
        # left duplex.state stuck at "speaking" for the
        # whole plan+per-chunk-synth UI flow.
        generation = self.duplex.plan(" ".join(chunks))
        return {"chunks": chunks,
                "generation": generation,
                "turn_id": self.duplex.turn_id}


def main(argv=None):
    """Explicit voice-pack actions only. Nothing here runs
    on import, discovery, or status: downloading the
    SWARAI ASR Nano model is always a user action."""
    parser = argparse.ArgumentParser(
        prog="python -m mothership_app.voice_keyless",
        description="SWARAI Duplex Nano System voice pack. "
                    + ASR_ATTRIBUTION)
    sub = parser.add_subparsers(dest="command",
                                required=True)
    download = sub.add_parser(
        "download-swarai-asr-nano",
        help="download SWARAI ASR Nano (based on Whisper "
             "tiny, MIT) into ~/.neugi/voice-pack with "
             "SHA256 verification")
    download.add_argument(
        "--dest", default=None,
        help="voice-pack directory (default "
             "~/.neugi/voice-pack)")
    download.add_argument(
        "--force", action="store_true",
        help="replace an existing unverified model file "
             "after the download verifies")
    sub.add_parser(
        "status",
        help="offline voice-pack status as JSON: model "
             "present + SHA256-verified against the pin, "
             "whisper-cli present + executable, exact "
             "next steps; downloads nothing. Exit 0 when "
             "the pack is ready, 3 when a piece is "
             "missing")
    args = parser.parse_args(argv)
    if args.command == "status":
        result = voice_pack_status(verify=True)
        print(json.dumps(result, indent=2))
        return 0 if result["ready"] else 3
    if args.command == "download-swarai-asr-nano":
        try:
            result = download_swarai_asr_nano(
                args.dest, force=args.force)
        except VoiceError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(result, indent=2))
        return 0
    parser.error(f"unknown command {args.command!r}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
