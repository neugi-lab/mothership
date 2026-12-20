"""Small-model client + routed small-task runner (Stage 5).

Small read-only helper tasks run through ``run_small_task``; the
core brain (Savant by default) runs through
``core_request``. The small runner asks the router first; if the
router says core tier (core role, giant, oversize, unknown,
pinned), it refuses instead of quietly shrinking the task.
Live Savant/NIM runs use the user's own key; Kilo keyless
helps only the multimodal sense layer.

Answers pass a deterministic gate before they are trusted:
classification must be one of the allowed labels, a citation check
must agree with the verbatim substring test computed in code, and a
summary must be non-empty and shorter than its input. A small model
proposes; deterministic code disposes — same rule as the core.

Identical repeat questions are served from the content cache at zero
tokens. Prompt caching is provider-side: when the provider reports
cached prompt tokens in usage, the meter records them; we never
claim prompt-cache savings the provider did not report.

Localization: Indonesian secret-label alternatives in the
 echo-scrub regex (ID+EN security vocabulary).
"""
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.request

from mothership_http_transport import (
    ResponseTooLarge, open_credential, read_capped,
    read_capped_truncate)

from . import routing
from .cache import small_task_key

PROMPTS = {
    "classify": (
        "Classify the text below as exactly one of: bug, feature, "
        "question, other. Reply with that one word only.\n\n{text}"),
    "summarize_short": (
        "Summarise the text below in at most two sentences. Keep "
        "every number and name exactly as written.\n\n{text}"),
    "title": (
        "Suggest a short title (at most eight words) for the text "
        "below. Reply with the title only.\n\n{text}"),
    "triage_short": (
        "Triage the report below. Reply with exactly one of: "
        "urgent, normal, low. One word only.\n\n{text}"),
    "citation_check": (
        "Does the quote below appear word-for-word in the source "
        "below? Reply with exactly one word: yes or no.\n\n"
        "SOURCE:\n{source}\n\nQUOTE:\n{quote}"),
}

LABELS = {
    "classify": ("bug", "feature", "question", "other"),
    "triage_short": ("urgent", "normal", "low"),
    "citation_check": ("yes", "no"),
}


class SmallTaskRefused(RuntimeError):
    """Router sent this task to the core tier; small path refuses."""


class ProviderError(RuntimeError):
    """Structured provider failure (Turn 3 P1-5).

    A disconnect, timeout, or provider HTTP error is reported
    as data, never a raw traceback: stable type/title, honest
    retryable flag, the phase that failed (connect/read/http),
    and how many attempts were made. Detail carries no key and
    no internal stack. Transient failures are retried once
    inside the request helpers before this is raised."""

    def __init__(self, provider, phase, detail, retryable,
                 attempts=1, status=502):
        super().__init__(detail)
        self.structured = {
            "type": "urn:mothership:provider-error",
            "title": "Provider request failed",
            "status": status,
            "detail": detail,
            "retryable": bool(retryable),
            "phase": phase,
            "provider": provider,
            "attempts": attempts,
        }


_ECHO_MORPHEMES = {
    "api_key", "apikey", "secret", "secrets", "token",
    "tokens", "password", "passwd", "passphrase", "auth",
    "credential", "credentials", "kredensial", "private_key",
    "access_key", "signing_key", "session", "cookie",
    "pin", "otp", "rahasia", "senha", "authorization",
    "sandi", "kunci", "laluan", "pwd", "cvv", "cvc",
}
_ECHO_RE = re.compile(
    r"(?i)" +
    r"(?<![\w-])\\?[\"']?(?P<key>[\w-]{2,60})\\?[\"']?"
    r"(?:\s+(?:saya|kami|kita|anda|dia|mereka|akun|utama|kantor|"
    r"masuk|verifikasi|akses|my|the|actual|real|asli|sebenarnya)){0,3}"
    r"\s*(?P<sep>(?:[:=]\s*)?(?:is|was|were|adalah|ialah|yaitu|"
    r"yakni|merupakan|menjadi|equals?|é)\s*[:=]?|[:=]|->|=>)\s*"
    r"(?P<val>\[[^\]]*\]|\\?\"[^\"]*\\?\"|\\?'[^']*\\?'|[^\s,;}\]]+)")
