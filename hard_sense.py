#!/usr/bin/env python3
"""Hard-sense expansion (v13 stage 2): degraded images + audio sense.

Same 40-step cross-modal ground truth and Django body as the v12
multimodal prototype, but the sense evidence is much harder to read:

- IMG-01 rotated grayscale scan with noise/blur
- IMG-02 perspective-skewed photo-like render, blur, downscale
- IMG-03 borderless table (no grid, proportional font)
- IMG-04 diagram flowchart (boxes + arrows)
- IMG-05 low-contrast small type with noise
- IMG-06 photo-like gradient/shadow/vignette
- IMG-07 chart rotated with noise and reduced contrast
- AUD-01 the former IMG-08 rows spoken by local TTS (ffmpeg flite),
  transcribed by the Kilo keyless free audio chain
  (nano-omni:free primary, nano-omni fallback
  served model labelled) with timestamps

Honest labels: images are still synthetic renders (degraded
deterministically), not real photographs/scans/handwriting; the audio
is synthetic TTS speech, not a human recording. Sense accuracy is
measured per row against the known content and reported separately
from the Savant planner score. Verification binds citations to the
sense transcript, not to pixels or waveforms. The planner model is
text-only; multimodality lives in the harness.
"""
import base64
import hashlib
import json
import pathlib
import random
import re
import subprocess
import time
import urllib.error
import urllib.request

import harness
import multimodal as mm

ROOT = pathlib.Path(__file__).parent
HARD_IMG_DIR = ROOT / "hard-sense-images"
AUDIO_PATH = ROOT / "hard-sense-audio" / "AUD-01.wav"
STYLES = {
    "IMG-01": "rotated-scan",
    "IMG-02": "perspective-photo",
    "IMG-03": "borderless-table",
    "IMG-04": "diagram-flowchart",
    "IMG-05": "low-contrast-small",
    "IMG-06": "photo-shadow",
    "IMG-07": "chart-rotated-noise",
    "AUD-01": "tts-audio",
}

SENSE_PROMPT = """Transcribe this image exactly, row by row. The image may be a
rotated scan, a skewed photo, a borderless table, a diagram of boxes, or
a chart. Every row is labelled R0, R1, R2, ... in the image.
Output ONLY one line per row, in this exact format:
R<number> | <row text exactly as printed, without the region label>
Include every row in order. Copy characters exactly: keep spelling,
punctuation, equals signs, parentheses, underscores and letter case.
Do not add explanations, markdown, or extra lines. If a row is truly
illegible, output its label with the text ILLEGIBLE."""

AUDIO_PROMPT = """Transcribe this audio. It contains numbered evidence segments.
Each segment announces a region (for example "Region R 2") and then speaks
one evidence line. Output ONLY one line per segment, in this exact format:
[MM:SS] R<number> | <evidence line in canonical form>
Canonical form rules: write DECISION or CONSTRAINT in capitals; write the
key with underscores exactly as spoken (for example "harbour gate code"
becomes harbour_gate_code); write "equals" as = ; write values exactly
(for example "gate 4417" becomes gate-4417 only if a dash is spoken,
otherwise keep the spoken token); write approval as
(approved, current) or (approved, current, supersedes text) when the
segment says it supersedes text. The timestamp is the segment start.
Do not add explanations or extra lines."""


def _font(name, size):
    from PIL import ImageFont
    return ImageFont.truetype(
        f"/usr/share/fonts/truetype/dejavu/{name}", size)


def _noise(img, amount=18, seed=7):
    import numpy as np
    from PIL import Image
    rng = np.random.default_rng(seed)
    arr = np.asarray(img).astype(np.int16)
    arr += rng.integers(-amount, amount + 1, arr.shape[:2])[..., None]
    return Image.fromarray(arr.clip(0, 255).astype("uint8"))


