"""SubQ Snap 1.3 decision client (stdlib only).

Snap is a *decision* model, not a chat model: one POST to
``https://api.subq.ai/v1/systemone`` carries a ``state`` plus 1-256
named questions (``noul`` yes/no probability, ``choice`` over 2-2,500
options, ``score`` over 2-10 ordered levels) and returns typed answers
with probabilities. It generates no text. Official reference:
https://docs.subq.ai/endpoints/decisions-api/ (verified 2026-12-13).

Position in NeuGI MotherShip: Snap is a fast advisory reflex around the
proof-carrying Savant core, never a replacement for it. A probability
from this client authorizes nothing: evidence gates, consensus and
the irreversible/spending/public approval floor stay deterministic
(see ``reflexes.py``). Every caller must handle ``SnapError`` by
falling back to the deterministic path; the reflexes already do.

Vendor claims (labelled, not measured here): 384K-token context
(393,216), Decision Index 77, 136 ms/task, list price $0.04/1M text
input tokens and $0.08/1M image input tokens, output free
(``output_tokens`` is always 0). What this repo measures itself is in
``docs/SNAP.md`` / ``docs/MEASURED.md``.

The API key comes from the caller, the ``SUBQ_API_KEY`` environment
variable, or a key file the caller names. It is never logged, never
put in an error message, and never returned.
"""
import base64
import binascii
import json
import os
import pathlib
import time
import urllib.error
import urllib.parse
import urllib.request

from mothership_http_transport import (
    ResponseTooLarge, open_credential, read_capped,
    read_capped_truncate)

ENDPOINT = "https://api.subq.ai/v1/systemone"
MODEL = "subq-snap-1.3"

# Documented limits for subq-snap-1.3 (Decisions API reference).
MAX_QUESTIONS = 256
MAX_CHOICE_OPTIONS = 2500
MIN_CHOICE_OPTIONS = 2
MIN_SCORE_LEVELS = 2
MAX_SCORE_LEVELS = 10
MAX_QUESTION_NAME = 100
MAX_IMAGES = 16
MAX_IMAGE_BYTES = 4 * 1024 * 1024          # per image, decoded
MAX_IMAGES_TOTAL_BYTES = 23 * 1024 * 1024  # decoded total
CONTEXT_TOKENS = 393216                    # "384K"
IMAGE_MEDIA_TYPES = ("image/png", "image/jpeg", "image/webp")

# List prices (vendor page, 2026-12-13). Used ONLY for labelled cost
# estimates; the API reports tokens, not dollars.
PRICE_TEXT_PER_1M_USD = 0.04
PRICE_IMAGE_PER_1M_USD = 0.08

QUESTION_TYPES = ("noul", "choice", "score")


class SnapError(RuntimeError):
    """Snap unavailable or answer unusable: caller must fall back.

    ``status`` is the HTTP status when there was one, else None.
    Messages never contain the API key or the request state.
    """

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


# -- request validation (deterministic, before any network) ----------

def validate_questions(questions):
    """Reject a malformed question set before it costs a call."""
    if not isinstance(questions, dict) or not questions:
        raise SnapError("questions must be a non-empty object")
    if len(questions) > MAX_QUESTIONS:
        raise SnapError(
            f"{len(questions)} questions exceeds the documented "
            f"limit of {MAX_QUESTIONS} per call")
    for name, question in questions.items():
        if not isinstance(name, str) or not name \
                or len(name) > MAX_QUESTION_NAME:
            raise SnapError(
                f"question name must be 1-{MAX_QUESTION_NAME} chars")
        if not isinstance(question, dict):
            raise SnapError(f"question {name!r} must be an object")
        qtype = question.get("type")
        if qtype not in QUESTION_TYPES:
            raise SnapError(
                f"question {name!r}: type must be one of "
                f"{QUESTION_TYPES}")
        if not str(question.get("instructions") or "").strip():
            raise SnapError(f"question {name!r}: instructions required")
        criteria = question.get("criteria")
        if qtype == "noul":
            if criteria is not None:
                if not isinstance(criteria, dict) or \
                        set(criteria) - {"true", "false"}:
                    raise SnapError(
                        f"question {name!r}: noul criteria may only "
                        "describe 'true' and 'false'")
        elif qtype == "choice":
            if not isinstance(criteria, dict):
                raise SnapError(
                    f"question {name!r}: choice criteria must be an "
                    "object of option -> description-or-null")
            if not MIN_CHOICE_OPTIONS <= len(criteria) \
                    <= MAX_CHOICE_OPTIONS:
                raise SnapError(
                    f"question {name!r}: choice needs "
                    f"{MIN_CHOICE_OPTIONS}-{MAX_CHOICE_OPTIONS} "
                    f"options, got {len(criteria)}")
            if any(not str(option).strip() for option in criteria):
                raise SnapError(
                    f"question {name!r}: option names must be "
                    "non-empty")
        else:  # score
            if not isinstance(criteria, (list, tuple)):
                raise SnapError(
                    f"question {name!r}: score criteria must be an "
                    "ordered list of levels")
            if not MIN_SCORE_LEVELS <= len(criteria) \
                    <= MAX_SCORE_LEVELS:
                raise SnapError(
                    f"question {name!r}: score needs "
                    f"{MIN_SCORE_LEVELS}-{MAX_SCORE_LEVELS} levels, "
                    f"got {len(criteria)}")
    return questions