_ECHO_GUARD = {"required", "missing", "empty", "invalid",
               "expired", "changed", "reset", "none",
               "null", "[redacted]", "strong", "weak", "valid",
               "active", "safe", "public", "verified", "correct",
               "healthy", "available", "locked", "aman", "benar",
               "aktif", "sehat"}


def _echo_key_is_secret(key):
    low = key.lower()
    parts = re.split(r"[_-]", low)
    if parts[-1] in ("count", "length", "policy", "format",
                     "version", "total", "size",
                     "limit", "min", "max", "type", "status"):
        return False
    if any(part in _ECHO_MORPHEMES for part in parts):
        return True
    joined = low.replace("-", "_")
    if joined.endswith("_key") or joined in ("authorization",):
        return True
    if any(m in joined for m in (
            "api_key", "private_key", "access_key",
            "signing_key")):
        return True
    return any(
        part.startswith(("secret", "password", "passwd",
                         "passphrase", "credential",
                         "kredensial"))
        for part in parts)


def scrub_secret_echo(text):
    """Generic key=value secret echo scrub (Turn 5.2):
    any secret-morpheme key redacts its value, whatever
    its shape. Component binding keeps shipping/author."""
    def repl(m):
        if not _echo_key_is_secret(m.group("key")):
            # Quoted detail value may itself carry an echo:
            # rescan its inner text instead of consuming it.
            val = m.group("val")
            stripped = val.strip("\\")
            if len(stripped) > 2 and stripped[0] in "\"'":
                inner = scrub_secret_echo(stripped[1:-1])
                if inner != stripped[1:-1]:
                    head = m.group(0)[:m.start("val") - m.start()]
                    return head + stripped[0] + inner + stripped[-1]
            return m.group(0)
        val = m.group("val").strip("\"'")
        if val.lower() in _ECHO_GUARD or val.lower() in (
                "kata","istilah","sebutan","topik","alat","kode",
                "singkatan","kombinasi","deretan","susunan","umum",
                "pembahasan","diskusi","nomor"):
            return m.group(0)
            return m.group(0)
        sep=m.group("sep");return m.group("key") + (" "+sep+" " if sep.isalpha() else sep) + "[REDACTED]"

    norm = str(text or "").replace('\\"', '"').replace("\\'", "'")
    _v089_benign_echo = bool(re.search(
        r"(?i)\b(?:pembahasan|diskusi|topik|contoh|example)\b|"
        r"\b(?:password|token|secret|pin|sandi|kunci|rahasia)\b[^.!?\n]{0,30}?"
        r"\b(?:adalah|ialah|yaitu|is|merupakan)\s+"
        r"(?:kata|istilah|sebutan|topik|alat|kode|singkatan|kombinasi|deretan|susunan)\b|"
        r"<your[-_]|YOUR_[A-Z_]+|\$\{|\{\{|placeholder|"
        r"\bpassword\s+harus\s+diganti\b", norm))
    try:
        from injection_defense import redact_secrets as _v089_pre
        norm = _v089_pre(norm)
    except Exception:
        pass
    def phrase(m):
        if m.group(3).lower() in _ECHO_GUARD or m.group(3).lower() in (
                "kata","istilah","sebutan","topik","alat","kode",
                "singkatan","kombinasi","deretan","susunan"):
            return m.group(0)
        return m.group(1) + m.group(2) + "[REDACTED]"
    norm = norm if _v089_benign_echo else re.sub(
        r"(?i)\b(password|passwd|passphrase|secret(?:\s+key)?|"
        r"token(?:nya)?|auth|credential|kredensial|sandi|kunci|"
        r"rahasia|senha|api(?:[_\-]|\s+)?key|authorization)"
        r"((?:\s+(?:saya|kami|akun|utama|masuk|verifikasi|akses|baru|for|staging|\(staging\)))*"
        r"\s*(?:[:=]\s*)?(?:is\s+equal\s+to|set\s+to|is|was|were|adalah|ialah|yaitu|yakni|berupa|"
        r"merupakan|menjadi|equals?|[:=]|->)\s*[:=]?\s*[\"']?)"
        r"([^\s\",;}\]]{3,}(?:[ ,]+[\"']?(?![A-Za-z0-9_\\-]*(?:secret|token|password|api[_\\-]?key)[A-Za-z0-9_\\-]*\s*[:=])[A-Za-z0-9+/=_\\-]{3,}[\"']?)?)", phrase, norm)
    out = norm if _v089_benign_echo else _ECHO_RE.sub(repl, norm)
    out = re.sub(r"(?i)(authorization\s*(?:is|adalah|[:=])\s*"
                 r"\[REDACTED\]\s+)[A-Za-z0-9._~+/=-]{4,}",
                 r"\1[REDACTED]", out)
    # v0.8.9: echo lane must not diverge from canon redactor
    # (qualifier chains, connectors, encoded labels, chunkjoin).
    try:
        from injection_defense import redact_secrets as _v089_echo
        out = _v089_echo(out)
    except Exception:
        pass
    return out


