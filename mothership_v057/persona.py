"""Avatar / persona settings (personal-agent pattern: identity settings).

Name, vibe, signature mark, language and tone are human-owned
settings: only a human stamp changes them, data can never rename
the assistant. Avatar *generation* is a seam — no image provider
is bundled, ``request_avatar`` records the brief and says so
instead of faking a picture.

v0.5.8 Lane A: field values must be strings (no silent ``str()``
coercion of dicts/objects into settings), stamps are bound to the
exact field set being changed, validation precedes stamp
consumption, and avatar requests are capped/rate-limited.
``get()`` stays unauthenticated: persona is display identity.
"""
from ._common import (DEMO_LABEL, HostClock, JsonStore, PatternError,
                      check_human, clean, ensure_capacity,
                      ensure_rate, new_id, require_human, sha256_text,
                      store_transaction, txn_items, txn_put)

DEFAULTS = {"name": "NeuGI MotherShip", "vibe": "sharp, warm, calm",
            "signature": "NG", "language": "en",
            "tone": "plain human language, result first"}
MAX_AVATAR_REQUESTS = 50
AVATAR_RATE = 5            # per hour


class PersonaStore(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "persona_v057")

    def get(self):
        try:
            return self.store.get("persona")
        except PatternError:
            return dict(DEFAULTS, id="persona", status="default",
                        avatar={"kind": "initials",
                                "label": DEFAULTS["signature"]})

    def update(self, provenance=None, ts=None, **fields):
        unknown = set(fields) - set(DEFAULTS)
        if unknown:
            raise PatternError(
                f"unknown persona fields: {sorted(unknown)}")
        if not fields:
            raise PatternError("nothing to update")
        cleaned = {key: clean(value, key, 200)
                   for key, value in fields.items()}
        audit_ts = self._audit_ts(ts)
        payload = {"action": "update", "fields": cleaned}
        check_human(provenance, "persona",
                    "change persona settings", target="persona",
                    payload=payload)

        def txn(store):
            items = {i["id"]: i for i in txn_items(store)}
            current = items.get("persona") or dict(
                DEFAULTS, id="persona", status="default")
            require_human(provenance, "persona",
                          "change persona settings",
                          target="persona", payload=payload)
            current.update(cleaned)
            current.update(id="persona", status="custom",
                           updated_at=self._now(),
                           avatar={"kind": "initials",
                                   "label": current["signature"]})
            return txn_put(store, current, "persona_updated",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def request_avatar(self, brief, provenance=None, ts=None):
        brief = clean(brief, "avatar brief", 1000)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "request_avatar",
                   "brief_sha256": sha256_text(brief)}
        check_human(provenance, "persona", "request an avatar",
                    payload=payload)
        at = self._now()

        def txn(store):
            requests = [i for i in txn_items(store)
                        if i.get("status") == "queued_no_provider"]
            ensure_capacity(len(requests), MAX_AVATAR_REQUESTS,
                            "avatar requests")
            ensure_rate([r["requested_at"] for r in requests], at,
                        3600, AVATAR_RATE, "avatar requests")
            require_human(provenance, "persona", "request an avatar",
                          payload=payload)
            item = {"id": new_id("avatar"), "brief": brief,
                    "status": "queued_no_provider",
                    "label": DEMO_LABEL, "requested_at": at}
            return txn_put(store, item, "avatar_requested",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def verify_audit(self):
        return self.store.verify_audit()
