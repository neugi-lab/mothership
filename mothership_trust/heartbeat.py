"""Scheduled proactivity (personal-agent pattern: cron + heartbeat checks).

Checks are registered with an interval or a daily UTC time. A tick
reports only what is due AND changed: each check carries a fingerprint
of the state it last reported, and an unchanged fingerprint stays
silent (delta-only — a heartbeat that repeats itself trains the human
to ignore it). This module decides *when* and *whether to speak*; the
caller supplies the observed state and does the speaking. No daemon is
started here.
"""
import calendar
import hashlib
import json
import math
import time

from ._patterns import JsonStore, PatternError, now
from .authority import is_human


def _canonical(state, depth=0, budget=None):
    """Type-tagged canonical form (v0.5.3 lane C).

    Plain ``json.dumps(default=str)`` conflated distinct states
    ((1,2) vs [1,2], {1:"a"} vs {"1":"a"}) — a real delta could
    fingerprint identical and stay silent — and made set order
    (hence the fingerprint) process-dependent, inventing deltas.
    Every value carries its type; sets are sorted by canonical
    form; depth/node caps keep a hostile state from crashing tick.
    """
    if budget is None:
        budget = [10000]
    budget[0] -= 1
    if budget[0] < 0 or depth > 64:
        raise PatternError("heartbeat state too large/deep")
    if state is None or isinstance(state, bool):
        return ["bool" if isinstance(state, bool) else "none", state]
    if isinstance(state, int):
        return ["int", state]
    if isinstance(state, float):
        return ["float", repr(state)]
    if isinstance(state, str):
        return ["str", state]
    if isinstance(state, (bytes, bytearray)):
        return ["bytes", bytes(state).hex()]
    if isinstance(state, (list, tuple)):
        return ["list" if isinstance(state, list) else "tuple",
                [_canonical(v, depth + 1, budget) for v in state]]
    if isinstance(state, (set, frozenset)):
        items = [_canonical(v, depth + 1, budget) for v in state]
        return ["set", sorted(items, key=lambda v: json.dumps(v))]
    if isinstance(state, dict):
        items = [[_canonical(k, depth + 1, budget),
                  _canonical(v, depth + 1, budget)]
                 for k, v in state.items()]
        return ["dict", sorted(items, key=lambda kv: json.dumps(kv[0]))]
    return ["repr", type(state).__name__, repr(state)]


def fingerprint(state):
    return hashlib.sha256(json.dumps(
        _canonical(state), sort_keys=True).encode()).hexdigest()


class Heartbeat:
    def __init__(self, path):
        self.path = path
        self.store = JsonStore(path, "heartbeat_check")

    def _reload(self):
        """A stale second instance must not re-report a delta the
        first already reported (or overwrite its fingerprint)."""
        self.store = JsonStore(self.path, "heartbeat_check")

    def register(self, name, interval_seconds=None, daily_utc=None, ts=None,
                 provenance=None):
        if not is_human(
                provenance, "heartbeat", target=str(name),
                payload={"action": "register_check",
                         "name": name,
                         "interval_seconds": interval_seconds,
                         "daily_utc": daily_utc}):
            raise PatternError("human authority stamp required to "
                               "register a heartbeat check")
        if not isinstance(name, str) or not name.strip():
            raise PatternError("check name required")
        if bool(interval_seconds) == bool(daily_utc):
            raise PatternError("give exactly one of interval_seconds / "
                               "daily_utc ('HH:MM')")
        if interval_seconds is not None and (
                isinstance(interval_seconds, bool)
                or not isinstance(interval_seconds, (int, float))
                or not math.isfinite(interval_seconds)
                or interval_seconds < 60):
            raise PatternError("interval_seconds must be >= 60")
        if daily_utc is not None:
            parts = str(daily_utc).split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts) \
                    or not (0 <= int(parts[0]) < 24
                            and 0 <= int(parts[1]) < 60):
                raise PatternError("daily_utc must be 'HH:MM'")
            daily_utc = f"{int(parts[0]):02d}:{int(parts[1]):02d}"
        self._reload()
        # Idempotent re-register (restart-safe): same name + same
        # schedule returns the existing check instead of creating
        # a duplicate that double-reports every delta; same name
        # with a different schedule is refused, not silently forked.
        for check in self.store.all():
            if check["name"] == name and check["status"] == "active":
                if check["interval_seconds"] == interval_seconds \
                        and check["daily_utc"] == daily_utc:
                    return check
                raise PatternError(
                    f"check {name!r} already registered with a "
                    "different schedule")
        item = {"id": self.store.next_id("chk"), "name": name,
                "interval_seconds": interval_seconds,
                "daily_utc": daily_utc, "status": "active",
                "last_run_at": None, "last_fingerprint": None}
        return self.store.put(item, "heartbeat_registered", ts=ts)

    def _due(self, check, at):
        if check["last_run_at"] is None:
            return True
        if check["interval_seconds"]:
            return at - check["last_run_at"] >= check["interval_seconds"]
        hh, mm = (int(p) for p in check["daily_utc"].split(":"))
        day = time.gmtime(at)
        scheduled = calendar.timegm((day.tm_year, day.tm_mon,
                                     day.tm_mday, hh, mm, 0, 0, 0, 0))
        return at >= scheduled > check["last_run_at"]

    def tick(self, states, ts=None, defer_commit=False):
        """``states``: {check_id: observed state}. Returns delta reports
        for due checks whose state changed since last report; due but
        unchanged checks are marked run and stay silent."""
        if not isinstance(states, dict):
            raise PatternError("states must be {check_id: state}")
        at = now(ts)
        if not math.isfinite(at):
            raise PatternError("tick timestamp must be finite")
        self._reload()
        reports = []
        for check in self.store.all():
            if check["status"] != "active" or check["id"] not in states \
                    or not self._due(check, at):
                continue
            fp = fingerprint(states[check["id"]])
            changed = fp != check["last_fingerprint"]
            if defer_commit and changed:
                # P1-11: fingerprint commits only after the caller
                # acknowledges delivery (ack()); a crash before ack
                # re-reports the delta instead of losing it.
                check.update(last_run_at=at, pending_fingerprint=fp)
            else:
                check.update(last_run_at=at, last_fingerprint=fp)
            self.store.put(check, "heartbeat_tick", ts=ts)
            if changed:
                reports.append({"check_id": check["id"],
                                "name": check["name"],
                                "state": states[check["id"]],
                                "fingerprint": fp})
        return reports

    def ack(self, check_id, fp, ts=None):
        """Commit a deferred fingerprint after delivery."""
        self._reload()
        check = self.store.get(check_id)
        if check.get("pending_fingerprint") != fp:
            raise PatternError("ack fingerprint does not match the "
                               "pending heartbeat delta")
        check.update(last_fingerprint=fp, pending_fingerprint=None)
        return self.store.put(check, "heartbeat_ack", ts=ts)

    def verify_audit(self):
        return self.store.verify_audit()
