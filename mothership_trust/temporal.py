"""Temporal claim graph (v0.5.0 leap 1).

Idea adopted from Graphiti/Zep's bi-temporal fact model (Apache-2.0;
this is an original stdlib implementation, no code copied): a claim
carries two time axes — when it is valid in the world
(``valid_from``/``valid_to``) and when the hive learned it
(``learned_at``). A newer claim supersedes an older one explicitly;
history is never overwritten, so "what did we believe on date X, as
known on date Y" stays answerable.

Rules (deterministic, fail-closed):
- Every claim must carry a verbatim citation verified against its
  source text at write time (same proof rule as the blackboard and
  organism memory). No proof, no claim.
- Same (subject, predicate), different value, overlapping validity:
  * explicit ``supersede=True`` with a strictly later ``valid_from``
    closes the old claim (status ``superseded``, ``valid_to`` set,
    supersedes/superseded_by linked both ways);
  * otherwise BOTH claims become ``contested``. The graph never
    silently picks a winner.
- Same value corroborates: both stay active, consensus view dedups.
- A contest is resolved only by a named human actor presenting a
  verified citation for the winner; the loser becomes ``superseded``
  with the resolution recorded. Resolution is never automatic.
- Consensus may only use active claims. ``consensus_view`` returns
  active claims plus the contested set, displayed, never hidden.
"""
import contextlib
import tempfile
import threading
import hashlib
import json
import math
import os
import re
import pathlib
import sqlite3
import time
import unicodedata
import uuid
import weakref

from .firewall import normalize_key
from .authority import is_human, provenance_label

STATUSES = ("active", "superseded", "contested", "scheduled",
            "revoked")


class ClaimGateError(ValueError):
    """A claim was rejected by the proof/temporal gate (fail-closed)."""


def _iso(ts):
    return None if ts is None else time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def value_token_in(value, quote):
    """True when ``value`` appears in ``quote`` as a whole token.

    Substring matching launders values: a quote saying ``ttl = 100``
    contains ``10`` but does not assert it (lane N probe A2, same
    class as counterfactual P0-2). Token boundaries are non-word,
    non-dot, non-hyphen characters, so ``postgres16`` does not
    contain ``postgres`` and ``1.5`` does not contain ``1``.
    """
    needle = normalize_key(value)
    if not needle:
        return False
    haystack = normalize_key(quote)
    return re.search(
        r"(?<![\w.\-])" + re.escape(needle) + r"(?![\w.\-])",
        haystack) is not None


def semantic_bound(subject, predicate, value, quote):
    """True when ``quote`` semantically asserts subject.predicate=value.

    Reuses the counterfactual binder (negation / threshold /
    hypothetical / historical / arithmetic / disjunction / dated
    mentions do not assert), lazily imported to avoid a package
    cycle (v0.6.8 lane D, D-01). The predicate head is tried as a
    fallback key so unit-suffixed predicates bind their natural
    phrasing ("budget ceiling is 100 dollars" for
    budget/ceiling_dollars, "auth ttl = 100 seconds" for
    auth/ttl_seconds); the subject must always be named.
    """
    try:
        from mothership_counterfactual.counterfactual import \
            value_binding_status
    except Exception:
        return False
    keys = [f"{subject}.{predicate}"]
    head = re.split(r"[^a-z0-9]+", str(predicate).lower())[0]
    if head and head != predicate:
        keys.append(f"{subject}.{head}")
    return any(value_binding_status(k, value, quote)[0]
               for k in keys)


def _value_key(value):
    """Casefolded value identity: "Postgres" and "postgres"
    are one value, not a contest (v0.7.1 lane C P2-4)."""
    return unicodedata.normalize(
        "NFKC", str(value or "")).strip().casefold()


