"""Shared plumbing for the personal-agent-pattern modules (v0.5.0 addendum).

Product patterns adopted, implementations original: scoped connector
grants, per-topic threads, goals/tracking, tap-to-decide options,
background handoffs, scheduled heartbeat. Every store is an
HMAC-sealed JSON document beside a hash-chained audit log; every
state change is
appended to that log. Proof rule is unchanged from the core: a claim,
result or completion enters only with a verbatim citation verified
deterministically at write time.
"""
import contextlib
import copy
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import json
import os
import pathlib
import stat
import threading
import time

from mothership_organism._log import HashChainLog

from .firewall import (SealError, hmac_seal, hmac_verify,
                       store_hmac_key)


class PatternError(ValueError):
    """A pattern-store operation was refused (fail-closed)."""


class SealedStoreError(PatternError):
    """A sealed store failed verification at load (tamper,
    corruption, missing key/anchor): fail-closed, and the one
    type entry points catch to answer with a human message
    instead of a raw traceback (audit v0.10.11 error UX)."""


def describe_sealed_store_failure(exc):
    """Human wording for a SealedStoreError, one owner for the
    CLI and the desktop shell. The technical detail (store
    path + which check failed, never secret material) stays in
    the message so the user can act on the exact file."""
    return (
        "MotherShip refused to start: a sealed local store "
        "failed its integrity check, so its contents are not "
        "trusted and nothing was loaded from it. This usually "
        "means the file was edited, corrupted, or copied "
        "without its key/anchor files. Detail: "
        f"{exc}. Restore the store (and its .anchor.json / "
        ".audit.jsonl companions) from a backup, or move the "
        "named file aside and start again to create a fresh "
        "store; moving it aside loses what was in it (for "
        "settings.json your settings, for vault.json your "
        "stored keys).")


class _AnchoredAuditLog(HashChainLog):
    """Audit log whose appends keep the store anchor in step.

    Several pattern modules append audit-only events directly
    (connector/approval decisions, curiosity spends) instead of
    going through JsonStore.put. Those appends used to leave the
    sealed anchor behind the chain, which load tolerated -- and
    that tolerance is exactly what let an edited/forged tail
    pass. Now a direct append is one locked store transaction:
    reload, verify the existing anchor exactly (a missing or
    tampered anchor refuses the append instead of being
    overwritten), append, re-anchor. Appends already inside a
    put transaction (lock depth > 0) skip the reload/verify:
    the put's _save has just anchored the pre-append state.
    """

    _store = None

    def append(self, event, detail=None, ts=None):
        store = self._store
        if store is None:
            return super().append(event, detail, ts=ts)
        nested = getattr(store._lock_local, "depth", 0) > 0
        with store._locked():
            if not nested:
                store._reload()
                store._verify_anchor()
            record = super().append(event, detail, ts=ts)
            store._write_anchor()
            return record


def now(ts=None):
    return float(ts if ts is not None else time.time())


def verify_citations(citations, required=True,
                     trusted_registry=None, ts=None,
                     allow_unpinned_sources=False):
    """Verify verbatim quotes against their sources; return pinned form.

    v0.5.4 P0-2: a trusted registry is REQUIRED. Without one, a
    fabricated source+quote pair verifies against itself, so the
    default is fail-closed; ``allow_unpinned_sources=True`` is an
    explicit test/dev opt-out that production paths must not use.
    """
    citations = citations or []
    if required and not citations:
        raise PatternError("proof required: at least one citation")
    if citations and trusted_registry is None \
            and not allow_unpinned_sources:
        raise PatternError(
            "trusted source registry required: unpinned citations "
            "can fabricate source+quote together (fail-closed)")
    verified = []
    for citation in citations:
        if not isinstance(citation, dict):
            raise PatternError("citation must be an object")
        quote = citation.get("quote") or ""
        source_ref = citation.get("source_ref") or ""
        if len(quote.strip()) < 8:
            raise PatternError("citation quote missing or too short")
        if not source_ref.strip():
            raise PatternError("citation source_ref is required")
        source_text = citation.get("source_text")
        if source_text is not None and len(source_text) > 2_000_000:
            raise PatternError("citation source exceeds 2 MB cap")
        if source_text is None and citation.get("source_path"):
            path = pathlib.Path(citation["source_path"]).expanduser()
            if not path.is_file():
                raise PatternError(f"citation source not found: {source_ref}")
            if path.stat().st_size > 2_000_000:
                raise PatternError("citation source exceeds 2 MB cap")
            source_text = path.read_text(errors="replace", encoding="utf-8")
        if source_text is None:
            raise PatternError(
                "unverifiable citation: pass source_text or source_path")
        if quote not in source_text:
            raise PatternError(
                f"citation quote is not verbatim in its source ({source_ref})")
        if trusted_registry is not None:
            trusted_registry.check(source_ref, source_text, ts=ts)
        verified.append({
            "source_ref": source_ref, "quote": quote,
            "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(),
            "source_sha256": hashlib.sha256(source_text.encode()).hexdigest(),
        })
    return verified


