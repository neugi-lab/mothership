"""Tap-to-talk half-duplex voice lane: chunking, energy VAD, barge-in,
transcript gate. Pure stdlib, no model, no key, no network.

Canonical labels live here so GUI, TUI/CLI (settings cards)
and docs say the same thing. Models are never in the repo:
the SWARAI Duplex Nano System (SWARAI Nano TTS + SWARAI
ASR Nano) arrives as a separate voice pack / local install
and is lazy-loaded, then unloaded after idle. SWARAI ASR
Nano is based on Whisper tiny by OpenAI (MIT), ggml
conversion via whisper.cpp (MIT); NeuGI did not train the
ASR weights, and every surface that names SWARAI ASR Nano
carries that attribution. Kroko ONNX is non-commercial and
is never bundled.

Night lane 18 Dec 2026 (merge into revision only after
freeze): normalisation now expands dates / numbers / names
to spoken words BEFORE chunking, so chunk length is the
spoken length (raw "Rp1.500.000" is 11 chars, spoken is 32;
chunking raw text ballooned chunks 2-3x and broke long
paragraph tails). Expansion follows the ear-locked Nano
rules (internal inference config, not shipped): scale word before "rupiah",
comma after a money nominal dropped, decimal comma read
"koma ...". Words produced here pass through g2p.normalize
unchanged (idempotent), so the worker needs no change.
Respellings in _NAME_SPELL are proposals pending the founder's
ear gate, not locked.
"""
import math
import re
import struct
import threading
import time
import wave
import io

VOICE_SYSTEM_NAME = "SWARAI Duplex Nano System"
ASR_DISPLAY_NAME = "SWARAI ASR Nano"
TTS_DISPLAY_NAME = "SWARAI Nano TTS"
ASR_ATTRIBUTION = ("SWARAI ASR Nano is based on Whisper "
                   "tiny by OpenAI (MIT), ggml conversion "
                   "via whisper.cpp (MIT); NeuGI did not "
                   "train the ASR weights.")
VOICE_LABEL = ("Experimental: voice control (default OFF). "
               "SWARAI Duplex Nano System: local SWARAI "
               "Nano TTS + local SWARAI ASR Nano (based "
               "on Whisper tiny, MIT), keyless, "
               "tap-to-talk half-duplex today, audio "
               "stays on this machine; browser speech "
               "is the labelled fallback and may send "
               "audio to the browser vendor.")
VOICE_DISCLAIMER = ("Indonesian accuracy is limited "
                    "(SWARAI ASR Nano, based on Whisper "
                    "tiny as-is); the transcript "
                    "is shown for review and context-"
                    "checked by Savant before any command "
                    "runs. Nothing is auto-sent.")
VOICE_PACK_LABEL = ("Voice models are not in the repo and "
                    "never download silently: install the "
                    "voice pack (SWARAI Nano TTS + SWARAI "
                    "ASR Nano, based on Whisper tiny, "
                    "MIT) locally, models lazy-load on "
                    "first use and unload after idle. "
                    "SWARAI ASR Nano model, explicit "
                    "action only: python -m "
                    "mothership_app.voice_keyless "
                    "download-swarai-asr-nano")
IDLE_UNLOAD_S = 180

# --- Indonesian number words (mirror of Nano g2p rules) -----
_ONES = ["nol", "satu", "dua", "tiga", "empat", "lima",
         "enam", "tujuh", "delapan", "sembilan", "sepuluh",
         "sebelas"]
NUM_WORDS = frozenset(_ONES + [
    "belas", "puluh", "ratus", "seratus", "ribu", "seribu",
    "juta", "miliar", "triliun", "koma", "minus", "rupiah",
    "persen", "dolar", "euro"])