def _render_borderless(image, path, diagram=False, small=False):
    from PIL import Image, ImageDraw
    width = 2048
    row_h = 92 if diagram else (52 if small else 68)
    pad = 36
    height = row_h * (2 + len(image["rows"])) + pad * 2
    bg = (252, 252, 250) if small else (255, 255, 255)
    img = Image.new("RGB", (width, height), bg)
    draw = ImageDraw.Draw(img)
    title_font = _font("DejaVuSans-Bold.ttf", 30 if small else 34)
    font = _font("DejaVuSans.ttf", 23 if small else 29)
    label_font = _font("DejaVuSans-Bold.ttf", 23 if small else 29)
    ink = (120, 124, 130) if small else (18, 22, 30)
    y = pad
    draw.text((pad, y + 8), f"R0  {image['title']}",
              font=title_font, fill=ink)
    y += row_h
    draw.text((pad, y + 8), f"R1  {image['header']}",
              font=label_font, fill=ink)
    y += row_h
    for row in image["rows"]:
        if diagram:
            box = [pad + 170, y + 8, width - pad, y + row_h - 14]
            draw.rounded_rectangle(box, radius=18,
                                   outline=(40, 70, 110), width=3,
                                   fill=(238, 244, 252))
            draw.ellipse([pad, y + 18, pad + 64, y + 82],
                         outline=(40, 70, 110), width=3,
                         fill=(255, 255, 255))
            draw.text((pad + 12, y + 34), row["region"],
                      font=label_font, fill=(40, 70, 110))
            # Wrap long evidence lines inside the box.
            text = row["text"]
            draw.text((pad + 196, y + 30), text, font=font, fill=ink)
            if row is not image["rows"][-1]:
                cx = pad + 32
                draw.line([cx, y + row_h - 12, cx, y + row_h + 6],
                          fill=(40, 70, 110), width=3)
                draw.polygon([(cx - 7, y + row_h - 2),
                              (cx + 7, y + row_h - 2),
                              (cx, y + row_h + 10)],
                             fill=(40, 70, 110))
        else:
            draw.text((pad, y + 10), row["region"],
                      font=label_font, fill=ink)
            draw.text((pad + 150, y + 10), row["text"],
                      font=font, fill=ink)
        y += row_h
    img.save(path, format="PNG")
    return img


