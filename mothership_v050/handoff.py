"""Background handoff queue (personal-agent pattern: delegated subagent work).

Work is handed off as a job with a bounded spec; a worker claims it,
then completes or fails it. A result enters only with verbatim
citations — a handoff that returns an uncited claim is refused, so
delegated work cannot smuggle unverified conclusions into the hive.
Retries are capped; exhausted jobs stay visible as failed, never
silently dropped. This is the queue and its proof rules, not a worker
runtime: who executes jobs is the caller's process.
"""
from ._patterns import JsonStore, PatternError, now, verify_citations

STATUSES = ("queued", "running", "done", "failed")


class HandoffQueue:
    def __init__(self, path, max_attempts=3,
                 trusted_registry=None, allow_unpinned_sources=False):
        self.store = JsonStore(path, "handoff")
        self.max_attempts = max_attempts
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    def enqueue(self, task, citations=None, ts=None):
        if not (task or "").strip():
            raise PatternError("task is required")
        item = {"id": self.store.next_id("job"), "task": task.strip(),
                "status": "queued", "attempts": 0, "worker": None,
                "created_at": now(ts), "result": None, "error": None,
                "citations": verify_citations(
                    citations, required=False,
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned_sources,
                    ts=ts)}
        return self.store.put(item, "handoff_enqueued", ts=ts)

    def claim(self, job_id, worker, ts=None):
        item = self.store.get(job_id)
        if item["status"] != "queued":
            raise PatternError(f"job {job_id} is {item['status']}, not queued")
        if not (worker or "").strip():
            raise PatternError("worker is required")
        item.update(status="running", worker=worker,
                    attempts=item["attempts"] + 1, claimed_at=now(ts))
        return self.store.put(item, "handoff_claimed", ts=ts)

    def complete(self, job_id, result, citations, ts=None):
        item = self.store.get(job_id)
        if item["status"] != "running":
            raise PatternError(f"job {job_id} is {item['status']}, not running")
        if not (result or "").strip():
            raise PatternError("result is required")
        item.update(status="done", result=result, finished_at=now(ts),
                    result_citations=verify_citations(
                        citations,
                        trusted_registry=self.trusted_registry,
                        allow_unpinned_sources=self.allow_unpinned_sources,
                        ts=ts))
        return self.store.put(item, "handoff_done", ts=ts)

    def fail(self, job_id, error, ts=None):
        item = self.store.get(job_id)
        if item["status"] != "running":
            raise PatternError(f"job {job_id} is {item['status']}, not running")
        retry = item["attempts"] < self.max_attempts
        item.update(status="queued" if retry else "failed", error=error,
                    worker=None, finished_at=None if retry else now(ts))
        return self.store.put(item, "handoff_failed", ts=ts)

    def list(self, status=None):
        return [j for j in self.store.all()
                if status is None or j["status"] == status]

    def verify_audit(self):
        return self.store.verify_audit()
