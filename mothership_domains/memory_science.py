"""Memory science: decay, spacing, human pins, honest forgetting.

Generic forgetting-curve / spaced-repetition patterns, reimplemented
originally.  Strength decays exponentially with a per-kind
half-life; a successful recall stretches the half-life (spacing);
a human pin exempts a memory from decay and from forget candidacy.
Forgetting is archiving with a tombstone hash -- never erasing the
audit trail, and never something the model does to a pinned memory
on its own.  A memory that asserts a fact still needs citations.
"""
import math
import re

from ._common import (JsonStore, PatternError, clean, finite, now,
                      require_human, sha256_text, verified_claim)

__all__ = ["MemoryScience", "HALF_LIFE_DAYS"]

HALF_LIFE_DAYS = {"episodic": 7.0, "semantic": 90.0,
                  "preference": 180.0, "procedural": 365.0}
_DAY = 86400.0
_WORD = re.compile(r"[a-z0-9]+")


class MemoryScience:
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False):
        self.store = JsonStore(path, "domain-memory")
        self.trusted_registry = trusted_registry
        self.allow_unpinned = allow_unpinned_sources

    def remember(self, text, kind="episodic", salience=0.5,
                 citations=None, ts=None):
        if kind not in HALF_LIFE_DAYS:
            raise PatternError(f"kind must be one of "
                               f"{tuple(HALF_LIFE_DAYS)}")
        text = clean(text, "memory text")
        salience = finite(salience, "salience", 0.0, 1.0)
        pinned_cites = []
        if citations:
            pinned_cites = verified_claim(
                text, citations,
                trusted_registry=self.trusted_registry,
                allow_unpinned_sources=self.allow_unpinned,
                ts=ts)["citations"]
        item = {"id": self.store.next_id("memory"),
                "status": "active", "text": text, "kind": kind,
                "salience": salience, "citations": pinned_cites,
                "half_life_days": HALF_LIFE_DAYS[kind],
                "pinned_by_human": False, "recalls": 0,
                "created_at": now(ts), "last_recalled_at": now(ts)}
        return self.store.put(item, "memory.remember", ts=ts)

    def strength(self, item, ts=None):
        if item["pinned_by_human"]:
            return 1.0
        age_days = max(0.0, (now(ts) - item["last_recalled_at"])
                       / _DAY)
        decay = 0.5 ** (age_days / item["half_life_days"])
        return round(item["salience"] * decay, 6) \
            if item["salience"] else round(decay, 6)

    def recall(self, query, limit=5, reinforce=True, ts=None):
        terms = set(_WORD.findall(clean(query, "query").lower()))
        scored = []
        # Snapshot deep copies (store.all reloads under the
        # lock); never mutate the store's live dicts.
        for item in self.store.all():
            if item["status"] != "active":
                continue
            words = set(_WORD.findall(item["text"].lower()))
            overlap = len(terms & words)
            if not overlap:
                continue
            score = overlap * (0.25 + self.strength(item, ts=ts))
            scored.append((score, item))
        scored.sort(key=lambda pair: -pair[0])
        out = []
        for score, item in scored[:max(1, int(limit))]:
            if reinforce:
                # Spacing: each recall stretches the half-life,
                # capped so nothing becomes immortal by
                # accident. Savant run1 P2: this used to write
                # back the whole stale item without CAS, so a
                # concurrent human pin/unpin was overwritten
                # by the recall copy and the memory lost its
                # pin protection. Mutate the CURRENT item
                # atomically under the store lock instead;
                # every other field (pin included) is the
                # fresh value, not the scored snapshot.
                def _reinforce(current):
                    if current["status"] != "active":
                        return None
                    return dict(
                        current,
                        recalls=current["recalls"] + 1,
                        last_recalled_at=now(ts),
                        half_life_days=min(
                            current["half_life_days"] * 1.5,
                            3650.0))
                updated = self.store.update(
                    item["id"], _reinforce, "memory.recall",
                    ts=ts)
                if updated is not None:
                    item = updated
            out.append({"id": item["id"], "text": item["text"],
                        "score": round(score, 6),
                        "strength": self.strength(item, ts=ts),
                        "pinned_by_human": item["pinned_by_human"],
                        "citations": item["citations"]})
        return out

    def pin(self, memory_id, provenance, ts=None):
        item = self.store.get(memory_id)
        require_human(provenance, "domains_memory",
                      "pin a memory against forgetting",
                      target=str(memory_id),
                      payload={"action": "pin_memory",
                               "memory_id": memory_id,
                               "text_sha256":
                                   sha256_text(item["text"])})
        return self.store.update(
            memory_id,
            lambda current: dict(current, pinned_by_human=True),
            "memory.pin", ts=ts)

    def unpin(self, memory_id, provenance, ts=None):
        item = self.store.get(memory_id)
        require_human(provenance, "domains_memory",
                      "unpin a memory",
                      target=str(memory_id),
                      payload={"action": "unpin_memory",
                               "memory_id": memory_id,
                               "text_sha256":
                                   sha256_text(item["text"])})
        return self.store.update(
            memory_id,
            lambda current: dict(
                current, pinned_by_human=False,
                last_recalled_at=now(ts)),
            "memory.unpin", ts=ts)

    def forget_candidates(self, threshold=0.05, ts=None):
        threshold = finite(threshold, "threshold", 0.0, 1.0)
        return [{"id": item["id"], "text": item["text"],
                 "strength": self.strength(item, ts=ts)}
                for item in self.store.all()
                if item["status"] == "active"
                and not item["pinned_by_human"]
                and self.strength(item, ts=ts) < threshold]

    def archive(self, memory_id, provenance, ts=None):
        """Forget = archive with tombstone; audit is never erased."""
        item = self.store.get(memory_id)
        if item["pinned_by_human"]:
            raise PatternError(
                "pinned memory cannot be forgotten; a human must "
                "unpin it first, explicitly")
        require_human(provenance, "domains_memory",
                      "archive (forget) a memory",
                      target=str(memory_id),
                      payload={"action": "archive_memory",
                               "memory_id": memory_id,
                               "text_sha256":
                                   sha256_text(item["text"])})
        def _archive(current):
            # Pin may have landed after the pre-check above;
            # the fresh item decides, not the stale copy.
            if current["pinned_by_human"]:
                raise PatternError(
                    "pinned memory cannot be forgotten; a "
                    "human must unpin it first, explicitly")
            return {"id": current["id"], "status": "archived",
                    "text_sha256": sha256_text(current["text"]),
                    "kind": current["kind"],
                    "citations": current["citations"],
                    "pinned_by_human": False,
                    "archived_at": now(ts)}
        return self.store.update(
            memory_id, _archive, "memory.archive", ts=ts)

    def verify_audit(self):
        return self.store.audit.verify()