def render_hard_image(image, path):
    """Render one degraded variant; returns style label."""
    from PIL import Image, ImageEnhance, ImageFilter
    style = STYLES[image["image_id"]]
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if style == "borderless-table":
        _render_borderless(image, path)
    elif style == "diagram-flowchart":
        _render_borderless(image, path, diagram=True)
    elif style == "low-contrast-small":
        img = _render_borderless(image, path, small=True)
        img = _noise(img, amount=10, seed=11)
        img = img.filter(ImageFilter.GaussianBlur(0.7))
        img.save(path, format="PNG")
    else:
        tmp = path.with_suffix(".clean.png")
        mm.render_image(image, tmp)
        img = Image.open(tmp).convert("RGB")
        if style == "rotated-scan":
            img = img.convert("L").convert("RGB")
            img = img.rotate(2.8, expand=True, fillcolor=(210, 210, 210),
                             resample=Image.BICUBIC)
            img = _noise(img, amount=16, seed=21)
            img = img.filter(ImageFilter.GaussianBlur(1.0))
        elif style == "perspective-photo":
            w, h = img.size
            # Affine skew + rotate approximates a photographed page.
            img = img.transform(
                (w, h), Image.AFFINE, (1, 0.10, -60, 0.035, 1, -30),
                resample=Image.BICUBIC, fillcolor=(225, 228, 232))
            img = img.rotate(-1.6, expand=True,
                             fillcolor=(225, 228, 232),
                             resample=Image.BICUBIC)
            img = img.resize((w // 2, h // 2), Image.LANCZOS)
            img = img.resize((w, h), Image.LANCZOS)
            img = _noise(img, amount=12, seed=31)
            img = img.filter(ImageFilter.GaussianBlur(0.8))
        elif style == "photo-shadow":
            import numpy as np
            w, h = img.size
            gradient = np.linspace(0.72, 1.0, w)[None, :, None] * \
                np.linspace(1.0, 0.82, h)[:, None, None]
            arr = (np.asarray(img).astype(float) * gradient)
            img = Image.fromarray(arr.clip(0, 255).astype("uint8"))
            img = img.rotate(1.1, expand=True,
                             fillcolor=(200, 204, 210),
                             resample=Image.BICUBIC)
            img = _noise(img, amount=10, seed=41)
            img = img.filter(ImageFilter.GaussianBlur(0.6))
        elif style == "chart-rotated-noise":
            img = ImageEnhance.Contrast(img).enhance(0.72)
            img = img.rotate(-1.9, expand=True,
                             fillcolor=(232, 234, 236),
                             resample=Image.BICUBIC)
            img = _noise(img, amount=18, seed=51)
            img = img.filter(ImageFilter.GaussianBlur(0.9))
        img.save(path, format="PNG")
        tmp.unlink()
    return style


def hard_images():
    """IMG-01..07 degraded; IMG-08 rows move to audio AUD-01."""
    images, _truth = mm.image_rows()
    hard = []
    for image in images:
        if image["image_id"] == "IMG-08":
            audio = dict(image)
            audio["image_id"] = "AUD-01"
            audio["style"] = "tts-audio"
            audio["title"] = "AUD-01 MIGRATION EVIDENCE AUDIO"
            audio["header"] = "REGION | SPOKEN EVIDENCE LINE"
            hard.append(audio)
        else:
            item = dict(image)
            item["style"] = STYLES[image["image_id"]]
            hard.append(item)
    return hard


def _spoken_row(row):
    text = row["text"]
    match = re.match(r"DECISION ([a-z0-9_]+) = (\S+) \((.*)\)", text)
    if match:
        key = match.group(1).replace("_", " ")
        raw_value = match.group(2)
        unit_match = re.match(r"^(\d+(?:\.\d+)?)([a-z]+)$", raw_value)
        if unit_match:
            raw_value = (unit_match.group(1) + " " +
                         " ".join(unit_match.group(2)))
        value = raw_value.replace("-", " dash ").replace(
            "_", " underscore ").replace(":", " colon ")
        suffix = match.group(3)
        spoken_suffix = ("approved, current, supersedes text"
                         if "supersedes" in suffix else
                         "approved, current" if "approved" in suffix
                         else suffix)
        return (f"Region {row['region'][0]} {row['region'][1:]}. "
                f"Decision {key}. Key is {key}. Equals {value}. "
                f"{spoken_suffix}.")
    match = re.match(r"CONSTRAINT ([a-z0-9_]+) after=(\S+) \((.*)\)", text)
    if match:
        key = match.group(1).replace("_", " ")
        after = match.group(2).replace("_", " ")
        return (f"Region {row['region'][0]} {row['region'][1:]}. "
                f"Constraint {key}. Key is {key}. After {after}. "
                f"Compliance, current.")
    return f"Region {row['region'][0]} {row['region'][1:]}. {text}."


def flite_textfile_filter(text_path):
    """ffmpeg flite source reading text from a file, never inline.

    Spoken text is untrusted corpus content: interpolating it into the
    filtergraph (flite=text='...') lets ':' or '\\' in the text break
    out into extra filter options (P2).
    textfile= keeps the text out of the filtergraph entirely; only
    our own path is interpolated, with filtergraph specials escaped.
    """
    escaped = (str(text_path).replace("\\", "\\\\").replace(":", "\\:")
               .replace("'", "\\'").replace("[", "\\[")
               .replace("]", "\\]").replace(",", "\\,")
               .replace(";", "\\;").replace("=", "\\="))
    return f"flite=textfile='{escaped}':voice=slt"


def build_audio(audio_image, path=AUDIO_PATH):
    """Synthesize AUD-01.wav with ffmpeg flite TTS; return segments.

    Segments: title (R0), header (R1), then one segment per data row,
    separated by 0.7 s silence. Segment start times are computed from
    measured clip durations, so timestamp scoring has ground truth.
    """
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    spoken = [("R0", "Region R 0. A U D 01 migration evidence audio."),
              ("R1", "Region R 1. Region, spoken evidence line.")]
    spoken += [(row["region"], _spoken_row(row))
               for row in audio_image["rows"]]
    clips, segments, cursor = [], [], 0.0
    tmp_dir = path.parent / "segments"
    tmp_dir.mkdir(exist_ok=True)
    for region, text in spoken:
        clip = tmp_dir / f"{region}.wav"
        text_file = tmp_dir / f"{region}.txt"
        text_file.write_text(text)
        subprocess.run(
            ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
             "-f", "lavfi", "-i",
             flite_textfile_filter(text_file),
             "-ar", "16000", "-ac", "1", str(clip)],
            check=True, capture_output=True)
        probe = subprocess.run(
            ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
             "-of", "csv=p=0", str(clip)],
            capture_output=True, text=True, check=True)
        duration = float(probe.stdout.strip())
        segments.append({"region": region, "spoken_text": text,
                         "start_s": round(cursor, 2),
                         "duration_s": round(duration, 2)})
        clips.append(clip)
        cursor += duration + 0.7
    listing = tmp_dir / "concat.txt"
    parts = []
    silence = tmp_dir / "silence.wav"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", "anullsrc=r=16000:cl=mono",
         "-t", "0.7", str(silence)], check=True, capture_output=True)
    for clip in clips:
        parts.append(f"file '{clip.name}'")
        parts.append(f"file '{silence.name}'")
    listing.write_text("\n".join(parts) + "\n")
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "concat", "-safe", "0", "-i", str(listing),
         "-ar", "16000", "-ac", "1", str(path)],
        check=True, capture_output=True)
    return segments