def _finite_ts(label, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ClaimGateError(f"{label} must be a finite timestamp")
    return float(value)


class ClaimGraph:
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False, clock=None):
        """Citations must come from a human-pinned trusted registry
        (v0.5.3): caller-supplied source text alone is laundering —
        a caller can fabricate quote and source together.
        ``allow_unpinned_sources=True`` is an explicit, unsafe
        opt-out for isolated tests/dev only.
        """
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources
        self._clock = clock or time.time
        self.path = pathlib.Path(path)
        if self.path.is_symlink():
            raise ValueError(
                "claims db path is a symlink; refusing to "
                "open a database through a link")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._rlock = threading.RLock()
        self._lock_depth = 0
        self.db = sqlite3.connect(str(self.path), timeout=5.0)
        self.db.execute("PRAGMA busy_timeout = 5000")
        self.db.row_factory = sqlite3.Row
        self._closed = False
        # WinError 32 hygiene (reaudit v0.10.14): an open
        # sqlite handle blocks deleting/moving the file on
        # Windows. Explicit close() is the contract; this
        # finalizer is the safety net for owners dropped
        # without close (failed __init__, leaked test app,
        # interpreter exit), closing before a surrounding
        # TemporaryDirectory finalizer registered earlier.
        self._finalizer = weakref.finalize(
            self, self.db.close)
        try:
            with self._mutation_lock():
                self._init_schema()
        except BaseException:
            # A refused load (tampered anchor) must not
            # leak the handle it just opened.
            self.close()
            raise

    def _init_schema(self):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS claims (
                id TEXT PRIMARY KEY, subject TEXT NOT NULL,
                predicate TEXT NOT NULL, value TEXT NOT NULL,
                claim_text TEXT NOT NULL, status TEXT NOT NULL,
                valid_from REAL NOT NULL, valid_to REAL,
                learned_at REAL NOT NULL,
                supersedes TEXT, superseded_by TEXT,
                contest_group TEXT, resolution TEXT,
                close_learned_at REAL);
            CREATE TABLE IF NOT EXISTS claim_citations (
                claim_id TEXT NOT NULL, source_ref TEXT NOT NULL,
                quote TEXT NOT NULL, quote_sha256 TEXT NOT NULL,
                source_sha256 TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS idx_claims_sp
                ON claims(subject, predicate, status);
            CREATE TABLE IF NOT EXISTS claim_revocations (
                claim_id TEXT PRIMARY KEY, cause TEXT NOT NULL,
                actor TEXT NOT NULL, reason TEXT NOT NULL,
                revoked_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS revoked_claim_sources (
                source_ref TEXT PRIMARY KEY, actor TEXT NOT NULL,
                reason TEXT NOT NULL, revoked_at REAL NOT NULL);
        """)
        cols = {r[1] for r in self.db.execute(
            "PRAGMA table_info(claims)")}
        if "close_learned_at" not in cols:
            self.db.execute(
                "ALTER TABLE claims ADD COLUMN close_learned_at REAL")
        self.db.commit()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        self._verify_db_anchor()

    # -- DB integrity anchor (P1-3) -----------------------------------
    def _db_digest(self):
        rows = [list(r) for r in self.db.execute(
            "SELECT * FROM claims ORDER BY id")]
        cites = [list(r) for r in self.db.execute(
            "SELECT * FROM claim_citations ORDER BY claim_id, quote")]
        try:
            revs = [list(r) for r in self.db.execute(
                "SELECT * FROM claim_revocations "
                "ORDER BY claim_id")]
            rsrc = [list(r) for r in self.db.execute(
                "SELECT * FROM revoked_claim_sources "
                "ORDER BY source_ref")]
        except Exception:
            revs, rsrc = [], []
        return hashlib.sha256(json.dumps(
            {"claims": rows, "citations": cites,
             "revocations": revs, "revoked_sources": rsrc},
            sort_keys=True, default=str).encode()).hexdigest(), \
            len(rows)

    def _anchor_path(self):
        return self.path.with_suffix(self.path.suffix + ".anchor.json")

    def _write_db_anchor(self):
        from .firewall import hmac_seal, store_hmac_key
        key = store_hmac_key(self.path, create=True)
        digest, count = self._db_digest()
        body = {"kind": "claim_graph", "rows": count,
                "digest": digest}
        body["anchor_hmac"] = hmac_seal(
            key, "claim-graph-anchor", body)
        # Savant run1 P1: same predictable-.tmp O_TRUNC
        # symlink class as the executor ledger anchor.
        # mkstemp random + O_EXCL; replace swaps the anchor
        # name itself, never a planted link target.
        anchor = self._anchor_path()
        fd, tmp = tempfile.mkstemp(
            dir=str(anchor.parent), prefix=anchor.name + ".",
            suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                if hasattr(os, "fchmod"):  # absent on Windows
                    os.fchmod(handle.fileno(), 0o600)
                handle.write(json.dumps(body, sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, anchor)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def _verify_db_anchor(self):
        anchor_path = self._anchor_path()
        if not anchor_path.exists():
            # D-09: deleting the anchor used to launder a direct
            # DB edit via "legacy migration" over a non-empty DB.
            # Only a genuinely empty DB may mint a first anchor.
            _digest, count = self._db_digest()
            if count:
                raise ClaimGateError(
                    "claim DB anchor missing for a non-empty DB; "
                    "refusing to re-anchor unverified claims")
            self._write_db_anchor()
            return
        from .firewall import hmac_verify, store_hmac_key
        try:
            anchor = json.loads(anchor_path.read_text(encoding="utf-8"))
            key = store_hmac_key(self.path, create=False)
        except Exception as exc:
            raise ClaimGateError(
                f"claim DB anchor unreadable: {exc}") from exc
        body = {k: v for k, v in anchor.items()
                if k != "anchor_hmac"}
        if key is None or not hmac_verify(
                key, "claim-graph-anchor", body,
                anchor.get("anchor_hmac")):
            raise ClaimGateError("claim DB anchor tampered")
        digest, count = self._db_digest()
        if count != anchor.get("rows"):
            raise ClaimGateError(
                "claim DB edited outside the harness "
                "(anchor mismatch); refusing to load")
        if digest != anchor.get("digest"):
            # v5 migration: pre-revocation anchors digested only
            # claims+citations. Accept that exact legacy digest
            # only while both revocation tables are empty, then
            # re-anchor in the new shape. Any other mismatch is
            # still a tamper refusal.
            rows = [list(r) for r in self.db.execute(
                "SELECT * FROM claims ORDER BY id")]
            cites = [list(r) for r in self.db.execute(
                "SELECT * FROM claim_citations "
                "ORDER BY claim_id, quote")]
            legacy = hashlib.sha256(json.dumps(
                {"claims": rows, "citations": cites},
                sort_keys=True, default=str).encode()).hexdigest()
            empty = not self.db.execute(
                "SELECT 1 FROM claim_revocations LIMIT 1"
            ).fetchone() and not self.db.execute(
                "SELECT 1 FROM revoked_claim_sources LIMIT 1"
            ).fetchone()
            if not (empty and legacy == anchor.get("digest")):
                raise ClaimGateError(
                    "claim DB edited outside the harness "
                    "(anchor mismatch); refusing to load")
            self._write_db_anchor()

    # -- proof gate ---------------------------------------------------
    @contextlib.contextmanager
    def _mutation_lock(self):
        """Audit v0.10.23 #12: one writer at a time across
        instances/processes, held across read-rivals +
        commit + anchor write. Without it two conflicting
        claims both stayed active and a stale anchor could
        brick reopen. Instance stays thread-affine for its
        sqlite connection (check_same_thread default)."""
        with self._rlock:
            if self._lock_depth:
                self._lock_depth += 1
                try:
                    yield
                finally:
                    self._lock_depth -= 1
                return
            from mothership_portable_lock import flock_exclusive
            lock_path = self.path.with_suffix(
                self.path.suffix + ".lock")
            fd = os.open(lock_path, os.O_RDWR | os.O_CREAT,
                         0o600)
            try:
                flock_exclusive(fd)
                self._lock_depth = 1
                try:
                    yield
                finally:
                    self._lock_depth = 0
            finally:
                os.close(fd)

    def add_claim(self, *args, **kwargs):
        with self._mutation_lock():
            return self._add_claim_locked(*args, **kwargs)

    def resolve_contest(self, *args, **kwargs):
        with self._mutation_lock():
            return self._resolve_contest_locked(*args, **kwargs)

    def activate_due(self, *args, **kwargs):
        with self._mutation_lock():
            return self._activate_due_locked(*args, **kwargs)

    def revoke_claim(self, *args, **kwargs):
        with self._mutation_lock():
            return self._revoke_claim_locked(*args, **kwargs)

    def revoke_source(self, *args, **kwargs):
        with self._mutation_lock():
            return self._revoke_source_locked(*args, **kwargs)

    def _verify_citation(self, citation):
        if not isinstance(citation, dict):
            raise ClaimGateError("citation must be an object")
        quote = citation.get("quote") or ""
        source_ref = citation.get("source_ref") or ""
        if not isinstance(quote, str) or not isinstance(source_ref, str):
            raise ClaimGateError("citation quote/source_ref must be text")
        if len(quote.strip()) < 8:
            raise ClaimGateError("citation quote missing or too short")
        if not source_ref.strip():
            raise ClaimGateError("citation source_ref is required")
        source_text = citation.get("source_text")
        if source_text is not None and len(source_text) > 2_000_000:
            raise ClaimGateError("citation source exceeds 2 MB cap")
        if source_text is None and citation.get("source_path"):
            p = pathlib.Path(citation["source_path"]).expanduser()
            if not p.is_file():
                raise ClaimGateError(f"citation source not found: {source_ref}")
            if p.stat().st_size > 2_000_000:
                raise ClaimGateError("citation source exceeds 2 MB cap")
            source_text = p.read_text(errors="replace", encoding="utf-8")
        if source_text is None:
            raise ClaimGateError(
                "unverifiable citation: pass source_text or source_path")
        if quote not in source_text:
            raise ClaimGateError(
                f"citation quote is not verbatim in its source ({source_ref})")
        if self.trusted_registry is not None:
            try:
                self.trusted_registry.check(source_ref, source_text)
            except ValueError as exc:
                raise ClaimGateError(str(exc)) from exc
        elif not self.allow_unpinned_sources:
            raise ClaimGateError(
                "unpinned citation source rejected: caller-supplied "
                "text cannot prove itself; register the source in "
                "the trusted registry (hash-pinned) first")
        return {"source_ref": source_ref, "quote": quote,
                "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(),
                "source_sha256": hashlib.sha256(
                    source_text.encode()).hexdigest()}

    # -- write --------------------------------------------------------
    def _add_claim_locked(self, subject, predicate, value, claim_text, citations,
                  valid_from, valid_to=None, learned_at=None,
                  supersede=False, claim_id=None, provenance=None):
        if not isinstance(supersede, bool):
            raise ClaimGateError(
                "supersede must be a bool (supersede='false' "
                "used to supersede)")
        # One normalization point: NFKC+casefold+strip, so case,
        # whitespace and unicode variants (fullwidth ＡＵＴＨ,
        # zero-width joiners) are the same key and contest instead
        # of coexisting as separate "facts" (P1-3, v0.5.3).
        subject = normalize_key(subject)
        predicate = normalize_key(predicate)
        value = unicodedata.normalize(
            "NFKC", str(value or "")).strip()
        claim_text = str(claim_text or "")
        for label, v in (("subject", subject), ("predicate", predicate),
                         ("value", value), ("claim_text", claim_text)):
            if not (v or "").strip():
                raise ClaimGateError(f"empty {label}")
        if valid_from is None:
            raise ClaimGateError("valid_from is required (temporal claim)")
        valid_from = _finite_ts("valid_from", valid_from)
        if valid_to is not None:
            valid_to = _finite_ts("valid_to", valid_to)
            if valid_to <= valid_from:
                raise ClaimGateError("valid_to must be after valid_from")
        if not citations:
            raise ClaimGateError("claim without proof is rejected")
        verified = [self._verify_citation(c) for c in citations]
        _revoked_refs = {r[0] for r in self.db.execute(
            "SELECT source_ref FROM revoked_claim_sources")}
        _bad = [c.get("source_ref") for c in verified
                if c.get("source_ref") in _revoked_refs]
        if _bad:
            raise ClaimGateError(
                "citation source revoked, claim refused: "
                + ", ".join(sorted(_bad)))
        learned = _finite_ts(
            "learned_at",
            learned_at if learned_at is not None else time.time())
        # P1-3: learned_at may not run ahead of both wall clock and
        # validity start (future learned_at made a future claim
        # active today). Simulated-time callers set learned_at ==
        # valid_from; time-travel beyond that is refused.
        if learned > self._clock() + 300:
            raise ClaimGateError(
                "learned_at is in the future (clock skew > 300s)")
        cid = claim_id or ("clm_" + uuid.uuid4().hex[:16])
        if self.get(cid) is not None:
            raise ClaimGateError(f"duplicate claim id {cid}")

        # Value binding (P1-3): a supersede replaces a believed
        # fact, so the new value must appear as a whole token in
        # a verified quote — or a human stamp must own it. An
        # unbound value may still be recorded (flagged), but it
        # can never silently supersede a bound claim.
        value_bound = any(
            semantic_bound(subject, predicate, value, c["quote"])
            for c in verified)
        if supersede and not value_bound \
                and not is_human(
                    provenance, "temporal",
                    target=f"{subject}.{predicate}",
                    payload={"subject": subject,
                             "predicate": predicate,
                             "value": value,
                             "valid_from": valid_from}):
            # Only a supersede that would close a rival *now*
            # is refused; a future-dated (scheduled) claim closes
            # nothing yet and is contested at activation if it
            # is still unbound then.
            rivals_exist = not (
                valid_from > self._clock()
                and valid_from > learned) and any(
                c["status"] == "active"
                and valid_from > c["valid_from"]
                and _value_key(c["value"]) != _value_key(value)
                and _overlaps(c["valid_from"], c["valid_to"],
                              valid_from, valid_to)
                for c in self._by_sp(subject, predicate))
            if rivals_exist:
                raise ClaimGateError(
                    "supersede refused: citation quote does not "
                    "semantically assert this subject/predicate/"
                    "value (semantic binding) and no human stamp "
                    "owns the replacement")
        rivals = [c for c in self._by_sp(subject, predicate)
                  if c["status"] in ("active", "contested")
                  and _value_key(c["value"]) != _value_key(value)
                  and _overlaps(c["valid_from"], c["valid_to"],
                                valid_from, valid_to)]
        status, contest_group, supersedes = "active", None, None
        if valid_from > self._clock() and valid_from > learned:
            # Future-dated claim is scheduled, never immediately
            # active/consensus-eligible, with or without rivals or
            # supersede; current rivals stay untouched (v0.5.3).
            status = "scheduled"
        elif rivals:
            # v0.6.9 lane D: a supersede learned before the
            # rival was learned backdates close_learned_at and
            # rewrites as_of history ("we believed the new
            # value before we ever learned the old one").
            if supersede and any(
                    learned < r["learned_at"] for r in rivals):
                raise ClaimGateError(
                    "supersede refused: learned_at precedes the "
                    "rival claim being closed; backdated "
                    "supersede would rewrite bi-temporal history")
            can_supersede = supersede and all(
                valid_from > r["valid_from"] and r["status"] == "active"
                for r in rivals)
            if can_supersede:
                supersedes = rivals[-1]["id"]
                for r in rivals:
                    self.db.execute(
                        "UPDATE claims SET status='superseded', "
                        "valid_to=?, superseded_by=?, "
                        "close_learned_at=? WHERE id=?",
                        (valid_from, cid, learned, r["id"]))
            else:
                # Never silently pick: both sides become contested.
                status = "contested"
                contest_group = rivals[0]["contest_group"] or \
                    ("contest_" + hashlib.sha256(
                        f"{subject}|{predicate}".encode()).hexdigest()[:12])
                for r in rivals:
                    self.db.execute(
                        "UPDATE claims SET status='contested', "
                        "contest_group=? WHERE id=?",
                        (contest_group, r["id"]))
        self.db.execute(
            "INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (cid, subject.strip(), predicate.strip(), value.strip(),
             claim_text.strip(), status, float(valid_from),
             None if valid_to is None else float(valid_to),
             float(learned), supersedes, None, contest_group, None, None))
        for cit in verified:
            self.db.execute(
                "INSERT INTO claim_citations VALUES (?,?,?,?,?)",
                (cid, cit["source_ref"], cit["quote"],
                 cit["quote_sha256"], cit["source_sha256"]))
        self.db.commit()
        self._write_db_anchor()
        return self.get(cid)

    def _resolve_contest_locked(self, winner_id, actor, citation,
                        resolved_at=None, actor_provenance=None):
        """Human-only contest resolution with verified proof.

        Provenance has no default: omitting it is not human.
        """
        if not str(actor or "").strip():
            raise ClaimGateError("contest resolution needs a named actor")
        winner = self.get(winner_id)
        if winner is None or winner["status"] != "contested":
            raise ClaimGateError("winner is not a contested claim")
        if not is_human(
                actor_provenance, "temporal", target=str(winner_id),
                payload={"winner_id": winner_id,
                         "subject": winner["subject"],
                         "predicate": winner["predicate"],
                         "value": winner["value"]}):
            raise ClaimGateError(
                "contest resolution is human-only; "
                f"{provenance_label(actor_provenance)} provenance refused")
        verified = self._verify_citation(citation)
        # P1-3: resolution citation must actually mention the
        # winning value (anti-laundering, like claim_from_memory).
        # Lane N: whole-token mention only -- "ttl = 100" does not
        # resolve a contest for the value "10" by substring.
        if not semantic_bound(winner["subject"],
                              winner["predicate"],
                              winner["value"],
                              citation.get("quote")):
            raise ClaimGateError(
                "resolution citation does not semantically "
                "assert the winning subject/predicate/value")
        ts = _finite_ts(
            "resolved_at",
            resolved_at if resolved_at is not None else time.time())
        if ts < winner["learned_at"]:
            raise ClaimGateError(
                "resolved_at precedes the claim being learned; "
                "backdated resolution refused")
        if ts > self._clock() + 300:
            raise ClaimGateError("resolved_at is in the future")
        resolution = json.dumps({
            "actor": actor, "resolved_at": ts,
            "quote_sha256": verified["quote_sha256"],
            "source_ref": verified["source_ref"]}, sort_keys=True)
        losers = [c for c in self._by_sp(winner["subject"],
                                         winner["predicate"])
                  if c["status"] == "contested" and c["id"] != winner_id
                  and c["contest_group"] == winner["contest_group"]]
        # v0.6.9 lane D: resolution also cannot predate a
        # loser being learned (same backdating class).
        if any(ts < loser["learned_at"] for loser in losers):
            raise ClaimGateError(
                "resolved_at precedes a contested claim being "
                "learned; backdated resolution refused")
        self.db.execute(
            "UPDATE claims SET status='active', contest_group=NULL, "
            "resolution=? WHERE id=?", (resolution, winner_id))
        for loser in losers:
            self.db.execute(
                "UPDATE claims SET status='superseded', "
                "superseded_by=?, contest_group=NULL, resolution=?, "
                "valid_to=?, close_learned_at=? WHERE id=?",
                (winner_id, resolution, ts, ts, loser["id"]))
        self.db.commit()
        self._write_db_anchor()
        return self.get(winner_id)

    # -- read ---------------------------------------------------------
    def _row(self, row):
        if row is None:
            return None
        claim = dict(row)
        claim["valid_from_iso"] = _iso(claim["valid_from"])
        claim["valid_to_iso"] = _iso(claim["valid_to"])
        claim["learned_at_iso"] = _iso(claim["learned_at"])
        claim["citations"] = [dict(r) for r in self.db.execute(
            "SELECT source_ref, quote, quote_sha256, source_sha256 "
            "FROM claim_citations WHERE claim_id=?", (claim["id"],))]
        # D-01 (v0.6.8): value_in_quote is semantic binding, not
        # token presence -- a negated quote about another subject
        # ("auth ttl is not 100") no longer marks budget=100 bound
        # or consensus-eligible. Unbound claims may still be
        # recorded (seed/import paths), flagged, never counted.
        claim["value_in_quote"] = any(
            semantic_bound(claim["subject"], claim["predicate"],
                           claim["value"], c["quote"])
            for c in claim["citations"])
        claim["semantic_bound"] = claim["value_in_quote"]
        # P2-4: every read surface carries blocked, not only
        # as_of -- a consumer of get()/history()/active_claims()
        # must not read an unbound/contested value as fact.
        claim["blocked"] = claim["status"] in (
            "contested", "scheduled", "revoked") \
            or not claim["value_in_quote"]
        try:
            rev = self.db.execute(
                "SELECT cause, actor, reason, revoked_at FROM "
                "claim_revocations WHERE claim_id=?",
                (claim["id"],)).fetchone()
        except Exception:
            rev = None
        claim["revocation"] = dict(rev) if rev else None
        try:
            revoked_refs = {r[0] for r in self.db.execute(
                "SELECT source_ref FROM revoked_claim_sources")}
        except Exception:
            revoked_refs = set()
        claim["revoked_citation_sources"] = sorted(
            {c["source_ref"] for c in claim["citations"]}
            & revoked_refs)
        # claim_text is caller prose, not bound to
        # subject/predicate/value; label it (v0.7.0 lane C).
        claim["claim_text_verified"] = False
        return claim

    def _by_sp(self, subject, predicate):
        return [self._row(r) for r in self.db.execute(
            "SELECT * FROM claims WHERE subject=? AND predicate=? "
            "ORDER BY valid_from, learned_at",
            (normalize_key(subject), normalize_key(predicate)))]

    def _activate_due_locked(self, at=None):
        """Activate scheduled claims whose validity has begun.

        A due claim with a live rival becomes contested (both
        sides); without one it becomes active. Returns activated
        ids. Called on consensus reads so a future-dated claim can
        never be eligible early, nor stuck scheduled forever.
        """
        at = _finite_ts("at", at if at is not None else self._clock())
        due = [self._row(r) for r in self.db.execute(
            "SELECT * FROM claims WHERE status='scheduled' "
            "AND valid_from<=? ORDER BY valid_from", (at,))]
        activated = []
        for claim in due:
            rivals = [c for c in self._by_sp(claim["subject"],
                                             claim["predicate"])
                      if c["id"] != claim["id"]
                      and c["status"] in ("active", "contested")
                      and _value_key(c["value"])
                != _value_key(claim["value"])
                      and _overlaps(c["valid_from"], c["valid_to"],
                                    claim["valid_from"],
                                    claim["valid_to"])]
            if rivals or not claim["value_in_quote"]:
                group = (rivals[0]["contest_group"] if rivals
                         else None) or (
                    "contest_" + hashlib.sha256(
                        f"{claim['subject']}|{claim['predicate']}"
                        .encode()).hexdigest()[:12])
                self.db.execute(
                    "UPDATE claims SET status='contested', "
                    "contest_group=? WHERE id=?",
                    (group, claim["id"]))
                for rival in rivals:
                    self.db.execute(
                        "UPDATE claims SET status='contested', "
                        "contest_group=? WHERE id=?",
                        (group, rival["id"]))
            else:
                self.db.execute(
                    "UPDATE claims SET status='active' WHERE id=?",
                    (claim["id"],))
            activated.append(claim["id"])
        if activated:
            self.db.commit()
            self._write_db_anchor()
        return activated

    def get(self, claim_id):
        return self._row(self.db.execute(
            "SELECT * FROM claims WHERE id=?", (claim_id,)).fetchone())

    def history(self, subject, predicate):
        """Full chain incl. superseded/contested, oldest first."""
        return self._by_sp(subject, predicate)

    def as_of(self, valid_at, learned_by=None):
        """Claims valid at ``valid_at`` as known by ``learned_by``.

        Bi-temporal: a claim learned later never rewrites what the
        hive believed earlier.
        """
        valid_at = _finite_ts("valid_at", valid_at)
        if learned_by is not None:
            learned_by = _finite_ts("learned_by", learned_by)
        rows = self.db.execute(
            "SELECT * FROM claims WHERE valid_from<=? "
            "ORDER BY subject, predicate, valid_from",
            (valid_at,)).fetchall()
        claims = []
        for r in rows:
            c = self._row(r)
            if learned_by is not None and c["learned_at"] > learned_by:
                continue
            valid_to = c["valid_to"]
            if (learned_by is not None and valid_to is not None
                    and (c.get("close_learned_at") or 0) > learned_by):
                valid_to = None  # closure not yet known then
            if valid_to is None or valid_to > valid_at:
                # Scheduled claims are not yet believed facts
                # either (v0.6.9 lane D): as_of a future date
                # must not present them unblocked.
                # Unbound claims are blocked in as_of too: a
                # consumer must not read an unasserted value
                # as fact (v0.7.0 lane C).
                c["blocked"] = c["status"] in (
                    "contested", "scheduled", "revoked") \
                    or not c["value_in_quote"]
                claims.append(c)
        return claims

    def active_claims(self, at=None, include_unbound=False):
        # v0.6.3 P1: a future-dated READ (at=tomorrow) used to
        # permanently activate scheduled claims today. Reads
        # activate only what is due by the graph clock; the
        # explicit activate_due(at) remains the simulated-time
        # write API.
        # v0.6.4 lane B: at=None means the graph clock, and the
        # validity window always filters — an expired (or
        # not-yet-valid) status-active claim is not consensus
        # material today.
        moment = self._clock() if at is None else _finite_ts(
            "at", at)
        self.activate_due(min(moment, self._clock()))
        rows = [self._row(r) for r in self.db.execute(
            "SELECT * FROM claims WHERE status='active' "
            "ORDER BY subject, predicate")]
        # P2-4: unbound actives are not facts; they surface
        # only on explicit request (consensus_view splits
        # them out itself) and always carry blocked=True.
        return [c for c in rows if c["valid_from"] <= moment
                and (c["valid_to"] is None
                     or c["valid_to"] > moment)
                and (include_unbound or c["value_in_quote"])]

    def scheduled(self):
        return [self._row(r) for r in self.db.execute(
            "SELECT * FROM claims WHERE status='scheduled' "
            "ORDER BY subject, predicate, valid_from")]

    def contested(self):
        return [self._row(r) for r in self.db.execute(
            "SELECT * FROM claims WHERE status='contested' "
            "ORDER BY subject, predicate, valid_from")]

    def consensus_view(self, at=None):
        """What consensus may use: active claims only; contested shown.

        ``blocked_keys`` lists (subject, predicate) pairs consensus
        must not decide until a human resolves the contest.
        Scheduled (future-dated) claims are shown separately and
        are never consensus-eligible before their validity begins.
        """
        active = self.active_claims(at=at, include_unbound=True)
        bound = [c for c in active if c["value_in_quote"]]
        unbound = [c for c in active if not c["value_in_quote"]]
        moment = self._clock() if at is None else _finite_ts(
            "at", at)
        # D-16: an expired contest (valid_to in the past) or a
        # scheduled claim starting after the current claim expires
        # must not block consensus forever. Only contests live at
        # ``moment`` block; all are still shown.
        live_contested = [
            c for c in self.contested()
            if c["valid_from"] <= moment
            and (c["valid_to"] is None or c["valid_to"] > moment)]
        return {
            # Consensus may use semantically bound active claims
            # only; unbound actives are shown separately and block
            # their key, never silently counted as fact.
            "active": bound,
            "unbound": unbound,
            "contested": self.contested(),
            "scheduled": self.scheduled(),
            "blocked_keys": sorted(
                {(c["subject"], c["predicate"])
                 for c in live_contested + unbound}),
        }

    def consensus_eligible(self, subject, predicate):
        self.activate_due()
        subject, predicate = (normalize_key(subject),
                              normalize_key(predicate))
        # Eligible only when a semantically bound active claim
        # exists for the key and no unbound active rival shadows
        # it. A key with no claims at all is not eligible.
        actives = [c for c in self.active_claims(
                       include_unbound=True)
                   if c["subject"] == subject
                   and c["predicate"] == predicate]
        if not actives or not all(
                c["value_in_quote"] for c in actives):
            return False
        # D-16: only a contest/scheduled claim whose window
        # overlaps a live active claim blocks it; expired
        # contests and non-overlapping future claims do not
        # block forever (fail-closed for live contests stays).
        for c in self.contested() + self.scheduled():
            if c["subject"] != subject \
                    or c["predicate"] != predicate:
                continue
            if any(_overlaps(c["valid_from"], c["valid_to"],
                             a["valid_from"], a["valid_to"])
                   for a in actives):
                return False
        return True

    @staticmethod
    def _check_revoke(actor, reason):
        if not isinstance(actor, str) or not actor.strip() \
                or len(actor) > 120:
            raise ClaimGateError("revocation needs a named actor")
        if not isinstance(reason, str) or len(reason) > 500:
            raise ClaimGateError(
                "revocation reason must be text of at most "
                "500 characters")
        return actor.strip(), reason.strip()

    def _revoke_claim_ids(self, seed_ids, cause, actor, reason):
        now = self._clock()
        revoked = []
        for cid in sorted(set(seed_ids)):
            row = self.db.execute(
                "SELECT status FROM claims WHERE id=?",
                (cid,)).fetchone()
            if row is None or row["status"] == "revoked":
                continue
            self.db.execute(
                "UPDATE claims SET status='revoked', "
                "contest_group=NULL, "
                "valid_to=COALESCE(valid_to, ?), "
                "close_learned_at=COALESCE(close_learned_at, ?) "
                "WHERE id=?", (now, now, cid))
            self.db.execute(
                "INSERT OR REPLACE INTO claim_revocations "
                "VALUES (?,?,?,?,?)",
                (cid, cause, actor, reason, now))
            revoked.append(cid)
        if revoked:
            self.db.commit()
            self._write_db_anchor()
        return revoked

    def _revoke_claim_locked(self, claim_id, actor=None, reason="",
                     provenance=None):
        """Human-stamped hard revocation; history stays, blocked."""
        actor, reason = self._check_revoke(actor, reason)
        if not is_human(
                provenance, "temporal", target=str(claim_id),
                payload={"action": "revoke_claim",
                         "claim_id": claim_id, "actor": actor}):
            raise ClaimGateError(
                "claim revocation is human-only; "
                f"{provenance_label(provenance)} refused")
        claim = self.get(claim_id)
        if claim is None:
            raise ClaimGateError(f"claim not found: {claim_id}")
        if claim["status"] == "revoked":
            return {"claim_id": claim_id,
                    "already_revoked": True, "revoked": []}
        revoked = self._revoke_claim_ids(
            [claim_id], "direct", actor, reason)
        return {"claim_id": claim_id,
                "already_revoked": False, "revoked": revoked}

    def _revoke_source_locked(self, source_ref, actor=None, reason="",
                      provenance=None):
        """Revoke every claim whose citations are all from source.

        A claim with another live citation survives (degraded is
        reported via revoked_citation_sources on read); a claim
        standing only on the revoked source is revoked.
        """
        actor, reason = self._check_revoke(actor, reason)
        if not isinstance(source_ref, str) \
                or not source_ref.strip() \
                or len(source_ref) > 500:
            raise ClaimGateError("source_ref is required")
        source_ref = source_ref.strip()
        if not is_human(
                provenance, "temporal", target=source_ref,
                payload={"action": "revoke_source",
                         "source_ref": source_ref,
                         "actor": actor}):
            raise ClaimGateError(
                "source revocation is human-only; "
                f"{provenance_label(provenance)} refused")
        if self.db.execute(
                "SELECT 1 FROM revoked_claim_sources "
                "WHERE source_ref=?", (source_ref,)).fetchone():
            return {"source_ref": source_ref,
                    "already_revoked": True, "revoked": [],
                    "degraded": []}
        self.db.execute(
            "INSERT INTO revoked_claim_sources VALUES (?,?,?,?)",
            (source_ref, actor, reason, self._clock()))
        self.db.commit()
        seeds, degraded = [], []
        for row in self.db.execute(
                "SELECT id, status FROM claims "
                "WHERE status != 'revoked'"):
            refs = {r[0] for r in self.db.execute(
                "SELECT source_ref FROM claim_citations "
                "WHERE claim_id=?", (row["id"],))}
            revoked_refs = {r[0] for r in self.db.execute(
                "SELECT source_ref FROM revoked_claim_sources")}
            if refs and refs <= revoked_refs:
                seeds.append(row["id"])
            elif source_ref in refs:
                degraded.append(row["id"])
        revoked = self._revoke_claim_ids(
            seeds, f"source_revoked:{source_ref}", actor, reason)
        if not revoked:
            self._write_db_anchor()
        return {"source_ref": source_ref,
                "already_revoked": False, "revoked": revoked,
                "degraded": sorted(degraded)}

    def revocation_audit(self):
        missing = [r[0] for r in self.db.execute(
            "SELECT c.id FROM claims c LEFT JOIN "
            "claim_revocations r ON r.claim_id=c.id "
            "WHERE c.status='revoked' AND r.claim_id IS NULL")]
        return {"ok": not missing,
                "revoked_without_record": missing}

    def close(self):
        """Idempotent; safe to call from any teardown."""
        if self._closed:
            return
        self._closed = True
        self._finalizer.detach()
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _overlaps(a_from, a_to, b_from, b_to):
    a_end = a_to if a_to is not None else float("inf")
    b_end = b_to if b_to is not None else float("inf")
    return a_from < b_end and b_from < a_end


def _value_appears_as_token(value, haystack):
    """Whole-token occurrence of ``value`` in ``haystack``.

    Substring matching laundered values (Savant P1 #9): a
    quote saying ``100`` promoted a claim for ``10``, ``10.5``
    promoted ``10``, ``-10`` promoted ``10``, and ``New Yorker``
    promoted ``New York``. The value must now stand as its own
    token: not glued to letters/digits/underscore/dot on either
    side, and a leading minus belongs to the number it signs.
    """
    needle = str(value).strip()
    if not needle or not haystack:
        return False
    pattern = re.compile(
        r"(?<![A-Za-z0-9_.\-])" + re.escape(needle)
        + r"(?![A-Za-z0-9_.])")
    return bool(pattern.search(haystack))


def claim_from_memory(graph, memory, subject, predicate, value,
                      valid_from, **kwargs):
    """Bridge: promote an organism memory into a temporal claim.

    The memory's own verified citations are re-verified against the
    claim text, so a memory can never launder an unproven value into
    the graph.
    """
    # Anti-laundering (audit P0-2): the promoted value must appear
    # in the memory claim or one of its quotes, and each quote must
    # be verbatim in the memory claim itself -- never in a source
    # text fabricated from the quote.
    haystacks = [memory.get("claim") or ""] + [
        c.get("quote") or "" for c in memory.get("citations", [])]
    if not any(_value_appears_as_token(value, h)
               for h in haystacks):
        raise ClaimGateError(
            "promoted value does not appear in the memory or its "
            "citations; refusing to launder an unproven value")
    # No fabricated source: the memory claim itself is not the
    # cited source. Without the original (registry-pinned) source
    # text the promotion is unverifiable and add_claim refuses it.
    citations = [{"quote": c["quote"], "source_ref": c["source_ref"],
                  "source_text": c.get("source_text")}
                 for c in memory.get("citations", [])]
    return graph.add_claim(subject, predicate, value, memory["claim"],
                           citations, valid_from,
                           learned_at=memory.get("created_at"), **kwargs)
