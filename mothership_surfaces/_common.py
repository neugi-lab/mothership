"""Shared plumbing for v0.5.7 personal-agent-pattern modules (Lane H).

Product patterns only, original implementations. State reuses the
existing sealed JsonStore (HMAC + hash-chained audit + anchor) and
human authority stamps read-only from mothership_trust; nothing here
edits or weakens those gates. Fail-closed everywhere: data
provenance is never authority, proof-carrying writes need verified
verbatim citations, and seams with no real provider say so.

v0.5.8 Lane A hardening (audit 13 Dec 2026): every human gate is
bound to its object (``target``) and its exact parameters
(``payload``) — a stamp minted for one object/amount/choice is
refused at every other, and an unbound stamp is refused at an
object gate. Expiry is judged by a host-owned clock (injectable at
construction, default wall clock), never by caller-supplied ``ts``;
``ts`` is audit-only and may not be future-dated. Validation runs
before the single-use stamp is consumed, so a refused request does
not burn a legitimate stamp. Status transitions go through
``JsonStore.compare_and_swap`` or a locked read-check-write
transaction, never check-then-put outside a lock.
"""
import copy
import hashlib
import hmac
import math
import re
import secrets
import time
import unicodedata

from mothership_trust._patterns import (JsonStore, PatternError, now,
                                       verify_citations)
from mothership_trust.authority import is_human

__all__ = ["JsonStore", "PatternError", "now", "verify_citations",
           "require_human", "check_human", "clean", "sha256_text",
           "tokens", "finite_positive", "DEMO_LABEL", "HostClock",
           "validate_expires_at", "new_id", "new_secret",
           "hash_secret", "secret_matches", "store_transaction",
           "txn_put", "txn_items", "ensure_capacity",
           "ensure_rate", "require_citation_support",
           "identity_registry", "identity_matches"]

DEMO_LABEL = "demo seam — no real provider, nothing leaves this device"

# Caller audit timestamps may be slightly ahead of the host clock
# (clock skew between surfaces) but never meaningfully future-dated:
# a future ``ts`` must not suppress a feed edition or extend a grant.
_MAX_TS_SKEW = 300.0


class HostClock:
    """Host-owned clock mixin: expiry/rate decisions read this clock.

    The host may inject a clock at construction (tests, a trusted
    time source); data callers can never pick it per-call. ``ts``
    parameters remain audit timestamps only.
    """

    def __init__(self, clock=None):
        self._clock = clock or time.time

    def _now(self):
        value = self._clock()
        if isinstance(value, bool) \
                or not isinstance(value, (int, float)) \
                or not math.isfinite(value):
            raise PatternError("host clock returned a non-finite time")
        return float(value)

    def _audit_ts(self, ts):
        """Validate a caller audit timestamp; never a decision input."""
        if ts is None:
            return self._now()
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
                or not math.isfinite(ts):
            raise PatternError("ts must be a finite number")
        if float(ts) > self._now() + _MAX_TS_SKEW:
            raise PatternError(
                "ts is future-dated beyond host clock skew; "
                "refusing (expiry/schedule use the host clock)")
        return float(ts)


def _stamp_binding_ok(provenance, target, payload):
    """Unbound stamps are refused at object/payload gates.

    ``verify_human_stamp`` alone treats a stamp with no target (or
    no payload hash) as matching anything; that is exactly the
    confused-deputy hole the v0.5.8 audit reproduced, so the gate
    that names a target/payload requires the stamp to name it too.
    """
    if not isinstance(provenance, dict):
        return False
    if target is not None and provenance.get("target") != target:
        return False
    if payload is not None and not provenance.get("payload_hash"):
        return False
    return True