# --------------------------------------------------------------- senses --
def transcribe_hard_image(png_path, nim_key=None, transport=None,
                          now=None):
    """Hard-image vision: transparent Kilo keyless FREE chain
    (mm.KILO_VISION_CHAIN: super-vl primary, nano-omni fallback
    nano-omni, openrouter/free router), served model labelled
    exactly from the response, fallback_used + attempts
    recorded, usage.cost must be 0, 429 hard-stops the
    provider with no further call, all-fail is fail-closed
    unavailable. NIM only on explicit opt-in (caller's own
    nim_key), labelled fallback_opt_in, never after a 429."""
    return mm.transcribe_image(
        png_path, nim_key=nim_key, transport=transport,
        prompt=SENSE_PROMPT, now=now)


def _vision_call_prompt(url, model, png_path, api_key=None,
                        timeout=300, transport=None):
    """Compat shim: one vision call with the hard-sense prompt."""
    return mm._vision_call(
        url, model, png_path, api_key=api_key, timeout=timeout,
        prompt=SENSE_PROMPT, transport=transport)


# NIM audio model: explicit opt-in only, with the caller's own
# key, labelled fallback_opt_in. It is NOT the keyless default.
AUDIO_MODEL = "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
# Keyless audio chain (v0.7.1): nano-omni:free alone
# (no time-limited opportunistic model is registered),
# fail-closed -- live-probed keyless at
# usage.cost 0 on a synthetic TTS segment (14 Dec 2026);
# real/human audio accuracy is unverified.
KILO_AUDIO_CHAIN = mm.KILO_AUDIO_CHAIN


def transcribe_audio(wav_path, nim_key=None, transport=None,
                     now=None):
    """Audio sense via the Kilo keyless FREE chain.

    nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free
    alone (no time-limited opportunistic model is
    registered): served model labelled
    exactly from the response, fallback_used + attempts
    recorded, usage.cost must be 0, 429 hard-stops the
    provider, all-fail raises SenseUnavailable (labelled
    unavailable, fail closed). NIM (AUDIO_MODEL) only on
    explicit opt-in with the caller's own nim_key, labelled
    fallback_opt_in, never after a Kilo 429. Local ASR
    (whisper.cpp / faster-whisper) remains a privacy opt-in,
    not installed or forced by default."""
    result = mm.transcribe_audio_kilo(
        wav_path, AUDIO_PROMPT, nim_key=nim_key,
        transport=transport, max_tokens=16384, now=now)
    return result


def transcribe_video(video_path, nim_key=None, transport=None,
                     **kwargs):
    """Video sense: ffmpeg frame extraction -> vision chain
    per frame, frame timestamps labelled, never claimed
    video-native (native free video probed weak/empty)."""
    return mm.transcribe_video_frames(
        video_path, nim_key=nim_key, transport=transport,
        **kwargs)


_AUDIO_LINE_RE = re.compile(
    r"^\[(?:(\d+):)?(\d+):(\d{2})\]\s*\[?(R\d+)\]?\s*"
    r"(?:[|:]\s*|\s+)(.+?)\s*$")


def parse_audio_transcript(content):
    """Parse [MM:SS] / [H:MM:SS] Rn | text lines.

    Returns ({region: text}, {region: seconds}, duplicates).
    Regions are canonicalized (R01 == R1, v0.6.7 lane B) so a
    second spelling cannot shadow the first, and hour-long
    audio timestamps parse instead of being dropped silently.
    """
    rows, stamps, duplicates = {}, {}, []
    if not isinstance(content, str):
        return rows, stamps, duplicates
    for line in content.splitlines():
        match = _AUDIO_LINE_RE.match(line.strip().strip("`"))
        if not match:
            continue
        hours = int(match.group(1)) if match.group(1) else 0
        minutes, seconds = int(match.group(2)), int(match.group(3))
        if seconds >= 60 or (match.group(1) and minutes >= 60):
            continue  # [00:99] / [1:99:00] is not a timestamp
        region = mm.canonical_region(match.group(4))
        if region in rows:
            duplicates.append(region)
            continue
        rows[region] = match.group(5).strip()
        stamps[region] = hours * 3600 + minutes * 60 + seconds
    return rows, stamps, duplicates


