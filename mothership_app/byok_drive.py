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
cloud endpoints are deliberately not drivable: they need a
human-approved host-pinning flow (custom-connector quarantine
shape), not a settings text field. The one self-hosted shape
that IS drivable is a model server on this machine only
(loopback, born disabled, keyless by default), implemented
in the local-model section at the end of this module. No
live provider call was made building this lane (no spend);
the cloud path is proven with an injected mock transport
through the real vault gate, the local path against a
deterministic loopback fixture server.
"""
import json
import urllib.error
import urllib.request
from urllib.parse import urlparse

from mothership_gateway.settings import BYOK_HOSTS
from mothership_http_transport import credential_opener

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
        # No redirects, no proxy env (one owner:
        # mothership_http_transport).
        opener = credential_opener()
        req = urllib.request.Request(
            f"https://{config['host']}{config['path']}",
            data=request["body"], method="POST",
            headers=request["headers"])
        try:
            # No ``with``: _lines is lazy and owns closing
            # the response; exiting a with-block here would
            # close it before the first line is read (the
            # local-model fixture proved the empty stream).
            resp = opener.open(req, timeout=TIMEOUT_SECONDS)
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


# -- local model on this machine (BYOK-local lane) ----------------
# Same owner, second egress shape: an OpenAI-compatible model
# server on THIS machine only (Ollama / LM Studio style).
# Deliberately separate from the cloud allowlist above: the
# cloud path pins known provider hosts over https with a
# required vault key; the local path pins loopback only
# (settings.validate_loopback_url, re-checked at call time),
# needs no key, and is born disabled behind the
# local_model_enabled opt-in plus the Local model brain
# choice. A non-loopback URL is refused in local mode, so
# this field can never become an SSRF back door to the LAN
# or the internet. Redirects are refused and the proxy
# environment is ignored (credential_opener), so a local
# server cannot bounce the request off-machine either.
# An optional key (some local servers want one) lives in the
# vault as local_model_api_key and is released only through
# the local_model connector gate, pinned to 127.0.0.1 /
# localhost; keyless is the normal path and needs no
# connector at all.

LOCAL_CONNECTOR = "local_model"
# read_ prefix is load-bearing: the vault scope floor reads
# a bare "chat"/"models" operation name as send/write tier;
# these operations only read from a server on this machine.
LOCAL_OPERATION = "read_local_chat"
LOCAL_MODELS_OPERATION = "read_local_models"
LOCAL_DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
LOCAL_LABEL = "local model on this machine"
# Local inference can be slow to first token on modest
# hardware; the cap is generous but finite.
LOCAL_TIMEOUT_SECONDS = 300
LOCAL_PROBE_TIMEOUT_SECONDS = 5


def validate_local(base_url, model):
    """(config dict) or raise ByokError naming the fix.

    Accepts http://127.0.0.1:11434/v1 (Ollama),
    http://127.0.0.1:1234/v1 (LM Studio), localhost / ::1
    spellings, a bare host:port (the /v1 prefix is assumed),
    or a full .../chat/completions URL. Loopback only; see
    settings.validate_loopback_url for the refusal rules."""
    from mothership_gateway.settings import (
        SettingsError, validate_loopback_url)
    base = (base_url or "").strip() or LOCAL_DEFAULT_BASE_URL
    model = (model or "").strip()
    if not model or any(c.isspace() for c in model) \
            or len(model) > 200:
        raise ByokError(
            "set the local model name in Settings first "
            "(one name, no spaces, exactly as your local "
            "server lists it)")
    try:
        parsed = validate_loopback_url(base)
    except SettingsError as exc:
        raise ByokError(str(exc)) from None
    prefix = parsed["path"]
    if prefix.endswith("/chat/completions"):
        prefix = prefix[:-len("/chat/completions")]
    if not prefix:
        prefix = "/v1"
    host = parsed["host"]
    display_host = f"[{host}]" if ":" in host else host
    origin = (f"{parsed['scheme']}://{display_host}"
              f":{parsed['port']}")
    return {"host": host, "port": parsed["port"],
            "scheme": parsed["scheme"],
            "chat_path": prefix + "/chat/completions",
            "models_path": prefix + "/models",
            "model": model,
            "provider_label": LOCAL_LABEL,
            "base_url": origin + prefix}


def local_readiness(settings_get, vault_names, card):
    """Honest effective state; never a key value.

    ``can_drive`` = opt-in on + loopback config valid. No
    key is required. ``key_will_be_sent`` is true only when
    a key is stored AND the local_model connector is enabled
    with read scope AND the host is one the vault pins
    (127.0.0.1 / localhost; ::1 is keyless-only).
    ``drives_chat`` also requires the Local model brain."""
    provider = settings_get("model_provider")
    enabled_optin = bool(settings_get("local_model_enabled"))
    base_url = settings_get("local_model_base_url") or ""
    model = settings_get("local_model_model") or ""
    key_stored = "local_model_api_key" in (vault_names or [])
    connector_enabled = bool((card or {}).get("enabled"))
    granted = list((card or {}).get("granted_scopes") or [])
    config, config_error = None, None
    if model or base_url:
        try:
            config = validate_local(base_url, model)
        except ByokError as exc:
            config_error = str(exc)
    missing = []
    if not enabled_optin:
        missing.append(
            "local model opt-in is off in Settings")
    if config is None:
        missing.append(config_error or
                       "local model name not set")
    can_drive = not missing
    key_will_be_sent = bool(
        key_stored and connector_enabled
        and "read" in granted and config
        and config["host"] in ("127.0.0.1", "localhost"))
    notes = []
    if key_stored and not key_will_be_sent:
        notes.append(
            "a local_model_api_key is stored but will not "
            "be sent (connector not enabled with read "
            "scope, or the address is ::1 which is "
            "keyless-only); chat runs keyless")
    return {
        "provider": provider,
        "enabled": enabled_optin,
        "base_url": base_url, "model": model,
        "key_required": False,
        "key_stored": key_stored,
        "key_will_be_sent": key_will_be_sent,
        "connector_enabled": connector_enabled,
        "granted_scopes": granted,
        "host": config["host"] if config else None,
        "port": config["port"] if config else None,
        "can_drive": can_drive,
        "drives_chat": bool(can_drive
                            and provider == "Local model"),
        "missing": missing, "notes": notes,
        "label": (
            f"Chat uses a {LOCAL_LABEL}: {model} at "
            f"{config['base_url']} (loopback only, "
            + ("vault key sent to this machine only)"
               if key_will_be_sent else
               "no key needed, nothing leaves this "
               "machine)")
            if can_drive and provider == "Local model" else
            f"A {LOCAL_LABEL} is ready ({model} at "
            f"{config['base_url']}); choose Local model "
            "as the brain to use it"
            if can_drive else
            f"Local model is off or not ready: "
            + "; ".join(missing)
            + ". Choosing Local model blocks Savant "
              "instead of silently sending work there."),
    }


def _local_origin(config):
    host = config["host"]
    display = f"[{host}]" if ":" in host else host
    return f"{config['scheme']}://{display}:{config['port']}"


def _local_egress(config, transport=None,
                  timeout=LOCAL_TIMEOUT_SECONDS):
    """Pinned loopback egress: exact host/port/path/method.

    The request dict carries no URL, so neither the model
    nor a typed string can steer it; the origin is rebuilt
    from the validated config. Redirects refused, proxy
    environment ignored (credential_opener)."""
    def egress(request):
        if request.get("host") != config["host"] \
                or request.get("method") not in ("GET", "POST") \
                or request.get("path") not in (
                    config["chat_path"],
                    config["models_path"]):
            raise chat_transport.ChatError("generic")
        if transport is not None:
            return transport(request)
        opener = credential_opener()
        req = urllib.request.Request(
            _local_origin(config) + request["path"],
            data=request.get("body"),
            method=request["method"],
            headers=request.get("headers") or {})
        try:
            resp = opener.open(req, timeout=timeout)
            if request["method"] == "GET":
                with resp:
                    return {"status": resp.status,
                            "body": resp.read(1024 * 1024)}
            # Lazy lines own the response (see BYOK egress).
            return {"status": resp.status,
                    "lines": _lines(resp)}
        except urllib.error.HTTPError as exc:
            body = exc.read(4096) if exc.fp else b""
            return {"status": exc.code, "body": body}
        except (urllib.error.URLError, TimeoutError, OSError):
            raise chat_transport.ChatError(
                "local_unreachable", retryable=True) from None
    return egress


def _local_status_error(status, persona=None):
    # 429 stays a hard stop; the rest is one honest local
    # sentence (provider bodies never surface, and the
    # SubQ-flavoured cloud texts would be a lie here).
    if status == 429:
        return chat_transport.ChatError(
            "local_error", persona, status=status)
    return chat_transport.ChatError(
        "local_error", persona, retryable=True,
        status=status)


def probe_local(config, catalog=None, use_key=False,
                transport=None):
    """Health + model-list check; never raises for a dead
    server. Returns {reachable, models, model_present,
    label, error} with a human error, no traceback text."""
    egress = _local_egress(
        config, transport,
        timeout=LOCAL_PROBE_TIMEOUT_SECONDS)
    try:
        if use_key and catalog is not None:
            raw = catalog.use_secret(
                LOCAL_CONNECTOR, config["host"], "api",
                lambda handle: handle.request(
                    egress, method="GET",
                    path=config["models_path"],
                    headers={"Accept": "application/json"}),
                scope="read",
                operation=LOCAL_MODELS_OPERATION)
        else:
            raw = egress({
                "host": config["host"], "method": "GET",
                "path": config["models_path"],
                "headers": {"Accept": "application/json"},
                "body": None})
    except chat_transport.ChatError:
        return {"reachable": False, "models": [],
                "model_present": False,
                "error": "could not reach the local model "
                         f"server at {config['base_url']}; "
                         "is it running on this machine?",
                "label": f"{LOCAL_LABEL}: not reachable at "
                         f"{config['base_url']}"}
    except Exception:
        return {"reachable": False, "models": [],
                "model_present": False,
                "error": "the local model check failed; "
                         "the optional vault key may not "
                         "be releasable (connector enabled "
                         "with read scope?)",
                "label": f"{LOCAL_LABEL}: check failed at "
                         f"{config['base_url']}"}
    if not isinstance(raw, dict) or raw.get("status") != 200:
        status = raw.get("status") if isinstance(raw, dict) \
            else None
        return {"reachable": False, "models": [],
                "model_present": False,
                "error": "the local model server answered "
                         f"HTTP {status} for its model list; "
                         "check the address and that it "
                         "speaks the OpenAI-compatible API",
                "label": f"{LOCAL_LABEL}: model list failed "
                         f"at {config['base_url']}"}
    body = raw.get("body") or b""
    if isinstance(body, (bytes, bytearray)):
        body = bytes(body).decode("utf-8", "replace")
    try:
        data = json.loads(body)
        models = [str(item["id"])[:200]
                  for item in (data.get("data") or [])
                  if isinstance(item, dict)
                  and item.get("id")][:200]
    except (ValueError, AttributeError):
        return {"reachable": True, "models": [],
                "model_present": False,
                "error": "the local server answered but "
                         "its model list could not be read",
                "label": f"{LOCAL_LABEL}: reachable at "
                         f"{config['base_url']}, model list "
                         "unreadable"}
    present = config["model"] in models
    return {"reachable": True, "models": models,
            "model_present": present,
            "error": None if present else
            f"the server is up but does not list "
            f"{config['model']!r}; pick one of: "
            + (", ".join(models[:12]) or "(none listed)"),
            "label": f"{LOCAL_LABEL}: {config['model']} "
                     f"ready at {config['base_url']}"
                     if present else
                     f"{LOCAL_LABEL}: reachable at "
                     f"{config['base_url']}, model "
                     f"{config['model']!r} not listed"}


def live_local_stream(catalog, config, messages, persona=None,
                      transport=None, effort="default",
                      stream=True, use_key=False):
    """One capped local-model call, same typed-chunk shape
    as live_byok_stream. Streaming (SSE) and non-streaming
    (plain JSON) replies both parse through the shared
    chat_transport parser. Keyless by default; with
    ``use_key`` the optional vault key crosses the
    local_model connector gate exactly like BYOK. A dead
    server is the human local_unreachable error, never a
    traceback; 429 is a hard stop, never retried."""
    payload_dict = {
        "model": config["model"],
        "max_tokens": chat_transport.EFFORT_MAX_TOKENS.get(
            effort, chat_transport.MAX_OUTPUT_TOKENS),
        "stream": bool(stream),
        "messages": messages}
    if stream:
        payload_dict["stream_options"] = {
            "include_usage": True}
    payload = json.dumps(payload_dict).encode()
    egress = _local_egress(config, transport)

    def parse(raw):
        if not isinstance(raw, dict) or "status" not in raw:
            raise chat_transport.ChatError(
                "unreadable", persona)
        if raw["status"] != 200:
            raise _local_status_error(
                int(raw["status"]), persona)
        if "lines" in raw:
            yield from chat_transport._sse_delta_events(
                raw["lines"])
        else:
            body = raw.get("body") or b""
            if isinstance(body, (bytes, bytearray)):
                body = bytes(body).decode("utf-8", "replace")
            yield from chat_transport._sse_delta_events(
                body.splitlines(True))

    if not use_key:
        raw = egress({
            "host": config["host"], "method": "POST",
            "path": config["chat_path"],
            "headers": {"Content-Type": "application/json"},
            "body": payload})
        yield from parse(raw)
        return

    def callback(handle):
        raw = handle.request(
            egress, method="POST", path=config["chat_path"],
            headers={"Content-Type": "application/json"},
            body=payload)
        yield from chat_transport._encode_typed_chunks(
            parse(raw))

    try:
        yield from chat_transport._decode_typed_chunks(
            catalog.use_secret_stream(
                LOCAL_CONNECTOR, config["host"], "api",
                callback, scope="read",
                operation=LOCAL_OPERATION))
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
                "local_not_ready", persona) from None
        raise chat_transport.ChatError(
            "generic", persona, retryable=True) from None


# -- Kilo keyless live brain (opt-in) ---------------------------
# Explicit brain choice only: model_provider "Kilo keyless (no
# key)". Savant stays the default core brain; nothing routes to
# Kilo unless the human chose it. Pinned host+path, no key, no
# Authorization header, redirects refused via credential_opener,
# 429 is a hard stop (never retried). Prompts leave this machine
# to Kilo; the free router alias may serve varying models and
# provider logging/retention follows Kilo terms (not private).
KILO_HOST = "ai-gateway.kilo.ai"
KILO_PATH = "/api/v1/chat/completions"
KILO_MODEL = "kilo-auto/free"
KILO_LABEL = "Kilo keyless (no key)"
KILO_TIMEOUT_SECONDS = 180


def kilo_config():
    return {"host": KILO_HOST, "path": KILO_PATH,
            "model": KILO_MODEL, "provider_label": KILO_LABEL,
            "base_url": f"https://{KILO_HOST}/api/v1"}


def live_kilo_stream(config, messages, persona=None,
                     transport=None, effort="default"):
    """One capped Kilo keyless call, typed-chunk shape.

    ``transport`` is a test seam only; production egress is the
    pinned https request below. No vault key is read or sent."""
    config = config or kilo_config()
    if config.get("host") != KILO_HOST or \
            config.get("path") != KILO_PATH or \
            config.get("model") != KILO_MODEL:
        raise chat_transport.ChatError("generic", persona)
    payload = json.dumps({
        "model": KILO_MODEL, "temperature": 0,
        "max_tokens": max(256, chat_transport.EFFORT_MAX_TOKENS.get(
            effort, chat_transport.MAX_OUTPUT_TOKENS)),
        "stream": True,
        "stream_options": {"include_usage": True},
        "messages": messages}).encode()
    if transport is not None:
        raw = transport({
            "host": KILO_HOST, "method": "POST",
            "path": KILO_PATH,
            "headers": {"Content-Type": "application/json"},
            "body": payload})
        if not isinstance(raw, dict) or "status" not in raw:
            raise chat_transport.ChatError("unreadable", persona)
        if raw["status"] != 200:
            raise chat_transport.error_for_status(
                int(raw["status"]), persona)
        if "lines" in raw:
            yield from chat_transport._sse_delta_events(raw["lines"])
        else:
            body = raw.get("body") or b""
            if isinstance(body, (bytes, bytearray)):
                body = bytes(body).decode("utf-8", "replace")
            yield from chat_transport._sse_delta_events(
                body.splitlines(True))
        return
    opener = credential_opener()
    req = urllib.request.Request(
        f"https://{KILO_HOST}{KILO_PATH}", data=payload,
        method="POST",
        headers={"Content-Type": "application/json"})
    try:
        resp = opener.open(req, timeout=KILO_TIMEOUT_SECONDS)
    except urllib.error.HTTPError as exc:
        try:
            exc.read(4096)
        except Exception:  # best effort drain; status error below is authoritative
            pass
        raise chat_transport.error_for_status(
            exc.code, persona) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise chat_transport.ChatError(
            "unreachable", persona, retryable=True) from None
    yield from chat_transport._sse_delta_events(_lines(resp))
