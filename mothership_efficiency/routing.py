"""Declarative per-role / per-task model routing (Stage 5).

The red line, enforced in code, not in prose:

* Core brain: SubQ Savant giant context + Snap reflex. The four
  mothership roles (planner, executor, reviewer, critic) and
  every giant-context / long-horizon task run whole on that core
  brain in one context. No user config can route them to a
  small-helper tier; a config that tries is rejected fail-closed.
  Kilo keyless helps only the multimodal sense layer; it is not
  the core brain. NIM is an explicit alternative on the user's
  own key. Live core runs need the user's own SUBQ_API_KEY;
  offline demo/ingest/scan need no key. Local models are a
  privacy opt-in, never forced at the cost of capability or UX.
* Only small, read-only, self-contained helper tasks (classify a short
  text, summarise a short text, mechanically check one citation,
  suggest a title, triage a short report) may go to a small free
  model, and only when the ENTIRE input fits the small-task budget.
  Routing never truncates a big context to make it fit: oversize
  input goes to Savant whole, or the caller is told it does not fit.
* Doubt routes to the core brain (Savant by default):
  unknown task kind, unknown role, missing or invalid config
  values, and any explicit long-horizon flag all land there
  whole, with the reason recorded.

Routing is declarative and user-owned (Continue-style): a JSON config
names the provider/model per small-task kind and the budget caps.
Defaults are safe without any config file.
"""
import json
import math
import pathlib

# The four core roles share one giant core-brain context (Savant
# by default). Never routable to the small-helper tier.
CORE_ROLES = ("planner", "executor", "reviewer", "critic")
# Task kinds that are giant / long-horizon by definition.
GIANT_KINDS = ("fix", "plan", "execute", "review", "critique",
               "consensus", "multimodal", "multilingual", "audit",
               "long_horizon", "giant")
# Small read-only helper kinds eligible for a small free model.
SMALL_KINDS = ("classify", "summarize_short", "citation_check",
               "title", "triage_short")

PROVIDERS = {
    # Proven live from this codebase: keyless, cost 0 reported in
    # usage, OpenAI-compatible. Model is a router alias; the actual
    # served model is recorded per call from the response.
    "kilo": {
        "base_url": "https://ai-gateway.kilo.ai/api/v1",
        "model": "kilo-auto/free",
        "key_env": None,          # keyless
        "free": True,
        "temperature": 0,
    },
    # NVIDIA NIM: advanced opt-in only, needs the user's own key.
    # Never a default; never silently used without explicit config.
    "nim": {
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "meta/llama-3.1-8b-instruct",
        "key_env": "NVIDIA_API_KEY",
        "free": True,
        "temperature": 0,
    },
    # SubQ Savant: the core brain, on the user's own key for live
    # runs. Offline demo/ingest/scan need no key. Live-measured
    # 2026-12-15 (three-POV review): model "savant" 404s
    # model_not_found and temperature 0 is rejected HTTP 400
    # ("temperature must be 1"); the registered model is
    # "subq-savant-latest" at temperature 1, same as the harness
    # and Frigate agent paths.
    "savant": {
        "base_url": "https://api.subq.ai/v1",
        "model": "subq-savant-latest",
        "key_env": "SUBQ_API_KEY",
        "free": False,
        "temperature": 1,
    },
}

DEFAULT_CONFIG = {
    # Core brain for roles/giant/doubt: Savant + Snap reflex.
    # Kilo keyless is only the multimodal sense helper.
    "core_provider": "savant",
    "core_model": None,             # None -> provider default
    "small_provider": "savant",
    "small_model": None,            # None -> provider default
    # A small task must fit ENTIRELY in this many input characters.
    # Oversize is never truncated; it routes to Savant whole.
    "small_max_input_chars": 8000,
    "small_max_output_tokens": 512,
    # Per-kind pin: {"classify": "savant"} keeps a helper on the
    # core brain; {"fix": "kilo"} explicitly re-pins the core.
    "pin": {},
    # Budget caps for the meter (None = no cap set by the user).
    "budget_tokens": None,
    "budget_cost_usd": None,
    # Price used ONLY for labelled cost estimates when the provider
    # does not report a cost. None = cost unknown, shown as unknown.
    "price_per_1k_tokens_usd": None,
    "budget_action": "warn",        # "warn" or "stop" (fail-closed)
}


class RoutingConfigError(ValueError):
    """Invalid routing config: fail closed, never guess."""


