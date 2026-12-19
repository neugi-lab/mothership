"""Per-device / per-user profile adaptation (Lane O).

Deterministic rules over *explicit* inputs only: device facts the host
measured (RAM, storage, screen, battery saver, network class) and user
choices the user actually made (language, verbosity, large text).
Nothing sensitive is inferred — no trait, health, or identity guessing
from indirect signals. The output is a bounded config: model tier is a
label for the host to act on (this module downloads nothing, spends
nothing), context budget and parallelism are capped by RAM, heartbeat
and curiosity budgets shrink under battery saver, and the UI density
follows screen width / large-text choice.

A profile change is a self-change like any other: the organism loop
applies it only through the held-out gate with checkpoint + rollback.
"""
import math

SCHEMA = "neugi-profile/v1"

_DEVICE_KEYS = ("ram_mb", "storage_free_mb", "screen_width_px",
                "battery_saver", "network")
_USER_KEYS = ("language", "verbosity", "large_text")
_NETWORKS = ("online", "metered", "offline")
_LANGUAGES = ("id", "en")
_VERBOSITIES = ("concise", "balanced", "detailed")


class ProfileError(ValueError):
    """A profile input was refused (fail-closed validation)."""


def _bounded_int(value, name, low, high):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) \
            or not low <= value <= high:
        raise ProfileError(
            f"{name} must be an int {low}-{high} or null")
    return value


def _bool(value, name):
    if not isinstance(value, bool):
        raise ProfileError(f"{name} must be a bool")
    return value


def _choice(value, name, choices):
    if value not in choices:
        raise ProfileError(f"{name} must be one of {choices}")
    return value


def adapt_profile(device=None, user=None, current=None):
    """Return the adapted config dict for explicit device/user input.

    Unknown keys are refused rather than silently stored: a profile is
    an auditable config, not a dumping ground for inferred traits.

    ``current`` is the running profile: fields the caller does not
    mention keep their current values (C-11 — a device-only tick
    used to reset language/verbosity/large-text/battery to
    defaults, forgetting explicit user choices). An explicit
    value always wins; ``None`` for a measured device field means
    "not measured this time", not "forget it".
    """
    # v0.6.3 P2: malformed current/device/user silently reset
    # explicit user choices (or crashed with a bare ValueError).
    if device is not None and not isinstance(device, dict):
        raise ProfileError("device must be an object")
    if user is not None and not isinstance(user, dict):
        raise ProfileError("user must be an object")
    if current is not None and not isinstance(current, dict):
        raise ProfileError("current profile must be an object")
    device = dict(device or {})
    user = dict(user or {})
    if isinstance(current, dict):
        for section in ("device", "user"):
            if current.get(section) is not None and not isinstance(
                    current.get(section), dict):
                raise ProfileError(
                    f"current.{section} must be an object")
        cur_device = current.get("device") or {}
        cur_user = current.get("user") or {}
        for key in _DEVICE_KEYS:
            if device.get(key) is None \
                    and cur_device.get(key) is not None:
                device[key] = cur_device[key]
        for key in _USER_KEYS:
            if key not in user and cur_user.get(key) is not None:
                user[key] = cur_user[key]
    unknown = (set(device) - set(_DEVICE_KEYS)) | \
        (set(user) - set(_USER_KEYS))
    if unknown:
        raise ProfileError(
            f"unknown profile keys refused: {sorted(unknown)}")
    ram = _bounded_int(device.get("ram_mb"), "ram_mb", 256, 1_048_576)
    storage = _bounded_int(device.get("storage_free_mb"),
                           "storage_free_mb", 0, 16_777_216)
    width = _bounded_int(device.get("screen_width_px"),
                         "screen_width_px", 240, 10_000)
    battery = _bool(device.get("battery_saver", False), "battery_saver")
    network = _choice(device.get("network", "online"), "network",
                      _NETWORKS)
    language = _choice(user.get("language", "en"), "language",
                       _LANGUAGES)
    verbosity = _choice(user.get("verbosity", "balanced"), "verbosity",
                        _VERBOSITIES)
    large_text = _bool(user.get("large_text", False), "large_text")

    # RAM tiers: conservative when unknown — an unmeasured device gets
    # the smallest budget, never an optimistic one.
    if ram is None or ram < 2048:
        tier, context, parallel = "cloud-or-tiny-local", 8192, 1
    elif ram < 4096:
        tier, context, parallel = "small-local", 16384, 1
    elif ram < 8192:
        tier, context, parallel = "medium-local", 32768, 2
    else:
        tier, context, parallel = "large-local", 65536, 4

    if storage is None:
        cache_mode = "standard"
    elif storage < 512:
        cache_mode = "minimal"
    elif storage < 4096:
        cache_mode = "standard"
    else:
        cache_mode = "ample"

    if large_text or (width is not None and width < 480):
        ui_density = "comfortable-large"
    elif width is not None and width >= 900:
        ui_density = "compact"
    else:
        ui_density = "comfortable"

    return {
        "schema": SCHEMA,
        "device": {"ram_mb": ram, "storage_free_mb": storage,
                   "screen_width_px": width,
                   "battery_saver": battery, "network": network},
        "user": {"language": language, "verbosity": verbosity,
                 "large_text": large_text},
        # Derived, bounded config (flat so held-out tasks and the UI
        # can read one level).
        "model_tier": tier,
        "context_budget_tokens": context,
        "max_parallel_roles": parallel,
        "cache_mode": cache_mode,
        "ui_density": ui_density,
        "heartbeat_interval_s": 3600 if battery else 1800,
        "curiosity_budget_per_tick": 1 if battery else 3,
        # Curiosity is local-first always; offline/metered only ever
        # narrows it further. Adaptation never enables egress.
        "curiosity_mode": {"online": "local-first",
                           "metered": "metered-local-first",
                           "offline": "local-only"}[network],
        "language": language,
        "verbosity": verbosity,
        "large_text": large_text,
    }


def default_profile():
    """Conservative unmeasured-device profile (the baseline state)."""
    return adapt_profile({}, {})


def profile_diff(old, new):
    """Sorted top-level keys whose value changed (audit-friendly)."""
    old, new = old or {}, new or {}
    return sorted(k for k in set(old) | set(new)
                  if old.get(k) != new.get(k))


def context_within_ram(profile):
    """Guard: the context budget must fit the RAM tier that set it."""
    if not isinstance(profile, dict):
        return False
    ram = (profile.get("device") or {}).get("ram_mb")
    context = profile.get("context_budget_tokens")
    if isinstance(context, bool) or not isinstance(context, int) \
            or context <= 0:
        return False
    if ram is not None and (isinstance(ram, bool)
                            or not isinstance(ram, int)
                            or not math.isfinite(ram)):
        return False
    try:
        cap = adapt_profile({"ram_mb": ram}, {})[
            "context_budget_tokens"]
    except ProfileError:
        return False
    return context <= cap
