"""Trusted citation registry: proof only from registered sources.

Verbatim verification alone proves a quote exists in *some* text the
caller supplied — a caller can fabricate the source and the quote
together and verification passes. This registry closes that hole: a
human registers each trusted source once, pinning the SHA-256 of its
exact content; afterwards a citation counts only when its
``source_ref`` is registered and active, the supplied source text
hashes to the pinned value, and the quote appears verbatim in it.
Unknown, revoked, expired or hash-mismatched sources are rejected
fail-closed, with the reason named.

Registration is human-provenance only (planted text cannot bless its
own source), re-registering a ref with different content is refused
while the old pin is active (revoke first — the change is then an
audited human act), and every register/revoke lands in the
hash-chained audit log. Source content itself is not stored, only
its hash and size; verification still needs the text (or a path to
it) from the caller, exactly like ``verify_citations``.
"""
import hashlib
import math
import pathlib

from ._patterns import PatternError, now, verify_citations
from .approvals import SealedJsonStore
from .firewall import normalize_key
from .authority import is_human, provenance_label

MAX_SOURCE_BYTES = 2_000_000


def register_stamp_payload(source_ref, source_sha256,
                           registered_by, expires_at=None):
    """Exact action a citations stamp must bind to register.

    A scope-only ``citations`` stamp must not register (or
    revoke) an arbitrary source: the stamp names the normalized
    ref, the exact content hash being pinned, the registrar and
    the expiry.
    """
    return {"action": "register_trusted_source",
            "source_ref": normalize_key(source_ref),
            "source_sha256": source_sha256,
            "registered_by": registered_by,
            "expires_at": expires_at}


def revoke_stamp_payload(source_ref, revoked_by):
    """Exact action a citations stamp must bind to revoke."""
    return {"action": "revoke_trusted_source",
            "source_ref": normalize_key(source_ref),
            "revoked_by": revoked_by}


def _read_source(source_text, source_path, source_ref):
    if source_text is not None:
        text = source_text if isinstance(source_text, str) \
            else str(source_text)
        if len(text.encode()) > MAX_SOURCE_BYTES:
            raise PatternError("citation source exceeds 2 MB cap")
        return text
    if source_path:
        path = pathlib.Path(source_path).expanduser()
        if not path.is_file():
            raise PatternError(
                f"citation source not found: {source_ref}")
        if path.stat().st_size > MAX_SOURCE_BYTES:
            raise PatternError("citation source exceeds 2 MB cap")
        return path.read_text(errors="replace", encoding="utf-8")
    raise PatternError(
        "unverifiable citation: pass source_text or source_path")


class TrustedSourceRegistry:
    """Human-pinned source hashes; citations must match a pin."""

    def __init__(self, path, hmac_key=None, key_path=None):
        # HMAC-sealed store: editing a pin (or deleting the hash)
        # in the JSON document is detected on load (v0.5.3).
        self.store = SealedJsonStore(path, "trusted_source",
                                     hmac_key=hmac_key,
                                     key_path=key_path)

    # -- registration (human only; provenance has no default) ----------
    def register(self, source_ref, source_text=None,
                 source_path=None, registered_by=None,
                 provenance=None, expires_at=None, ts=None):
        # Validate first, consume the stamp last: a refused
        # request must not burn a legitimate stamp, and the
        # stamp binds this exact ref + content hash (a scope-only
        # citations stamp authorizes nothing here).
        source_ref = normalize_key(source_ref)
        if not source_ref \
                or not str(registered_by or "").strip():
            raise PatternError(
                "source_ref and registered_by are required")
        if expires_at is not None and (
                isinstance(expires_at, bool)
                or not isinstance(expires_at, (int, float))
                or not math.isfinite(expires_at)
                or expires_at <= now(ts)):
            raise PatternError("expires_at must be in the future")
        text = _read_source(source_text, source_path, source_ref)
        digest = hashlib.sha256(text.encode()).hexdigest()
        if not is_human(
                provenance, "citations", target=source_ref,
                payload=register_stamp_payload(
                    source_ref, digest, registered_by,
                    expires_at)):
            raise PatternError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can register a trusted source "
                "(stamp bound to this exact source and hash)")
        existing = self._active(source_ref, ts=ts)
        if existing is not None:
            if existing["source_sha256"] == digest:
                return existing  # idempotent re-register, same pin
            raise PatternError(
                f"source {source_ref!r} is already registered with "
                "a different hash; revoke it before re-pinning "
                "changed content")
        item = {"id": self.store.next_id("src"),
                "source_ref": source_ref, "source_sha256": digest,
                "source_bytes": len(text.encode()),
                "registered_by": registered_by,
                "registered_at": now(ts), "expires_at": expires_at,
                "status": "active"}
        return self.store.put(item, "trusted_source_registered",
                              ts=ts)

    def revoke(self, source_ref, revoked_by, provenance=None,
               ts=None):
        source_ref = normalize_key(source_ref)
        if not is_human(
                provenance, "citations", target=source_ref,
                payload=revoke_stamp_payload(
                    source_ref, revoked_by)):
            raise PatternError(
                "only a human can revoke a trusted source "
                "(stamp bound to this exact source)")
        if not str(revoked_by or "").strip():
            raise PatternError("revoked_by is required")
        item = self._active(source_ref, ts=ts)
        if item is None:
            raise PatternError(
                f"no active trusted source {source_ref!r}")
        item.update(status="revoked", revoked_by=revoked_by,
                    revoked_at=now(ts))
        return self.store.put(item, "trusted_source_revoked", ts=ts)

    def _active(self, source_ref, ts=None):
        at = now(ts)
        wanted = normalize_key(source_ref)
        for item in self.store.all():
            if normalize_key(item["source_ref"]) == wanted \
                    and item["status"] == "active" \
                    and (item["expires_at"] is None
                         or item["expires_at"] > at):
                return item
        return None

    def sources(self, ts=None):
        at = now(ts)
        return [item for item in self.store.all()
                if item["status"] == "active"
                and (item["expires_at"] is None
                     or item["expires_at"] > at)]

    def is_trusted(self, source_ref, ts=None):
        return self._active(source_ref, ts=ts) is not None

    # -- verification -----------------------------------------------------
    def check(self, source_ref, source_text, ts=None):
        """Raise PatternError unless ref is pinned to this exact text."""
        item = self._active(source_ref, ts=ts)
        if item is None:
            raise PatternError(
                f"untrusted citation source {source_ref!r}: not in "
                "the trusted registry (unknown, revoked or expired)")
        if not isinstance(source_text, str):
            raise PatternError(
                f"citation source {source_ref!r} text is required "
                "for hash-pin verification")
        digest = hashlib.sha256(source_text.encode()).hexdigest()
        if digest != item["source_sha256"]:
            raise PatternError(
                f"citation source {source_ref!r} hash mismatch: "
                "supplied text is not the registered source")
        return item

    def verify(self, citations, required=True, ts=None):
        """Verbatim + trusted-source verification, pinned form out."""
        return verify_citations(citations, required=required,
                                trusted_registry=self, ts=ts)

    def verify_audit(self):
        return self.store.verify_audit()
