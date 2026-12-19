"""Per-topic threads (personal-agent pattern: side chats).

Each topic gets its own thread with its own proof-carrying blackboard:
entries enter only with verbatim citations verified at write time, and
one thread's entries are never visible to another (isolation is the
point — a side topic must not leak into the main line, or vice versa).
Threads can be archived (read-only, still auditable), never deleted.
"""
from ._patterns import JsonStore, PatternError, now, verify_citations


class ThreadStore:
    def __init__(self, path, trusted_registry=None, allow_unpinned_sources=False):
        self.store = JsonStore(path, "thread")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    def create(self, topic, ts=None):
        if not (topic or "").strip():
            raise PatternError("topic is required")
        item = {"id": self.store.next_id("thr"), "topic": topic.strip(),
                "status": "active", "created_at": now(ts), "entries": []}
        return self.store.put(item, "thread_created", ts=ts)

    def post(self, thread_id, author, text, citations, ts=None):
        thread = self.store.get(thread_id)
        if thread["status"] != "active":
            raise PatternError(f"thread {thread_id} is {thread['status']}")
        if not (author or "").strip() or not (text or "").strip():
            raise PatternError("author and text are required")
        entry = {"seq": len(thread["entries"]) + 1, "author": author,
                 "text": text, "ts": now(ts),
                 "citations": verify_citations(
                     citations,
                     trusted_registry=self.trusted_registry,
                     allow_unpinned_sources=self.allow_unpinned_sources,
                     ts=ts)}
        thread["entries"].append(entry)
        self.store.put(thread, "thread_entry", ts=ts)
        return entry

    def archive(self, thread_id, ts=None):
        thread = self.store.get(thread_id)
        if thread["status"] != "active":
            raise PatternError(f"thread {thread_id} is not active")
        thread["status"] = "archived"
        return self.store.put(thread, "thread_archived", ts=ts)

    def list(self, status=None):
        return [{"id": t["id"], "topic": t["topic"], "status": t["status"],
                 "entries": len(t["entries"])}
                for t in self.store.all()
                if status is None or t["status"] == status]

    def blackboard(self, thread_id):
        """Only this thread's verified entries — isolation by construction."""
        return list(self.store.get(thread_id)["entries"])

    def verify_audit(self):
        return self.store.verify_audit()