class JsonStore:
    """One HMAC-sealed JSON document + hash-chained audit log.

    v0.5.3 integration: the seal approvals/citations got in lane A
    now covers EVERY pattern store (goals, threads, connectors,
    decisions, handoff, surfaces, heartbeat, curiosity, cron, MCP
    launch approvals). A plain ``content_sha256`` is forgeable by
    whoever edits the file, and deleting it used to skip the check;
    the document therefore also carries ``content_hmac`` under a
    key from env ``NEUGI_STORE_HMAC_KEY`` or a mode-0600 key file
    beside the store. A missing/forged seal, a missing key for an
    existing store, or a legacy unsealed document is refused
    fail-closed (legacy stores need an explicit human
    re-create/migration; they are never silently trusted).
    """

    def __init__(self, path, kind, hmac_key=None, key_path=None):
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.kind = kind
        self._lock_local = threading.local()
        # Last state known to match disk; _save() diffs local
        # mutations against it so a reload-under-lock (R10) does
        # not erase the caller's own pending change.
        self._base_data = None
        self.audit = _AnchoredAuditLog(
            self.path.with_suffix(self.path.suffix + ".audit.jsonl"))
        self.audit._store = self
        # Load/create under the store lock (lane A item 4): a
        # constructor racing another instance's put must not
        # observe the mid-transaction store/anchor pair and
        # refuse a legitimate write as a rollback.
        with self._locked():
            try:
                self._load_or_create(hmac_key, key_path)
            except PatternError as exc:
                # Load-time verification failures get the typed
                # subclass entry points turn into a human
                # message; still fail-closed, same detail.
                raise SealedStoreError(str(exc)) from exc

    def _load_or_create(self, hmac_key, key_path):
        kind = self.kind
        if self.path.exists() or self.path.is_symlink():
            # Regular file only (v0.6.9 lane A): a FIFO store
            # blocked read_text forever, a directory crashed
            # with a raw OSError, a symlink was followed.
            if not stat.S_ISREG(self.path.lstat().st_mode):
                raise PatternError(
                    f"sealed {kind} store {self.path} is not a "
                    "regular file; refusing to load")
            try:
                self._key = store_hmac_key(
                    self.path, key=hmac_key, key_path=key_path,
                    create=False)
            except SealError as exc:
                raise PatternError(str(exc)) from exc
            if self._key is None:
                raise PatternError(
                    f"sealed {kind} store {self.path} exists but no "
                    "HMAC key is available (env or key file); "
                    "refusing to load unverifiable state")
            self.data = self._read_sealed_doc(self._key)
            # P1-1: rollback/truncation must fail at load, not
            # only when someone remembers verify_audit().
            self._verify_anchor()
            self._snapshot_base()
        else:
            try:
                self._key = store_hmac_key(
                    self.path, key=hmac_key, key_path=key_path,
                    create=True)
            except SealError as exc:
                raise PatternError(str(exc)) from exc
            self.data = {"counter": 0, "items": {}}
            self._save(_lock_held=True)

    def _read_sealed_doc(self, key):
        """Parse + seal-verify the store document; PatternError
        on any break. Shared by load and recover_anchor so
        recovery stands on exactly the load-time evidence."""
        kind = self.kind
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError,
                OSError) as exc:
            raise PatternError(
                f"corrupt {kind} store {self.path}: {exc}; "
                "refusing to treat it as empty") from exc
        if not isinstance(doc, dict) \
                or not doc.get("content_hmac") \
                or not doc.get("content_sha256"):
            raise PatternError(
                f"unsealed {kind} store {self.path}: content "
                "hash/HMAC missing; refusing to load "
                "(tamper or legacy document)")
        body = {k: v for k, v in doc.items()
                if k != "content_hmac"}
        if not hmac_verify(key, f"jsonstore:{kind}", body,
                           doc["content_hmac"]):
            raise PatternError(
                f"tampered {kind} store {self.path}: HMAC seal "
                "mismatch; refusing to load")
        content = {k: v for k, v in doc.items()
                   if k not in ("content_hmac",
                                "content_sha256")}
        digest = hashlib.sha256(json.dumps(
            content, sort_keys=True).encode()).hexdigest()
        if digest != doc["content_sha256"]:
            raise PatternError(
                f"tampered {kind} store {self.path}: content "
                "hash mismatch; refusing to load")
        if not isinstance(doc.get("items"), dict) \
                or not isinstance(doc.get("counter"), int):
            raise PatternError(
                f"corrupt {kind} store {self.path}: missing "
                "counter/items; refusing to load")
        return doc

    @classmethod
    def recover_anchor(cls, path, kind, actor, provenance=None,
                       reason="", hmac_key=None, key_path=None):
        """Explicit human recovery for crash-between-append-and-
        anchor (the exact-anchor residual): the constructor
        refuses a store whose sealed anchor is behind its audit
        chain, and until now nothing could ever load it again.

        Recovery is a classmethod because the broken store
        cannot be constructed. It re-anchors ONLY the one
        shape a crash can produce, all under the store lock:
        store document seal-verifies, the sealed store anchor
        exists and seal-verifies, its store hash matches the
        document exactly, the audit chain recomputes in full,
        and the anchor's audit count/head is a true prefix of
        that chain (strictly behind, or already exact = no-op).
        The audit log's own anchor gets the same prefix test.
        Anything else refuses and writes nothing: anchor
        deleted/forged/ahead (truncation), broken chain, or a
        store hash the anchor never saw (crash before the
        anchor write inside _save is indistinguishable from a
        sealed rollback, so it stays refused, stated).
        A human stamp bound to this store + actor + reason is
        required, and the recovery itself is appended to the
        audit chain so the gap is audited, not erased."""
        from .authority import is_human
        if not str(actor or "").strip() \
                or not str(reason or "").strip():
            raise PatternError(
                "actor and reason are required for recovery")
        if not is_human(provenance, "jsonstore_recovery",
                        target=pathlib.Path(path).name,
                        payload={"actor": actor,
                                 "reason": reason,
                                 "kind": kind}):
            raise PatternError(
                "human authority stamp required for store "
                "anchor recovery")
        store = object.__new__(cls)
        store.path = pathlib.Path(path)
        store.kind = kind
        store._lock_local = threading.local()
        store.audit = _AnchoredAuditLog(
            store.path.with_suffix(
                store.path.suffix + ".audit.jsonl"))
        store.audit._store = store
        with store._locked():
            if not store.path.exists() \
                    or not stat.S_ISREG(
                        store.path.lstat().st_mode):
                raise PatternError(
                    f"sealed {kind} store {store.path} missing "
                    "or not a regular file; recovery refused")
            try:
                store._key = store_hmac_key(
                    store.path, key=hmac_key,
                    key_path=key_path, create=False)
            except SealError as exc:
                raise PatternError(str(exc)) from exc
            if store._key is None:
                raise PatternError(
                    f"sealed {kind} store {store.path} has no "
                    "HMAC key available; recovery refused")
            store.data = store._read_sealed_doc(store._key)
            anchor_path = store._anchor_path()
            if not anchor_path.exists():
                raise PatternError(
                    f"{kind} anchor missing; recovery refused "
                    "(anchor deletion has no prefix evidence)")
            try:
                anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError,
                    OSError) as exc:
                raise PatternError(
                    f"corrupt {kind} anchor: {exc}; recovery "
                    "refused") from exc
            if not isinstance(anchor, dict):
                raise PatternError(
                    f"corrupt {kind} anchor; recovery refused")
            body = {k: v for k, v in anchor.items()
                    if k != "anchor_hmac"}
            if not hmac_verify(
                    store._key, f"jsonstore-anchor:{kind}",
                    body, anchor.get("anchor_hmac")):
                raise PatternError(
                    f"tampered {kind} anchor; recovery refused")
            if anchor.get("store_sha256") != \
                    store.data.get("content_sha256"):
                raise PatternError(
                    f"{kind} store hash does not match sealed "
                    "anchor; recovery refused (rollback or "
                    "crash before the _save anchor write is "
                    "not distinguishable from one)")
            entries = store.audit.chain_entries()
            if entries is None:
                raise PatternError(
                    f"{kind} audit chain invalid; recovery "
                    "refused")
            count = anchor.get("audit_count")
            if isinstance(count, bool) \
                    or not isinstance(count, int) or count < 0 \
                    or count > len(entries):
                raise PatternError(
                    f"{kind} anchor audit count {count!r} is "
                    f"ahead of the chain ({len(entries)}); "
                    "recovery refused (truncation?)")
            prefix_head = entries[count - 1]["hash"] \
                if count else "0" * 64
            if anchor.get("audit_head") != prefix_head:
                raise PatternError(
                    f"{kind} anchor audit head is not a chain "
                    "prefix; recovery refused")
            log_state, _log_anchor = store.audit.anchor_state(
                entries)
            if entries and log_state == "refused":
                raise PatternError(
                    f"{kind} audit log anchor missing, forged, "
                    "ahead, or non-prefix; recovery refused")
            if count == len(entries) and (
                    log_state == "exact" or not entries):
                return {"recovered": False,
                        "reason": "anchor already exact",
                        "from_count": count,
                        "to_count": len(entries)}
            if log_state == "behind":
                store.audit.recover_anchor()
            store._write_anchor()
            # Audited, not erased: the recovery event joins the
            # chain (nested append re-anchors the store).
            store.audit.append("anchor_recovered", {
                "kind": kind, "actor": actor,
                "reason": reason, "from_count": count,
                "to_count": len(entries)})
            return {"recovered": True, "from_count": count,
                    "to_count": len(entries)}

    def _content_hash(self):
        body = {k: v for k, v in self.data.items()
                if k not in ("content_hmac", "content_sha256")}
        return hashlib.sha256(json.dumps(
            body, sort_keys=True).encode()).hexdigest()

    # -- cross-anchor store<->audit (v0.5.4 P1-1) ---------------------
    def _anchor_path(self):
        return self.path.with_suffix(self.path.suffix + ".anchor.json")

    def _audit_state(self):
        entries = self.audit.entries()
        return len(entries), (entries[-1]["hash"] if entries
                              else "0" * 64)

    def _write_anchor(self):
        count, head = self._audit_state()
        body = {"kind": self.kind,
                "store_sha256": self.data.get("content_sha256"),
                "audit_count": count, "audit_head": head}
        body["anchor_hmac"] = hmac_seal(
            self._key, f"jsonstore-anchor:{self.kind}", body)
        tmp = self._anchor_path().with_suffix(".tmp")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                     | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(body, sort_keys=True))
        tmp.replace(self._anchor_path())

    def _verify_anchor(self):
        """Rollback of the store alone, or truncation of the audit
        tail, must fail: the sealed anchor binds store hash to
        audit count+head. Rolling back store+audit+anchor together
        is pair-rollback and needs an external anchor (stated)."""
        anchor_path = self._anchor_path()
        if not anchor_path.exists():
            # Missing anchor is refused, never migrated or
            # re-anchored (lane A item 4): deleting the anchor
            # must not launder a rolled-back store or truncated
            # audit into a freshly anchored one. A brand-new
            # store writes its anchor at creation in _save().
            raise SealedStoreError(
                f"{self.kind} anchor missing; refusing load "
                "(anchor deletion is not a migration)")
        try:
            anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise SealedStoreError(
                f"corrupt {self.kind} anchor: {exc}") from exc
        body = {k: v for k, v in anchor.items()
                if k != "anchor_hmac"}
        if not hmac_verify(self._key,
                           f"jsonstore-anchor:{self.kind}", body,
                           anchor.get("anchor_hmac")):
            raise SealedStoreError(
                f"tampered {self.kind} anchor; refusing load")
        if anchor.get("store_sha256") != \
                self.data.get("content_sha256"):
            raise SealedStoreError(
                f"{self.kind} store rolled back or replaced: "
                "content hash does not match sealed anchor")
        # Full audit-chain verification at load (lane A item 4),
        # not just the anchor's count/head: an edited interior
        # entry keeps count and head fields intact, so only
        # re-hashing every record catches it. Count/head must
        # match the sealed anchor EXACTLY -- an unanchored tail
        # (forged append, or crash between audit append and
        # anchor write) is refused rather than laundered by the
        # next put; recovery is a human decision, not a load
        # side effect.
        try:
            chain_ok = self.audit.verify()
            entries = self.audit.entries()
        except (ValueError, UnicodeDecodeError, OSError) as exc:
            raise SealedStoreError(
                f"{self.kind} audit log unreadable: {exc}; "
                "refusing load") from exc
        if not chain_ok:
            raise SealedStoreError(
                f"{self.kind} audit chain invalid; refusing load")
        count = anchor.get("audit_count", 0)
        if len(entries) != count:
            raise SealedStoreError(
                f"{self.kind} audit log length {len(entries)} "
                f"does not match sealed anchor count {count} "
                "(truncation or unanchored tail)")
        head = entries[-1]["hash"] if entries else "0" * 64
        if head != anchor.get("audit_head"):
            raise SealedStoreError(
                f"{self.kind} audit head does not match anchor")
        return True

    def _reload(self):
        """Reload-under-lock support: another live instance's writes
        must not be lost or collide (P1-1)."""
        if not self.path.exists():
            return
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError):
            return
        if not isinstance(doc, dict) or \
                doc.get("content_sha256") == \
                self.data.get("content_sha256"):
            return
        body = {k: v for k, v in doc.items()
                if k != "content_hmac"}
        if not hmac_verify(self._key, f"jsonstore:{self.kind}",
                           body, doc.get("content_hmac")):
            raise SealedStoreError(
                f"tampered {self.kind} store on reload")
        counter = max(doc.get("counter", 0),
                      self.data.get("counter", 0))
        self.data = doc
        self.data["counter"] = counter
        self._verify_anchor()
        self._snapshot_base()

    def reload_from_disk(self):
        """Re-read the sealed document under the store lock.

        Cross-surface owner support (audit v0.10.23 X2): a
        long-lived instance must see cards another surface
        minted/resolved, instead of serving its constructor
        snapshot forever. Returns True when disk state changed.
        Malformed/tampered disk state raises, fail-closed.
        """
        with self._locked():
            before = self.data.get("content_sha256")
            if self.path.exists():
                try:
                    doc = json.loads(
                        self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError,
                        UnicodeDecodeError) as exc:
                    raise SealedStoreError(
                        f"tampered {self.kind} store on "
                        f"reload: {exc}") from exc
                if not isinstance(doc, dict):
                    raise SealedStoreError(
                        f"tampered {self.kind} store on reload")
            self._reload()
            return self.data.get("content_sha256") != before

    # -- R10: reload-under-lock without losing local mutation --
    def _snapshot_base(self):
        self._base_data = copy.deepcopy(self.data)

    def _local_delta(self):
        """Local mutations since the last disk-synced snapshot.

        Top-level keys and items are diffed per key/id, so an
        unrelated writer's keys/items survive the reload in
        _save(). A key/id changed on both sides resolves to the
        local value: it is the explicit mutation being saved.
        A brand-new None-valued key is skipped: constructors
        setdefault() such keys (e.g. ApprovalPolicy preset)
        without intending a write, and applying it would erase
        another writer's value. Clearing an existing key to
        None still applies (the key is in the base snapshot)."""
        base = getattr(self, "_base_data", None) or {}
        local = self.data
        skip = ("content_hmac", "content_sha256", "items",
                "counter")
        delta = {"set": {}, "del": [], "items_set": {},
                 "items_del": [],
                 "counter": local.get("counter", 0)}
        for key, value in local.items():
            if key in skip:
                continue
            if key not in base:
                if value is not None:
                    delta["set"][key] = copy.deepcopy(value)
            elif base[key] != value:
                delta["set"][key] = copy.deepcopy(value)
        for key in base:
            if key not in skip and key not in local:
                delta["del"].append(key)
        base_items = base.get("items") or {}
        local_items = local.get("items") or {}
        for item_id, item in local_items.items():
            if base_items.get(item_id) != item:
                delta["items_set"][item_id] = copy.deepcopy(item)
        for item_id in base_items:
            if item_id not in local_items:
                delta["items_del"].append(item_id)
        return delta

    def _apply_delta(self, delta):
        for key in delta["del"]:
            self.data.pop(key, None)
        self.data.update(copy.deepcopy(delta["set"]))
        items = self.data.setdefault("items", {})
        for item_id in delta["items_del"]:
            items.pop(item_id, None)
        items.update(copy.deepcopy(delta["items_set"]))
        self.data["counter"] = max(self.data.get("counter", 0),
                                   delta["counter"])

    def _save(self, _lock_held=False):
        """Persist self.data. Without _lock_held this is the
        mutate-then-save path (ApprovalPolicy.set_preset,
        curiosity budget): it now reloads under the store lock
        and re-applies only the local delta, so another
        process's intervening write is not lost (R10). With
        _lock_held the caller already reloaded inside _locked()
        (put/next_id/create) and the write is unchanged."""
        if _lock_held:
            self._write_sealed()
            return
        with self._locked():
            delta = self._local_delta()
            self._reload()
            self._apply_delta(delta)
            self._write_sealed()

    def _write_sealed(self):
        body = {k: v for k, v in self.data.items()
                if k not in ("content_hmac", "content_sha256")}
        body["content_sha256"] = hashlib.sha256(json.dumps(
            body, sort_keys=True).encode()).hexdigest()
        body["content_hmac"] = hmac_seal(
            self._key, f"jsonstore:{self.kind}",
            {k: v for k, v in body.items() if k != "content_hmac"})
        self.data = body
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT
                     | os.O_EXCL | O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(self.data, indent=1,
                                    sort_keys=True))
            # fsync before the atomic replace (lane B): a
            # crash must not resurrect the previous document
            # or a torn one -- decision-card proof and spent
            # single-use state ride this write.
            handle.flush()
            os.fsync(handle.fileno())
        tmp.replace(self.path)
        if os.name != "nt":
            try:
                dir_fd = os.open(self.path.parent,
                                 os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                pass
        self._write_anchor()
        self._snapshot_base()

    def verify_seal(self):
        """Re-read the document from disk and verify its seal."""
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return False
        if not isinstance(doc, dict) or not doc.get("content_hmac") \
                or not doc.get("content_sha256"):
            return False
        body = {k: v for k, v in doc.items()
                if k != "content_hmac"}
        return hmac_verify(self._key, f"jsonstore:{self.kind}",
                           body, doc["content_hmac"])

    @contextlib.contextmanager
    def _locked(self):
        """Exclusive store lock (flock on a fresh open, so threads
        and processes contend alike). Reload+check+save+audit+anchor
        for one operation all happen inside it: that is what makes
        put_if_absent / compare_and_swap atomic (v0.5.5 P0-6).
        Reentrant for the holding thread (lane A item 4): the
        anchored audit append joins the caller's transaction
        instead of deadlocking on its own flock."""
        if getattr(self._lock_local, "depth", 0) > 0:
            self._lock_local.depth += 1
            try:
                yield
            finally:
                self._lock_local.depth -= 1
            return
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        # R13: never unlink a symlinked lock path. Unlinking
        # splits mutual exclusion (a concurrent holder keeps
        # flocking the unlinked inode while a newcomer locks a
        # fresh file). Fail closed instead; O_NOFOLLOW covers
        # the swap-between-check-and-open race on POSIX.
        if lock_path.is_symlink():
            raise PatternError(
                f"{self.kind} lock path is a symlink; refusing "
                f"(fail-closed, not unlinking): {lock_path}")
        try:
            _lfd = os.open(lock_path, os.O_RDWR | os.O_CREAT
                           | O_NOFOLLOW, 0o600)
        except OSError as exc:
            raise PatternError(
                f"{self.kind} lock cannot be opened safely: "
                f"{exc}") from exc
        with os.fdopen(_lfd, "r+", encoding="utf-8", newline="\n") as lock:
            flock_exclusive(lock)
            self._lock_local.depth = 1
            try:
                yield
            finally:
                self._lock_local.depth = 0

    def _put_locked(self, item, event, ts=None):
        """Store a deep copy of ``item``; caller holds _locked and
        has already reloaded. Returns a deep copy, so neither the
        caller's object nor the return value aliases sealed state
        (v0.5.5 P0-3: mutating a returned draft/settings/vault/
        session object must never rewrite the store, and must
        never ride along into the next unrelated put's save)."""
        if not isinstance(item, dict) or not item.get("id"):
            raise PatternError(
                f"{self.kind} item must be an object with an id")
        stored = copy.deepcopy(item)
        try:
            # Validate before mutating: a non-JSON item must fail
            # here, not halfway through _save with the in-memory
            # document already poisoned.
            json.dumps(stored, sort_keys=True, allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise PatternError(
                f"{self.kind} item is not JSON-serializable: "
                f"{exc}") from exc
        self.data["items"][stored["id"]] = stored
        self._save(_lock_held=True)
        self.audit.append(event, {
            "kind": self.kind, "id": stored["id"],
            "status": stored.get("status"),
            "item_sha256": hashlib.sha256(json.dumps(
                stored, sort_keys=True).encode()).hexdigest(),
            "store_sha256": self.data["content_sha256"]},
            ts=ts)
        self._write_anchor()
        return copy.deepcopy(stored)

    def next_id(self, prefix):
        # Atomic + persisted: two live instances/threads must not
        # mint the same id (the old reload+increment was neither
        # locked nor saved, so a concurrent put could also roll
        # the counter back).
        with self._locked():
            self._reload()
            self.data["counter"] += 1
            counter = self.data["counter"]
            self._save(_lock_held=True)
        return f"{prefix}_{counter:04d}"

    def put(self, item, event, ts=None):
        with self._locked():
            self._reload()
            return self._put_locked(item, event, ts=ts)

    def put_if_absent(self, item, event, ts=None):
        """Insert only if the id is unused, atomically under the
        store lock. Returns a deep copy of the stored item, or
        None if the id already existed (nothing written). This is
        the dedup primitive: check-then-put outside the lock let
        8 concurrent identical messages all through (P0-6)."""
        if not isinstance(item, dict) or not item.get("id"):
            raise PatternError(
                f"{self.kind} item must be an object with an id")
        with self._locked():
            self._reload()
            if item["id"] in self.data["items"]:
                return None
            return self._put_locked(item, event, ts=ts)

    def compare_and_swap(self, item_id, expected_status, new,
                         event, ts=None):
        """Replace an item only if its current status equals
        ``expected_status``, atomically under the store lock.
        ``new`` is the full replacement item (its id is forced to
        ``item_id``) or a status string to set on the current
        item. Returns a deep copy of the new item, or None on
        status mismatch / unknown id (nothing written). This is
        the single-use-button primitive: pending -> approved or
        denied can be won by exactly one caller (P0-6)."""
        with self._locked():
            self._reload()
            current = self.data["items"].get(item_id)
            if current is None or \
                    current.get("status") != expected_status:
                return None
            if isinstance(new, dict):
                replacement = copy.deepcopy(new)
                replacement["id"] = item_id
            elif isinstance(new, str):
                replacement = copy.deepcopy(current)
                replacement["status"] = new
            else:
                raise PatternError(
                    "compare_and_swap new must be an item or a "
                    "status string")
            return self._put_locked(replacement, event, ts=ts)

    def update(self, item_id, mutator, event, ts=None):
        """Atomically mutate one item under the store lock.

        ``mutator`` receives a deep copy of the CURRENT item
        (reloaded inside the lock) and returns the replacement
        dict, or None to write nothing. Returns a deep copy of
        the stored item, or None when the mutator declined.
        This is the compare-and-swap-by-construction primitive
        for read-modify-write callers (Savant run1 P2: memory
        recall wrote back a whole stale item, so a concurrent
        human pin/unpin was overwritten by the recall copy).
        """
        with self._locked():
            self._reload()
            current = self.data["items"].get(item_id)
            if current is None:
                raise PatternError(
                    f"unknown {self.kind} id: {item_id}")
            replacement = mutator(copy.deepcopy(current))
            if replacement is None:
                return None
            if not isinstance(replacement, dict):
                raise PatternError(
                    "update mutator must return an item or None")
            replacement = copy.deepcopy(replacement)
            replacement["id"] = item_id
            return self._put_locked(replacement, event, ts=ts)

    def get(self, item_id):
        with self._locked():
            self._reload()
            item = self.data["items"].get(item_id)
            if item is None:
                raise PatternError(
                    f"unknown {self.kind} id: {item_id}")
            return copy.deepcopy(item)

    def all(self):
        with self._locked():
            self._reload()
            return [copy.deepcopy(self.data["items"][k])
                    for k in sorted(self.data["items"])]

    def verify_audit(self):
        # Under the store lock so a verify racing a legitimate
        # put cannot observe a mid-transaction pair (lane A 4).
        with self._locked():
            if not (self.verify_seal() and self.audit.verify()):
                return False
            try:
                # Re-read store hash from disk for anchor check.
                doc = json.loads(self.path.read_text(encoding="utf-8"))
                saved = self.data
                self.data = doc
                try:
                    return self._verify_anchor()
                finally:
                    self.data = saved
            except (PatternError, OSError, ValueError):
                return False
