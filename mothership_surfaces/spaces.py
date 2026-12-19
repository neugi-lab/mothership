"""Living spaces / artifacts (personal-agent pattern: Spaces + artifacts).

v0.5.0 registered durable documents hash-pinned; a *living* space
additionally versions: every edit is a new immutable version,
rollback creates a new version pointing at old content (history is
never rewritten), and sharing is a scoped human grant
(view|edit, revocable, expiring). Content is stored as text with a
sha256 per version; ``verify`` re-hashes. No host UI runtime is
claimed — ``ui/feed.html`` is a labelled demo surface, and a real
interactive space still needs a host the stdlib slice lacks.

v0.5.8 Lane A: reads are authenticated (human stamp bound to the
space, or a per-grantee secret issued at share time — a bare actor
name proves nothing and impersonates nobody), grant expiry is
judged by the host clock with a mandatory default and maximum,
ids are unguessable, and edits are locked read-check-writes so
concurrent editors cannot lose each other's versions.
"""
from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, hash_secret, new_id,
                      new_secret, require_human, secret_matches,
                      sha256_text, store_transaction, txn_items,
                      txn_put, validate_expires_at)

ROLES = ("view", "edit")
DEFAULT_SHARE_TTL = 7 * 86400
MAX_SHARE_TTL = 30 * 86400
MAX_SPACES = 500
MAX_VERSIONS = 1000
MAX_GRANTS = 50