def check_human(provenance, scope, what, target=None, payload=None):
    """Verify a bound human stamp WITHOUT consuming its nonce.

    Use for the validation phase; ``require_human`` consumes once
    every other check has passed. Returns the stamp actor — the
    authenticated identity, never a caller-supplied name string.
    """
    if not _stamp_binding_ok(provenance, target, payload) \
            or not is_human(provenance, scope, target=target,
                            payload=payload, consume=False):
        raise PatternError(
            f"human authority stamp required to {what} "
            "(bound to this object and payload; claimed identity / "
            "data provenance is not authority)")
    return provenance["actor"]


def require_human(provenance, scope, what, target=None, payload=None):
    """Verify and consume a bound human stamp; return its actor."""
    actor = check_human(provenance, scope, what, target=target,
                        payload=payload)
    if not is_human(provenance, scope, target=target,
                    payload=payload, consume=True):
        raise PatternError(
            f"human authority stamp required to {what} "
            "(stamp already spent — single-use)")
    return actor


def clean(value, field, max_len=4000):
    if not isinstance(value, str) or not value.strip():
        raise PatternError(f"{field} is required")
    value = value.strip()
    if len(value) > max_len:
        raise PatternError(f"{field} exceeds {max_len} characters")
    return value


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def _stem(token):
    """Light deterministic stem so ferry/ferries, cross/crossings meet."""
    if len(token) > 4 and token.endswith("ies"):
        token = token[:-3] + "i"
    elif len(token) > 3 and token.endswith("y") \
            and token[-2] not in "aeiou":
        token = token[:-1] + "i"
    # Iterate so crossings -> crossing -> cross meets cross, and
    # prefer bare -s (times -> time) over -es except after a
    # sibilant (crosses -> cross).
    for _ in range(3):
        if len(token) > 5 and token.endswith("ing"):
            token = token[:-3]
        elif len(token) > 4 and token.endswith("ed"):
            token = token[:-2]
        elif len(token) > 4 and token.endswith(
                ("sses", "xes", "zes", "ches", "shes")):
            token = token[:-2]
        elif len(token) > 3 and token.endswith("s") \
                and not token.endswith("ss"):
            token = token[:-1]
        else:
            break
    return token


def tokens(text):
    """Unicode tokenisation: any script, accents folded, case folded.

    The old ``[a-z0-9]`` pattern made Arabic/CJK/Hebrew memories
    unsearchable (v0.5.8 audit P2).
    """
    if not isinstance(text, str):
        return set()
    folded = unicodedata.normalize("NFKD", text.casefold())
    folded = "".join(ch for ch in folded
                     if not unicodedata.combining(ch))
    return {_stem(t) for t in re.findall(r"[^\W_]+", folded,
                                         re.UNICODE)}


_STOPWORDS = frozenset(
    "the a an and or of to in on at for with is are was were be "
    "it its this that as by from dan yang di ke dari untuk dengan "
    "adalah ini itu pada tidak akan sudah ada juga atau".split())
_NEGATIONS = frozenset(
    {"not", "no", "never", "none", "cannot", "tidak", "bukan",
     "jangan", "belum", "tanpa", "batal"})
# v0.6.0 lane C (C-03): adverse predicates negate a claim without
# a negation word -- "Alice approved budget 100" was "supported"
# by "Alice rejected budget 100" at ratio 1.0, and "ferry hourly
# Friday" by "...is cancelled". A clause carrying an adverse
# predicate the claim does not carry contradicts the claim; a
# claim carrying one its quotes do not carry is unproven.
_ADVERSE = frozenset(_stem(w) for w in (
    "rejected", "reject", "denied", "deny", "refused", "refuse",
    "cancelled", "canceled", "cancel", "banned", "blocked",
    "closed", "failed", "failure", "suspended", "revoked",
    "declined", "dismissed", "prohibited", "forbidden",
    "ditolak", "menolak", "dibatalkan", "membatalkan", "dilarang",
    "ditutup", "gagal", "diblokir", "dicabut", "dihentikan"))
