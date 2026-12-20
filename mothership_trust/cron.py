"""Persistent cron: scheduled jobs that actually run on tick.

Heartbeat decides *when to speak*; this module decides *when to act*.
A job is a named handler plus a JSON payload and one schedule —
a fixed interval, a daily UTC time, or a 5-field cron expression
(minute hour day-of-month month day-of-week, UTC; ``*``, ``*/n``,
``a-b``, ``a,b`` and single values; when both day fields are
restricted the Vixie OR rule applies). Jobs, next-due times, run
counts and last outcomes persist in the same hash-chained JsonStore
as the other pattern stores, so a schedule survives process death
and a restarted scheduler picks it up where the old one left off.

Misfire policy is explicit per job, because "the machine was off"
must not silently become "run everything at once" or "lose work":

- ``skip``     — occurrences missed beyond the grace window are
                 dropped and counted, never run late.
- ``run_once`` — missed occurrences coalesce into one run.
- ``run_all``  — missed occurrences run one by one, capped at
                 ``max_catchup``; the rest are counted as missed.

``tick()`` runs every due job through the handler registry the host
supplied (handler name -> callable ``fn(payload, context)``). A
handler that raises, or a job whose handler is no longer registered,
records an error outcome and the schedule still advances — one bad
job never wedges the tick or replays forever. Scheduling, pausing
and removing jobs is human-provenance only: planted text cannot
plant a recurring job. No daemon is started here; the host calls
``tick()`` from its own loop (heartbeat, CLI, service manager).
"""
import calendar
import contextlib
import hashlib
import copy
import math
import json
import os
import threading
import time

from mothership_portable_lock import O_NOFOLLOW, flock_exclusive

from ._patterns import JsonStore, PatternError, now
from .authority import is_human, provenance_label

MISFIRE_POLICIES = ("skip", "run_once", "run_all")

# (thread id, tick-lock path) currently inside a tick, so a
# reentrant tick on the same store fails fast, not deadlocks.
_TICK_HELD = set()
_TICK_HELD_LOCK = threading.Lock()


def schedule_stamp_payload(name, handler, payload=None,
                           interval_seconds=None, cron=None,
                           daily_utc=None, misfire="run_once",
                           max_catchup=10, grace_seconds=900,
                           created_by=None):
    """Exact action a cron stamp must bind to schedule a job.

    Target-only binding let a stamp for one job name schedule
    any handler/payload/interval under that name. The payload
    hash covers the job payload; every schedule parameter is
    named. Mint sites and the seams layer use this helper.
    """
    blob = json.dumps(payload or {}, sort_keys=True, default=str)
    return {"action": "schedule_job", "name": name,
            "handler": handler, "created_by": created_by,
            "interval_seconds": (float(interval_seconds)
                                 if interval_seconds else None),
            "cron": cron, "daily_utc": daily_utc,
            "misfire": misfire, "max_catchup": max_catchup,
            "grace_seconds": grace_seconds,
            "payload_sha256": hashlib.sha256(
                blob.encode()).hexdigest()}
_FIELD_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))
# Sunday is both 0 and 7 in cron; normalize 7 -> 0 at parse time.
_MAX_ENUMERATED = 10_000


def _parse_field(text, lo, hi, label):
    values = set()
    for part in text.split(","):
        step = 1
        if "/" in part:
            part, _, step_text = part.partition("/")
            if not step_text.isdigit() or int(step_text) < 1:
                raise PatternError(
                    f"cron {label}: bad step in {text!r}")
            step = int(step_text)
        if part == "*":
            start, end = lo, hi
        elif "-" in part:
            a, _, b = part.partition("-")
            if not (a.isdigit() and b.isdigit()):
                raise PatternError(
                    f"cron {label}: bad range in {text!r}")
            start, end = int(a), int(b)
        elif part.isdigit():
            start = end = int(part)
            if step != 1:
                end = hi  # "2/5" means 2,7,12,... in Vixie cron
        else:
            raise PatternError(f"cron {label}: bad field {text!r}")
        if not (lo <= start <= end <= hi):
            raise PatternError(
                f"cron {label}: {text!r} outside {lo}-{hi}")
        values.update(range(start, end + 1, step))
    return values


def parse_cron(expression):
    """Parse a 5-field cron expression into per-field value sets."""
    fields = str(expression or "").split()
    if len(fields) != 5:
        raise PatternError(
            "cron expression must have 5 fields "
            "(minute hour day-of-month month day-of-week)")
    labels = ("minute", "hour", "day-of-month", "month",
              "day-of-week")
    parsed = [_parse_field(text, lo, hi, label)
              for text, (lo, hi), label
              in zip(fields, _FIELD_RANGES, labels)]
    parsed[4] = {0 if v == 7 else v for v in parsed[4]}
    restricted = tuple(text != "*" for text in fields)
    return {"fields": parsed, "restricted": restricted,
            "expression": " ".join(fields)}


