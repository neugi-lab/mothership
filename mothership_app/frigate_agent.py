"""Frigate agent run: one real Savant call behind approval.

Before this module, approving a Frigate card recorded consent
only and no model executed. Now approval of a
``frigate:agent-run`` card executes exactly one bounded SubQ
Savant chat call, and only when the user has connected their
own key (BYOK):

- the key lives in the encrypted vault as ``subq_api_key``
  under the built-in ``subq`` connector (spending scope, sole
  egress host ``api.subq.ai``); it is injected by the vault
  into the request and never returned, displayed or logged;
- no key / connector not enabled / spending scope not granted
  means no call and an honest ``not_connected`` result naming
  the exact setup steps -- never a fabricated answer;
- the prompt is the approved card detail (capped by the card
  itself); file buffer content is not sent;
- when the answer carries a ``mothership-file`` proposal
  block, the caller turns it into the same single-use
  file-write approval card chat uses (diff shown, base
  pinned); the Frigate run itself still writes nothing;
- output is capped (``MAX_OUTPUT_TOKENS``) and the provider
  usage block is recorded verbatim; cost is shown only when
  the provider reports it, otherwise "not reported";
- a 429 is a hard stop surfaced as-is, never retried.

Mock vs real is never blurred: tests inject a fake transport
and the result is labelled ``mock``; the production transport
below is the only real egress and labels results ``live``.
Snap stays the advisory reflex layer (``mothership_snap``);
Kilo stays multimodal-only. Neither is substituted here.
"""
import json
import time
import urllib.error
import urllib.request

from mothership_app.chat_transport import MOTHERSHIP_IDENTITY
from mothership_http_transport import (
    ResponseTooLarge, credential_opener, read_capped)

HOST = "api.subq.ai"
PATH = "/v1/chat/completions"
# Live-measured 2026-12-15: "savant" 404s model_not_found;
# the harness core path's model id is the available one.
MODEL = "subq-savant-latest"
CONNECTOR = "subq"
OPERATION = "frigate_agent_run"
MAX_OUTPUT_TOKENS = 1024
TIMEOUT_SECONDS = 120
ANSWER_CAP = 8000

SETUP_STEPS = (
    "Open Settings, find 'SubQ Savant + Snap (your key)'",
    "Paste your own SubQ API key once; it goes into the "
    "encrypted vault as subq_api_key and is never displayed",
    "Tick the spending scope and tap Enable",
    "Request a Frigate agent run again and approve the "
    "single-use card; one capped Savant call runs and its "
    "token usage is shown",
)

_SYSTEM = (
    "You are the Frigate agent inside NeuGI MotherShip. "
    + MOTHERSHIP_IDENTITY + " The "
    "user approved this one run. Answer the request directly "
    "and concisely. If it asks for a code or HTML change to "
    "a named file, emit the complete new file content in "
    "exactly one fenced block: ```mothership-file "
    "path=<relative/path> then the content then ```. That "
    "block becomes a file-write approval card showing the "
    "diff; nothing is written until the user approves that "
    "second card. Do not claim you edited files, ran code, "
    "or browsed anything.")


def live_transport(request):
    """Fixed real egress: https to api.subq.ai only.

    ``request`` is the vault-finished dict {method, host, path,
    headers, body}; the host/path are re-pinned here so a
    tampered spec cannot redirect the credential elsewhere.
    Redirects are refused (a redirect would carry the
    Authorization header to a new host in urllib).
    """
    if request.get("host") != HOST or request.get("path") != PATH \
            or request.get("method") != "POST":
        raise RuntimeError(
            "Frigate egress refused: only POST "
            f"https://{HOST}{PATH} is allowed")

    # Refuse every redirect (following one would carry the
    # Authorization header to a new host) and ignore proxy
    # env: one owner in mothership_http_transport. A redirect
    # now surfaces as HTTPError with its 3xx code below.
    opener = credential_opener()
    req = urllib.request.Request(
        f"https://{HOST}{PATH}",
        data=request["body"], method="POST",
        headers=request["headers"])
    try:
        with opener.open(req, timeout=TIMEOUT_SECONDS) as resp:
            return {"status": resp.status,
                    "body": read_capped(resp, 1024 * 1024)}
    except urllib.error.HTTPError as exc:
        # Body may explain (quota, bad key); cap it. It never
        # contains our key: the provider echoes errors, and the
        # vault gate refuses results carrying the secret.
        return {"status": exc.code,
                "body": exc.read(4096) if exc.fp else b""}
    except ResponseTooLarge:
        raise RuntimeError(
            "SubQ API response over 1 MiB cap; refused, no "
            "answer was produced") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"SubQ API unreachable ({exc.reason}); no answer "
            "was produced and the approval card is spent") \
            from None