def _scrub_detail(detail, key=""):
    """Provider/proxy error text must never echo the key
    back into logs (Turn 5.1/5.2 secret-echo P1)."""
    text = str(detail or "")
    if key:
        text = text.replace(key, "[REDACTED]")
    text = re.sub(
        r"(?i)(bearer\s+)[A-Za-z0-9._~+/=-]{8,}",
        r"\1[REDACTED]", text)
    return scrub_secret_echo(text)


def provider_temperature(provider, spec=None):
    """Sampling temperature the provider actually accepts.

    Per-provider, never a global constant: SubQ Savant rejects
    temperature != 1 (live HTTP 400, 2026-12-15), Kilo/NIM take
    the deterministic 0. Unknown spec falls back by provider
    name so a stale spec cannot reintroduce the 400.
    """
    spec = spec if spec is not None else routing.PROVIDERS[provider]
    if "temperature" in spec:
        return spec["temperature"]
    return 1 if provider == "savant" else 0


def build_prompt(kind, text=None, source=None, quote=None):
    if kind == "citation_check":
        return PROMPTS[kind].format(source=source or "",
                                    quote=quote or "")
    return PROMPTS[kind].format(text=text or "")


def gate_small_answer(kind, answer, text=None, source=None, quote=None):
    """Deterministic gate. Returns (ok, normalised, reasons)."""
    reasons = []
    cleaned = (answer or "").strip()
    if not cleaned:
        return False, "", ["empty answer"]
    if kind in LABELS:
        label = cleaned.lower().strip(".!\"' ")
        # Accept a label embedded in a short reply, reject ambiguity.
        found = [word for word in LABELS[kind]
                 if word in label.split() or label == word]
        if len(found) != 1:
            return False, cleaned, [
                f"answer {cleaned!r} is not exactly one of "
                f"{LABELS[kind]}"]
        label = found[0]
        if kind == "citation_check":
            if not (quote or "").strip():
                return False, label, ["empty quote proves nothing"]
            # Mechanical truth computed in code; model must agree.
            truth = "yes" if (quote or "") in (source or "") else "no"
            if label != truth:
                return False, label, [
                    f"model said {label!r} but the verbatim "
                    f"substring test says {truth!r}"]
        return True, label, reasons
    if kind == "summarize_short":
        if text and len(cleaned) >= len(text):
            reasons.append("summary is not shorter than its input")
            return False, cleaned, reasons
        # Numbers in a summary must come from the source: an
        # invented figure is a hallucination the gate can catch
        # mechanically (v0.5.9 P2).
        if text:
            invented = [n for n in re.findall(r"\d[\d.,]*", cleaned)
                        if n.rstrip(".,") not in text]
            if invented:
                return False, cleaned, [
                    f"summary numbers not in source: {invented}"]
        return True, cleaned, reasons
    if kind == "title":
        if len(cleaned.split()) > 12:
            return False, cleaned, ["title longer than 12 words"]
        return True, cleaned, reasons
    return False, cleaned, [f"unknown small kind {kind!r}"]


