"""Goals and tracking (personal-agent pattern: durable goals + tracked items).

A goal is a durable outcome; a tracked item is a concrete commitment
(reservation, delivery, reminder, project step). Both carry proof:
progress and completion are recorded only with verbatim citations, so
"done" is a claim the hive can show, not a status someone flipped.
Closing requires evidence; reopening is explicit and audit-logged.
"""
from ._patterns import JsonStore, PatternError, now, verify_citations

KINDS = ("goal", "tracking")
STATUSES = ("active", "completed", "cancelled")


class GoalStore:
    def __init__(self, path, trusted_registry=None, allow_unpinned_sources=False):
        self.store = JsonStore(path, "goal")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    def create(self, kind, title, citations, due_at=None, ts=None):
        if kind not in KINDS:
            raise PatternError(f"kind must be one of {KINDS}")
        if not (title or "").strip():
            raise PatternError("title is required")
        item = {"id": self.store.next_id("goal" if kind == "goal" else "trk"),
                "kind": kind, "title": title.strip(), "status": "active",
                "created_at": now(ts), "due_at": due_at,
                "citations": verify_citations(
                    citations,
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned_sources,
                    ts=ts), "progress": []}
        return self.store.put(item, f"{kind}_created", ts=ts)

    def log_progress(self, item_id, note, citations, ts=None):
        item = self.store.get(item_id)
        if item["status"] != "active":
            raise PatternError(f"{item_id} is {item['status']}")
        entry = {"note": note, "ts": now(ts),
                 "citations": verify_citations(
                    citations,
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned_sources,
                    ts=ts)}
        item["progress"].append(entry)
        self.store.put(item, "goal_progress", ts=ts)
        return entry

    def complete(self, item_id, citations, ts=None):
        item = self.store.get(item_id)
        if item["status"] != "active":
            raise PatternError(f"{item_id} is {item['status']}")
        item.update(status="completed", completed_at=now(ts),
                    completion_citations=verify_citations(
                    citations,
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned_sources,
                    ts=ts))
        return self.store.put(item, "goal_completed", ts=ts)

    def cancel(self, item_id, reason, ts=None):
        item = self.store.get(item_id)
        if item["status"] != "active" or not (reason or "").strip():
            raise PatternError("only an active item can be cancelled, "
                               "with a reason")
        item.update(status="cancelled", cancel_reason=reason)
        return self.store.put(item, "goal_cancelled", ts=ts)

    def reopen(self, item_id, citations, ts=None):
        item = self.store.get(item_id)
        if item["status"] != "completed":
            raise PatternError("only a completed item can be reopened")
        item.update(status="active", reopened_at=now(ts),
                    reopen_citations=verify_citations(
                    citations,
                    trusted_registry=self.trusted_registry,
                    allow_unpinned_sources=self.allow_unpinned_sources,
                    ts=ts))
        return self.store.put(item, "goal_reopened", ts=ts)

    def list(self, kind=None, status=None, overdue_at=None):
        rows = []
        for item in self.store.all():
            if kind and item["kind"] != kind:
                continue
            if status and item["status"] != status:
                continue
            if overdue_at is not None and not (
                    item["status"] == "active" and item["due_at"]
                    and item["due_at"] < overdue_at):
                continue
            rows.append(item)
        return rows

    def verify_audit(self):
        return self.store.verify_audit()
