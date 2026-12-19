"""BYOK other-model drive: OpenAI-compatible, allowlisted hosts.

Before this module BYOK was recorded-not-driving: the builtin
``byok`` connector pinned a placeholder host
(``api.byok.example``), so the vault egress gate could never
release ``byok_api_key`` to a real provider, and choosing
"Other API" only blocked Savant. This module closes that gap
without trusting a user-typed host silently:

- The only egress hosts are the fixed allowlist below (known
  OpenAI-compatible provider APIs). A typed base URL whose host
  is not on the list is refused with the list named; it is
  never sent the key. Adding a provider is a code change +
  review, exactly like the SubQ pin (``api.subq.ai``).
- The key still lives only in the vault (``byok_api_key``),
  released through ``ConnectorCatalog.use_secret_stream``
  (connector ``byok``, operation ``byok_chat``, spending
  scope) with the chunk-holdback secret-echo gate, and the
  transport re-pins host+path and refuses redirects (a
  redirect would carry Authorization to a new host).
- Temperature is omitted (several providers/models reject a
  non-default value); output is capped by effort like Savant.
- A 429 is a hard stop, never retried. Errors are the shared
  human-language chat errors; provider bodies never surface.

Honest bounds: Anthropic's native API is NOT OpenAI-compatible
(auth header + payload differ), so Claude direct is not on the
list; Claude/Gemini/etc. are reachable only through an
allowlisted OpenAI-compatible gateway (e.g. OpenRouter) or
Gemini's own OpenAI-compatible endpoint. Custom/self-hosted
endpoints are deliberately not drivable yet: they need a
human-approved host-pinning flow (custom-connector quarantine
shape), not a settings text field. No live provider call was
made building this lane (no spend); the path is proven with an
injected mock transport through the real vault gate.
"""
import json
import urllib.error
import urllib.request
from urllib.parse import urlparse

from mothership_gateway.settings import BYOK_HOSTS

from . import chat_transport

CONNECTOR = "byok"
OPERATION = "byok_chat"
TIMEOUT_SECONDS = 120

# host -> (label, default chat path when base URL has no path)
PROVIDERS = {
    "api.openai.com": ("OpenAI", "/v1/chat/completions"),
    "api.x.ai": ("xAI Grok", "/v1/chat/completions"),
    "api.deepseek.com": ("DeepSeek", "/chat/completions"),
    "generativelanguage.googleapis.com": (
        "Google Gemini (OpenAI-compatible)",
        "/v1beta/openai/chat/completions"),
    "api.groq.com": ("Groq", "/openai/v1/chat/completions"),
    "openrouter.ai": ("OpenRouter", "/api/v1/chat/completions"),
    "api.mistral.ai": ("Mistral", "/v1/chat/completions"),
    "api.together.xyz": ("Together", "/v1/chat/completions"),
}
assert tuple(PROVIDERS) == tuple(BYOK_HOSTS), (
    "BYOK allowlist drift: settings.BYOK_HOSTS is the vault "
    "egress pin and must match PROVIDERS exactly")


class ByokError(ValueError):
    """Human-readable BYOK configuration refusal."""


def validate_byok(base_url, model):
    """(config dict) or raise ByokError naming the fix.

    Accepts https://host, https://host/v1 (prefix), or a full
    .../chat/completions URL, only for allowlisted hosts, no
    credentials/query/fragment/port, no dot-segments."""
    base = (base_url or "").strip()
    model = (model or "").strip()
    if not base:
        raise ByokError(
            "set the BYOK base URL in Settings first "
            "(https://api.openai.com/v1 shape)")
    if not model or any(c.isspace() for c in model) \
            or len(model) > 200:
        raise ByokError(
            "set the BYOK model name in Settings first "
            "(one name, no spaces)")
    parsed = urlparse(base)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not host \
            or parsed.username or parsed.password \
            or parsed.query or parsed.fragment:
        raise ByokError(
            "BYOK base URL must be https://host[/path] with "
            "no credentials, query, or fragment")
    try:
        port = parsed.port
    except ValueError:
        raise ByokError("BYOK base URL port is invalid") \
            from None
    if port not in (None, 443):
        raise ByokError(
            "BYOK base URL must use the standard https port")
    if host not in PROVIDERS:
        raise ByokError(
            f"BYOK host {host!r} is not on the allowlist, so "
            "the vault will not send your key there. "
            "Allowlisted hosts: " + ", ".join(PROVIDERS) +
            ". A custom endpoint needs a future "
            "human-approved host pin, not a typed URL.")
    label, default_path = PROVIDERS[host]
    path = parsed.path.rstrip("/")
    if ".." in path.split("/") or "//" in path:
        raise ByokError("BYOK base URL path is malformed")
    if not path:
        path = default_path
    elif not path.endswith("/chat/completions"):
        path = path + "/chat/completions"
    if len(path) > 200:
        raise ByokError("BYOK base URL path is too long")
    return {"host": host, "path": path, "model": model,
            "provider_label": label,
            "base_url": f"https://{host}{path}"}