def small_request(provider, model, prompt, max_tokens=512,
                  timeout=180, attempts=2):
    """One OpenAI-compatible chat call to a small provider.

    Transient disconnects/timeouts and HTTP 429/5xx retry once
    (attempts total); a final failure raises ProviderError
    with structured detail, never a raw traceback (P1-5)."""
    spec = routing.PROVIDERS[provider]
    headers = {"Content-Type": "application/json"}
    key = ""
    if spec["key_env"]:
        key = os.environ.get(spec["key_env"], "").strip()
        if not key:
            raise RuntimeError(
                f"provider {provider!r} needs your own key "
                f"in {spec['key_env']}; refusing to call "
                "without it. Offline demo/ingest/scan need "
                "no key")
        headers["Authorization"] = "Bearer " + key
    payload = {"model": model,
               "temperature": provider_temperature(provider, spec),
               "max_tokens": max(256, max_tokens),
               "messages": [{"role": "user", "content": prompt}]}
    started = time.monotonic()
    last_error = None
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(
            spec["base_url"] + "/chat/completions",
            data=json.dumps(payload).encode(), method="POST",
            headers=headers)
        try:
            # Credential leg: no redirects (Authorization
            # would ride along), no proxy env, capped body
            # (mothership_http_transport, one owner).
            with open_credential(
                    request, timeout=timeout) as resp:
                data = json.loads(read_capped(
                    resp, 4 * 1024 * 1024))
            content = data["choices"][0]["message"]["content"] or ""
            return {"content": content,
                    "usage": data.get("usage") or {},
                    "model": data.get("model") or model,
                    "duration_s": round(
                        time.monotonic() - started, 2),
                    "attempts": attempt}
        except urllib.error.HTTPError as exc:
            try:
                detail = _scrub_detail(
                    read_capped_truncate(exc).decode(
                        "utf-8", errors="replace"), key)[:300]
            except Exception:
                # A body read that raises is still a
                # structured provider error, never raw.
                detail = ""
            retryable = exc.code == 429 or exc.code >= 500
            last_error = ProviderError(
                provider, "http",
                f"{provider} API HTTP {exc.code}: {detail}",
                retryable, attempt,
                status=exc.code if 400 <= exc.code < 600 else 502)
            if not retryable:
                raise last_error from None
        except (urllib.error.URLError, ConnectionError,
                TimeoutError, http.client.HTTPException,
                ResponseTooLarge,
                json.JSONDecodeError, KeyError, IndexError,
                TypeError, AttributeError) as exc:
            phase = "connect" if isinstance(
                exc, urllib.error.URLError) else "read"
            last_error = ProviderError(
                provider, phase,
                f"{provider} API unreachable or disconnected "
                f"during {phase} ({type(exc).__name__}); "
                "check your connection and retry",
                True, attempt)
        if attempt < attempts:
            time.sleep(0.2 * attempt)
    raise last_error from None