def num_words(n):
    if n < 0:
        return "minus " + num_words(-n)
    if n < 12:
        return _ONES[n]
    if n < 20:
        return _ONES[n - 10] + " belas"
    if n < 100:
        return (_ONES[n // 10] + " puluh " +
                (_ONES[n % 10] if n % 10 else "")).strip()
    if n < 200:
        return ("seratus " +
                (num_words(n - 100) if n % 100 else "")).strip()
    if n < 1000:
        return (_ONES[n // 100] + " ratus " +
                (num_words(n % 100) if n % 100 else "")).strip()
    if n < 2000:
        return ("seribu " +
                (num_words(n - 1000) if n % 1000 else "")).strip()
    for scale, name in ((10**12, "triliun"), (10**9, "miliar"),
                        (10**6, "juta"), (10**3, "ribu")):
        if n >= scale:
            return (num_words(n // scale) + " " + name + " " +
                    (num_words(n % scale)
                     if n % scale else "")).strip()
    return str(n)


def _expand_number(tok):
    """'1.500.000' -> words; '3,5' -> tiga koma lima;
    '500.000,00' -> sen dropped; >=7 digits read per digit
    (phone / ID), except a bare 4-digit year stays whole."""
    tok = tok.strip()
    m = re.fullmatch(r"(\d{1,3}(?:\.\d{3})+),(\d+)", tok)
    if m:
        base = num_words(int(m.group(1).replace(".", "")))
        if set(m.group(2)) == {"0"}:
            return base
        return base + " koma " + " ".join(
            _ONES[int(d)] for d in m.group(2))
    if re.fullmatch(r"\d{1,3}(\.\d{3})+", tok):
        return num_words(int(tok.replace(".", "")))
    if re.fullmatch(r"\d+,\d+", tok):
        a, b = tok.split(",")
        return num_words(int(a)) + " koma " + " ".join(
            _ONES[int(d)] for d in b)
    if tok.isdigit():
        # Long digit runs (phone / ID) and leading-zero runs
        # (codes, PINs) read per digit: "007" is not "tujuh".
        if len(tok) >= 7 or (len(tok) > 1
                             and tok.startswith("0")):
            return " ".join(_ONES[int(d)] for d in tok)
        return num_words(int(tok))
    return tok


_MONTHS = {
    "jan": "januari", "januari": "januari", "january": "januari",
    "feb": "februari", "februari": "februari",
    "february": "februari", "mar": "maret", "maret": "maret",
    "march": "maret", "apr": "april", "april": "april",
    "mei": "mei", "may": "mei", "jun": "juni", "juni": "juni",
    "june": "juni", "jul": "juli", "juli": "juli",
    "july": "juli", "agu": "agustus", "agt": "agustus",
    "agustus": "agustus", "aug": "agustus",
    "august": "agustus", "sep": "september",
    "september": "september", "okt": "oktober",
    "oktober": "oktober", "oct": "oktober",
    "october": "oktober", "nov": "november",
    "november": "november", "des": "desember",
    "desember": "desember", "dec": "desember",
    "december": "desember"}
_MONTH_NUM = ["januari", "februari", "maret", "april", "mei",
              "juni", "juli", "agustus", "september",
              "oktober", "november", "desember"]
_MONTH_WORDS = frozenset(_MONTH_NUM)

# Names g2p would mangle. neugi/swarai/smar/webiz/rangga/
# hermawan are already in the Nano g2p lexicon: leave them.
# Values here are ear-gate proposals, not locked spellings.
_NAME_SPELL = {
    "mothership": "mother ship", "subq": "sub kyu",
    "savant": "savant", "snap": "snap", "kilo": "kilo",
    "wib": "waktu indonesia barat",
    "wita": "waktu indonesia tengah",
    "wit": "waktu indonesia timur",
    "utc": "u ti si", "gmt": "ji em ti",
}
_ABBR = [(r"\bdll\.", "dan lain-lain"),
         (r"\bdsb\.", "dan sebagainya"),
         (r"\bmis\.", "misalnya"), (r"&", " dan "),
         (r"\bAI\b", "ey ay")]
_MD = re.compile(r"```.*?```|`([^`]*)`|\*\*?([^*]+)\*\*?|"
                 r"\[([^\]]+)\]\([^)]+\)", re.S)
_URL = re.compile(r"https?://\S+|www\.\S+")
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))


def _date_words(day, month_word, year):
    return "%s %s %s" % (num_words(int(day)), month_word,
                         num_words(int(year)))


def _expand_dates(text):
    # ISO 2026-12-19
    text = re.sub(
        r"\b(19|20)(\d{2})-(0?[1-9]|1[0-2])-"
        r"(0?[1-9]|[12]\d|3[01])\b",
        lambda m: _date_words(m.group(4),
                              _MONTH_NUM[int(m.group(3)) - 1],
                              m.group(1) + m.group(2)), text)
    # 19/12/2026 or 19-12-2026 (day first, Indonesian order)
    text = re.sub(
        r"\b(0?[1-9]|[12]\d|3[01])[/-](0?[1-9]|1[0-2])[/-]"
        r"((?:19|20)\d{2})\b",
        lambda m: _date_words(m.group(1),
                              _MONTH_NUM[int(m.group(2)) - 1],
                              m.group(3)), text)
    # 19 Des 2026 / 19 Desember 2026
    text = re.sub(
        r"\b(0?[1-9]|[12]\d|3[01])\s+(%s)\.?\s+"
        r"((?:19|20)\d{2})\b" % _MONTH_RE,
        lambda m: _date_words(m.group(1),
                              _MONTHS[m.group(2).lower()],
                              m.group(3)), text, flags=re.I)
    # December 19, 2026
    text = re.sub(
        r"\b(%s)\.?\s+(0?[1-9]|[12]\d|3[01]),?\s+"
        r"((?:19|20)\d{2})\b" % _MONTH_RE,
        lambda m: _date_words(m.group(2),
                              _MONTHS[m.group(1).lower()],
                              m.group(3)), text, flags=re.I)
    # bare month+year: Des 2026 -> desember dua ribu ...
    text = re.sub(
        r"\b(%s)\.?\s+((?:19|20)\d{2})\b" % _MONTH_RE,
        lambda m: "%s %s" % (_MONTHS[m.group(1).lower()],
                             num_words(int(m.group(2)))),
        text, flags=re.I)
    return text


def normalize_for_tts(text):
    """Speakable plain text, numbers/dates/names expanded to
    words, paragraph breaks preserved as blank lines.
    Idempotent through Nano g2p.normalize."""
    text = _MD.sub(lambda m: next(
        (g for g in m.groups() if g), " "), text or "")
    text = _URL.sub("tautan", text)
    # domain: neugi.com -> neugi dot kom (g2p lexicon word)
    text = re.sub(r"\b([\w-]+)\.(com|id|co\.id|net|org|io|"
                  r"ai|dev|app)\b",
                  lambda m: "%s dot %s" % (
                      m.group(1),
                      m.group(2).replace(".", " dot ")),
                  text, flags=re.I)
    text = _expand_dates(text)
    # email / phone plus: symbols g2p cannot speak
    text = re.sub(r"(?<=\w)@(?=\w)", " at ", text)
    text = re.sub(r"\+(?=\d)", "plus ", text)
    # version v0.9.3 -> versi nol titik sembilan titik tiga
    # (a preceding "versi" is consumed, never doubled)
    text = re.sub(
        r"\b(?:versi\s+)?v(\d+(?:\.\d+){1,3})\b",
        lambda m: "versi " + " titik ".join(
            num_words(int(p)) for p in m.group(1).split(".")),
        text, flags=re.I)
    # clock 14:59 / 07.05 -> empat belas lima puluh sembilan
    # / tujuh nol lima (minute <10 keeps its nol)
    def _clock(m):
        h, minute = int(m.group(1)), int(m.group(2))
        if minute == 0:
            return num_words(h) + " tepat"
        if minute < 10:
            return num_words(h) + " nol " + _ONES[minute]
        return num_words(h) + " " + num_words(minute)
    text = re.sub(r"\b([01]?\d|2[0-3])[:.]([0-5]\d)\b",
                  _clock, text)
    # money, ear-locked: scale before rupiah, comma after the
    # nominal dropped (never moved after "rupiah")
    text = re.sub(
        r"(?i)\brp\.?\s*(\d{1,3}(?:\.\d{3})+(?:,\d+)?|"
        r"\d+(?:,\d+)?)(\s+(?:ribu|juta|miliar|triliun)\b)?"
        r"(?:\s+rupiah\b)?(?:\s*,(?!\d))?",
        lambda m: _expand_number(m.group(1)) +
        (m.group(2) or "") + " rupiah", text)

    def _dollars(m):
        tok = m.group(1).rstrip(".,")
        # US grouping $1,500 / $1,500.25 is thousands, not
        # an Indonesian decimal comma.
        us = re.fullmatch(r"(\d{1,3}(?:,\d{3})+)(?:\.(\d+))?",
                          tok)
        if us:
            words = num_words(int(us.group(1).replace(
                ",", "")))
            if us.group(2) and set(us.group(2)) != {"0"}:
                words += " koma " + " ".join(
                    _ONES[int(d)] for d in us.group(2))
            return words + " dolar"
        return _expand_number(tok) + " dolar"
    text = re.sub(r"\$\s*(\d[\d.,]*)(?:\s+dolar\b)?",
                  _dollars, text)
    # ordinal + range + fraction before plain numbers
    text = re.sub(
        r"\bke-(\d+)\b",
        lambda m: ("ke" + num_words(int(m.group(1)))
                   if int(m.group(1)) < 20
                   else "ke " + num_words(int(m.group(1)))),
        text, flags=re.I)
    text = re.sub(r"\b(\d+)\s*[-–]\s*(\d+)\b",
                  lambda m: "%s sampai %s" % (
                      num_words(int(m.group(1))),
                      num_words(int(m.group(2)))), text)
    text = re.sub(r"\b(\d+)\s*/\s*(\d+)\b",
                  lambda m: "%s per %s" % (
                      num_words(int(m.group(1))),
                      num_words(int(m.group(2)))), text)
    text = re.sub(r"(\d[\d.,]*)\s*%",
                  lambda m: _expand_number(
                      m.group(1).rstrip(".,")) + " persen", text)
    # dotted groups without a v (IP, bare version): read
    # group by group, never as thousand groups
    def _dotted(m):
        tok = m.group(0)
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", tok):
            return tok  # thousand groups, expanded below
        return " titik ".join(
            _expand_number(p) for p in tok.split("."))
    text = re.sub(r"\b\d+(?:\.\d+){2,}\b", _dotted, text)
    # English decimal dot 3.5 / 0.95 (1-2 digits after the
    # dot; 1.500 stays an Indonesian thousand group, and
    # 14.59 was already read as a clock above)
    text = re.sub(
        r"\b(\d+)\.(\d{1,2})\b",
        lambda m: num_words(int(m.group(1))) + " koma " +
        " ".join(_ONES[int(d)] for d in m.group(2)), text)
    # minus sign: ranges/dates/ordinals are already expanded,
    # so a dash glued to a number here is a negative
    text = re.sub(r"(?<![\w])[-–](?=\d)", "minus ", text)
    text = re.sub(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+,\d+|\d+",
                  lambda m: _expand_number(m.group(0)), text)
    for pat, rep in _ABBR:
        text = re.sub(pat, rep, text)
    # names + camelCase split (MotherShip -> mother ship)
    def _name(m):
        w = m.group(0)
        low = w.lower()
        if low in _NAME_SPELL:
            return _NAME_SPELL[low]
        return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", w)
    text = re.sub(r"\b[A-Za-z][A-Za-z0-9]*\b", _name, text)
    text = "".join(c for c in text
                   if (c.isprintable() or c == "\n") and ord(c) < 0x2500)
    text = re.sub(r"[*_#>|~^=]{1,}", " ", text)
    paras = [re.sub(r"[ \t]+", " ", p).strip()
             for p in re.split(r"\n\s*\n", text)]
    return "\n\n".join(p for p in paras if p)


def _safe_cut(sent, lo, hi, earliest=False):
    """Best clause/space cut in sent[lo:hi] that does not
    split a number/date phrase, or -1."""
    best, best_cut = -1, -1
    for m in re.finditer(r"[,;] | ", sent[:hi + 1]):
        cut = m.start()
        if cut < lo:
            continue
        before = sent[:cut].rstrip(",; ").rsplit(" ", 1)[-1]
        after = sent[cut:].strip(",; ").split(" ", 1)[0]
        if before.lower() in NUM_WORDS and (
                after.lower() in NUM_WORDS
                or after.lower() in _MONTH_WORDS):
            continue
        if after.lower() in _MONTH_WORDS:
            continue
        if before.lower() in ("pukul", "jam", "tanggal",
                              "versi", "ke"):
            continue
        if earliest:
            return cut
        score = cut + (20 if sent[cut] in ",;" else 0)
        if score > best:
            best, best_cut = score, cut
    return best_cut


def _split_long(sent, limit):
    """Split one sentence at clause boundaries; never cut
    inside a number/date phrase. A long atomic phrase may
    exceed the limit rather than be cut mid-phrase."""
    pieces = []
    while len(sent) > limit:
        cut = _safe_cut(sent, limit // 3, limit)
        if cut <= 0:  # atomic phrase: overflow to next safe cut
            cut = _safe_cut(sent, limit // 3, limit + 80, earliest=True)
        if cut <= 0:
            cut = sent.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        # tiny remainder: move the cut back instead of
        # merging past the limit afterwards
        while len(sent) - cut < 18 and cut > limit // 3:
            earlier = _safe_cut(sent, limit // 3, cut - 1)
            if earlier <= 0 or earlier >= cut:
                break
            cut = earlier
        head = sent[:cut].strip()
        if sent[cut:cut + 1] in ",;":
            head += ","  # clause comma = pause command
        pieces.append(head)
        sent = sent[cut:].strip(" ,;")
    if sent:
        pieces.append(sent)
    if len(pieces) > 1 and len(pieces[-1]) < 18 and (
            len(pieces[-2]) + 1 + len(pieces[-1]) <= limit
            or len(pieces[-1]) < 10):
        tail = pieces.pop()
        pieces[-1] += " " + tail
    return pieces


def chunk_for_tts(text, first_max=60, max_chars=90):
    """Paragraph-aware sentence chunks of SPOKEN text.
    First chunk short (fast first audio), later <=90 chars,
    never merged across a paragraph, never split inside a
    number/date phrase, no tiny tail chunk."""
    text = normalize_for_tts(text)
    if not text:
        return []
    chunks, limit = [], first_max
    for para in text.split("\n\n"):
        sentences = re.split(r"(?<=[.!?])\s+", para)
        para_chunks = []
        for sent in sentences:
            sent = sent.strip()
            if not sent:
                continue
            for piece in _split_long(sent, limit):
                if (para_chunks and len(para_chunks[-1]) + 1
                        + len(piece) <= limit
                        and len(chunks) + len(para_chunks) > 1):
                    para_chunks[-1] += " " + piece
                else:
                    para_chunks.append(piece)
                limit = max_chars
        if para_chunks and para_chunks[-1][-1] not in ".!?":
            para_chunks[-1] += "."
        chunks.extend(para_chunks)
        limit = max_chars
    return [c for c in chunks if c]


# --- Energy VAD ---------------------------------------------
def _rms_dbfs(samples):
    if not samples:
        return -999.0
    ms = sum(s * s for s in samples) / len(samples)
    if ms <= 0:
        return -999.0
    return 20 * math.log10(math.sqrt(ms) / 32768.0)


class EnergyVAD:
    """Own energy VAD: adaptive noise floor, hangover,
    endpointing, stricter barge-in while TTS speaks
    (echo guard). Feed PCM16 mono frames."""

    def __init__(self, sample_rate=16000, frame_ms=20,
                 hangover_ms=300, endpoint_ms=700,
                 min_speech_ms=120, barge_in_ms=180):
        if not isinstance(sample_rate, int) \
                or isinstance(sample_rate, bool) \
                or not 4000 <= sample_rate <= 96000:
            raise ValueError(
                "sample_rate must be an int in 4000..96000")
        if not isinstance(frame_ms, int) \
                or isinstance(frame_ms, bool) \
                or not 5 <= frame_ms <= 100:
            raise ValueError(
                "frame_ms must be an int in 5..100")
        for name, value in (
                ("hangover_ms", hangover_ms),
                ("endpoint_ms", endpoint_ms),
                ("min_speech_ms", min_speech_ms),
                ("barge_in_ms", barge_in_ms)):
            if not isinstance(value, int) \
                    or isinstance(value, bool) \
                    or not 0 <= value <= 10000:
                raise ValueError(
                    f"{name} must be an int in 0..10000")
        self.sr, self.frame_ms = sample_rate, frame_ms
        self.frame = sample_rate * frame_ms // 1000
        if self.frame < 1:
            raise ValueError("frame shorter than one sample")
        self.hangover = hangover_ms // frame_ms
        self.endpoint = endpoint_ms // frame_ms
        self.min_speech = max(1, min_speech_ms // frame_ms)
        self.barge_frames = max(1, barge_in_ms // frame_ms)
        self.noise_db = -60.0
        self.state = "silence"   # silence|speech
        self.speaking_tts = False
        self._above = self._below = 0
        self._t_ms = 0
        self._speech_start = None
        self._barge_sent = False
        self._tts_prev = False
        self._buf = b""  # partial frame carried across feeds

    def reset(self):
        """Back to silence; noise floor and clock restart.
        The TTS-speaking flag is part of the old turn: a
        reset VAD that kept it judged the next capture at
        the stricter barge-in threshold and reported
        barge_in instead of speech_start."""
        self.noise_db = -60.0
        self.state = "silence"
        self.speaking_tts = False
        self._tts_prev = False
        self._above = self._below = 0
        self._t_ms = 0
        self._speech_start = None
        self._barge_sent = False
        self._buf = b""

    def threshold_db(self, speaking_tts=None):
        # Capped like wav_energy_gate: in a loud room the
        # adaptive floor must not raise the bar above real
        # (quiet) speech and endpoint it as silence.
        # speaking_tts overrides the stored flag so a caller
        # reporting on a chunk it did not feed (stale drop)
        # still quotes the threshold for that chunk.
        if speaking_tts is None:
            speaking_tts = self.speaking_tts
        base = max(-50.0, min(self.noise_db + 12.0, -32.0))
        return base + (8.0 if speaking_tts else 0.0)

    def feed(self, pcm16):
        """Return list of (event, t_ms): speech_start,
        speech_end, barge_in. t_ms is the acoustic edge,
        not the detection time: speech_start/barge_in point
        at the first above-threshold frame, speech_end at
        the end of the last one (detection lags both by
        min_speech / endpoint frames)."""
        events = []
        if self.speaking_tts and not self._tts_prev:
            self._barge_sent = False  # new TTS turn
        self._tts_prev = bool(self.speaking_tts)
        # Buffer partial frames: a caller feeding 10 ms
        # frames must not have every frame silently dropped.
        data = self._buf + bytes(pcm16 or b"")
        usable = len(data) - (len(data) % (self.frame * 2))
        self._buf = data[usable:]
        n = usable // 2
        samples = struct.unpack("<%dh" % n, data[:usable])
        for i in range(0, n - self.frame + 1, self.frame):
            db = _rms_dbfs(samples[i:i + self.frame])
            self._t_ms += self.frame_ms
            if db > self.threshold_db():
                self._above += 1
                self._below = 0
                need = (self.barge_frames if self.speaking_tts
                        else self.min_speech)
                onset = self._t_ms - need * self.frame_ms
                if self.state == "silence" and \
                        self._above >= need:
                    self.state = "speech"
                    self._speech_start = onset
                    if self.speaking_tts:
                        self._barge_sent = True
                    events.append((
                        "barge_in" if self.speaking_tts
                        else "speech_start", onset))
                elif self.speaking_tts and \
                        self.state == "speech" and \
                        not self._barge_sent and \
                        self._above >= self.barge_frames:
                    # TTS started (or resumed) while the user
                    # was already speaking: the silence ->
                    # speech edge never fires, so barge-in
                    # must fire from inside speech, once.
                    self._barge_sent = True
                    events.append(("barge_in", onset))
            else:
                # Adapt the floor only in silence: adapting
                # on dips inside speech walks the floor up
                # toward speech level and endpoints early.
                if db > -999 and self.state == "silence":
                    self.noise_db = (0.95 * self.noise_db
                                     + 0.05 * db)
                self._below += 1
                self._above = 0
                if self.state == "speech" and \
                        self._below >= max(
                            self.hangover, self.endpoint):
                    self.state = "silence"
                    events.append((
                        "speech_end",
                        self._t_ms
                        - self._below * self.frame_ms))
        return events


def wav_energy_gate(data):
    """Silence/noise gate for WAV PCM: non-speech must never
    reach Whisper (it hallucinates 'you' on silence, phrases
    on hum/fan). Adaptive: threshold follows the recording's
    own floor, so quiet speech passes and a short utterance
    in a long recording passes, while a lone click and
    constant-level noise are gated. Returns stats or None
    if not parseable WAV."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            frames, ch, width, sr = (w.getnframes(),
                                     w.getnchannels(),
                                     w.getsampwidth(),
                                     w.getframerate())
            raw = w.readframes(frames)
    except (wave.Error, EOFError, OSError):
        return None
    if width not in (1, 2, 3, 4) or not raw or sr <= 0 \
            or ch <= 0:
        return None
    # Decode every PCM width to int16 scale; an unparseable
    # width used to return None and bypass the gate entirely.
    if width == 1:  # unsigned 8-bit
        flat = [(b - 128) * 256 for b in raw]
    elif width == 2:
        n = len(raw) // 2
        flat = list(struct.unpack("<%dh" % n, raw[:n * 2]))
    elif width == 3:
        flat = [int.from_bytes(raw[i:i + 3], "little",
                                signed=True) >> 8
                for i in range(0, len(raw) - 2, 3)]
    else:
        n = len(raw) // 4
        flat = [s >> 16 for s in struct.unpack(
            "<%di" % n, raw[:n * 4])]
    if ch > 1:
        # Loudest channel per sample frame: taking channel 0
        # only gated speech on the other channel as silence,
        # and averaging penalises single-channel speech 6 dB.
        # This is an energy gate, not a mixdown for listening.
        usable = len(flat) - (len(flat) % ch)
        samples = [max(flat[i:i + ch], key=abs)
                   for i in range(0, usable, ch)]
    else:
        samples = flat
    if not samples:
        return None
    frame = max(1, sr // 50)  # 20 ms
    dbs = [_rms_dbfs(samples[i:i + frame])
           for i in range(0, len(samples) - frame + 1, frame)]
    if not dbs:
        # Parseable but shorter than one frame: a transient,
        # gated as silence instead of bypassing to Whisper.
        dbs = [_rms_dbfs(samples)]
    ordered = sorted(dbs)
    pct = lambda q: ordered[min(len(ordered) - 1,
                                 int(q * len(ordered)))]
    floor, p50, p90 = pct(0.2), pct(0.5), pct(0.9)
    rms = _rms_dbfs(samples)
    peak = max(abs(s) for s in samples)
    peak_db = 20 * math.log10(peak / 32768.0) if peak else -999.0
    # cap: a file with no quiet reference must not
    # raise the threshold above real speech
    thr = max(-52.0, min(floor + 10.0, -32.0))
    above = [d > thr for d in dbs]
    speech_pct = 100.0 * sum(above) / len(dbs)
    longest = run = 0
    for a in above:
        run = run + 1 if a else 0
        longest = max(longest, run)
    longest_ms = longest * 20
    dynamic = p90 - floor
    crossings = sum(1 for a, b in zip(samples, samples[1:])
                    if (a < 0) != (b < 0))
    zcr = crossings / max(1, len(samples) - 1)
    if rms < -55.0 or peak_db < -50.0:
        verdict, reason = "silence", "below_energy_floor"
    elif longest_ms < 120:
        verdict, reason = "silence", "transient_only"
    elif dynamic < 4.0 and speech_pct > 80.0 and (
            zcr < 0.02 or zcr > 0.25):
        # constant hum (low ZCR) or fan hiss (high ZCR);
        # constant mid-ZCR is sustained voicing, keep it
        verdict, reason = "noise", "constant_level_noise"
    else:
        verdict, reason = "speech", "speech_energy"
    return {"rms_dbfs": round(rms, 1),
            "peak_dbfs": round(peak_db, 1),
            "floor_dbfs": round(floor, 1),
            "threshold_dbfs": round(thr, 1),
            "speech_frame_pct": round(speech_pct, 1),
            "longest_speech_ms": longest_ms,
            "zcr": round(zcr, 4),
            "duration_s": round(len(samples) / sr, 3),
            "verdict": verdict, "reason": reason,
            "is_silence": verdict != "speech"}


# --- Whisper hallucination post-gate ------------------------
_HALLUCINATIONS = frozenset([
    "you", "thank you", "thanks for watching",
    "thank you for watching", "please subscribe",
    "terima kasih", "sampai jumpa", "bye", "goodbye",
    "silence", "music", "applause", "subtitle",
    "subtitles by the amara.org community"])


def hallucination_gate(text, vad=None, segments=None):
    """Drop Whisper output that is likely hallucinated:
    known silence phrases only when the audio/segment
    evidence is weak (strong speech saying 'terima kasih'
    is kept), segments with no_speech_prob>0.6 /
    avg_logprob<-1 / compression_ratio>2.4, and token
    loops. Returns kept text + what was dropped and why."""
    weak_audio = bool(vad) and (
        vad.get("is_silence")
        or vad.get("speech_frame_pct", 100) < 8.0
        or vad.get("rms_dbfs", 0) < -45.0)
    def _num(seg, key):
        value = seg.get(key, 0)
        return value if isinstance(value, (int, float)) \
            and not isinstance(value, bool) else 0
    dropped, kept = [], []
    if segments:
        for seg in segments:
            if not isinstance(seg, dict):
                continue
            seg_text = (seg.get("text") or "").strip()
            if not seg_text:
                continue
            why = None
            if _num(seg, "no_speech_prob") > 0.6:
                why = "no_speech_prob"
            elif _num(seg, "avg_logprob") < -1.0:
                why = "avg_logprob"
            elif _num(seg, "compression_ratio") > 2.4:
                why = "compression_ratio"
            elif weak_audio and seg_text.lower().strip(
                    " .!?") in _HALLUCINATIONS:
                why = "silence_phrase_weak_audio"
            (dropped if why else kept).append(
                {"text": seg_text, "reason": why}
                if why else seg_text)
        result = " ".join(kept)
    else:
        result = (text or "").strip()
        if weak_audio and result.lower().strip(
                " .!?") in _HALLUCINATIONS:
            dropped.append({"text": result,
                            "reason": "silence_phrase_weak_audio"})
            result = ""
    words = result.lower().split()
    if len(words) >= 6:
        top = max(words.count(w) for w in set(words))
        # Exact phrase loops ("terima kasih" x6) keep every
        # word at 50% and slipped past the single-token rule.
        phrase_loop = any(
            len(words) % size == 0
            and len(words) // size >= 3
            and words == words[:size] * (len(words) // size)
            for size in (2, 3, 4))
        if top / len(words) > 0.5 or phrase_loop:
            dropped.append({"text": result,
                            "reason": "token_loop"})
            result = ""
    return {"text": result, "dropped": dropped,
            "hallucination_gated": bool(dropped)}


# --- Duplex session: race/cancel + transcript gate ----------
# Word-boundary stems, not substrings: "payment / sender /
# buyer / pushback" are conversation, while Indonesian
# suffixes (kirimkan, hapuskan, bayarkan) and prefixed forms
# (mengirim, dikirim) are commands. False positives only
# cost a confirmation prompt; false negatives cost the guard.
_RISKY_RE = re.compile(
    r"\b(?:delete|remove|send|pay|transfer|wire|remit|"
    r"withdraw|buy|sell|deploy|publish|post|submit|push|"
    r"merge|format|rm|"
    r"(?:mengirim|menghapus|membeli|membayar|mentransfer|"
    r"memposting|mengunggah|menarik|menjual|"
    r"(?:di)?(?:kirim|bayar|hapus|beli|transfer|posting|"
    r"unggah|tarik|jual))(?:kan|lah|i)?)\b",
    re.I)
RISKY = ("hapus", "delete", "kirim", "send", "bayar", "pay",
         "deploy", "publish", "submit", "rm", "format",
         "transfer", "beli", "buy", "push", "merge", "jual",
         "tarik", "unggah", "posting", "wire", "withdraw",
         "remove", "sell", "post")


def _check_turn_value(name, value):
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= 2 ** 53 - 1:
        raise ValueError(
            f"{name} must be an int in 0..2**53-1")
    return value


class DuplexSession:
    """Generation-counter session: barge-in / cancel bumps
    the generation so stale TTS chunks are dropped, never
    played. A monotonic turn_id rides alongside: every new
    spoken reply, capture turn, barge-in and cancel moves
    it forward, so VAD frames tagged with an older turn
    (in flight while the user barged in) are dropped as
    stale instead of endpointing the wrong turn. AEC runs
    in the browser before this VAD ever sees the audio;
    the stricter EnergyVAD threshold while TTS speaks is
    the second, server-side echo guard. A final transcript
    never dispatches directly: Savant context-check first,
    risky verbs also need explicit human confirmation."""

    def __init__(self):
        self._lock = threading.Lock()
        self.generation = 0
        self.state = "idle"  # idle|speaking|listening
        self.partial = ""
        self.turn_id = 0
        # Spoken-history marker for the current/last reply:
        # there is no separate history structure to truncate,
        # so barge-in records how much was actually heard.
        self.spoken_text = ""
        self.heard_chars = 0
        self.dropped_stale_frames = 0

    def _new_turn_locked(self, text=None):
        self.turn_id += 1
        self.spoken_text = text or ""
        self.heard_chars = 0
        return self.turn_id

    def begin_speaking(self, text=None):
        with self._lock:
            self.generation += 1
            self._new_turn_locked(text)
            self.state = "speaking"
            return self.generation

    def chunk_current(self, generation):
        with self._lock:
            return (generation == self.generation
                    and self.state == "speaking")

    def note_turn(self, turn_id):
        """Adopt a client turn id if it is ahead (page
        reload / client counter ahead of the server);
        never move the turn backwards. Returns current."""
        _check_turn_value("turn_id", turn_id)
        with self._lock:
            self.turn_id = max(self.turn_id, turn_id)
            return self.turn_id

    def drop_stale_frames(self, turn_id, frames=1):
        """Gate one VAD chunk by turn. Returns how many
        frames were dropped as stale (0 = chunk is current
        and must be fed to the VAD). A turn ahead of the
        server is adopted, so a reloaded client resyncs
        from the turn_id in the response instead of being
        dropped forever."""
        _check_turn_value("frames", frames)
        if turn_id is None:
            return 0
        _check_turn_value("turn_id", turn_id)
        with self._lock:
            if turn_id < self.turn_id:
                self.dropped_stale_frames += frames
                return frames
            self.turn_id = max(self.turn_id, turn_id)
            return 0

    def barge_in(self, turn_id=None, heard_chars=None):
        """Cancel TTS, flush to listening, advance the turn
        so late frames from the interrupted turn go stale.
        A barge-in tagged with an already-superseded turn
        must not cancel the newer turn: it is reported
        stale and changes nothing. heard_chars (client
        playback position) truncates the spoken marker to
        what the user actually heard."""
        if turn_id is not None:
            _check_turn_value("turn_id", turn_id)
        if heard_chars is not None:
            _check_turn_value("heard_chars", heard_chars)
        with self._lock:
            if turn_id is not None and \
                    turn_id < self.turn_id:
                return {"state": self.state,
                        "generation": self.generation,
                        "turn_id": self.turn_id,
                        "tts_cancelled": False,
                        "stale": True,
                        "heard_chars": self.heard_chars,
                        "spoken_chars":
                            len(self.spoken_text)}
            interrupted = (self.turn_id if turn_id is None
                           else turn_id)
            self.turn_id = max(self.turn_id, interrupted)
            if heard_chars is not None:
                # Clamp always: with no spoken text the old
                # branch kept the raw count, so heard_chars
                # could exceed spoken_chars (9999 heard of
                # 0 spoken) in the result and the snapshot.
                self.heard_chars = min(
                    heard_chars, len(self.spoken_text))
            self.generation += 1
            self.state = "listening"
            self.partial = ""
            heard = self.heard_chars
            spoken = len(self.spoken_text)
            self.turn_id += 1  # the listening turn
            return {"state": self.state,
                    "generation": self.generation,
                    "turn_id": self.turn_id,
                    "interrupted_turn_id": interrupted,
                    "tts_cancelled": True,
                    "stale": False,
                    "heard_chars": heard,
                    "spoken_chars": spoken,
                    "heard_text": self.spoken_text[:heard],
                    "unheard_chars": max(0, spoken - heard)}

    def cancel(self):
        with self._lock:
            self.generation += 1
            self.turn_id += 1
            self.state = "idle"
            self.partial = ""
            return {"state": self.state,
                    "generation": self.generation,
                    "turn_id": self.turn_id,
                    "heard_chars": self.heard_chars}

    def finish(self, generation):
        """Speaking session ended (or failed): back to idle,
        but only if this generation is still current. A
        barge-in in between keeps its listening state."""
        with self._lock:
            if generation == self.generation and \
                    self.state == "speaking":
                self.state = "idle"
            return {"state": self.state,
                    "generation": self.generation,
                    "turn_id": self.turn_id}

    def plan(self, text=None):
        """Reserve a generation for a chunk plan without
        claiming to speak: planning is not speaking, and a
        plan the client abandons must not stick the state.
        Still a new turn: frames from the previous reply
        are stale from here on."""
        with self._lock:
            self.generation += 1
            self._new_turn_locked(text)
            return self.generation

    def on_partial(self, text):
        with self._lock:
            self.partial = text or ""
            return self.partial

    def snapshot(self):
        with self._lock:
            return {"state": self.state,
                    "generation": self.generation,
                    "turn_id": self.turn_id,
                    "heard_chars": self.heard_chars,
                    "spoken_chars": len(self.spoken_text),
                    "dropped_stale_frames":
                        self.dropped_stale_frames}

    @staticmethod
    def gate_transcript(text):
        risky = sorted({m.group(0).lower() for m in
                        _RISKY_RE.finditer(text or "")})
        return {"text": (text or "").strip(),
                "auto_dispatch": False,
                "savant_context_check_required": True,
                "human_confirmation_required": bool(risky),
                "risky_verbs": risky,
                "disclaimer": VOICE_DISCLAIMER}

class IdleUnload:
    def __init__(self, idle_s=IDLE_UNLOAD_S):
        self.idle_s = idle_s
        self.last_used = None

    def touch(self, now=None):
        self.last_used = time.monotonic() if now is None \
            else now

    def should_unload(self, now=None, running=True):
        if not running or not self.idle_s \
                or self.last_used is None:
            return False
        now = time.monotonic() if now is None else now
        return now - self.last_used >= self.idle_s
