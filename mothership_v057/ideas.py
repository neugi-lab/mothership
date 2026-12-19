"""Ideas tab (personal-agent pattern: saved ideas you can act on).

An idea is a saved suggestion with provenance, not an instruction:
saving one never executes anything. Acting on or dismissing one is
a human tap. ``act`` only records the decision and hands back a
bounded next-step spec for the caller (e.g. a handoff enqueue);
this store runs nothing itself.

v0.5.8 Lane A: saving stays open to the suggesting agent (that is
the pattern) but is capped and rate-limited with atomic dedup;
reads and act/dismiss require human stamps bound to the idea,
and act/dismiss race through compare-and-swap.
"""
from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, ensure_rate, new_id,
                      require_human, sha256_text, store_transaction,
                      txn_items, txn_put)

MAX_IDEAS = 500
MAX_SAVED = 200
SAVE_RATE = 20             # per hour


class IdeaStore(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "idea_v057")

    _RESERVED_SOURCES = ("human", "owner", "user", "manual",
                         "rangga")

    def save(self, title, summary, source="agent", ts=None,
             provenance=None):
        title = clean(title, "idea title", 300)
        summary = clean(summary, "idea summary", 4000)
        source = clean(source, "source", 120)
        # A claimed human source is not authority (C-28): without
        # a bound human stamp it is stored as unverified, never
        # as "human". With one, the source is verified.
        source_verified = False
        if provenance is not None:
            check_human(provenance, "ideas", "save an idea",
                        payload={"action": "save",
                                 "title_sha256":
                                     sha256_text(title)})
            require_human(provenance, "ideas", "save an idea",
                          payload={"action": "save",
                                   "title_sha256":
                                       sha256_text(title)})
            source_verified = True
        elif source.lower() in self._RESERVED_SOURCES:
            source = f"unverified:{source.lower()}" 
        audit_ts = self._audit_ts(ts)
        at = self._now()
        key = title.lower()

        def txn(store):
            items = txn_items(store)
            for idea in items:
                if idea["title"].lower() == key \
                        and idea["status"] == "saved":
                    return idea  # dedup: saving twice is one idea
            ensure_capacity(len(items), MAX_IDEAS, "ideas")
            ensure_capacity(
                len([i for i in items if i["status"] == "saved"]),
                MAX_SAVED, "saved ideas")
            ensure_rate([i["saved_at"] for i in items], at, 3600,
                        SAVE_RATE, "idea saving")
            item = {"id": new_id("idea"), "title": title,
                    "summary": summary, "source": source,
                    "source_verified": source_verified,
                    "status": "saved", "saved_at": at,
                    "acted_at": None, "next_step": None}
            return txn_put(store, item, "idea_saved", ts=audit_ts)
        return store_transaction(self.store, txn)

    def list(self, status="saved", provenance=None):
        if status is not None and status not in (
                "saved", "acted", "dismissed"):
            raise PatternError("unknown idea status filter")
        require_human(provenance, "ideas", "list ideas",
                      payload={"action": "list", "status": status})
        return [i for i in self.store.all()
                if status is None or i["status"] == status]

    def _decide(self, idea_id, provenance, ts, action, status,
                event):
        audit_ts = self._audit_ts(ts)
        idea = self.store.get(idea_id)
        if idea["status"] != "saved":
            raise PatternError(f"idea {idea_id} is {idea['status']}")
        payload = {"action": action}
        check_human(provenance, "ideas", f"{action} an idea",
                    target=idea_id, payload=payload)
        require_human(provenance, "ideas", f"{action} an idea",
                      target=idea_id, payload=payload)
        updated = dict(idea, status=status, acted_at=self._now())
        if action == "act":
            updated["next_step"] = {
                "kind": "handoff_spec", "task": idea["title"],
                "detail": idea["summary"], "executes": False}
        saved = self.store.compare_and_swap(
            idea_id, "saved", updated, event, ts=audit_ts)
        if saved is None:
            raise PatternError(
                f"idea {idea_id} was already decided")
        return saved

    def act(self, idea_id, provenance=None, ts=None):
        return self._decide(idea_id, provenance, ts, "act", "acted",
                            "idea_acted")

    def dismiss(self, idea_id, provenance=None, ts=None):
        return self._decide(idea_id, provenance, ts, "dismiss",
                            "dismissed", "idea_dismissed")

    def verify_audit(self):
        return self.store.verify_audit()
