"""Background handoff engine (Lane J).

Composes the proof-carrying ``HandoffQueue`` (results enter only
with verified citations, retries capped, exhausted jobs stay
visible as failed) and adds what a proactive host needs around
it: dedup keys so the same background task is never queued twice
by parallel ticks, priority ordering for claiming, and stale
detection for jobs a worker claimed and never finished. No
worker runtime is bundled — a host claims and executes elsewhere.
"""
import pathlib

from mothership_trust.handoff import HandoffQueue

from ._common import (JsonStore, PatternError, budget_lock, clean,
                      finite, fingerprint, now)

PRIORITIES = ("low", "normal", "high")
_PRIORITY_ORDER = {"high": 0, "normal": 1, "low": 2}


class HandoffEngine:
    label = "queue + dedup + status only — no worker runtime bundled"

    def __init__(self, directory, max_attempts=3,
                 trusted_registry=None,
                 allow_unpinned_sources=False):
        root = pathlib.Path(directory)
        root.mkdir(parents=True, exist_ok=True)
        with budget_lock(root / "handoff-meta.json"):
            self.queue = HandoffQueue(
                root / "handoff.json", max_attempts=max_attempts,
                trusted_registry=trusted_registry,
                allow_unpinned_sources=allow_unpinned_sources)
            self.meta = JsonStore(root / "handoff-meta.json",
                                  "proactive_handoff_meta")

    def enqueue(self, *args, **kwargs):
        # v0.6.3 P1: dedup check + enqueue + meta record under
        # one cross-instance lock; parallel ticks each queued a
        # twin despite the dedup promise.
        with budget_lock(self.meta):
            return self._enqueue_locked(*args, **kwargs)

    def _enqueue_locked(self, task, citations=None,
                        priority="normal", dedup_key=None, ts=None):
        """Queue once: an identical dedup_key that is still queued
        or running returns the existing job instead of a twin."""
        task = clean(task, "task", 4000)
        if priority not in PRIORITIES:
            raise PatternError(f"priority must be one of {PRIORITIES}")
        # v0.6.9 lane D: dedup identity is normalised like
        # every other key -- "Deploy the thing" and
        # " deploy  the thing " queued twins.
        from mothership_trust.firewall import normalize_key
        key = fingerprint(
            {"dedup": normalize_key(dedup_key or task)})
        for meta in self.meta.all():
            if meta["dedup_fingerprint"] == key:
                job = self._job(meta["job_id"])
                if job and job["status"] in ("queued", "running"):
                    return dict(job, deduped=True,
                                priority=meta["priority"])
        job = self.queue.enqueue(task, citations=citations, ts=ts)
        self.meta.put({"id": self.meta.next_id("hmeta"),
                       "job_id": job["id"],
                       "dedup_fingerprint": key,
                       "priority": priority,
                       "enqueued_at": now(ts)},
                      "handoff_meta", ts=ts)
        return dict(job, deduped=False, priority=priority)

    def _job(self, job_id):
        for job in self.queue.list():
            if job["id"] == job_id:
                return job
        return None

    def _priority(self, job_id):
        for meta in self.meta.all():
            if meta["job_id"] == job_id:
                return meta["priority"]
        return "normal"

    def claim_next(self, worker, ts=None):
        """Claim the highest-priority queued job (oldest first
        inside a priority). None when the queue is empty.
        v0.6.4 lane B: select + claim under the cross-instance
        lock; parallel workers each claimed the same job. Losers
        see an empty queue (None), not a twin claim."""
        with budget_lock(self.meta):
            return self._claim_next_locked(worker, ts=ts)

    def _claim_next_locked(self, worker, ts=None):
        queued = [j for j in self.queue.list(status="queued")]
        if not queued:
            return None
        queued.sort(key=lambda j: (
            _PRIORITY_ORDER[self._priority(j["id"])],
            j["created_at"], j["id"]))
        return self.queue.claim(queued[0]["id"], worker, ts=ts)

    def claim(self, job_id, worker, ts=None):
        with budget_lock(self.meta):
            return self.queue.claim(job_id, worker, ts=ts)

    def complete(self, job_id, result, citations, ts=None):
        with budget_lock(self.meta):
            return self.queue.complete(job_id, result, citations,
                                       ts=ts)

    def fail(self, job_id, error, ts=None):
        with budget_lock(self.meta):
            return self.queue.fail(job_id, error, ts=ts)

    def list(self, status=None):
        return [dict(j, priority=self._priority(j["id"]))
                for j in self.queue.list(status=status)]

    def status(self, ts=None, stale_seconds=3600):
        """Queue health in one dict; stale = claimed longer than
        ``stale_seconds`` with no finish (worker presumed lost,
        job stays visible — never silently re-queued here)."""
        at = now(ts)
        stale_seconds = finite(stale_seconds, "stale_seconds", 0)
        jobs = self.queue.list()
        stale = [j["id"] for j in jobs
                 if j["status"] == "running"
                 and j.get("claimed_at") is not None
                 and at - j["claimed_at"] >= stale_seconds]
        return {
            "queued": sum(1 for j in jobs if j["status"] == "queued"),
            "running": sum(1 for j in jobs
                           if j["status"] == "running"),
            "done": sum(1 for j in jobs if j["status"] == "done"),
            "failed": sum(1 for j in jobs if j["status"] == "failed"),
            "stale_running": stale,
            "label": self.label,
        }

    def verify_audit(self):
        return self.queue.verify_audit() and self.meta.verify_audit()