class SpaceRegistry(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "space_v057")

    # -- helpers -------------------------------------------------------
    def _space(self, space_id):
        if not isinstance(space_id, str) or not space_id:
            raise PatternError("space id is required")
        return self.store.get(space_id)

    @staticmethod
    def _current_of(space):
        version = space["versions"][-1]
        return {"id": space["id"], "title": space["title"],
                "version": version["version"],
                "content": version["content"],
                "sha256": version["sha256"],
                "versions": len(space["versions"])}

    def _live_grant(self, space, actor, grant_token, roles):
        """Authenticated grant: name + per-grantee secret, unexpired
        on the host clock. Legacy grants without a secret hash (or
        without expiry) fail closed."""
        if not isinstance(actor, str) or not actor:
            return None
        at = self._now()
        for grant in space["grants"]:
            if grant["actor"] == actor and grant["role"] in roles \
                    and not grant["revoked"] \
                    and isinstance(grant.get("expires_at"),
                                   (int, float)) \
                    and grant["expires_at"] > at \
                    and secret_matches(grant_token,
                                       grant.get("token_sha256")):
                return grant
        return None

    def _authorize_read(self, space, provenance, actor, grant_token,
                        action):
        if provenance is not None:
            return require_human(
                provenance, "spaces", f"{action} a space",
                target=space["id"], payload={"action": action})
        if self._live_grant(space, actor, grant_token, ROLES):
            return actor
        raise PatternError(
            f"{action} denied: human stamp or authenticated view "
            "grant required (default-deny)")

    # -- create / read ---------------------------------------------------
    def create(self, title, content, provenance=None, ts=None):
        title = clean(title, "title", 300)
        content = clean(content, "space content", 200000)
        audit_ts = self._audit_ts(ts)
        payload = {"action": "create", "title": title,
                   "content_sha256": sha256_text(content)}
        check_human(provenance, "spaces", "create a space",
                    payload=payload)
        at = self._now()

        def txn(store):
            ensure_capacity(len(txn_items(store)), MAX_SPACES,
                            "spaces")
            require_human(provenance, "spaces", "create a space",
                          payload=payload)
            item = {"id": new_id("space"), "title": title,
                    "status": "active", "created_at": at,
                    "versions": [{"version": 1, "content": content,
                                  "sha256": sha256_text(content),
                                  "author": "human", "at": at,
                                  "note": "created"}],
                    "grants": []}
            return txn_put(store, item, "space_created", ts=audit_ts)
        return store_transaction(self.store, txn)

    def current(self, space_id, provenance=None, actor=None,
                grant_token=None):
        space = self._space(space_id)
        self._authorize_read(space, provenance, actor, grant_token,
                             "view")
        return self._current_of(space)

    def history(self, space_id, provenance=None, actor=None,
                grant_token=None):
        space = self._space(space_id)
        self._authorize_read(space, provenance, actor, grant_token,
                             "history")
        return [{k: v[k] for k in
                 ("version", "sha256", "author", "at", "note")}
                for v in space["versions"]]

    def verify(self, space_id, provenance=None, actor=None,
               grant_token=None):
        space = self._space(space_id)
        self._authorize_read(space, provenance, actor, grant_token,
                             "verify")
        bad = [v["version"] for v in space["versions"]
               if sha256_text(v["content"]) != v["sha256"]]
        return {"id": space_id, "ok": not bad, "bad_versions": bad,
                "versions": len(space["versions"])}

    def list(self, provenance=None):
        require_human(provenance, "spaces", "list spaces",
                      payload={"action": "list"})
        return [{"id": s["id"], "title": s["title"],
                 "status": s["status"],
                 "version": s["versions"][-1]["version"]}
                for s in self.store.all()]

    # -- edit / rollback ---------------------------------------------------
    def edit(self, space_id, content, actor=None, provenance=None,
             grant_token=None, note="edit", ts=None):
        content = clean(content, "space content", 200000)
        note = clean(note, "note", 300)
        audit_ts = self._audit_ts(ts)
        space = self._space(space_id)
        if space["status"] != "active":
            raise PatternError(f"space {space_id} is {space['status']}")
        if sha256_text(content) == space["versions"][-1]["sha256"]:
            raise PatternError("no change: identical to current version")
        payload = {"action": "edit",
                   "content_sha256": sha256_text(content)}
        if provenance is not None:
            check_human(provenance, "spaces", "edit a space",
                        target=space_id, payload=payload)
            author = provenance["actor"]
        elif self._live_grant(space, actor, grant_token, ("edit",)):
            author = actor
        else:
            raise PatternError(
                "edit denied: no live authenticated edit grant and "
                "no human stamp (default-deny)")
        at = self._now()

        def txn(store):
            current = store.data["items"].get(space_id)
            if current is None or current["status"] != "active":
                raise PatternError(f"space {space_id} is not active")
            # Re-check authorisation against locked state: a grant
            # revoked (or expired) since the pre-check must not edit.
            if provenance is not None:
                require_human(provenance, "spaces", "edit a space",
                              target=space_id, payload=payload)
            elif not self._live_grant(current, actor, grant_token,
                                      ("edit",)):
                raise PatternError("edit grant no longer live")
            if sha256_text(content) == \
                    current["versions"][-1]["sha256"]:
                raise PatternError(
                    "no change: identical to current version")
            ensure_capacity(len(current["versions"]), MAX_VERSIONS,
                            "space versions")
            current["versions"].append({
                "version": len(current["versions"]) + 1,
                "content": content, "sha256": sha256_text(content),
                "author": author, "at": at, "note": note})
            saved = txn_put(store, current, "space_edited",
                            ts=audit_ts)
            return self._current_of(saved)
        return store_transaction(self.store, txn)

    def rollback(self, space_id, to_version, provenance=None, ts=None):
        if isinstance(to_version, bool) \
                or not isinstance(to_version, int) or to_version < 1:
            raise PatternError("to_version must be a positive integer")
        audit_ts = self._audit_ts(ts)
        space = self._space(space_id)
        if not any(v["version"] == to_version
                   for v in space["versions"]):
            raise PatternError(f"unknown version {to_version}")
        payload = {"action": "rollback", "to_version": to_version}
        check_human(provenance, "spaces", "roll back a space",
                    target=space_id, payload=payload)
        at = self._now()

        def txn(store):
            current = store.data["items"].get(space_id)
            if current is None:
                raise PatternError(f"unknown space {space_id}")
            match = [v for v in current["versions"]
                     if v["version"] == to_version]
            if not match:
                raise PatternError(f"unknown version {to_version}")
            ensure_capacity(len(current["versions"]), MAX_VERSIONS,
                            "space versions")
            require_human(provenance, "spaces", "roll back a space",
                          target=space_id, payload=payload)
            current["versions"].append({
                "version": len(current["versions"]) + 1,
                "content": match[0]["content"],
                "sha256": match[0]["sha256"],
                "author": provenance["actor"], "at": at,
                "note": f"rollback to v{to_version}"})
            saved = txn_put(store, current, "space_rolled_back",
                            ts=audit_ts)
            return self._current_of(saved)
        return store_transaction(self.store, txn)

    # -- sharing -----------------------------------------------------------
    def share(self, space_id, actor, role, expires_at=None,
              provenance=None, ts=None):
        actor = clean(actor, "actor", 120)
        if role not in ROLES:
            raise PatternError(f"role must be one of {ROLES}")
        audit_ts = self._audit_ts(ts)
        self._space(space_id)
        expiry, explicit = validate_expires_at(
            expires_at, self._now(), DEFAULT_SHARE_TTL, MAX_SHARE_TTL)
        payload = {"action": "share", "actor": actor, "role": role,
                   "expires_at": explicit}
        check_human(provenance, "spaces", "share a space",
                    target=space_id, payload=payload)
        secret = new_secret()
        grant = {"actor": actor, "role": role, "expires_at": expiry,
                 "revoked": False, "granted_at": self._now(),
                 "token_sha256": hash_secret(secret)}

        def txn(store):
            current = store.data["items"].get(space_id)
            if current is None:
                raise PatternError(f"unknown space {space_id}")
            others = [g for g in current["grants"]
                      if g["actor"] != actor]
            ensure_capacity(len(others), MAX_GRANTS, "space grants")
            require_human(provenance, "spaces", "share a space",
                          target=space_id, payload=payload)
            current["grants"] = others + [grant]
            txn_put(store, current, "space_shared", ts=audit_ts)
            # The secret is returned once, to the human who shared;
            # only its hash is stored.
            return dict(grant, grant_token=secret)
        return store_transaction(self.store, txn)

    def revoke_share(self, space_id, actor, provenance=None, ts=None):
        actor = clean(actor, "actor", 120)
        audit_ts = self._audit_ts(ts)
        space = self._space(space_id)
        if not any(g["actor"] == actor and not g["revoked"]
                   for g in space["grants"]):
            raise PatternError(f"no live share for {actor!r}")
        payload = {"action": "revoke_share", "actor": actor}
        check_human(provenance, "spaces", "revoke a space share",
                    target=space_id, payload=payload)

        def txn(store):
            current = store.data["items"].get(space_id)
            hit = False
            for grant in (current or {}).get("grants", []):
                if grant["actor"] == actor and not grant["revoked"]:
                    grant["revoked"] = True
                    hit = True
            if not hit:
                raise PatternError(f"no live share for {actor!r}")
            require_human(provenance, "spaces",
                          "revoke a space share", target=space_id,
                          payload=payload)
            txn_put(store, current, "space_share_revoked",
                    ts=audit_ts)
            return {"id": space_id, "actor": actor, "revoked": True}
        return store_transaction(self.store, txn)

    def can_view(self, space_id, actor, grant_token=None, ts=None):
        """Authenticated view check; ``ts`` never moves expiry."""
        self._audit_ts(ts)
        space = self._space(space_id)
        return self._live_grant(space, actor, grant_token,
                                ROLES) is not None

    def verify_audit(self):
        return self.store.verify_audit()