def core_request(provider, model, prompt, max_tokens=8192,
                 timeout=600, attempts=2, image_parts=None):
    """One core-brain chat call (giant task, whole, untruncated).

    The default core provider is Savant, reached with the
    user's own key from the environment. A keyless provider
    sends no Authorization header and reads no key. A missing
    key is a configuration error and raises a plain
    RuntimeError before any call. Every transport, HTTP,
    unreadable, or empty-reply failure raises a structured
    ProviderError (phase connect/read/http, honest retryable
    flag, accurate attempts); transient failures (disconnect,
    timeout, HTTP 429/5xx, empty/unreadable reply) retry once
    by default, a non-transient 4xx never retries (Turn 5).
    Streaming SSE is parsed when offered; a plain JSON reply is
    accepted too. max_tokens is floored at 256 (Kilo reasoning
    models return empty content below that in testing).
    """
    spec = routing.PROVIDERS[provider]
    headers = {"Content-Type": "application/json"}
    key = ""
    if spec["key_env"]:
        key = os.environ.get(spec["key_env"], "").strip()
        if not key:
            raise RuntimeError(
                f"{provider} needs your own key in "
                f"{spec['key_env']} for live runs; offline "
                "demo/ingest/scan need no key")
        headers["Authorization"] = "Bearer " + key
    content = prompt
    if image_parts:
        content = [{"type": "text", "text": prompt}] \
            + list(image_parts)
    payload = {"model": model,
               "temperature": provider_temperature(provider, spec),
               "max_tokens": max(256, int(max_tokens)),
               "stream": True,
               "stream_options": {"include_usage": True},
               "messages": [{"role": "user", "content": content}]}
    attempts = max(1, int(attempts))
    started = time.monotonic()
    last_error = None
    for attempt in range(1, attempts + 1):
        request = urllib.request.Request(
            spec["base_url"] + "/chat/completions",
            data=json.dumps(payload).encode(), method="POST",
            headers=headers)
        try:
            response = open_credential(
                request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            try:
                detail = _scrub_detail(
                    read_capped_truncate(exc).decode(
                        "utf-8", errors="replace"), key)[:300]
            except Exception:
                detail = ""
            retryable = exc.code == 429 or exc.code >= 500
            last_error = ProviderError(
                provider, "http",
                f"the {'keyless ' if not spec['key_env'] else ''}"
                f"{provider} brain returned HTTP {exc.code}: "
                f"{detail}. Try again in a moment, or use "
                "--mock-plan for a fully offline run",
                retryable, attempt,
                status=exc.code if 400 <= exc.code < 600 else 502)
            if not retryable:
                raise last_error from None
        except urllib.error.URLError as exc:
            last_error = ProviderError(
                provider, "connect",
                f"the {'keyless ' if not spec['key_env'] else ''}"
                f"{provider} brain is unreachable "
                f"({_scrub_detail(exc.reason, key)}). "
                "Check your connection and "
                "try again, or use --mock-plan for a fully "
                "offline run",
                True, attempt)
        except (ConnectionError, TimeoutError, OSError,
                http.client.HTTPException) as exc:
            last_error = ProviderError(
                provider, "connect",
                f"the {provider} brain disconnected while "
                f"connecting ({type(exc).__name__}); try "
                "again, or use --mock-plan for a fully "
                "offline run",
                True, attempt)
        else:
            parts, usage, resp_model, finish = [], {}, None, None
            saw_done = False
            try:
                with response as resp:
                    # SSE for a giant-context reply is big
                    # but not unbounded: 32 MiB fail-closed.
                    body = read_capped(
                        resp, 32 * 1024 * 1024).decode(
                            "utf-8", errors="replace")
            except (urllib.error.URLError, ConnectionError,
                    TimeoutError, OSError, ResponseTooLarge,
                    http.client.HTTPException) as exc:
                last_error = ProviderError(
                    provider, "read",
                    f"the {provider} brain disconnected while "
                    f"replying ({type(exc).__name__}); try "
                    "again, or use --mock-plan for a fully "
                    "offline run",
                    True, attempt)
            else:
                unreadable = False
                if body.lstrip().startswith("{"):
                    try:
                        data = json.loads(body)
                        choice = (data.get("choices")
                                  or [{}])[0]
                        content_part = (
                            (choice.get("message") or {})
                            .get("content") or "")
                        if not isinstance(content_part, str):
                            raise TypeError("content not text")
                        parts.append(content_part)
                        usage = data.get("usage") or {}
                        resp_model = data.get("model")
                        finish = choice.get("finish_reason")
                    except (json.JSONDecodeError, ValueError,
                            AttributeError, TypeError,
                            IndexError, KeyError):
                        unreadable = True
                else:
                    sse_broken = False
                    for line in body.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        if not line.startswith("data:"):
                            if parts or saw_done:
                                sse_broken = True
                            continue
                        chunk_text = line[5:].strip()
                        if chunk_text == "[DONE]":
                            saw_done = True
                            continue
                        if saw_done:
                            sse_broken = True
                            continue
                        try:
                            chunk = json.loads(chunk_text)
                        except (json.JSONDecodeError,
                                ValueError):
                            # Malformed chunk after partial
                            # content is a structured
                            # retryable error, never a
                            # silent partial success.
                            sse_broken = True
                            continue
                        if not isinstance(chunk, dict):
                            sse_broken = True
                            continue
                        if chunk.get("error") or \
                                chunk.get("type") == "error":
                            sse_broken = True
                            continue
                        if chunk.get("usage"):
                            usage = chunk["usage"]
                        if chunk.get("model"):
                            resp_model = chunk["model"]
                        for choice in chunk.get(
                                "choices") or []:
                            if not isinstance(choice, dict):
                                continue
                            delta = choice.get("delta") or {}
                            if isinstance(delta, dict) \
                                    and delta.get("content"):
                                parts.append(delta["content"])
                            if choice.get("finish_reason"):
                                finish = choice[
                                    "finish_reason"]
                content = "".join(
                    part for part in parts
                    if isinstance(part, str))
                if key and key in content:
                    # Provider echoing our own key back in SSE
                    # content is never a legitimate answer.
                    content = content.replace(
                        key, "[REDACTED]")
                if sse_broken if not body.lstrip().startswith(
                        "{") else False:
                    last_error = ProviderError(
                        provider, "read",
                        f"{provider} brain stream broke "
                        "mid-reply (malformed or error "
                        "event after partial content); "
                        "try again, or use --mock-plan "
                        "for a fully offline run",
                        True, attempt)
                elif unreadable:
                    last_error = ProviderError(
                        provider, "read",
                        f"{provider} brain returned an "
                        "unreadable reply; please try again, "
                        "or use --mock-plan for a fully "
                        "offline run",
                        True, attempt)
                elif content.strip() and finish is None \
                        and not saw_done and \
                        not body.lstrip().startswith("{"):
                    # Clean-EOF truncated SSE is a disconnect,
                    # not a complete plan (Turn 5.1 P1).
                    last_error = ProviderError(
                        provider, "read",
                        f"{provider} brain stream ended "
                        "incomplete (no finish_reason, no "
                        "[DONE]); try again, or use "
                        "--mock-plan for a fully offline run",
                        True, attempt)
                elif not content.strip():
                    last_error = ProviderError(
                        provider, "read",
                        f"{provider} brain returned an empty "
                        f"reply (finish_reason={finish}); "
                        "try again, or use --mock-plan for "
                        "a fully offline run",
                        True, attempt)
                else:
                    return {"content": content, "usage": usage,
                            "model": resp_model or model,
                            "provider": provider,
                            "keyless": not spec["key_env"],
                            "finish_reason": finish,
                            "attempts": attempt,
                            "duration_s": round(
                                time.monotonic() - started, 2)}
        if attempt < attempts:
            time.sleep(0.2 * attempt)
    raise last_error from None


def run_small_task(kind, text=None, source=None, quote=None,
                   config=None, cache=None, meter=None, role="helper",
                   live=True, request_fn=None):
    """Route + (cache | call) + gate one small task. Returns a record.

    Raises SmallTaskRefused when the router sends the task to the
    core tier: the small path never truncates or splits a giant
    task to fit, even when both tiers are Kilo keyless.
    """
    prompt = build_prompt(kind, text=text, source=source, quote=quote)
    decision = routing.decide(kind, len(prompt), config=config,
                              role=role)
    if decision.get("tier") != "small":
        raise SmallTaskRefused(
            f"routed to the core brain ({decision['reason']}); "
            "use the giant-context core path, this task was "
            "not shrunk to fit the small tier")
    record = {"kind": kind, "decision": decision}
    if not live:
        record.update({"answer": None, "gate_ok": None,
                       "cache_hit": False,
                       "note": "dry run: no model called, "
                               "cache not consulted"})
        return record
    key = small_task_key(decision["provider"], decision["model"],
                         prompt)
    if cache is not None:
        cached = cache.get("small-task", key)
        if cached is not None:
            # Cache is untrusted storage (hash, no HMAC): re-gate
            # the answer and never let it overwrite kind/decision
            # identity fields (v0.5.9 P1-4).
            ok, normalised, reasons = gate_small_answer(
                kind, cached.get("raw_answer") or cached.get("answer"),
                text=text, source=source, quote=quote)
            if not ok:
                cached = None
            else:
                record.update({
                    "answer": normalised,
                    "raw_answer": cached.get("raw_answer"),
                    "gate_ok": True, "gate_reasons": reasons,
                    "model": cached.get("model", decision["model"]),
                    "usage": cached.get("usage") or {},
                    "latency_s": cached.get("latency_s")})
                record["cache_hit"] = True
                if meter is not None:
                    meter.record(role, decision["provider"],
                                 record["model"], usage={},
                                 latency_s=0.0, cache_hit=True,
                                 kind=kind)
                return record
            # Poisoned/stale cache entry: fall through to a real
            # call instead of serving a gate-failing answer.
    if meter is not None:
        meter.check_before_call()
    call = request_fn or small_request
    raw = call(decision["provider"], decision["model"], prompt,
               max_tokens=decision["max_output_tokens"])
    if meter is not None:
        meter.record(role, decision["provider"], raw["model"],
                     usage=raw["usage"], latency_s=raw["duration_s"],
                     kind=kind)
    if not (raw["content"] or "").strip():
        # Measured 2026-12-13: free reasoning models can spend the
        # whole output budget on reasoning and return empty content.
        # One retry with double budget; both calls are metered and
        # the empty first attempt is recorded, never hidden.
        first = raw
        raw = call(decision["provider"], decision["model"], prompt,
                   max_tokens=decision["max_output_tokens"] * 2)
        if meter is not None:
            meter.record(role, decision["provider"], raw["model"],
                         usage=raw["usage"],
                         latency_s=raw["duration_s"], kind=kind)
        raw = {**raw,
               "usage": {
                   "prompt_tokens": (first["usage"].get(
                       "prompt_tokens", 0)
                       + raw["usage"].get("prompt_tokens", 0)),
                   "completion_tokens": (first["usage"].get(
                       "completion_tokens", 0)
                       + raw["usage"].get("completion_tokens", 0)),
                   "total_tokens": (first["usage"].get(
                       "total_tokens", 0)
                       + raw["usage"].get("total_tokens", 0)),
                   "cost": (first["usage"].get("cost", 0)
                            + raw["usage"].get("cost", 0))
                   if "cost" in first["usage"]
                   or "cost" in raw["usage"] else None},
               "duration_s": round(first["duration_s"]
                                   + raw["duration_s"], 2),
               "retried_after_empty": True}
    ok, normalised, reasons = gate_small_answer(
        kind, raw["content"], text=text, source=source, quote=quote)
    record.update({
        "answer": normalised, "raw_answer": raw["content"],
        "gate_ok": ok, "gate_reasons": reasons,
        "model": raw["model"], "usage": raw["usage"],
        "latency_s": raw["duration_s"], "cache_hit": False,
        "retried_after_empty": bool(raw.get("retried_after_empty")),
    })
    if cache is not None and ok:
        # Only gate-passing answers are cached; a failed answer is
        # never replayed as if it were good.
        cache.put("small-task", key, {
            "answer": normalised, "raw_answer": raw["content"],
            "gate_ok": ok, "gate_reasons": reasons,
            "model": raw["model"], "usage": raw["usage"],
            "latency_s": raw["duration_s"]})
    return record