def _parse_reply(raw):
    if not isinstance(raw, dict) or "status" not in raw:
        raise RuntimeError("transport returned no status")
    body = raw.get("body") or b""
    if isinstance(body, (bytes, bytearray)):
        body = bytes(body).decode("utf-8", "replace")
    status = raw["status"]
    if status == 429:
        raise RuntimeError(
            "SubQ API HTTP 429 (rate limit / quota): hard "
            "stop, not retried; the approval card is spent")
    if status != 200:
        raise RuntimeError(
            f"SubQ API HTTP {status}: {body[:300]}")
    try:
        data = json.loads(body)
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError(
            "SubQ API returned an unreadable reply") from None
    if not isinstance(content, str) or not content.strip():
        raise RuntimeError("Savant returned an empty reply")
    usage = data.get("usage") or {}
    clean_usage = {}
    for key in ("prompt_tokens", "completion_tokens",
                "total_tokens"):
        value = usage.get(key)
        if isinstance(value, int) and not isinstance(value, bool):
            clean_usage[key] = value
    cost = usage.get("cost")
    return {
        "answer": content[:ANSWER_CAP],
        "answer_truncated": len(content) > ANSWER_CAP,
        "model": data.get("model") or MODEL,
        "usage": clean_usage,
        "cost_usd": cost if isinstance(cost, (int, float))
        and not isinstance(cost, bool) else None,
        "cost_label": "provider-reported" if isinstance(
            cost, (int, float)) and not isinstance(cost, bool)
        else "not reported by provider",
    }


def run_frigate_agent(catalog, prompt, transport=None):
    """Execute one approved Frigate run. Never raises for the
    expected refusals; returns a labelled result dict.

    ``transport=None`` means the real fixed egress. Tests pass
    a fake transport and get ``mode="mock"`` on the result.
    """
    mock = transport is not None
    base = {"mode": "mock" if mock else "live",
            "provider": "savant", "host": HOST,
            "max_output_tokens": MAX_OUTPUT_TOKENS}
    if not isinstance(prompt, str) or not prompt.strip():
        return {**base, "status": "refused",
                "detail": "empty prompt; no model called"}
    payload = json.dumps({
        # Savant rejects temperature != 1 (measured live
        # 2026-12-15: HTTP 400 unsupported_value).
        "model": MODEL, "temperature": 1,
        "max_tokens": MAX_OUTPUT_TOKENS,
        "messages": [
            {"role": "system", "content": _SYSTEM},
            {"role": "user", "content": prompt.strip()[:400]}],
    }).encode()
    started = time.monotonic()
    try:
        raw = catalog.use_secret_via_transport(
            CONNECTOR, HOST, "api",
            transport or live_transport,
            method="POST", path=PATH,
            headers={"Content-Type": "application/json"},
            body=payload, scope="spending",
            operation=OPERATION)
        reply = _parse_reply(raw)
    except Exception as exc:  # SettingsError + RuntimeError
        detail = str(exc)
        not_connected = any(marker in detail for marker in (
            "not enabled", "no key named", "was not granted",
            "no vault"))
        result = {**base,
                  "status": "not_connected" if not_connected
                  else "failed",
                  "detail": detail[:500],
                  "seconds": round(time.monotonic() - started, 3)}
        if not_connected:
            result["setup_steps"] = list(SETUP_STEPS)
            result["detail"] = (
                "No model called: " + detail[:300] +
                ". Connect your own SubQ key (BYOK) first.")
        return result
    return {**base, "status": "answered", **reply,
            "seconds": round(time.monotonic() - started, 3),
            "label": ("MOCK transport (test double): no real "
                      "model ran, no tokens spent" if mock else
                      "Live Savant call on your own SubQ key; "
                      "usage as reported by the provider")}
