"""One revocation owner for chat and organism memory.

The app writes user-visible chat memories to
``chat-memory.sqlite3`` while the proof-carrying organism store
uses ``memory.db`` in the same home.  They are different schemas,
but a human revocation must reach both: otherwise the CLI can
report "not found" for a memory that chat recall still serves
(brutal reaudit v8.1, section 7e).

This module is the single coordination point.  It does not merge
the schemas or invent a second recall path; it applies the same
human-stamped revocation to whichever store owns the id/source,
propagates each store's own derived-child/FTS rules, and only
reports not-found when neither store knows the target.
"""
import pathlib

from mothership_app import chat_transport
from mothership_organism.memory import MemoryGateError, MemoryStore
from mothership_trust.authority import is_human


class UnifiedMemoryRevoker:
    """Human-stamped revocation across both memory stores."""

    def __init__(self, home, chat_memory=None,
                 organism_store=None,
                 trusted_registry=None):
        self.home = pathlib.Path(home).expanduser()
        self._chat_memory = chat_memory
        self._owns_chat = False
        self._organism_store = organism_store
        self._owns_organism = False
        self._trusted_registry = trusted_registry

    def close(self):
        if self._owns_chat and self._chat_memory is not None:
            self._chat_memory.close()
        if self._owns_organism and \
                self._organism_store is not None:
            self._organism_store.close()
        self._chat_memory = None
        self._organism_store = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def _chat(self):
        if self._chat_memory is None:
            path = self.home / "chat-memory.sqlite3"
            if not path.exists():
                return None
            self._chat_memory = chat_transport.MemoryFTS(path)
            self._owns_chat = True
        return self._chat_memory

    def _organism(self):
        if self._organism_store is None:
            path = self.home / "memory.db"
            if not path.exists():
                return None
            self._organism_store = MemoryStore(
                path,
                trusted_registry=self._trusted_registry)
            self._owns_organism = True
        return self._organism_store

    @staticmethod
    def _is_not_found(error):
        text = str(error)
        return text == "generic" or text.startswith(
            "memory not found")

    @classmethod
    def _partial(cls, errors):
        """Audit v0.10.21 #3: a real per-store failure must
        never be reported as plain success.  Not-found in
        one store is normal (the other store owns the id);
        anything else is partial."""
        return any(not cls._is_not_found(e)
                   for e in errors.values())

    def _open(self, name, errors):
        try:
            return (self._chat() if name == "chat"
                    else self._organism())
        except Exception as exc:  # corrupt/locked store
            errors[name] = f"{type(exc).__name__}: {exc}"
            return None

    @staticmethod
    def _check_actor(actor, reason):
        if not isinstance(actor, str) or not actor.strip() \
                or len(actor) > 120:
            raise MemoryGateError(
                "revocation needs a named actor")
        if not isinstance(reason, str) or len(reason) > 500:
            raise MemoryGateError(
                "revocation reason must be text of at most "
                "500 characters")
        return actor.strip(), reason.strip()

    @staticmethod
    def _check_stamp(provenance, target, payload):
        # Non-consuming check: the same one-shot stamp must
        # still be presentable to the organism store, whose
        # gate consumes it.  Chat-only revocation consumes it
        # in _consume_stamp after the mutation succeeds.
        if not is_human(
                provenance, "memory_revoke", target=target,
                payload=payload, consume=False):
            raise MemoryGateError(
                "human authority stamp + named actor required "
                "to revoke memory")

    @staticmethod
    def _consume_stamp(provenance, target, payload):
        return is_human(
            provenance, "memory_revoke", target=target,
            payload=payload, consume=True)

    def revoke_memory(self, memory_id, actor=None,
                      provenance=None, reason=""):
        actor, reason = self._check_actor(actor, reason)
        if not isinstance(memory_id, str) \
                or not memory_id.strip():
            raise MemoryGateError("memory id is required")
        memory_id = memory_id.strip()
        self._check_stamp(
            provenance, memory_id,
            {"action": "revoke_memory",
             "memory_id": memory_id, "actor": actor})

        results = {}
        errors = {}
        chat = self._open("chat", errors)
        if chat is not None:
            try:
                results["chat"] = chat.revoke_memory(
                    memory_id, actor=actor, reason=reason)
            except chat_transport.ChatError as exc:
                errors["chat"] = str(exc)
        organism = self._open("organism", errors)
        if organism is not None:
            try:
                results["organism"] = organism.revoke_memory(
                    memory_id, actor=actor,
                    provenance=provenance, reason=reason)
            except MemoryGateError as exc:
                errors["organism"] = str(exc)
        if organism is None and results:
            self._consume_stamp(
                provenance, memory_id,
                {"action": "revoke_memory",
                 "memory_id": memory_id, "actor": actor})
        if not results:
            raise MemoryGateError(
                f"memory not found: {memory_id}")
        revoked = []
        degraded = []
        for result in results.values():
            for mid in result.get("revoked") or []:
                if mid not in revoked:
                    revoked.append(mid)
            for mid in result.get("degraded") or []:
                if mid not in degraded:
                    degraded.append(mid)
        return {
            "memory_id": memory_id,
            "already_revoked": all(
                bool(r.get("already_revoked"))
                for r in results.values()),
            "revoked": revoked,
            "degraded": degraded,
            "stores": results,
            "store_errors": errors,
            "partial": self._partial(errors),
        }

    def revoke_source(self, source_ref, actor=None,
                      provenance=None, reason=""):
        actor, reason = self._check_actor(actor, reason)
        if not isinstance(source_ref, str) \
                or not source_ref.strip() \
                or len(source_ref) > 500:
            raise MemoryGateError("source_ref is required")
        source_ref = source_ref.strip()
        self._check_stamp(
            provenance, source_ref,
            {"action": "revoke_source",
             "source_ref": source_ref, "actor": actor})

        results = {}
        errors = {}
        # Chat source labels "user"/"user-supersede" are generic
        # and cannot be mass-revoked in the chat store.  That
        # refusal must not block a real organism citation source
        # with the same spelling, so it is recorded per store.
        chat = self._open("chat", errors)
        if chat is not None:
            try:
                results["chat"] = chat.revoke_source(
                    source_ref, actor=actor, reason=reason)
            except chat_transport.ChatError as exc:
                errors["chat"] = str(exc)
        organism = self._open("organism", errors)
        if organism is not None:
            try:
                results["organism"] = organism.revoke_source(
                    source_ref, actor=actor,
                    provenance=provenance, reason=reason)
            except MemoryGateError as exc:
                errors["organism"] = str(exc)
        if organism is None and results:
            self._consume_stamp(
                provenance, source_ref,
                {"action": "revoke_source",
                 "source_ref": source_ref, "actor": actor})
        if not results:
            detail = "; ".join(
                f"{name}: {error}"
                for name, error in sorted(errors.items()))
            raise MemoryGateError(
                "source could not be revoked in any memory "
                f"store ({detail or 'no memory store found'})")
        revoked = []
        degraded = []
        for result in results.values():
            for mid in result.get("revoked") or []:
                if mid not in revoked:
                    revoked.append(mid)
            for mid in result.get("degraded") or []:
                if mid not in degraded:
                    degraded.append(mid)
        return {
            "source_ref": source_ref,
            "already_revoked": all(
                bool(r.get("already_revoked"))
                for r in results.values()),
            "revoked": revoked,
            "degraded": degraded,
            "stores": results,
            "store_errors": errors,
            "partial": self._partial(errors),
        }