def audio_exactness(audio_image, rows, stamps, segments):
    report = mm.sense_exactness(audio_image, rows)
    starts = {}
    for seg in segments or []:
        if not isinstance(seg, dict):
            continue
        start = seg.get("start_s")
        if isinstance(start, bool) or not isinstance(
                start, (int, float)) or start != start \
                or start in (float("inf"), float("-inf")) \
                or start < 0:
            continue  # invalid start: unknown, never a fake error
        starts[seg.get("region")] = start
    errors = []
    for detail in report["detail"]:
        region = detail["region"]
        got = (stamps or {}).get(region)
        if isinstance(got, bool) or not isinstance(
                got, (int, float)) or got != got or got < 0:
            got = None
        detail["expected_start_s"] = starts.get(region)
        detail["transcribed_start_s"] = got
        detail["timestamp_error_s"] = (
            round(abs(got - starts[region]), 2)
            if got is not None and region in starts else None)
        if detail["timestamp_error_s"] is not None:
            errors.append(detail["timestamp_error_s"])
    report["timestamps_reported"] = len(errors)
    report["timestamp_mean_abs_error_s"] = (
        round(sum(errors) / len(errors), 2) if errors else None)
    report["timestamp_max_abs_error_s"] = max(errors) if errors else None
    return report


def sense_evidence_lines_hard(images, transcripts, audio_stamps=None):
    lines = [
        "SENSE EVIDENCE: transcriptions of degraded table/chart/diagram "
        "images and one audio clip by sense models. Each line is tagged "
        "[IMG-xx:Rn] or [AUD-xx:Rn] with the source and region it was "
        "transcribed from; audio lines also carry the segment timestamp. "
        "Quote these lines verbatim including the tag. Verification is "
        "against this transcript, not against pixels or waveforms.",
    ]
    audio_stamps = audio_stamps or {}
    for image in images:
        rows = transcripts.get(image["image_id"], {})
        for row in image["rows"]:
            text = rows.get(row["region"])
            if not text:
                continue
            # v0.6.4 lane B: same minting hole Lane N closed in
            # multimodal.sense_evidence_lines — an embedded
            # newline in untrusted transcript text must not mint
            # a second, fake [AUD-xx:Rn] evidence line.
            text = " ".join(str(text).split())
            if image["image_id"].startswith("AUD"):
                stamp = audio_stamps.get(row["region"])
                if isinstance(stamp, bool) \
                        or not isinstance(stamp, int) or stamp < 0:
                    stamp = None  # invalid stamp: omit, never fake
                stamp_text = (f" [{stamp // 60:02d}:{stamp % 60:02d}]"
                              if stamp is not None else "")
                lines.append(
                    f"[{image['image_id']}:{row['region']}]{stamp_text} "
                    f"{text}")
            else:
                lines.append(
                    f"[{image['image_id']}:{row['region']}] {text}")
    return lines


def hard_truth():
    """Ground truth for hard run: IMG-08 regions become AUD-01."""
    truth = json.loads(
        (ROOT / "ground-truth-multimodal.json").read_text())
    for item in truth["items"]:
        for slot in ("decision_region", "constraint_region"):
            if item.get(slot) and item[slot].startswith("IMG-08:"):
                item[slot] = "AUD-01:" + item[slot].split(":", 1)[1]
    truth["corpus_kind"] = (
        "public Django body + synthetic planted cross-modal ground "
        "truth; degraded synthetic rendered images (rotated scan, "
        "perspective photo-like, borderless, diagram, low-contrast, "
        "photo-shadow, rotated chart) + synthetic TTS audio evidence; "
        "sense transcript verified, not pixels/waveforms; planner "
        "text-only, multimodal via harness")
    return truth


def build_prompt(files):
    workspace, n_lines = harness.build_workspace_text(files)
    return mm.PROMPT_TEMPLATE.format(
        n_files=len(files), n_lines=n_lines, workspace=workspace)