def byok_readiness(settings_get, vault_names, card):
    """Honest effective state; never a key value.

    ``can_drive`` = config valid + key stored + connector
    enabled with spending granted. ``drives_chat`` also
    requires the human to have chosen Other API as brain."""
    provider = settings_get("model_provider")
    base_url = settings_get("byok_base_url") or ""
    model = settings_get("byok_model") or ""
    key_stored = "byok_api_key" in (vault_names or [])
    enabled = bool((card or {}).get("enabled"))
    granted = list((card or {}).get("granted_scopes") or [])
    config, config_error = None, None
    if base_url or model:
        try:
            config = validate_byok(base_url, model)
        except ByokError as exc:
            config_error = str(exc)
    missing = []
    if config is None:
        missing.append(config_error or
                       "BYOK base URL + model not set")
    if not key_stored:
        missing.append("byok_api_key not in the vault")
    if not enabled:
        missing.append("BYOK connector not enabled")
    if "spending" not in granted:
        missing.append("spending scope not granted")
    can_drive = not missing
    return {
        "provider": provider,
        "default_api": "SubQ (api.subq.ai)",
        "base_url": base_url, "model": model,
        "key_stored": key_stored,
        "connector_enabled": enabled,
        "granted_scopes": granted,
        "host": config["host"] if config else None,
        "provider_label": (config["provider_label"]
                           if config else None),
        "allowlisted_hosts": list(PROVIDERS),
        "can_drive": can_drive,
        "drives_chat": bool(can_drive
                            and provider == "Other API"),
        "missing": missing,
        "label": (
            f"BYOK drives chat: {config['provider_label']} "
            f"model {model} on your own vault key "
            f"(host pinned to {config['host']})"
            if can_drive and provider == "Other API" else
            "BYOK is ready to drive chat; choose Other API "
            "as the brain to use it (default API stays SubQ "
            "Savant)" if can_drive else
            "Default API is SubQ Savant. BYOK other-model "
            "is not ready: " + "; ".join(missing) +
            ". Choosing Other API blocks Savant instead of "
            "silently sending work there."),
    }


def _pinned_transport(config, transport=None):
    """Egress that re-pins host+path; refuses redirects."""
    def egress(request):
        if request.get("host") != config["host"] \
                or request.get("path") != config["path"] \
                or request.get("method") != "POST":
            raise chat_transport.ChatError("generic")
        if transport is not None:
            return transport(request)
        opener = urllib.request.build_opener(type(
            "_NoRedirect",
            (urllib.request.HTTPRedirectHandler,),
            {"redirect_request":
             lambda self, *a, **k: None})())
        req = urllib.request.Request(
            f"https://{config['host']}{config['path']}",
            data=request["body"], method="POST",
            headers=request["headers"])
        try:
            with opener.open(req,
                             timeout=TIMEOUT_SECONDS) as resp:
                return {"status": resp.status,
                        "lines": _lines(resp)}
        except urllib.error.HTTPError as exc:
            body = exc.read(4096) if exc.fp else b""
            return {"status": exc.code, "body": body}
        except (urllib.error.URLError, TimeoutError, OSError):
            raise chat_transport.ChatError(
                "unreachable", retryable=True) from None
    return egress


def _lines(resp):
    total = 0
    try:
        while True:
            line = resp.readline(65536)
            if not line:
                break
            total += len(line)
            if total > 4 * 1024 * 1024:
                raise chat_transport.ChatError("unreadable")
            yield line
    finally:
        resp.close()


def live_byok_stream(catalog, config, messages, persona=None,
                     transport=None, effort="default"):
    """One capped BYOK call streamed through the vault gate.

    Yields typed chunks ({"thought": str} for provider
    reasoning, {"text": str} for answer) + final
    {usage, model}, same shape as
    chat_transport.live_savant_stream; typed chunks cross the
    gate marker-encoded as one text stream and are decoded
    back after it. ``transport`` is a test seam only;
    production egress is the pinned transport."""
    payload = json.dumps({
        "model": config["model"],
        "max_tokens": chat_transport.EFFORT_MAX_TOKENS.get(
            effort, chat_transport.MAX_OUTPUT_TOKENS),
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": messages}).encode()
    egress = _pinned_transport(config, transport)

    def callback(handle):
        raw = handle.request(
            egress, method="POST", path=config["path"],
            headers={"Content-Type": "application/json"},
            body=payload)
        if not isinstance(raw, dict) or "status" not in raw:
            raise chat_transport.ChatError("unreadable", persona)
        if raw["status"] != 200:
            raise chat_transport.error_for_status(
                int(raw["status"]), persona)
        if "lines" in raw:
            yield from chat_transport._encode_typed_chunks(
                chat_transport._sse_delta_events(raw["lines"]))
        else:
            body = raw.get("body") or b""
            if isinstance(body, (bytes, bytearray)):
                body = bytes(body).decode("utf-8", "replace")
            yield from chat_transport._encode_typed_chunks(
                chat_transport._sse_delta_events(
                    body.splitlines(True)))

    try:
        yield from chat_transport._decode_typed_chunks(
            catalog.use_secret_stream(
                CONNECTOR, config["host"], "api", callback,
                scope="spending", operation=OPERATION))
    except chat_transport.ChatError:
        raise
    except Exception as exc:
        detail = str(exc)
        if "contained the secret" in detail:
            raise chat_transport.ChatError(
                "generic", persona) from None
        if any(marker in detail for marker in (
                "not enabled", "no key named",
                "was not granted", "no vault",
                "unknown operation", "allowlist")):
            raise chat_transport.ChatError(
                "byok_not_ready", persona) from None
        raise chat_transport.ChatError(
            "generic", persona, retryable=True) from None
