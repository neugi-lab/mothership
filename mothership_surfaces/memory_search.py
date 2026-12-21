"""Memory search with provenance (personal-agent pattern: memory recall).

Memories enter proof-carrying (verified verbatim citations) and
are reconciled by supersede-never-overwrite, matching the core.
Search is deterministic token overlap; every hit carries its
provenance — source, quote hash, learned time, and whether a
newer memory superseded it — so recall can always answer
"how do you know that?" instead of asserting from nowhere.

v0.5.8 Lane A: every memory carries a mandatory ``scope``;
search/explain require a human stamp bound to that scope (or the
memory), superseded text is owner/audit-only (the stamp payload
must explicitly ask for it), and the memory text must be
supported by its citations, not merely sit beside them. Legacy
memories without a scope fail closed.
"""
from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, new_id,
                      require_citation_support, require_human,
                      sha256_text, store_transaction, tokens, txn_items,
                      txn_put, verify_citations)

MAX_MEMORIES = 1000


class MemoryIndex(HostClock):
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "memory_v057")
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources

    def _verified(self, text, citations, audit_ts):
        verified = verify_citations(
            citations, trusted_registry=self.trusted_registry,
            allow_unpinned_sources=self.allow_unpinned_sources,
            ts=audit_ts)
        support = require_citation_support(text, verified, "memory")
        return verified, support

    def remember(self, text, citations, scope=None, provenance=None,
                 ts=None):
        text = clean(text, "memory text", 4000)
        scope = clean(scope, "memory scope", 80)
        audit_ts = self._audit_ts(ts)
        verified, support = self._verified(text, citations, audit_ts)
        payload = {"action": "remember", "scope": scope,
                   "text_sha256": sha256_text(text)}
        check_human(provenance, "memory", "save a memory",
                    target=scope, payload=payload)
        item = {"id": new_id("mem"), "text": text, "scope": scope,
                "citations": verified, "citation_support": support,
                "status": "current", "learned_at": self._now(),
                "superseded_by": None}

        def txn(store):
            ensure_capacity(len(txn_items(store)), MAX_MEMORIES,
                            "memories")
            require_human(provenance, "memory", "save a memory",
                          target=scope, payload=payload)
            return txn_put(store, item, "memory_saved", ts=audit_ts)
        return store_transaction(self.store, txn)

    def supersede(self, old_id, text, citations, provenance=None,
                  ts=None):
        text = clean(text, "memory text", 4000)
        audit_ts = self._audit_ts(ts)
        old = self.store.get(old_id)
        if old["status"] != "current":
            raise PatternError(f"memory {old_id} already superseded")
        scope = old.get("scope")
        if not scope:
            raise PatternError(
                "legacy memory without a scope cannot be superseded "
                "(fail-closed; re-remember it under a scope)")
        verified, support = self._verified(text, citations, audit_ts)
        payload = {"action": "supersede", "scope": scope,
                   "text_sha256": sha256_text(text)}
        check_human(provenance, "memory", "supersede a memory",
                    target=old_id, payload=payload)
        new = {"id": new_id("mem"), "text": text, "scope": scope,
               "citations": verified, "citation_support": support,
               "status": "pending", "learned_at": self._now(),
               "superseded_by": None}

        def txn(store):
            items = {i["id"]: i for i in txn_items(store)}
            current_old = items.get(old_id)
            if current_old is None \
                    or current_old["status"] != "current":
                raise PatternError(
                    f"memory {old_id} already superseded")
            ensure_capacity(len(items), MAX_MEMORIES, "memories")
            require_human(provenance, "memory",
                          "supersede a memory", target=old_id,
                          payload=payload)
            # Pending first, then flip old, then activate new — all
            # under one lock, so a racing supersede loses cleanly
            # and no half-visible memory escapes.
            txn_put(store, new, "memory_saved", ts=audit_ts)
            current_old.update(status="superseded",
                               superseded_by=new["id"])
            txn_put(store, current_old, "memory_superseded",
                    ts=audit_ts)
            new["status"] = "current"
            return txn_put(store, new, "memory_activated",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def search(self, query, scope=None, include_superseded=False,
               provenance=None):
        if not isinstance(query, str):
            raise PatternError("search query is required")
        wanted = tokens(query)
        if not wanted:
            raise PatternError("search query is required")
        scope = clean(scope, "memory scope", 80)
        if not isinstance(include_superseded, bool):
            raise PatternError("include_superseded must be a boolean")
        require_human(
            provenance, "memory", "search memories", target=scope,
            payload={"action": "search",
                     "include_superseded": include_superseded,
                     "query_sha256": sha256_text(query)})
        hits = []
        for memory in self.store.all():
            if memory.get("scope") != scope:
                continue
            if memory["status"] == "pending":
                continue
            if memory["status"] == "revoked":
                continue
            if memory["status"] != "current" \
                    and not include_superseded:
                continue
            score = len(wanted & tokens(memory["text"]))
            if score:
                hits.append((score, memory))
        return [dict(m, score=s, provenance=self._provenance(m))
                for s, m in sorted(
                    hits, key=lambda h: (-h[0], -h[1]["learned_at"]))]

    def _provenance(self, memory):
        return {"learned_at": memory["learned_at"],
                "scope": memory.get("scope"),
                "status": memory["status"],
                "superseded_by": memory["superseded_by"],
                "sources": [{"source_ref": c["source_ref"],
                             "quote": c["quote"],
                             "quote_sha256": c["quote_sha256"]}
                            for c in memory["citations"]]}

    def explain(self, memory_id, provenance=None):
        memory = self.store.get(memory_id)
        if not memory.get("scope"):
            raise PatternError(
                "legacy memory without a scope cannot be explained "
                "(fail-closed)")
        require_human(
            provenance, "memory", "explain a memory",
            target=memory_id,
            payload={"action": "explain", "scope": memory["scope"],
                     "status": memory["status"]})
        return {"id": memory["id"], "text": memory["text"],
                "scope": memory["scope"],
                "provenance": self._provenance(memory)}

    def revoke_memory(self, memory_id, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        memory = self.store.get(memory_id)
        payload = {"action": "revoke_memory",
                   "memory_id": memory_id}
        check_human(provenance, "memory", "revoke a memory",
                    target=memory_id, payload=payload)
        def txn(store):
            items = {i["id"]: i for i in txn_items(store)}
            cur = items.get(memory_id)
            if cur is None:
                raise PatternError(f"memory {memory_id} not found")
            if cur["status"] == "revoked":
                return cur
            require_human(provenance, "memory",
                          "revoke a memory", target=memory_id,
                          payload=payload)
            cur.update(status="revoked")
            return txn_put(store, cur, "memory_revoked",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def revoke_source(self, source_ref, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        payload = {"action": "revoke_source",
                   "source_ref": source_ref}
        check_human(provenance, "memory", "revoke a source",
                    target=source_ref, payload=payload)
        revoked, degraded = [], []
        def txn(store):
            require_human(provenance, "memory",
                          "revoke a source", target=source_ref,
                          payload=payload)
            for item in txn_items(store):
                if item["status"] == "revoked":
                    continue
                refs = {c["source_ref"]
                        for c in item.get("citations", [])}
                if refs and refs <= {source_ref}:
                    item.update(status="revoked")
                    txn_put(store, item, "memory_revoked",
                            ts=audit_ts)
                    revoked.append(item["id"])
                elif source_ref in refs:
                    degraded.append(item["id"])
            return {"source_ref": source_ref,
                    "revoked": sorted(revoked),
                    "degraded": sorted(degraded)}
        return store_transaction(self.store, txn)

    def verify_audit(self):
        return self.store.verify_audit()