def validate_images(images):
    """Check the documented image limits locally (count/size/type)."""
    if images is None:
        return None
    if not isinstance(images, (list, tuple)):
        raise SnapError("images must be a list")
    if len(images) > MAX_IMAGES:
        raise SnapError(
            f"{len(images)} images exceeds the documented limit "
            f"of {MAX_IMAGES}")
    total = 0
    checked = []
    for index, image in enumerate(images):
        if not isinstance(image, dict):
            raise SnapError(f"images/{index} must be an object")
        media = image.get("mediaType")
        if media not in IMAGE_MEDIA_TYPES:
            raise SnapError(
                f"images/{index}: mediaType must be one of "
                f"{IMAGE_MEDIA_TYPES}")
        encoded = image.get("base64") or ""
        if not isinstance(encoded, str) or encoded.startswith("data:") \
                or "://" in encoded[:16]:
            raise SnapError(
                f"images/{index}: base64 must be raw base64, "
                "no URL and no data: prefix")
        try:
            decoded = base64.b64decode(encoded, validate=True)
        except (binascii.Error, ValueError):
            raise SnapError(
                f"images/{index}: invalid base64") from None
        if len(decoded) > MAX_IMAGE_BYTES:
            raise SnapError(f"images/{index}: image over 4 MiB")
        total += len(decoded)
        if total > MAX_IMAGES_TOTAL_BYTES:
            raise SnapError("images over 23 MiB decoded in total")
        checked.append({"mediaType": media, "base64": encoded})
    return checked


def build_payload(state, questions, images=None, model=MODEL):
    if state is None or (isinstance(state, str) and not state.strip()):
        raise SnapError("state is required")
    payload = {"model": model, "state": state,
               "questions": validate_questions(questions)}
    checked = validate_images(images)
    if checked:
        payload["images"] = checked
    return payload


# -- response validation (a probability we cannot parse is no answer)

