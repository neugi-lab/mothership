"""Shared plumbing for the proactive engine (Lane J).

The engine is the machinery under the surfaces Lane H owns
(feed / ideas / goals UI): it decides when to check, what changed,
what is worth saying, and what to prepare before asking. It starts
no daemon, opens no network, and executes no external action by
itself — a host process calls ``tick()`` and does the speaking /
acting through its own gated connectors.

Fail-closed everywhere: registering schedules, hooks, watches,
notification policy, evolution schedules and answering decisions
need a verified human stamp (data provenance is never authority);
spending / public / irreversible actions always ask; every seam
with no real provider is labelled, never faked.
"""
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import json
import math

from mothership_trust._patterns import (JsonStore, PatternError, now,
                                       verify_citations)
from mothership_trust.approvals import NEVER_ALWAYS, RISKS
from mothership_trust.authority import is_human

__all__ = ["JsonStore", "PatternError", "now", "verify_citations",
           "RISKS", "NEVER_ALWAYS", "require_human", "clean",
           "finite", "sha256_text", "fingerprint", "SEAM_LABEL",
           "ENGINE_LABEL"]

SEAM_LABEL = "seam — host supplies the provider, nothing leaves " \
             "this device from this module"
ENGINE_LABEL = "decision + preparation layer only — no daemon, " \
               "host calls tick() and acts through gated connectors"


def require_human(provenance, scope, what, target=None,
                  payload=None):
    """Human gate bound to the exact action (Savant run1 P1).

    Scope alone is not approval: this helper verified only
    the stamp scope, unlike the domain/v057 helpers, so a
    stamp minted for one proactive action (hook registration,
    notification policy, evolution schedule) authorized any
    other action in the same scope. Every gate must now name
    its ``target`` and a ``payload`` describing the exact
    action; a gate that passes no binding is a programming
    error and fails closed. (The wildcard "*" break-glass
    stamp is bound to this exact action, or the caller passes
    a bound stamp factory; there is no wildcard exemption.)
    """
    if target is None or payload is None:
        raise PatternError(
            f"human gate to {what} must bind the exact action "
            "(target + payload); scope-only approval is refused")
    if not is_human(provenance, scope, target=str(target),
                    payload=payload):
        raise PatternError(
            f"human authority stamp required to {what} "
            "(bound to this exact action; claimed identity / "
            "data provenance is not authority)")


def clean(value, field, max_len=2000):
    if not isinstance(value, str) or not value.strip():
        raise PatternError(f"{field} is required")
    value = value.strip()
    if len(value) > max_len:
        raise PatternError(f"{field} exceeds {max_len} characters")
    return value


def finite(value, field, minimum=None, maximum=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise PatternError(f"{field} must be a finite number")
    value = float(value)
    if minimum is not None and value < minimum:
        raise PatternError(f"{field} must be >= {minimum}")
    if maximum is not None and value > maximum:
        raise PatternError(f"{field} must be <= {maximum}")
    return value


import contextlib as _contextlib


@_contextlib.contextmanager
def budget_lock(store):
    """Cross-instance/process lock for check-then-spend budgets.

    Audit v0.6.2 P1: the store lock only protected each put, so
    four parallel scheduler/curiosity instances each passed the
    budget check and spent 4x a cap of 1. Budget decisions now
    hold this lock (a store-adjacent file, distinct from the
    store's own lock so put() inside cannot deadlock) across
    check + spend + record.
    """
    import pathlib
    import threading
    # Accept a store or a bare path: constructors serialise on
    # the same lock before the store object exists (v0.6.3: a
    # parallel constructor read the store between a writer's
    # file replace and anchor write and reported false tamper).
    raw = pathlib.Path(getattr(store, "path", store))
    lock_path = raw.with_suffix(raw.suffix + ".budget.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    # Reentrant per thread: a host seam that calls back into the
    # same budget (reentrancy probe) must reach the inner guard,
    # not deadlock on its own flock.
    held = getattr(budget_lock, "_held", None)
    if held is None:
        held = budget_lock._held = {}
    key = (threading.get_ident(), str(lock_path))
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    with open(lock_path, "a+", encoding="utf-8", newline="\n") as lock:
        flock_exclusive(lock)
        held[key] = 1
        try:
            yield
        finally:
            held.pop(key, None)


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(value):
    """Stable fingerprint of JSON-able state (dedup / delta keys)."""
    try:
        blob = json.dumps(value, sort_keys=True, default=str)
    except (TypeError, ValueError) as exc:
        raise PatternError(f"state is not fingerprintable: {exc}")
    return hashlib.sha256(blob.encode()).hexdigest()


# -- timestamp clamping (v0.5.8 P1-6) ------------------------------
# Host-supplied ts is simulation-friendly, but a caller who can
# fill ts must not reset budgets/rate limits by jumping it. The
# first timestamp establishes the store baseline; afterwards the
# effective time is monotonic per store and may advance at most
# (real wall time elapsed since the previous call + skew).
TS_SKEW_SECONDS = 3600.0


def clamp_ts(at, previous_at, previous_wall, wall_now=None):
    import time as _time
    wall_now = _time.time() if wall_now is None else wall_now
    if previous_at is None:
        return float(at), wall_now
    max_advance = max(0.0, wall_now - (previous_wall or wall_now)) \
        + TS_SKEW_SECONDS
    effective = min(max(float(at), float(previous_at)),
                    float(previous_at) + max_advance)
    return effective, wall_now


def effective_ts(ts, clock, previous_at, previous_wall):
    """Decision time for budget/schedule gates (C-13).

    A host-injected ``clock`` is authoritative: caller ``ts`` is
    audit metadata and can never move a budget window. Without a
    clock, caller ts is clamped exactly like notifications/hooks
    (monotonic per store, advance at most real wall elapsed +
    skew), so jumping ts a day spends nothing. Returns
    (effective_at, wall_at_to_persist).
    """
    import time as _time
    wall_now = _time.time()
    if clock is not None:
        at = float(clock())
        if not math.isfinite(at):
            raise PatternError("host clock returned non-finite time")
        return at, wall_now
    return clamp_ts(now(ts), previous_at, previous_wall,
                    wall_now=wall_now)


def previous_stamp(items, *fields):
    """(latest timestamp, its wall_at) over persisted items."""
    previous = None
    previous_wall = None
    for item in items:
        stamp = max([item.get(f) or 0 for f in fields] or [0])
        if stamp and (previous is None or stamp >= previous):
            previous = stamp
            previous_wall = item.get("wall_at")
    return previous, previous_wall