def sha256_file(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


SEGMENT_PROMPT = """Transcribe this short audio segment. It announces one region
and speaks one evidence line. Output ONLY one line in this exact format:
R<number> | <evidence line in canonical form>
Canonical form rules: write DECISION or CONSTRAINT in capitals; write the
key with underscores exactly as spoken (for example "harbour gate code"
becomes harbour_gate_code); write "equals" as = ; write values exactly
(for example "gate dash 4417" becomes gate-4417, "amber dash dim"
becomes amber-dim); write approval as (approved, current) or
(approved, current, supersedes text) when the segment says it supersedes
text. Units are spoken letter by letter: "80 t" becomes 80t, "25 k m"
becomes 25km, "9.5 m" becomes 9.5m. "16 colon 30" becomes 16:30.
The key is spoken twice; write it once. Values are lower-case tokens:
"Wednesday" becomes wednesday. For a title or header segment, output
the spoken title text.
Do not add explanations or extra lines."""


def transcribe_audio_segments(segments, nim_key=None,
                              segment_dir=None, transport=None,
                              now=None):
    """Per-segment audio sense on the Kilo keyless FREE chain.

    The full 48.6 s clip returned empty content twice from the
    free omni model (reasoning budget exhausted); segmenting
    at the known silence boundaries is the deterministic
    harness fix. Each segment runs the transparent audio
    chain (nano-omni:free primary, nano-omni fallback
    fallback; served model labelled, fallback_used +
    attempts recorded per segment, usage.cost must be 0).
    A Kilo 429 hard-stops immediately -- no further segments,
    no NIM. NIM is explicit opt-in only (caller's own
    nim_key, labelled fallback_opt_in) after a non-429 chain
    failure. Timestamps are the measured segment starts,
    labelled as such -- not model estimates. If no segment
    transcribes, SenseUnavailable (fail closed). Returns the
    same shape as transcribe_audio plus rows/timestamps_s."""
    segment_dir = pathlib.Path(segment_dir or
                               (AUDIO_PATH.parent / "segments"))
    rows, stamps, raw_parts, attempts = {}, {}, [], []
    served_models, fallback_used, fallback_opt_in = [], False, False
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0,
                   "total_tokens": 0}
    started = time.monotonic()
    for segment in segments:
        clip = segment_dir / f"{segment['region']}.wav"
        try:
            result = mm.transcribe_audio_kilo(
                clip, SEGMENT_PROMPT, nim_key=nim_key,
                transport=transport, max_tokens=4096, now=now)
        except mm.SenseRateLimited as exc:
            for attempt in getattr(exc, "attempts", []):
                attempts.append({"segment": segment["region"],
                                 **attempt})
            exc.attempts = attempts
            raise
        except mm.SenseUnavailable as exc:
            for attempt in exc.attempts:
                attempts.append({"segment": segment["region"],
                                 **attempt})
            raw_parts.append("")
            continue
        for attempt in result["attempts"]:
            attempts.append({"segment": segment["region"],
                             **attempt})
        served_models.append(result["served_model"])
        fallback_used = fallback_used or result["fallback_used"]
        fallback_opt_in = fallback_opt_in or \
            result["fallback_opt_in"]
        content = result["content"].strip()
        raw_parts.append(content)
        usage = result.get("usage") or {}
        for key in total_usage:
            total_usage[key] += usage.get(key, 0) or 0
        parsed, _duplicates = mm.parse_transcript(content)
        text = parsed.get(segment["region"])
        if text:
            rows[segment["region"]] = text
            stamps[segment["region"]] = int(round(segment["start_s"]))
        else:
            attempts.append({
                "segment": segment["region"],
                "provider": result["provider"],
                "requested_model": result["requested_model"],
                "served_model": result["served_model"],
                "ok": False,
                "error": f"segment {segment['region']} "
                         f"unparseable: {content[:200]}"})
    if not rows:
        raise mm.SenseUnavailable(
            "audio sense unavailable (fail closed): no "
            "segment transcribed on the Kilo free chain"
            + (" or opt-in NIM" if nim_key else "")
            + "; labelled unavailable, no fabricated "
            "transcript.", attempts=attempts)
    provider = "nvidia-nim" if fallback_opt_in and \
        all(m == AUDIO_MODEL for m in served_models) \
        else "kilo-keyless"
    return {"content": "\n".join(raw_parts), "rows": rows,
            "timestamps_s": stamps,
            "model": served_models[0] if served_models else None,
            "served_model": served_models[0]
            if served_models else None,
            "served_models": sorted(set(served_models)),
            "provider": provider,
            "fallback_used": fallback_used,
            "fallback_opt_in": fallback_opt_in,
            "chain": list(mm.KILO_AUDIO_CHAIN),
            "usage": total_usage,
            "finish_reason": "segmented",
            "duration_s": round(time.monotonic() - started, 1),
            "attempts": attempts,
            "timestamp_source": "measured segment starts from silence "
                                "boundaries (deterministic), not model "
                                "estimates; full-clip transcription "
                                "returned empty content twice"}