# Positive decision predicates must actually appear in the quote:
# approval cannot be inferred from a quote that never approves.
_POSITIVE_PREDICATES = frozenset(_stem(w) for w in (
    "approved", "approve", "accepted", "accept", "allowed",
    "allow", "confirmed", "confirm", "granted", "opened",
    "disetujui", "menyetujui", "diterima", "menerima",
    "diizinkan", "dibuka", "dikonfirmasi"))


def _significant(text):
    return {t for t in tokens(text)
            if t not in _STOPWORDS and (len(t) >= 3 or t.isdigit())}


def require_citation_support(text, citations, what):
    """Bind a claim to its citations, not merely to their existence.

    Verified verbatim quotes prove a source said those words; they
    do not prove the title/body/memory text follows. This
    deterministic overlap gate refuses text whose significant
    tokens are mostly absent from the quotes, any number the
    quotes do not contain, and negation the quotes do not carry.
    It is labelled honestly: token support, not entailment proof.
    """
    claim = _significant(text)
    # Negations/adverse predicates are read from the raw token
    # stream: _significant drops stopwords like "tidak", which
    # silently disarmed the negation check for Indonesian.
    claim_raw = tokens(text)
    quoted = set()
    clauses = []
    for citation in citations or []:
        quote = citation.get("quote") or ""
        quoted |= tokens(quote)
        for clause in re.split(r"[;.\n,]", quote):
            if clause.strip():
                clauses.append(tokens(clause))
    if not claim:
        raise PatternError(f"{what} has no checkable claim tokens")
    numbers = {t for t in claim if any(ch.isdigit() for ch in t)}
    missing_numbers = numbers - quoted
    if missing_numbers:
        raise PatternError(
            f"{what} cites numbers its quotes do not contain: "
            f"{sorted(missing_numbers)} (citation laundering refused)")
    # Negation is symmetric (C-03): a claim that drops its
    # quote's negation ("safe" from "not safe") launders just as
    # much as one that invents a negation.
    if bool(claim_raw & _NEGATIONS) != bool(quoted & _NEGATIONS):
        raise PatternError(
            f"{what} negation disagrees with its quotes "
            "(citation laundering refused)")
    claim_adverse = claim_raw & _ADVERSE
    if claim_adverse and not claim_adverse <= quoted:
        raise PatternError(
            f"{what} asserts {sorted(claim_adverse)} its quotes "
            "do not state (citation laundering refused)")
    claim_positive = claim_raw & _POSITIVE_PREDICATES
    if claim_positive and not claim_positive <= quoted:
        raise PatternError(
            f"{what} asserts {sorted(claim_positive)} its quotes "
            "never state (citation laundering refused)")
    # An adverse predicate in a clause that otherwise matches
    # the claim contradicts it, even at token ratio 1.0.
    for clause in clauses:
        adverse = (clause & _ADVERSE) - claim_raw
        if adverse and len(claim & clause) >= max(
                2, (len(claim) + 1) // 2):
            raise PatternError(
                f"{what} is contradicted by its citation clause "
                f"({sorted(adverse)}; antonym laundering refused)")
    supported = claim & quoted
    ratio = len(supported) / len(claim)
    # Short claims must bind inside ONE clause (subject +
    # predicate together): "Alice approved budget 100" cannot
    # assemble Alice from one clause and budget/100 from a
    # clause about Bob. Ratio bar is higher for short claims,
    # where 0.6 lets 40% of critical tokens go unsupported.
    if len(claim) <= 8:
        best = max((len(claim & clause) for clause in clauses),
                   default=0)
        clause_ratio = best / len(claim)
        if clause_ratio < 0.8 or (len(claim) >= 2 and best < 2):
            raise PatternError(
                f"{what} is not supported by any single citation "
                f"clause ({best}/{len(claim)} significant tokens "
                "together; assembling a claim across clauses "
                "about other subjects is laundering, refused)")
        ratio = clause_ratio
        supported_count = best
    else:
        if ratio < 0.6 or len(supported) < 2:
            raise PatternError(
                f"{what} is not supported by its citations "
                f"({len(supported)}/{len(claim)} significant "
                "tokens in the verbatim quotes; a citation beside "
                "an unrelated claim is laundering, refused)")
        supported_count = len(supported)
    return {"method": "significant-token overlap with verbatim "
                      "quotes, clause-bound for short claims, "
                      "antonym/negation screened (support check, "
                      "not entailment proof)",
            "supported_tokens": supported_count,
            "claim_tokens": len(claim),
            "ratio": round(ratio, 4)}


def finite_positive(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value) or value <= 0:
        raise PatternError(f"{field} must be a positive finite number")
    return float(value)


def validate_expires_at(value, host_now, default_ttl, max_ttl,
                        field="expires_at"):
    """Expiry is mandatory, bounded, and typed (audit P2).

    ``None`` takes the documented default — never "forever". A
    string/bool/NaN/past/over-maximum value is refused at the door
    instead of crashing (or silently extending) a later check.
    Returns ``(expires_at, explicit_value_for_stamp_payload)``.
    """
    if value is None:
        return host_now + default_ttl, None
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise PatternError(f"{field} must be a finite number")
    value = float(value)
    if value <= host_now:
        raise PatternError(f"{field} is already in the past")
    if value > host_now + max_ttl:
        raise PatternError(
            f"{field} exceeds the maximum grant lifetime "
            f"({max_ttl} seconds)")
    return value, value


def new_id(prefix):
    """Unguessable ids: sequential ids invited guessing (audit P0)."""
    return f"{prefix}_{secrets.token_hex(8)}"


def new_secret():
    return secrets.token_urlsafe(32)


def hash_secret(secret):
    return hashlib.sha256(secret.encode()).hexdigest()


def secret_matches(secret, stored_hash):
    if not isinstance(secret, str) or not secret \
            or not isinstance(stored_hash, str):
        return False
    return hmac.compare_digest(hash_secret(secret), stored_hash)


def identity_registry(tokens_map, what):
    """Host-configured identity -> secret map, kept as hashes only.

    Worker/author identities are configured by the host process
    (never self-registered by data); an empty registry fails
    closed. Returns {identity: secret_sha256}.
    """
    registry = {}
    for identity, secret in (tokens_map or {}).items():
        if not isinstance(identity, str) or not identity.strip() \
                or not isinstance(secret, str) or len(secret) < 16:
            raise PatternError(
                f"{what} identities need a name and a >=16-char "
                "host-configured secret")
        registry[identity.strip()] = hash_secret(secret)
    return registry


def identity_matches(registry, identity, secret):
    if not isinstance(identity, str):
        return False
    return secret_matches(secret, registry.get(identity.strip(), ""))


def store_transaction(store, fn):
    """Locked read-check-write over one JsonStore.

    ``fn(store)`` runs under the store's exclusive lock after a
    reload, so check-then-write cannot race another thread or
    process (audit P1-2). Inside ``fn`` use ``txn_items`` /
    ``txn_put`` only — the locking public methods would deadlock.
    """
    with store._locked():
        store._reload()
        return fn(store)


def txn_items(store):
    return [copy.deepcopy(store.data["items"][k])
            for k in sorted(store.data["items"])]


def txn_put(store, item, event, ts=None):
    return store._put_locked(item, event, ts=ts)


def ensure_capacity(count, cap, what):
    if count >= cap:
        raise PatternError(
            f"{what} capacity reached ({cap}); refusing more "
            "(bounded store, fail-closed)")


def ensure_rate(timestamps, host_now, window_seconds, cap, what):
    recent = [t for t in timestamps
              if isinstance(t, (int, float))
              and host_now - window_seconds < t <= host_now]
    if len(recent) >= cap:
        raise PatternError(
            f"{what} rate limit reached ({cap} per "
            f"{window_seconds} seconds); refusing")