def _probability(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SnapError(f"{where}: probability is not a number")
    if not 0.0 <= float(value) <= 1.0:
        raise SnapError(f"{where}: probability {value} outside 0-1")
    return float(value)


def parse_answers(data, questions):
    """Validate the answers object against what was asked.

    Missing answers, unknown choices and out-of-range probabilities
    are errors, not things to paper over: the caller falls back to
    the deterministic path instead of acting on a garbled reflex.
    """
    if not isinstance(data, dict):
        raise SnapError("response is not a JSON object")
    answers = data.get("answers")
    if not isinstance(answers, dict):
        raise SnapError("response has no answers object")
    parsed = {}
    for name, question in questions.items():
        answer = answers.get(name)
        if not isinstance(answer, dict):
            raise SnapError(f"answer {name!r} missing")
        qtype = question["type"]
        if answer.get("type") not in (None, qtype):
            raise SnapError(
                f"answer {name!r}: type {answer.get('type')!r} "
                f"does not match question type {qtype!r}")
        if qtype == "noul":
            parsed[name] = {
                "type": "noul",
                "noul": _probability(answer.get("noul"),
                                     f"answer {name!r}"),
            }
        elif qtype == "choice":
            options = question["criteria"]
            choice = answer.get("choice")
            if choice not in options:
                raise SnapError(
                    f"answer {name!r}: choice {choice!r} is not "
                    "one of the offered options")
            # Savant run2 P2: a choice answer with NO
            # probabilities was accepted (the sum check ran
            # only when the object was non-empty), while
            # docs/SNAP.md documents a probability per option
            # plus confidence. Require exactly that: every
            # offered option present, no unoffered keys,
            # sum ~1, confidence present. Anything less is
            # a garbled answer and the caller falls back.
            raw_probs = answer.get("probabilities")
            if not isinstance(raw_probs, dict) or not raw_probs:
                raise SnapError(
                    f"answer {name!r}: probabilities missing "
                    "(a probability per option is required)")
            unknown = set(raw_probs) - set(options)
            if unknown:
                raise SnapError(
                    f"answer {name!r}: probabilities for "
                    f"unoffered options {sorted(unknown)}")
            probabilities = {}
            for option in options:
                if option not in raw_probs:
                    raise SnapError(
                        f"answer {name!r}: probability for "
                        f"option {option!r} missing")
                probabilities[option] = _probability(
                    raw_probs[option],
                    f"answer {name!r} option {option!r}")
            if abs(sum(probabilities.values()) - 1.0) > 0.05:
                raise SnapError(
                    f"answer {name!r}: probabilities sum to "
                    f"{sum(probabilities.values()):.3f}, not ~1")
            if "confidence" not in answer:
                raise SnapError(
                    f"answer {name!r}: confidence missing")
            parsed[name] = {
                "type": "choice", "choice": choice,
                "probabilities": probabilities,
                "confidence": _probability(
                    answer["confidence"], f"answer {name!r}"),
            }
        else:  # score
            levels = len(question["criteria"])
            score = answer.get("score")
            if isinstance(score, bool) \
                    or not isinstance(score, (int, float)) \
                    or not -0.001 <= float(score) <= levels - 1 + 0.001:
                raise SnapError(
                    f"answer {name!r}: score {score!r} outside "
                    f"0-{levels - 1}")
            raw_probs = answer.get("probabilities") or {}
            probabilities = {}
            for level in range(levels):
                key = str(level)
                if key in raw_probs:
                    probabilities[key] = _probability(
                        raw_probs[key],
                        f"answer {name!r} level {key}")
            parsed[name] = {
                "type": "score", "score": float(score),
                "legend": answer.get("legend") or {
                    str(i): text for i, text
                    in enumerate(question["criteria"])},
                "probabilities": probabilities,
                "confidence": _probability(
                    answer["confidence"], f"answer {name!r}")
                if "confidence" in answer else None,
            }
    return parsed


def estimate_cost_usd(input_tokens):
    """Labelled list-price estimate (text rate; image split unknown)."""
    if not isinstance(input_tokens, (int, float)):
        return None
    return round(input_tokens / 1_000_000 * PRICE_TEXT_PER_1M_USD, 8)


# -- client ------------------------------------------------------------

def _load_key(api_key=None, key_file=None):
    if api_key and str(api_key).strip():
        return str(api_key).strip()
    env = os.environ.get("SUBQ_API_KEY", "").strip()
    if env:
        return env
    if key_file:
        path = pathlib.Path(key_file).expanduser()
        try:
            return path.read_text(encoding="utf-8").strip() or None
        except OSError:
            return None
    return None


class SnapClient:
    """One decision call, bounded retries, injectable transport.

    ``transport(payload, timeout) -> (status, data)`` is the seam the
    unit tests mock. The default transport is urllib with the key in
    the Authorization header. Retry policy follows the vendor guide:
    429/5xx retry with backoff (bounded), 4xx fix-and-resend is the
    caller's problem, so no retry.
    """

    def __init__(self, api_key=None, key_file=None, transport=None,
                 timeout=20, max_retries=2, meter=None,
                 sleep=time.sleep, endpoint=ENDPOINT, model=MODEL,
                 allow_custom_endpoint=False):
        # The API key rides in the Authorization header: a free-form
        # endpoint is a key-exfiltration shape (v0.5.9 P1-5). Only
        # the vendor https endpoint by default; a custom endpoint
        # needs the explicit operator flag and still must be https
        # (http only on loopback, for local tests).
        parsed = urllib.parse.urlparse(endpoint or "")
        loopback = (parsed.hostname or "") in (
            "localhost", "127.0.0.1", "::1")
        if endpoint != ENDPOINT and not allow_custom_endpoint:
            raise SnapError(
                "custom Snap endpoint refused; pass "
                "allow_custom_endpoint=True only for an endpoint "
                "you operate")
        if parsed.scheme != "https" and not (
                parsed.scheme == "http" and loopback):
            raise SnapError(
                "Snap endpoint must be https (http only on "
                "loopback); the API key never travels cleartext")
        if parsed.username or parsed.password or parsed.fragment:
            raise SnapError(
                "Snap endpoint must not carry credentials/fragment")
        self._key = _load_key(api_key, key_file)
        self.transport = transport
        self.timeout = timeout
        self.max_retries = max(0, int(max_retries))
        self.meter = meter
        self.sleep = sleep
        self.endpoint = endpoint
        self.model = model
        self.calls = 0        # logical decide() calls
        self.attempts = 0     # HTTP attempts incl. retries

    def __repr__(self):  # never the key
        return (f"SnapClient(model={self.model!r}, "
                f"key={'set' if self._key else 'missing'}, "
                f"calls={self.calls})")

    @property
    def has_key(self):
        return bool(self._key) or self.transport is not None

    def _urllib_transport(self, payload, timeout):
        if not self._key:
            raise SnapError(
                "Snap live is advanced opt-in and no SubQ "
                "key was given (SUBQ_API_KEY or key_file); "
                "the deterministic fallback needs no key")
        request = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode(),
            method="POST",
            headers={"Content-Type": "application/json",
                     "Authorization": "Bearer " + self._key})
        try:
            with open_credential(request,
                                 timeout=timeout) as resp:
                return resp.status, json.loads(read_capped(
                    resp, 1024 * 1024))
        except ResponseTooLarge:
            raise SnapError(
                "Snap API response over 1 MiB cap; refused") \
                from None
        except urllib.error.HTTPError as exc:
            try:
                data = json.loads(
                    read_capped_truncate(exc).decode(
                        "utf-8", errors="replace"))
            except (ValueError, OSError):
                data = {}
            return exc.code, data
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SnapError(
                f"Snap API unreachable: {type(exc).__name__}") \
                from None

    def decide(self, state, questions, images=None, kind="snap"):
        """Ask Snap. Returns answers + usage + latency, or raises
        SnapError. The result authorizes nothing by itself."""
        payload = build_payload(state, questions, images=images,
                                model=self.model)
        transport = self.transport or self._urllib_transport
        self.calls += 1
        started = time.monotonic()
        attempt = 0
        while True:
            attempt += 1
            self.attempts += 1
            status, data = transport(payload, self.timeout)
            if status == 200:
                break
            detail = ""
            if isinstance(data, dict):
                raw_detail = data.get("detail")
                if isinstance(raw_detail, dict):
                    detail = str(raw_detail.get("error_type")
                                 or "")[:80]
                elif isinstance(raw_detail, str):
                    detail = raw_detail[:80]
            retryable = status == 429 or 500 <= status < 600
            if retryable and attempt <= self.max_retries:
                self.sleep(min(0.5 * (2 ** (attempt - 1)), 4.0))
                continue
            raise SnapError(
                f"Snap API HTTP {status}"
                + (f" ({detail})" if detail else "")
                + f" after {attempt} attempt(s)",
                status=status)
        latency_ms = round((time.monotonic() - started) * 1000, 1)
        answers = parse_answers(data, questions)
        usage = data.get("usage")
        if not isinstance(usage, dict):
            usage = {}
        input_tokens = usage.get("input_tokens")
        if isinstance(input_tokens, bool) or not isinstance(
                input_tokens, (int, float)):
            input_tokens = None
        if self.meter is not None:
            self.meter.record(
                "snap", "subq-snap", data.get("model") or self.model,
                usage={"prompt_tokens": input_tokens,
                       "completion_tokens": usage.get(
                           "output_tokens", 0)},
                latency_s=latency_ms / 1000.0, kind=kind)
        return {
            "source": "snap",
            "model": data.get("model") or self.model,
            "answers": answers,
            "usage": {"input_tokens": input_tokens,
                      "output_tokens": usage.get("output_tokens", 0)},
            "latency_ms": latency_ms,
            "attempts": attempt,
            "est_cost_usd_list": estimate_cost_usd(input_tokens),
            "authorizes": False,
        }