def validate_config(config):
    """Merge user config over defaults; reject anything unsafe.

    A config that tries to route a core role or a giant kind to
    the small-helper tier is an error, not a preference: the
    one-giant-context core is not configurable away. The core
    provider choice itself (savant default, nim/kilo explicit)
    stays user-owned.
    """
    merged = dict(DEFAULT_CONFIG)
    if config:
        unknown = set(config) - set(DEFAULT_CONFIG)
        if unknown:
            raise RoutingConfigError(
                f"unknown routing config keys: {sorted(unknown)}")
        merged.update(config)
    if merged["small_provider"] not in PROVIDERS:
        raise RoutingConfigError(
            f"unknown small_provider {merged['small_provider']!r}; "
            f"choose one of {sorted(PROVIDERS)}")
    if merged["core_provider"] not in PROVIDERS:
        raise RoutingConfigError(
            f"unknown core_provider {merged['core_provider']!r}; "
            f"choose one of {sorted(PROVIDERS)} (default "
            "'savant' is the core brain)")
    for key in ("small_max_input_chars", "small_max_output_tokens"):
        if not isinstance(merged[key], int) or merged[key] <= 0:
            raise RoutingConfigError(f"{key} must be a positive int")
    pin = merged["pin"]
    if not isinstance(pin, dict):
        raise RoutingConfigError("pin must be an object")
    for kind, target in pin.items():
        if kind in CORE_ROLES or kind in GIANT_KINDS:
            if target not in PROVIDERS:
                raise RoutingConfigError(
                    f"refusing to route core/giant task {kind!r} to "
                    f"{target!r}: the four roles and giant tasks "
                    "always run whole on the core brain (Savant "
                    "by default), never the small tier")
        elif kind not in SMALL_KINDS:
            raise RoutingConfigError(
                f"unknown task kind in pin: {kind!r}")
        elif target not in ("savant", "small", "kilo", "nim"):
            raise RoutingConfigError(
                f"pin[{kind!r}] must be 'small' or a provider "
                f"{sorted(PROVIDERS)}")
    if merged["budget_action"] not in ("warn", "stop"):
        raise RoutingConfigError("budget_action must be warn or stop")
    for key in ("budget_tokens", "budget_cost_usd",
                "price_per_1k_tokens_usd"):
        value = merged[key]
        if value is not None and (isinstance(value, bool)
                                  or not isinstance(value, (int, float))
                                  or not math.isfinite(value)
                                  or value < 0):
            raise RoutingConfigError(f"{key} must be a number >= 0")
    return merged


def load_config(path=None):
    """Load + validate a user routing config JSON (defaults if None)."""
    if path is None:
        return validate_config(None)
    try:
        text = pathlib.Path(path).expanduser().read_text(
            encoding="utf-8")
    except UnicodeDecodeError:
        raise RoutingConfigError(
            "routing config is not UTF-8 text; "
            "re-save it as UTF-8") from None
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RoutingConfigError(
            f"routing config is not valid JSON: {exc}") from None
    if not isinstance(raw, dict):
        raise RoutingConfigError("routing config must be a JSON object")
    return validate_config(raw)


def decide(kind, input_chars, config=None, role=None,
           long_horizon=False):
    """Route one task. Returns a decision dict with the reason.

    Default-safe: anything not provably small and eligible goes
    whole to the core brain, Savant by default.
    """
    cfg = validate_config(config)
    decision = {"kind": kind, "role": role,
                "input_chars": input_chars}

    def core(reason):
        pinned = cfg["pin"].get(kind)
        provider = pinned if pinned in PROVIDERS \
            else cfg["core_provider"]
        spec = PROVIDERS[provider]
        return {**decision, "provider": provider,
                "model": cfg["core_model"] or spec["model"],
                "tier": "core", "needs_key": bool(spec["key_env"]),
                "keyless": not spec["key_env"],
                "reason": reason + (
                    f" [{provider}: your own key]" if spec["key_env"]
                    else " [keyless, no setup, no key]"),
                "truncated": False}

    if role in CORE_ROLES:
        return core(
            f"core role {role!r}: four roles share one giant "
            "core-brain context (Savant by default), "
            "never routed to the small-helper tier")
    if kind in GIANT_KINDS or long_horizon:
        return core(
            "giant/long-horizon task: stays whole on the core "
            "brain (Savant by default) in one giant "
            "context, never split or truncated")
    if kind not in SMALL_KINDS:
        return core(
            f"unknown task kind {kind!r}: doubt routes to the "
            "core brain whole")
    if cfg["pin"].get(kind) in PROVIDERS:
        return core(
            f"user config pins {kind!r} to "
            f"{cfg['pin'][kind]!r} (explicit opt-in)")
    if isinstance(input_chars, bool) \
            or not isinstance(input_chars, (int, float)) \
            or not math.isfinite(input_chars) or input_chars < 0:
        return core(
            "input size is not a finite non-negative number: "
            "doubt routes to the core brain whole")
    if input_chars > cfg["small_max_input_chars"]:
        return core(
            f"input {input_chars} chars exceeds the small-task "
            f"budget {cfg['small_max_input_chars']}: routed to "
            "the core brain whole, never truncated to fit a "
            "small model")
    provider = cfg["small_provider"]
    return {**decision, "provider": provider, "tier": "small",
            "needs_key": bool(PROVIDERS[provider]["key_env"]),
            "keyless": not PROVIDERS[provider]["key_env"],
            "model": cfg["small_model"] or PROVIDERS[provider]["model"],
            "reason": (f"small read-only {kind!r} task fits the "
                       f"{cfg['small_max_input_chars']}-char budget; "
                       f"routed to small provider {provider!r}"),
            "truncated": False,
            "max_output_tokens": cfg["small_max_output_tokens"]}