def _cron_matches(parsed, at):
    day = time.gmtime(at)
    minute, hour, dom, month, dow = parsed["fields"]
    if day.tm_min not in minute or day.tm_hour not in hour \
            or day.tm_mon not in month:
        return False
    # tm_wday: Monday=0..Sunday=6; cron: Sunday=0..Saturday=6.
    cron_dow = (day.tm_wday + 1) % 7
    dom_hit = day.tm_mday in dom
    dow_hit = cron_dow in dow
    dom_restricted = parsed["restricted"][2]
    dow_restricted = parsed["restricted"][4]
    if dom_restricted and dow_restricted:
        return dom_hit or dow_hit
    return dom_hit and dow_hit


def _next_cron(parsed, after):
    """First matching minute boundary strictly after ``after``."""
    candidate = int(after // 60 + 1) * 60
    # Five years of minutes bounds even Feb-29-only schedules.
    deadline = candidate + 5 * 366 * 24 * 3600
    while candidate <= deadline:
        if _cron_matches(parsed, candidate):
            return float(candidate)
        candidate += 60
    raise PatternError("cron expression has no occurrence "
                       "within five years")


def _next_daily(daily_utc, after):
    hh, mm = (int(p) for p in daily_utc.split(":"))
    day = time.gmtime(after)
    scheduled = calendar.timegm((day.tm_year, day.tm_mon,
                                 day.tm_mday, hh, mm, 0, 0, 0, 0))
    if scheduled <= after:
        scheduled += 24 * 3600
    return float(scheduled)


class CronScheduler:
    """Persistent scheduled jobs, executed by explicit ``tick()``."""

    def __init__(self, path, handlers=None):
        self.store = JsonStore(path, "cron_job")
        self.handlers = dict(handlers or {})
        self._tick_lock = threading.Lock()

    # -- host wiring --------------------------------------------------
    def register_handler(self, name, handler):
        if not callable(handler):
            raise PatternError("cron handler must be callable")
        self.handlers[name] = handler
        return name

    # -- schedule management (human only) ------------------------------
    def schedule(self, name, handler, payload=None,
                 interval_seconds=None, cron=None, daily_utc=None,
                 misfire="run_once", max_catchup=10,
                 grace_seconds=900, created_by=None,
                 provenance=None, ts=None):
        if not (name or "").strip() or not (handler or "").strip() \
                or not (created_by or "").strip():
            raise PatternError(
                "name, handler and created_by are required")
        kinds = [bool(interval_seconds), bool(cron),
                 bool(daily_utc)]
        if sum(kinds) != 1:
            raise PatternError(
                "give exactly one of interval_seconds / cron / "
                "daily_utc ('HH:MM')")
        if interval_seconds is not None and (
                isinstance(interval_seconds, bool)
                or not isinstance(interval_seconds, (int, float))
                or not math.isfinite(interval_seconds)
                or interval_seconds < 60):
            raise PatternError(
                "interval_seconds must be finite and >= 60")
        if daily_utc is not None:
            parts = str(daily_utc).split(":")
            if len(parts) != 2 or not all(p.isdigit() for p in parts) \
                    or not (0 <= int(parts[0]) < 24
                            and 0 <= int(parts[1]) < 60):
                raise PatternError("daily_utc must be 'HH:MM'")
        parsed = parse_cron(cron) if cron else None
        if misfire not in MISFIRE_POLICIES:
            raise PatternError(
                f"misfire must be one of {MISFIRE_POLICIES}")
        if isinstance(max_catchup, bool) \
                or not isinstance(max_catchup, int) \
                or not math.isfinite(grace_seconds) \
                or max_catchup < 1 or grace_seconds < 0:
            raise PatternError(
                "max_catchup must be >= 1, grace_seconds >= 0")
        if any(j["name"] == name and j["status"] != "removed"
               for j in self.store.all()):
            raise PatternError(f"cron job {name!r} already exists")
        try:
            json.dumps(payload or {})
        except (TypeError, ValueError) as exc:
            raise PatternError(
                f"cron payload must be JSON-serializable: {exc}"
            ) from exc
        # Validate first, consume last; stamp binds the exact
        # schedule (target + payload), not the job name alone.
        if not is_human(
                provenance, "cron", target=str(name),
                payload=schedule_stamp_payload(
                    name, handler, payload, interval_seconds,
                    cron, daily_utc, misfire, max_catchup,
                    grace_seconds, created_by)):
            raise PatternError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can schedule a recurring job "
                "(stamp bound to this exact schedule)")
        at = now(ts)
        # Duplicate-name check + id mint + insert under one
        # store lock: check-then-put let two instances
        # schedule the same job name twice.
        with self.store._locked():
            self.store._reload()
            if any(j["name"] == name
                   and j["status"] != "removed"
                   for j in self.store.data["items"].values()):
                raise PatternError(
                    f"cron job {name!r} already exists")
            self.store.data["counter"] += 1
            item = {
                "id": f"cron_"
                      f"{self.store.data['counter']:04d}",
                "name": name,
                "handler": handler, "payload": payload or {},
                "interval_seconds": interval_seconds,
                "cron": parsed["expression"] if parsed else None,
                "daily_utc": daily_utc, "misfire": misfire,
                "max_catchup": int(max_catchup),
                "grace_seconds": float(grace_seconds),
                "status": "active", "created_by": created_by,
                "created_at": at, "next_due_at": None,
                "last_run_at": None, "last_status": None,
                "last_error": None, "run_count": 0,
                "missed_count": 0,
            }
            item["next_due_at"] = self._next_after(item, at)
            return self.store._put_locked(
                item, "cron_scheduled", ts=ts)

    def _set_status(self, job_id, status, actor, provenance, ts,
                    event):
        if not is_human(provenance, "cron",
                        target=str(job_id),
                        payload={"job_id": job_id,
                                 "status": status,
                                 "actor": actor}):
            raise PatternError(
                "only a human can change a cron job's status")
        if not (actor or "").strip():
            raise PatternError("actor is required")
        item = self.store.get(job_id)
        if item["status"] == "removed":
            raise PatternError(f"cron job {job_id} is removed")
        item["status"] = status
        if status == "active":
            # Resuming never replays the paused window: the next
            # occurrence is computed from now, misfire-free.
            item["next_due_at"] = self._next_after(item, now(ts))
        return self.store.put(item, event, ts=ts)

    def pause(self, job_id, actor, provenance=None, ts=None):
        return self._set_status(job_id, "paused", actor,
                                provenance, ts, "cron_paused")

    def resume(self, job_id, actor, provenance=None, ts=None):
        return self._set_status(job_id, "active", actor,
                                provenance, ts, "cron_resumed")

    def remove(self, job_id, actor, provenance=None, ts=None):
        return self._set_status(job_id, "removed", actor,
                                provenance, ts, "cron_removed")

    def jobs(self, include_removed=False):
        return [j for j in self.store.all()
                if include_removed or j["status"] != "removed"]

    def get(self, job_id):
        return self.store.get(job_id)

    # -- occurrence math ------------------------------------------------
    def _next_after(self, job, after):
        if job["interval_seconds"]:
            anchor = job.get("next_due_at")
            if anchor is None:
                return after + job["interval_seconds"]
            # Advance on the original grid: no drift from late ticks.
            steps = int((after - anchor)
                        // job["interval_seconds"]) + 1
            return anchor + max(steps, 1) * job["interval_seconds"] \
                if anchor <= after else anchor
        if job["daily_utc"]:
            return _next_daily(job["daily_utc"], after)
        return _next_cron(parse_cron(job["cron"]), after)

    def _occurrences(self, job, at):
        """(due occurrence times capped, total due, next_due)."""
        first = job["next_due_at"]
        if job["interval_seconds"]:
            interval = job["interval_seconds"]
            total = int((at - first) // interval) + 1
            times = [first + i * interval
                     for i in range(min(total, _MAX_ENUMERATED))]
            return times, total, first + total * interval
        times = []
        cursor = first
        while cursor <= at and len(times) < _MAX_ENUMERATED:
            times.append(cursor)
            probe = dict(job, next_due_at=cursor)
            cursor = self._next_after(probe, cursor)
        if cursor <= at:
            # Pathological backlog: count is a lower bound, but the
            # schedule still advances past ``at`` in one jump.
            next_due = self._next_after(
                dict(job, next_due_at=None), at) \
                if job["daily_utc"] else _next_cron(
                    parse_cron(job["cron"]), at)
            return times, len(times), next_due
        return times, len(times), cursor

    # -- execution --------------------------------------------------------
    def tick(self, ts=None):
        """Run every due job; return one record per run/skip/error.

        Records: {job_id, name, scheduled_for, fired_at, status
        (ok|error|skipped_misfire), coalesced, error}. A job whose
        handler is missing or raises still advances its schedule.
        """
        if not self._tick_lock.acquire(blocking=False):
            raise PatternError("cron tick already running")
        try:
            with self._tick_file_lock():
                return self._tick(now(ts), ts)
        finally:
            self._tick_lock.release()

    @contextlib.contextmanager
    def _tick_file_lock(self):
        """Cross-instance/process tick lock (store-adjacent).

        Race probe 18 Dec 2026: two schedulers on one store
        both fired the same due occurrence, because the tick
        lock was per instance. The second tick now waits,
        then re-reads the store (``all()`` reloads) and sees
        the schedule already advanced. A handler that calls
        tick again on the same store from the same thread is
        refused instead of deadlocking on its own flock."""
        lock_path = self.store.path.with_suffix(
            self.store.path.suffix + ".tick.lock")
        key = (threading.get_ident(), str(lock_path))
        with _TICK_HELD_LOCK:
            if key in _TICK_HELD:
                raise PatternError("cron tick already running")
            _TICK_HELD.add(key)
        try:
            if lock_path.is_symlink():
                raise PatternError(
                    "cron tick lock path is a symlink; "
                    f"refusing (fail-closed): {lock_path}")
            try:
                fd = os.open(lock_path,
                             os.O_RDWR | os.O_CREAT
                             | O_NOFOLLOW, 0o600)
            except OSError as exc:
                raise PatternError(
                    f"cron tick lock cannot be opened "
                    f"safely: {exc}") from exc
            with os.fdopen(fd, "r+", encoding="utf-8", newline="\n") as lock:
                flock_exclusive(lock)
                yield
        finally:
            with _TICK_HELD_LOCK:
                _TICK_HELD.discard(key)

    def _tick(self, at, ts):
        records = []
        due = [j for j in self.store.all()
               if j["status"] == "active"
               and j["next_due_at"] is not None
               and j["next_due_at"] <= at]
        due.sort(key=lambda j: (j["next_due_at"], j["id"]))
        for job in due:
            times, total, next_due = self._occurrences(job, at)
            late = at - times[0]
            misfired = total > 1 or late > job["grace_seconds"]
            if misfired and job["misfire"] == "skip":
                job["missed_count"] += total
                job["last_status"] = "skipped_misfire"
                job["next_due_at"] = next_due
                self.store.put(job, "cron_misfire_skipped", ts=ts)
                records.append({
                    "job_id": job["id"], "name": job["name"],
                    "scheduled_for": times[0], "fired_at": at,
                    "status": "skipped_misfire", "coalesced": total,
                    "error": None})
                continue
            if job["misfire"] == "run_all" and misfired:
                run_times = times[:job["max_catchup"]]
            elif misfired:
                run_times = [times[-1]]
            else:
                run_times = times[:1]
            coalesced = total - len(run_times)
            job["missed_count"] += coalesced
            # P1-11: persist intent + advanced schedule BEFORE the
            # handler runs; a crash replays as a marked running
            # occurrence, never silently twice. At-least-once is
            # stated: handlers should be idempotent per
            # (job_id, scheduled_for).
            job["next_due_at"] = next_due
            job["running_occurrence"] = {
                "scheduled_for": run_times, "started_at": at}
            self.store.put(job, "cron_intent", ts=ts)
            for index, scheduled_for in enumerate(run_times):
                record = self._run_once(
                    job, scheduled_for, at,
                    coalesced if index == 0 else 0)
                records.append(record)
            job["running_occurrence"] = None
            self.store.put(job, "cron_tick", ts=ts)
        return records

    def _run_once(self, job, scheduled_for, at, coalesced):
        handler = self.handlers.get(job["handler"])
        context = {"job_id": job["id"], "name": job["name"],
                   "scheduled_for": scheduled_for, "fired_at": at,
                   "coalesced": coalesced}
        job["last_run_at"] = at
        job["run_count"] += 1
        try:
            if handler is None:
                raise PatternError(
                    f"no handler registered for {job['handler']!r}")
            # Deep copy: a handler mutating its payload must not
            # rewrite the persisted job definition.
            handler(copy.deepcopy(job["payload"]), context)
        except Exception as exc:  # one bad job never wedges tick
            job["last_status"] = "error"
            job["last_error"] = f"{type(exc).__name__}: {exc}"[:300]
            return {"job_id": job["id"], "name": job["name"],
                    "scheduled_for": scheduled_for, "fired_at": at,
                    "status": "error", "coalesced": coalesced,
                    "error": job["last_error"]}
        job["last_status"] = "ok"
        job["last_error"] = None
        return {"job_id": job["id"], "name": job["name"],
                "scheduled_for": scheduled_for, "fired_at": at,
                "status": "ok", "coalesced": coalesced,
                "error": None}

    def verify_audit(self):
        return self.store.verify_audit()
