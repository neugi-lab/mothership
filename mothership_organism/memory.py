"""Proof-carrying persistent memory across sessions (Stage 2).

The mothership's blackboard rule, applied to long-term memory: a memory
only enters the store carrying verbatim evidence. Every memory must
cite at least one exact quote, and the quote is verified
deterministically against its source text (or source file) at write
time — a memory without verifiable proof is rejected by the gate,
exactly like an uncited plan step. Each memory records its origin
session and timestamp.

Reconciliation is supersede, never silent overwrite: a newer decision
marks the older memory ``superseded`` (labelled, still readable and
auditable, excluded from default search). Memories decay with age
unless reinforced; decayed non-decision memories are archived, not
deleted. Deletion is a user action and leaves a hash tombstone in the
audit log. Search is local SQLite FTS5 — no embeddings, no egress.

Revocation propagation (lane E, Graphiti-style invalidation): a
memory may declare ``derived_from`` parent memories at write time,
so its support set is its citation sources plus its parents. When
a human revokes a source (or a memory), every active memory whose
supports are ALL dead becomes ``revoked`` transitively (chains and
diamonds included); a memory with only some supports dead stays
active but is flagged ``degraded`` in every view, never silently
presented as fully supported. Revoked memories are excluded from
default search/recall and stay readable for audit. Each transition
is a hash-chained audit-log event (the Proof record), and audit()
re-derives the expected state, so a planted status edit or a
missed propagation is detectable. A new memory citing an already
revoked source, or deriving from a non-active parent, is refused
at the gate: nothing is born revoked or laundered through a dead
parent.
"""
# Indonesian semantic vocabulary (ID+EN): adverse and
# negation markers below are vocabulary data, not prose.
import hashlib
import json
import math
import os
import pathlib
import re
import sqlite3
import time
import uuid
import weakref

from ._log import HashChainLog
from mothership_trust.authority import is_human

KINDS = ("decision", "fact", "preference", "lesson", "task")
STATUSES = ("active", "superseded", "archived", "revoked")
MAX_DERIVED_FROM = 20


class MemoryGateError(ValueError):
    """A memory was rejected by the proof gate (fail-closed)."""


def _now_iso(ts=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ",
                         time.gmtime(ts if ts is not None else time.time()))


def _claim_key(claim):
    """Normalised subject key of a claim for supersede binding.

    Structured ``key = value`` claims key on the key; free-text
    claims key on their content tokens minus stopwords, numbers
    and version tokens ("Current version is v0.1.2" and
    "...v0.2.0" share a key; "morning_drink = tea" does not
    share one with a budget_ceiling decision).
    """
    match = re.match(
        r"^([A-Za-z][A-Za-z0-9 _\-]{0,63}?)\s*(?:=|:)\s*(.+)$",
        str(claim or "").strip())
    if match:
        key = re.sub(r"[^a-z0-9]+", "_",
                     match.group(1).lower()).strip("_")
        if "_" in key or re.fullmatch(
                r"[A-Za-z0-9][A-Za-z0-9:.\-]*",
                match.group(2).strip()):
            return ("structured", key)
    stop = {"the", "a", "an", "is", "are", "was", "were", "of",
            "to", "in", "on", "for", "and", "or", "current",
            "currently", "now"}
    tokens = {t for t in re.findall(
        r"[^\W_]+", str(claim or "").lower(), re.UNICODE)
        if t not in stop and not any(c.isdigit() for c in t)
        and len(t) >= 3}
    return ("text", frozenset(tokens))


def _same_claim_key(a, b):
    ka, kb = _claim_key(a), _claim_key(b)
    if ka[0] != kb[0]:
        # Structured vs free text: compare token overlap of the
        # structured key against the text tokens.
        structured, text = (ka, kb) if ka[0] == "structured" \
            else (kb, ka)
        key_tokens = {t for t in structured[1].split("_") if t}
        return bool(key_tokens) and key_tokens <= set(text[1])
    if ka[0] == "structured":
        return ka[1] == kb[1]
    if not ka[1] or not kb[1]:
        return False
    overlap = len(ka[1] & kb[1])
    return overlap >= 1 and overlap / min(len(ka[1]), len(kb[1])) >= 0.5


class MemoryStore:
    def __init__(self, path, trusted_registry=None,
                 allow_unpinned_sources=False):
        self.trusted_registry = trusted_registry
        self.allow_unpinned_sources = allow_unpinned_sources
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(self.path))
        self.db.row_factory = sqlite3.Row
        self._closed = False
        self._support_cache = None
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
            self._init_schema()
        except BaseException:
            self.close()
            raise

    def _init_schema(self):
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS memories (
                id TEXT PRIMARY KEY, claim TEXT NOT NULL,
                kind TEXT NOT NULL, status TEXT NOT NULL,
                session_id TEXT NOT NULL, created_at REAL NOT NULL,
                halflife_days REAL NOT NULL DEFAULT 90,
                reinforce_count INTEGER NOT NULL DEFAULT 0,
                last_reinforced_at REAL,
                supersedes TEXT, superseded_by TEXT);
            CREATE TABLE IF NOT EXISTS citations (
                memory_id TEXT NOT NULL, source_ref TEXT NOT NULL,
                quote TEXT NOT NULL, quote_sha256 TEXT NOT NULL,
                source_sha256 TEXT NOT NULL);
            CREATE VIRTUAL TABLE IF NOT EXISTS memory_fts USING fts5(
                memory_id UNINDEXED, claim, quote);
            CREATE TABLE IF NOT EXISTS derivations (
                memory_id TEXT NOT NULL,
                derived_from_id TEXT NOT NULL,
                PRIMARY KEY (memory_id, derived_from_id));
            CREATE TABLE IF NOT EXISTS revoked_sources (
                source_ref TEXT PRIMARY KEY, actor TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                revoked_at REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS reinforcements (
                memory_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                PRIMARY KEY (memory_id, session_id));
            CREATE TABLE IF NOT EXISTS memory_revocations (
                memory_id TEXT PRIMARY KEY, cause TEXT NOT NULL,
                actor TEXT NOT NULL,
                reason TEXT NOT NULL DEFAULT '',
                revoked_at REAL NOT NULL);
        """)
        self.db.commit()
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass
        self.log = HashChainLog(
            self.path.with_suffix(".audit.jsonl"))

    # -- proof gate ---------------------------------------------------
    def _verify_citation(self, citation):
        if not isinstance(citation, dict):
            raise MemoryGateError("citation must be an object")
        quote = citation.get("quote") or ""
        source_ref = citation.get("source_ref") or ""
        if len(quote.strip()) < 8:
            raise MemoryGateError(
                "citation quote missing or too short to be proof")
        if not source_ref.strip():
            raise MemoryGateError("citation source_ref is required")
        if self.trusted_registry is None \
                and not self.allow_unpinned_sources:
            raise MemoryGateError(
                "trusted source registry required: unpinned "
                "citations can fabricate source+quote (fail-closed)")
        source_text = citation.get("source_text")
        if source_text is not None and len(str(source_text).encode()) > 2_000_000:
            raise MemoryGateError("citation source exceeds 2 MB cap")
        if source_text is None and citation.get("source_path"):
            path = pathlib.Path(citation["source_path"]).expanduser()
            if not path.is_file():
                raise MemoryGateError(
                    f"citation source file not found: {source_ref}")
            if path.stat().st_size > 2_000_000:
                raise MemoryGateError("citation source exceeds 2 MB cap")
            source_text = path.read_text(errors="replace", encoding="utf-8")
        if source_text is None:
            raise MemoryGateError(
                "unverifiable citation: pass source_text or "
                "source_path so the quote can be checked verbatim")
        if quote not in source_text:
            raise MemoryGateError(
                "citation quote is not verbatim in its source "
                f"({source_ref}); memory rejected")
        if self.trusted_registry is not None:
            try:
                self.trusted_registry.check(source_ref, source_text)
            except ValueError as exc:
                raise MemoryGateError(str(exc)) from exc
        return {
            "source_ref": source_ref, "quote": quote,
            "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(),
            "source_sha256": hashlib.sha256(
                source_text.encode()).hexdigest(),
        }

    @staticmethod
    def _check_claim_binding(claim, verified):
        """Bind the claim to its citation content (C-02).

        Verbatim verification only proves the source said the
        quote; it does not prove the claim. Previously
        ``budget_ceiling = 999999999`` entered active memory
        beside the quote "budget ceiling is 10 dollars".
        ``key = value`` claims need the value and a key token in
        the same quote with no negation/adverse predicate the
        claim does not carry; free-text claims go through the
        v0.5.7 citation-support gate (clause-bound, antonym
        screened)."""
        from mothership_surfaces._common import (
            PatternError, require_citation_support)
        match = re.match(
            r"^([A-Za-z][A-Za-z0-9 _\-]{0,63}?)\s*(?:=|:)\s*(.+)$",
            claim)
        key = value = None
        if match:
            candidate_key = re.sub(
                r"[^a-z0-9]+", "_", match.group(1).lower()).strip("_")
            candidate_value = match.group(2).strip()
            # Only structured claims take the key=value path; a
            # prose colon ("note: ferry leaves at nine") is a
            # free-text claim for the support gate.
            if "_" in candidate_key or re.fullmatch(
                    r"[A-Za-z0-9][A-Za-z0-9:.\-]*", candidate_value):
                key, value = candidate_key, candidate_value
        # v0.6.5: a superseded/conditional quote does not
        # assert a present-tense claim ("was formerly 10, now
        # 999" accepted budget=10). Historical claims carrying
        # the marker themselves stay allowed.
        _stale = {"formerly", "replaced",
                  "was wrong", "old timetable", "service ended",
                  "moved to", "dulu", "proposed", "if the",
                  "only when", "normally", "yesterday", "is now"}
        _claim_l = claim.lower()
        for cit in verified:
            _q = cit["quote"].lower()
            hit = [m for m in _stale
                   if m in _q and m not in _claim_l]
            if hit and not ("dulu" in hit and "sekarang"
                            not in _q and "now" not in _q):
                raise MemoryGateError(
                    f"memory claim {claim!r} cites a "
                    f"superseded/conditional quote "
                    f"({hit[0]!r}); stale citation refused")
        if key is None:
            # v0.7.1 lane C (P0-1): a free-text numeric claim
            # ("auth ttl is 100") took the citation-support
            # gate, which pooled clauses and bound "auth ttl
            # is 60 because budget is 100". Route it through
            # the same structured predication binder below.
            numeric = re.match(
                r"^(?:the\s+|a\s+|an\s+|current\s+)?"
                r"([A-Za-z][A-Za-z0-9 _\-]{0,63}?)\s+"
                r"(?:is|adalah)\s+(-?\d+(?:\.\d+)?)"
                r"(?:\s+(milliseconds?|seconds?|minutes?|hours?|"
                r"days?|dollars?|euros?|percent|pct|ms|sec|min|"
                r"hr|usd|eur|idr|rupiah|kb|mb|gb|tb))?"
                r"(?:\s|$)", claim.strip(), re.I)
            if numeric:
                key = re.sub(r"[^a-z0-9]+", "_",
                             numeric.group(1).lower()).strip("_")
                if numeric.group(3):
                    key += "_" + numeric.group(3).lower()
                value = numeric.group(2)
            else:
                try:
                    require_citation_support(
                        claim, verified, "memory claim")
                except PatternError as exc:
                    raise MemoryGateError(str(exc)) from exc
                return
        # v0.7.0 lane C (P0-1): every distinctive key token
        # (or a narrow synonym) must appear in the SAME clause
        # as a contiguous value sequence. One shared token
        # ("auth budget is 100" for auth_ttl, "preferred drink
        # is telegram" for preferred_channel) asserted a
        # different subject and bound anyway. Negation
        # contractions, interrogative/hypothetical/past/future
        # framing, comparators/approximations, ranges (incl.
        # en-dash and "60 to 100"), and a unit conflicting with
        # a unit-suffixed key do not assert a present value.
        def fold(token):
            return token[:-1] if len(token) > 3 \
                and token.endswith("s") \
                and not token.endswith("ss") else token

        def token_list(text):
            return [fold(t) for t in re.findall(
                r"[^\W_]+|[=:]", text.lower(), re.UNICODE)]

        def norm(text):
            return set(token_list(text))

        raw_key_tokens = [t for t in key.split("_") if t]
        unit_families = {
            "time": {"millisecond", "ms", "second", "sec",
                     "minute", "min", "hour", "hr", "day",
                     "week", "month", "year"},
            "currency": {"dollar", "usd", "euro", "eur",
                         "rupiah", "idr"},
            "percent": {"percent", "pct"},
            "data": {"byte", "kb", "mb", "gb", "tb"},
        }
        unit_synonyms = {
            "millisecond": {"millisecond", "ms"},
            "ms": {"millisecond", "ms"},
            "second": {"second", "sec"},
            "sec": {"second", "sec"},
            "minute": {"minute", "min"},
            "min": {"minute", "min"},
            "hour": {"hour", "hr"},
            "hr": {"hour", "hr"},
            "day": {"day"}, "week": {"week"},
            "month": {"month"}, "year": {"year"},
            "dollar": {"dollar", "usd"},
            "usd": {"dollar", "usd"},
            "euro": {"euro", "eur"}, "eur": {"euro", "eur"},
            "rupiah": {"rupiah", "idr"},
            "idr": {"rupiah", "idr"},
            "percent": {"percent", "pct"},
            "pct": {"percent", "pct"},
            "byte": {"byte"}, "kb": {"kb"}, "mb": {"mb"},
            "gb": {"gb"}, "tb": {"tb"},
        }
        unit_token = fold(raw_key_tokens[-1]) \
            if raw_key_tokens and fold(raw_key_tokens[-1]) \
            in unit_synonyms else None
        synonyms = {
            "preferred": {"preferred", "report", "default"},
            "default": {"default", "preferred"},
            "auth": {"auth", "authentication"},
            "authentication": {"authentication", "auth"},
            "db": {"db", "database"},
            "database": {"database", "db"},
            "ceiling": {"ceiling", "cap", "limit"},
            "cap": {"cap", "ceiling", "limit"},
            "limit": {"limit", "cap", "ceiling"},
            "max": {"max", "maximum"},
            "maximum": {"maximum", "max"},
            "min": {"min", "minimum"},
            "minimum": {"minimum", "min"},
        }
        key_tokens = []
        for token in raw_key_tokens:
            token = fold(token)
            if token in ("decision", "constraint"):
                continue  # marker, not a distinctive subject
            if unit_token and token == unit_token \
                    and token == fold(raw_key_tokens[-1]):
                continue  # bound by the unit check below
            if token not in key_tokens:
                key_tokens.append(token)
        value_seq = token_list(value)
        if not value_seq:
            raise MemoryGateError(
                f"memory claim {claim!r} has no checkable value")
        claim_tokens = norm(claim)
        adverse = {"not", "no", "never", "none", "neither",
                   "nor", "without", "cannot", "cant", "aint",
                   "isn", "aren", "wasn", "weren", "doesn",
                   "didn", "couldn", "wouldn", "shouldn",
                   "haven", "hasn", "hadn", "tidak", "bukan",
                   "jangan", "belum", "tanpa", "rejected",
                   "denied", "cancelled", "canceled", "refused",
                   "ditolak", "dibatalkan", "dilarang"}
        screened = adverse | {
            # threshold / comparator / approximation
            "threshold", "limit", "maximum", "minimum", "max",
            "min", "cap", "quota", "ceiling", "floor",
            "exceed", "exceeds", "exceeded", "exceeding",
            "over", "under", "above", "below", "beyond",
            "within", "greater", "less", "more", "fewer",
            "higher", "lower", "about", "around",
            "approximately", "approx", "nearly", "almost",
            "roughly", "batas", "maksimal", "minimal",
            "lebih", "kurang", "sekitar", "kira",
            # future / modal / recommendation
            "will", "would", "shall", "should", "must",
            "ought", "might", "could", "may", "maybe",
            "perhaps", "possibly", "probably", "planned",
            "projected", "expected", "target", "scheduled",
            "upcoming", "tomorrow", "soon", "later", "next",
            "become", "becomes", "became", "akan", "rencana",
            "besok", "nanti", "mendatang",
            # past / stale
            "was", "were", "had", "formerly", "previously",
            "earlier", "yesterday", "dulu", "kemarin",
            "pernah", "ended", "expired",
            # hypothetical / interrogative framing
            "suppose", "imagine", "hypothetical",
            "hypothetically", "if", "whether", "assuming",
            "assume", "pretend", "example", "jika", "kalau",
            "andaikan", "seandainya", "misalnya",
            # v0.7.1 lane C (P0-1): framing / approximation /
            # temporal-scope markers that bound as present
            # assertions ("false:", "rumor says", "near 100",
            # "starting Monday", "(deprecated)").
            "false", "rumor", "rumour", "draft", "proposal",
            "proposed", "allegedly", "supposedly", "near",
            "circa", "close", "starting", "effective", "stood",
            "deprecated", "testing",
            "or", "atau"}
        screened_phrases = ("at least", "at most", "up to",
                            "more than", "less than",
                            "greater than", "fewer than",
                            "going to", "used to", "for example")
        exempt = set(claim_tokens)
        for token in key_tokens:
            exempt |= synonyms.get(token, {token})
        if unit_token:
            exempt |= unit_synonyms[unit_token]
        # v0.7.1 lane C (P0-1): predication, not token
        # pooling. A value occurrence binds only when the
        # full key phrase (synonyms allowed) immediately
        # precedes a predicate (closed qualifier allowlist)
        # immediately preceding the value, in one clause.
        # Commas and subordinate conjunctions split clauses;
        # framing markers govern the whole sentence, so a
        # comma-separated "suppose," / "isn't it" / "(deprecated)"
        # asserts nothing; threshold markers govern the value
        # clause plus neighbours with no predication of their
        # own ("auth ttl is 100, minimum required").
        framing = {"suppose", "imagine", "hypothetical",
                   "hypothetically", "if", "whether", "assuming",
                   "assume", "pretend", "example", "jika",
                   "kalau", "andaikan", "seandainya", "misalnya",
                   "false", "rumor", "rumour", "draft",
                   "proposal", "proposed", "allegedly",
                   "supposedly", "deprecated", "starting",
                   "effective", "testing"}
        predicates = [("recorded", "as"), ("set", "to"),
                      ("equal", "to"), ("is",), ("are",),
                      ("equals",), ("adalah",), ("sebesar",),
                      ("=",), (":",)]
        qualifiers = [("currently",), ("exactly",), ("actually",),
                      ("precisely",), ("now",), ("set", "to"),
                      ("recorded", "as"), ("equal", "to"), ()]
        filler = {"value", "setting", "currently", "now",
                  "entity", "flag", "status", "state"}
        generic_prev = {"the", "a", "an", "this", "that",
                        "current", "decision", "constraint",
                        "note", "record", "reported", "overall",
                        "total", "applicant", "customer",
                        "client", "user", "account", "file",
                        "case", "is", "are", "was", "were",
                        "and", "or", "but", "dan"}

        def predicated(seq, value_at):
            for qual in qualifiers:
                pred_end = value_at - len(qual)
                if pred_end < 0 or tuple(
                        seq[pred_end:value_at]) != qual:
                    continue
                for pred in predicates:
                    pred_start = pred_end - len(pred)
                    if pred_start < 0 or tuple(
                            seq[pred_start:pred_end]) != pred:
                        continue
                    for fill in range(4):
                        key_end = pred_start - fill
                        if fill and (key_end < 0 or seq[key_end]
                                     not in filler):
                            break
                        key_start = key_end - len(key_tokens)
                        if key_start < 0:
                            continue
                        if all(seq[key_start + i] in
                               synonyms.get(t, {t})
                               for i, t in enumerate(key_tokens)):
                            if key_start == 0:
                                return True
                            prev = seq[key_start - 1]
                            return prev in generic_prev \
                                or prev.isdigit()
            return False

        numeric_value = bool(re.fullmatch(
            r"-?\d+(?:\.\d+)?", value.strip()))
        for cit in verified:
            quote_l = cit["quote"].lower()
            for sentence in re.split(
                    r"(?<!\d)\.(?!\d)(?=\s|$)|[;\n]", quote_l):
                clauses = [c.strip() for c in re.split(
                    r"(?<!\d),|,(?!\d)|\b(?:and|dan|because|"
                    r"since|when|until|unless|while|but|whereas|"
                    r"although|though|however|nevertheless|"
                    r"meanwhile|sedangkan|tetapi|namun|sementara|"
                    r"yet)\b", sentence)]
                sentence_tokens = set(token_list(sentence))
                if (sentence_tokens & framing) - exempt:
                    continue
                if "for example" in sentence \
                        and "for example" not in _claim_l:
                    continue
                if "?" in sentence:
                    continue
                if re.search(r"\b\w+n['\u2019]t\b", sentence) \
                        and "n't" not in _claim_l:
                    continue  # negation contraction / tag
                dated = re.findall(
                    r"\bin\s+(?:the\s+year\s+)?"
                    r"((?:19|20)\d{2})\b", sentence)
                if dated and value.strip() not in dated:
                    continue  # dated scope ("in 2020 ...")
                if unit_token:
                    required = unit_synonyms[unit_token]
                    family = next(
                        (units for units in
                         unit_families.values()
                         if unit_token in units), set())
                    # Unit conflict anywhere in the sentence,
                    # not only beside the value: "100 seconds
                    # (100 milliseconds)" asserts no unit.
                    if sentence_tokens & (family - required):
                        continue
                for index, clause in enumerate(clauses):
                    if not clause:
                        continue
                    spans = [(fold(m.group(0)), m.start(),
                              m.end()) for m in re.finditer(
                                  r"[^\W_]+|[=:]", clause,
                                  re.UNICODE)]
                    clause_seq = [t for t, _a, _b in spans]
                    governing = [clause]
                    for neighbour in (index - 1, index + 1):
                        if 0 <= neighbour < len(clauses) \
                                and not re.search(
                                    r"\b(?:is|are|was|were|"
                                    r"equals|adalah|sebesar)\b"
                                    r"|[=:]", clauses[neighbour]):
                            governing.append(clauses[neighbour])
                    governing_text = " ".join(governing)
                    governing_tokens = set(
                        token_list(governing_text))
                    if (governing_tokens & screened) - exempt:
                        continue
                    if any(p in governing_text
                           and p not in _claim_l
                           for p in screened_phrases):
                        continue
                    stripped = clause.strip(" \t\"'([")
                    if re.match(r"(?:is|are|do|does|did|can|"
                                r"has|have)\b", stripped):
                        continue  # inverted question framing
                    if re.search(r"[<>≥≤≠~≈±]", clause):
                        continue  # comparator, not a value
                    if re.search(r"\d\s*[-–—~]\s*\d", clause) \
                            and not re.search(
                                r"\d\s*[-–—~]\s*\d", value):
                        continue  # numeric range
                    if re.search(r"\d\s+to\s+\d", clause) \
                            and not re.search(
                                r"\d\s+to\s+\d", value):
                        continue  # "60 to 100" range
                    if re.search(r"\bbetween\b[^.]*\d", clause):
                        continue
                    if unit_token and not (
                            unit_synonyms[unit_token]
                            & set(clause_seq)):
                        continue  # unit-suffixed key, no unit
                    for value_at in range(
                            len(clause_seq) - len(value_seq) + 1):
                        if clause_seq[value_at:value_at
                                      + len(value_seq)] \
                                != value_seq:
                            continue
                        if not predicated(clause_seq, value_at):
                            continue
                        if numeric_value:
                            end_char = spans[
                                value_at + len(value_seq) - 1][2]
                            after = clause[end_char:]
                            attached = re.match(
                                r"([A-Za-z%+]+)", after)
                            if attached:
                                suffix = attached.group(
                                    1).lower()
                                allowed = unit_token and \
                                    suffix in unit_synonyms[
                                        unit_token]
                                allowed = allowed or (
                                    suffix in ("s", "sec", "secs")
                                    and {"ttl", "timeout"}
                                    & set(key_tokens))
                                allowed = allowed or (
                                    suffix == "%" and (
                                        unit_token == "percent"
                                        or "percent"
                                        in key_tokens))
                                if not allowed:
                                    continue
                            if re.match(
                                    r"\s*(?:%|percent\b|pct\b)",
                                    after) and not (
                                        unit_token == "percent"
                                        or "percent"
                                        in key_tokens):
                                continue
                            if re.match(
                                    r"\s*-\s*plus\b|\s+\+"
                                    r"|\s+plus\b", after):
                                continue
                        return
        raise MemoryGateError(
            f"memory claim {claim!r} is not asserted by its "
            "citation quote (value/key token binding failed; "
            "citation laundering refused)")

    def add(self, claim, kind, session_id, citations, supersedes=None,
            created_at=None, halflife_days=90, provenance=None,
            derived_from=None):
        if not isinstance(claim, str) or not claim.strip():
            raise MemoryGateError("empty claim")
        if kind not in KINDS:
            raise MemoryGateError(f"kind must be one of {KINDS}")
        if not isinstance(session_id, str) or not session_id.strip():
            raise MemoryGateError("origin session_id is required")
        if not citations:
            raise MemoryGateError(
                "memory without proof is rejected: at least one "
                "verbatim citation is required")
        if isinstance(halflife_days, bool) or not isinstance(
                halflife_days, (int, float)) \
                or not math.isfinite(halflife_days) \
                or halflife_days <= 0:
            raise MemoryGateError("halflife_days must be finite > 0")
        verified = [self._verify_citation(c) for c in citations]
        self._check_claim_binding(claim.strip(), verified)
        # Revocation gate: nothing is born supported by a dead
        # source or a dead parent.
        revoked_refs = self._revoked_source_refs()
        dead = sorted({c["source_ref"] for c in verified}
                      & revoked_refs)
        if dead:
            # Audit v0.10.23 #32: docstring promises nothing is
            # born laundered through a dead source. One revoked
            # citation refuses birth even beside a live one;
            # partial degradation remains by design only for
            # memories born before the revocation.
            raise MemoryGateError(
                "citation source is revoked "
                f"({', '.join(dead)}); memory refused")
        parents = []
        if derived_from is not None:
            if not isinstance(derived_from, (list, tuple)) \
                    or len(derived_from) > MAX_DERIVED_FROM \
                    or not all(isinstance(p, str) and p.strip()
                               for p in derived_from):
                raise MemoryGateError(
                    "derived_from must be a list of at most "
                    f"{MAX_DERIVED_FROM} memory ids")
            parents = list(dict.fromkeys(derived_from))
            for parent_id in parents:
                parent = self.get(parent_id)
                if parent is None:
                    raise MemoryGateError(
                        f"derived_from parent not found: {parent_id}")
                if parent["status"] != "active" \
                        or not parent.get("audit_verified", True):
                    raise MemoryGateError(
                        f"derived_from parent {parent_id} is "
                        f"{parent['status']}"
                        + ("" if parent.get("audit_verified", True)
                           else " and not audit-verified")
                        + "; deriving from a dead parent is refused")
        ts = created_at if created_at is not None else time.time()
        if isinstance(ts, bool) or not isinstance(ts, (int, float)) \
                or not math.isfinite(ts) or ts < 0 \
                or ts > time.time() + 300:
            raise MemoryGateError(
                "created_at must be a finite past timestamp")
        memory_id = "mem_" + uuid.uuid4().hex[:16]
        if supersedes:
            old = self.get(supersedes)
            if old is None:
                raise MemoryGateError(
                    f"supersedes target not found: {supersedes}")
            if old["status"] != "active":
                raise MemoryGateError(
                    f"supersedes target is {old['status']}, not active")
            # D-06 (v0.6.8): supersede is same-key, same-kind
            # reconciliation, or a human-stamped cross-key/kind
            # retirement. An unrelated cited fact must not retire
            # a decision memory.
            if not old.get("audit_verified", True):
                raise MemoryGateError(
                    "supersedes target is not audit-verified; "
                    "refusing to supersede a planted/unverifiable "
                    "memory")
            if not _same_claim_key(claim, old["claim"]) \
                    and not is_human(
                        provenance, "memory_supersede",
                        target=str(supersedes),
                        payload={"supersedes": supersedes,
                                 "kind": kind,
                                 "claim_sha256": hashlib.sha256(
                                     claim.strip().encode()
                                 ).hexdigest()}):
                raise MemoryGateError(
                    "supersede refused: new memory does not share "
                    "the target's normalised key and kind, and no "
                    "human stamp owns the cross-key retirement")
        # v0.6.4 lane B: supersede is one atomic transition.
        # Parallel instances each passed the active check and
        # minted twin successors; BEGIN IMMEDIATE + a
        # status-guarded UPDATE makes exactly one win.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            if supersedes:
                cursor = self.db.execute(
                    "UPDATE memories SET status='superseded', "
                    "superseded_by=? WHERE id=? AND status='active'",
                    (memory_id, supersedes))
                if cursor.rowcount != 1:
                    raise MemoryGateError(
                        f"supersedes target {supersedes} is no "
                        "longer active (concurrent supersede)")
            self.db.execute(
                "INSERT INTO memories VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (memory_id, claim.strip(), kind, "active",
                 session_id, ts, float(halflife_days), 0, None,
                 supersedes, None))
            for cit in verified:
                self.db.execute(
                    "INSERT INTO citations VALUES (?,?,?,?,?)",
                    (memory_id, cit["source_ref"], cit["quote"],
                     cit["quote_sha256"], cit["source_sha256"]))
                self.db.execute(
                    "INSERT INTO memory_fts VALUES (?,?,?)",
                    (memory_id, claim.strip(), cit["quote"]))
            for parent_id in parents:
                self.db.execute(
                    "INSERT INTO derivations VALUES (?,?)",
                    (memory_id, parent_id))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise
        self.log.append("memory_added", {
            "id": memory_id, "kind": kind, "session_id": session_id,
            # C-02: the audit log pins the claim itself, so a
            # direct SQLite edit of the claim is detectable.
            "claim_sha256": hashlib.sha256(
                claim.strip().encode()).hexdigest(),
            "supersedes": supersedes,
            "derived_from": parents,
            "citations": [{"source_ref": c["source_ref"],
                           "quote_sha256": c["quote_sha256"]}
                          for c in verified]}, ts=ts)
        self._support_cache = None
        return memory_id

    # -- revocation support graph -------------------------------------
    def _revoked_source_refs(self):
        return {r[0] for r in self.db.execute(
            "SELECT source_ref FROM revoked_sources")}

    def _support_state(self):
        """Per-memory (dead, total) support counts, fixpoint.

        Supports are citation sources (dead when the source is
        revoked) plus derived_from parents (dead when the parent
        is revoked, deleted, or itself fully unsupported). The
        fixpoint makes chains and diamonds order-independent; a
        planted derivation cycle resolves to fully dead rather
        than looping (fail-closed).
        """
        revoked_refs = self._revoked_source_refs()
        statuses = {r["id"]: r["status"] for r in self.db.execute(
            "SELECT id, status FROM memories")}
        sources = {}
        for r in self.db.execute(
                "SELECT memory_id, source_ref FROM citations"):
            sources.setdefault(r[0], set()).add(r[1])
        parents = {}
        for r in self.db.execute(
                "SELECT memory_id, derived_from_id FROM derivations"):
            parents.setdefault(r[0], []).append(r[1])
        fully_dead = {mid for mid, status in statuses.items()
                      if status == "revoked"}
        changed = True
        while changed:
            changed = False
            for mid in statuses:
                if mid in fully_dead:
                    continue
                supports = [ref in revoked_refs
                            for ref in sources.get(mid, ())]
                supports += [pid in fully_dead
                             or pid not in statuses
                             for pid in parents.get(mid, ())]
                if supports and all(supports):
                    fully_dead.add(mid)
                    changed = True
        # Planted derivation cycles: an SCC whose every
        # support outside the SCC is dead is fully dead
        # (fail-closed), not immortal by mutual reference.
        remaining = set(statuses) - fully_dead
        # Kosaraju on remaining parent edges.
        graph = {m: [x for x in parents.get(m, ()) if x in remaining]
                 for m in remaining}
        visited, order = set(), []
        for root in list(remaining):
            if root in visited:
                continue
            stack = [(root, 0)]
            while stack:
                node, idx = stack[-1]
                if idx == 0:
                    if node in visited:
                        stack.pop(); continue
                    visited.add(node)
                if idx < len(graph[node]):
                    stack[-1] = (node, idx + 1)
                    nxt = graph[node][idx]
                    if nxt not in visited:
                        stack.append((nxt, 0))
                else:
                    order.append(node); stack.pop()
        rgraph = {m: [] for m in remaining}
        for m, ps in graph.items():
            for x in ps:
                rgraph[x].append(m)
        seen = set()
        for root in reversed(order):
            if root in seen:
                continue
            comp, stack = [], [root]; seen.add(root)
            while stack:
                node = stack.pop(); comp.append(node)
                for nxt in rgraph[node]:
                    if nxt not in seen:
                        seen.add(nxt); stack.append(nxt)
            cyclic = len(comp) > 1 or comp[0] in graph[comp[0]]
            if not cyclic:
                continue
            comp_set = set(comp)
            external_dead = True
            has_external = False
            for mid in comp:
                for ref in sources.get(mid, ()):
                    has_external = True
                    if ref not in revoked_refs:
                        external_dead = False
                for pid in parents.get(mid, ()):
                    if pid in comp_set:
                        continue
                    has_external = True
                    if pid in statuses and pid not in fully_dead:
                        external_dead = False
            if has_external and external_dead:
                fully_dead.update(comp)
        state = {}
        for mid in statuses:
            supports = [ref in revoked_refs
                        for ref in sources.get(mid, ())]
            supports += [pid in fully_dead or pid not in statuses
                         for pid in parents.get(mid, ())]
            state[mid] = (sum(supports), len(supports),
                          mid in fully_dead)
        self._support_cache = state
        return state

    def _support_state_cached(self):
        if self._support_cache is None:
            return self._support_state()
        return self._support_cache

    # -- read ---------------------------------------------------------
    def _row(self, row):
        if row is None:
            return None
        mem = dict(row)
        mem["created_iso"] = _now_iso(mem["created_at"])
        mem["citations"] = [dict(r) for r in self.db.execute(
            "SELECT source_ref, quote, quote_sha256, source_sha256 "
            "FROM citations WHERE memory_id=?", (mem["id"],))]
        mem["derived_from"] = [r[0] for r in self.db.execute(
            "SELECT derived_from_id FROM derivations "
            "WHERE memory_id=? ORDER BY derived_from_id",
            (mem["id"],))]
        revocation = self.db.execute(
            "SELECT cause, actor, reason, revoked_at FROM "
            "memory_revocations WHERE memory_id=?",
            (mem["id"],)).fetchone()
        mem["revocation"] = dict(revocation) if revocation else None
        revoked_refs = self._revoked_source_refs()
        mem["revoked_citation_sources"] = sorted(
            {c["source_ref"] for c in mem["citations"]}
            & revoked_refs)
        dead, total, _fully = self._support_state_cached().get(
            mem["id"], (0, 0, False))
        mem["support"] = {"dead": dead, "total": total}
        mem["degraded"] = bool(
            mem["status"] == "active" and 0 < dead < total)
        mem["decay_score"] = round(self.decay_score(mem), 4)
        return mem

    def _audit_map(self):
        added = {}
        for entry in self.log.entries():
            if entry.get("event") == "memory_added":
                detail = entry.get("detail") or {}
                added[detail.get("id")] = detail
        return added

    def _verified(self, mem, added=None):
        """D-06: read-path verification against the audit log.

        A row planted directly in SQLite (no memory_added entry,
        or claim/citation hashes disagreeing with the log) is
        not served as fact by search/list, however active it
        claims to be. audit() still reports it.
        """
        if added is None:
            added = self._audit_map()
        detail = added.get(mem["id"])
        if detail is None:
            return False
        if detail.get("kind") is not None and \
                detail.get("kind") != mem.get("kind"):
            return False
        if detail.get("session_id") is not None and \
                detail.get("session_id") != mem.get("session_id"):
            return False
        if detail.get("claim_sha256") != hashlib.sha256(
                mem["claim"].encode()).hexdigest():
            return False
        logged = {(c.get("source_ref"), c.get("quote_sha256"))
                  for c in detail.get("citations") or []}
        live = {(c["source_ref"], c["quote_sha256"])
                for c in mem["citations"]}
        if logged != live or not live:
            return False
        if detail.get("supersedes") is not None and \
                detail.get("supersedes") != mem.get("supersedes"):
            return False
        # A derivation planted directly in SQLite (not pinned in
        # the memory_added entry) is not served as fact either.
        if sorted(detail.get("derived_from") or []) != \
                sorted(mem.get("derived_from") or []):
            return False
        return all(hashlib.sha256(c["quote"].encode()).hexdigest()
                   == c["quote_sha256"]
                   for c in mem["citations"])

    def get(self, memory_id):
        mem = self._row(self.db.execute(
            "SELECT * FROM memories WHERE id=?",
            (memory_id,)).fetchone())
        if mem is not None:
            mem["audit_verified"] = self._verified(mem)
        return mem

    def _list_raw(self, status=None, kind=None):
        query, params = "SELECT * FROM memories WHERE 1=1", []
        if status:
            query += " AND status=?"
            params.append(status)
        if kind:
            query += " AND kind=?"
            params.append(kind)
        query += " ORDER BY created_at"
        return [self._row(r) for r in self.db.execute(query, params)]

    def list(self, status=None, kind=None):
        """Audit-verified memories only (D-06 read gate)."""
        added = self._audit_map()
        out = []
        for mem in self._list_raw(status=status, kind=kind):
            mem["audit_verified"] = self._verified(mem, added)
            if mem["audit_verified"]:
                out.append(mem)
        return out

    def search(self, query, limit=10, include_superseded=False,
               include_archived=False, include_revoked=False):
        """FTS5 search. Query terms are quoted literals (prefix match);
        FTS syntax in user input can never broaden the search."""
        if isinstance(limit, bool) or not isinstance(limit, int) \
                or limit <= 0:
            raise MemoryGateError("search limit must be a positive int")
        # Unicode terms (v0.6.3): ASCII-only extraction made a
        # café/CJK query silently return [] on a multilingual store.
        terms = re.findall(r"[^\W_]+", query or "", re.UNICODE)
        if not terms:
            return []
        match = " OR ".join(f'"{t}"*' for t in terms)
        statuses = ["active"]
        if include_superseded:
            statuses.append("superseded")
        if include_archived:
            statuses.append("archived")
        if include_revoked:
            # Audit view only: default recall never serves a
            # revoked claim.
            statuses.append("revoked")
        marks = ",".join("?" * len(statuses))
        rows = self.db.execute(
            f"SELECT m.*, bm25(memory_fts) AS rank FROM memory_fts "
            f"JOIN memories m ON m.id = memory_fts.memory_id "
            f"WHERE memory_fts MATCH ? AND m.status IN ({marks}) "
            f"ORDER BY rank LIMIT ?",
            [match, *statuses, int(limit) * 4]).fetchall()
        seen, results = set(), []
        added = self._audit_map()
        for row in rows:
            if row["id"] in seen:
                continue
            seen.add(row["id"])
            mem = self._row(row)
            mem["audit_verified"] = self._verified(mem, added)
            if not mem["audit_verified"]:
                continue  # planted/unverifiable: never served
            mem["rank"] = row["rank"]
            results.append(mem)
            if len(results) >= limit:
                break
        return results

    # -- lifecycle ----------------------------------------------------
    def reinforce(self, memory_id, session_id, provenance=None):
        if not isinstance(session_id, str) \
                or not session_id.strip():
            raise MemoryGateError(
                "reinforce needs an origin session_id")
        if provenance is not None and not is_human(
                provenance, "memory_reinforce",
                target=str(memory_id),
                payload={"memory_id": memory_id,
                         "session_id": session_id}):
            raise MemoryGateError(
                "reinforce provenance stamp does not verify")
        mem = self.get(memory_id)
        if mem is None or mem["status"] != "active" \
                or not mem.get("audit_verified", True):
            raise MemoryGateError("only an active, audit-verified "
                                  "memory can be reinforced")
        # D-06: one reinforcement per session per memory -- 50
        # invented repeats from one session cannot inflate decay
        # resistance. (Distinct-session authority remains a
        # host/session-binding concern, labelled in the report.)
        for entry in self.log.entries():
            detail = entry.get("detail") or {}
            if entry.get("event") == "memory_reinforced" \
                    and detail.get("id") == memory_id \
                    and detail.get("session_id") == session_id:
                raise MemoryGateError(
                    "session already reinforced this memory")
        try:
            self.db.execute("BEGIN IMMEDIATE")
            self.db.execute(
                "INSERT INTO reinforcements VALUES (?, ?)",
                (memory_id, session_id))
            cur = self.db.execute(
                "UPDATE memories SET "
                "reinforce_count=reinforce_count+1, "
                "last_reinforced_at=? WHERE id=? "
                "AND status='active'",
                (time.time(), memory_id))
            if cur.rowcount != 1:
                raise MemoryGateError(
                    "only an active memory can be reinforced")
            self.db.commit()
        except BaseException as exc:
            if self.db.in_transaction:
                self.db.rollback()
            if exc.__class__.__name__ == "IntegrityError":
                raise MemoryGateError(
                    "session already reinforced this memory"
                ) from exc
            raise
        self.log.append("memory_reinforced",
                        {"id": memory_id, "session_id": session_id})
        return self.get(memory_id)

    @staticmethod
    def decay_score(mem, now=None):
        now = now if now is not None else time.time()
        anchor = mem.get("last_reinforced_at") or mem["created_at"]
        age_days = max(0.0, (now - anchor) / 86400.0)
        halflife = mem.get("halflife_days") or 90
        base = 0.5 ** (age_days / halflife)
        boost = 1.0 + 0.25 * math.log1p(mem.get("reinforce_count") or 0)
        return min(1.0, base * boost)

    def archive_decayed(self, now=None, threshold=0.05,
                        min_age_days=30, provenance=None):
        """Archive (never delete) decayed memories. Decisions are
        exempt: they leave only by supersede or user deletion."""
        now = now if now is not None else time.time()
        # v0.6.3 P2: threshold=2 / negative min_age archived
        # fresh memories wholesale; NaN silently archived none.
        if isinstance(now, bool) or not isinstance(now, (int, float)) \
                or not math.isfinite(now):
            raise MemoryGateError("now must be a finite timestamp")
        if isinstance(threshold, bool) or not isinstance(
                threshold, (int, float)) \
                or not math.isfinite(threshold) \
                or not 0.0 <= threshold <= 1.0:
            raise MemoryGateError("threshold must be within [0, 1]")
        if isinstance(min_age_days, bool) or not isinstance(
                min_age_days, (int, float)) \
                or not math.isfinite(min_age_days) \
                or min_age_days < 0:
            raise MemoryGateError("min_age_days must be finite >= 0")
        # D-06: aggressive archival (threshold near 1, zero
        # minimum age) archives fresh memory wholesale; it needs
        # a human stamp. Ordinary decay archival stays automatic.
        if (threshold > 0.5 or min_age_days < 1) and not is_human(
                provenance, "memory_archive",
                target="archive_decayed",
                payload={"threshold": threshold,
                         "min_age_days": min_age_days}):
            raise MemoryGateError(
                "aggressive archive parameters (threshold > 0.5 "
                "or min_age_days < 1) require a human stamp")
        archived = []
        for mem in self.list(status="active"):
            if mem["kind"] == "decision":
                continue
            age_days = (now - mem["created_at"]) / 86400.0
            if age_days >= min_age_days and \
                    self.decay_score(mem, now) < threshold:
                cur = self.db.execute(
                    "UPDATE memories SET status='archived' "
                    "WHERE id=? AND status='active'",
                    (mem["id"],))
                if cur.rowcount == 1:
                    archived.append(mem["id"])
        self.db.commit()
        if archived:
            self.log.append("memories_archived",
                            {"ids": archived, "threshold": threshold},
                            ts=now)
        return archived

    def delete(self, memory_id, actor=None, provenance=None):
        if not (actor or "").strip() \
                or not is_human(
                    provenance, "memory_delete",
                    target=str(memory_id),
                    payload={"memory_id": memory_id,
                             "actor": actor}):
            raise MemoryGateError(
                "human authority stamp + named actor required to "
                "delete a memory")
        mem = self.get(memory_id)
        if mem is None:
            raise MemoryGateError(f"memory not found: {memory_id}")
        self.db.execute("DELETE FROM citations WHERE memory_id=?",
                        (memory_id,))
        self.db.execute("DELETE FROM memory_fts WHERE memory_id=?",
                        (memory_id,))
        self.db.execute("DELETE FROM memories WHERE id=?",
                        (memory_id,))
        self.db.execute(
            "DELETE FROM derivations WHERE memory_id=?",
            (memory_id,))
        self.db.execute(
            "DELETE FROM memory_revocations WHERE memory_id=?",
            (memory_id,))
        self.db.commit()
        self.log.append("memory_deleted", {
            "id": memory_id, "actor": actor,
            "claim_sha256": hashlib.sha256(
                mem["claim"].encode()).hexdigest()})
        self._support_cache = None
        # Children derived from the deleted memory lose that
        # support; propagate exactly like a revocation.
        self._propagate_revocation(
            cause=f"parent_deleted:{memory_id}", actor=actor,
            reason="derived-from parent deleted by user")
        return True

    # -- revocation -----------------------------------------------------
    def _propagate_revocation(self, cause, actor, reason):
        """Revoke every active memory whose supports are all dead.

        Returns (revoked_ids, degraded_ids). Each transition is
        a hash-chained Proof event naming its cause, so the audit
        trail answers why a claim disappeared from recall.
        Superseded/archived rows keep their historical status;
        their dead support still propagates to active children.
        """
        self._support_cache = None
        state = self._support_state()
        revoked, degraded = [], []
        now = time.time()
        for mem in self._list_raw(status="active"):
            dead, total, fully_dead = state.get(
                mem["id"], (0, 0, False))
            if fully_dead and total:
                self.db.execute(
                    "UPDATE memories SET status='revoked' "
                    "WHERE id=? AND status='active'", (mem["id"],))
                self.db.execute(
                    "INSERT OR REPLACE INTO memory_revocations "
                    "VALUES (?,?,?,?,?)",
                    (mem["id"], cause, actor, reason, now))
                # Audit v0.10.21 #3: revoked claim+quote must
                # leave the FTS index in the same transaction.
                self.db.execute(
                    "DELETE FROM memory_fts WHERE memory_id=?",
                    (mem["id"],))
                revoked.append(mem["id"])
            elif 0 < dead < total:
                degraded.append(mem["id"])
        self.db.commit()
        self._support_cache = None
        for memory_id in revoked:
            self.log.append("memory_revoked", {
                "id": memory_id, "cause": cause, "actor": actor,
                "reason": reason})
        if degraded:
            self.log.append("memories_degraded", {
                "ids": degraded, "cause": cause, "actor": actor})
        return revoked, degraded

    @staticmethod
    def _check_revoke_actor(actor, reason):
        if not isinstance(actor, str) or not actor.strip() \
                or len(actor) > 120:
            raise MemoryGateError(
                "revocation needs a named actor")
        if not isinstance(reason, str) or len(reason) > 500:
            raise MemoryGateError(
                "revocation reason must be text of at most "
                "500 characters")
        return actor.strip(), reason.strip()

    def revoke_source(self, source_ref, actor=None,
                      provenance=None, reason=""):
        """Revoke one citation source; propagate transitively.

        Human-stamped like deletion: revoking a source retires
        every claim that stood only on it. Idempotent: revoking
        an already revoked source reports the current state and
        appends no second event.
        """
        actor, reason = self._check_revoke_actor(actor, reason)
        if not isinstance(source_ref, str) \
                or not source_ref.strip() \
                or len(source_ref) > 500:
            raise MemoryGateError("source_ref is required")
        source_ref = source_ref.strip()
        if not is_human(
                provenance, "memory_revoke", target=source_ref,
                payload={"action": "revoke_source",
                         "source_ref": source_ref,
                         "actor": actor}):
            raise MemoryGateError(
                "human authority stamp + named actor required "
                "to revoke a source")
        if source_ref in self._revoked_source_refs():
            return {"source_ref": source_ref,
                    "already_revoked": True,
                    "revoked": [], "degraded": []}
        self.db.execute(
            "INSERT INTO revoked_sources VALUES (?,?,?,?)",
            (source_ref, actor, reason, time.time()))
        self.db.commit()
        self.log.append("source_revoked", {
            "source_ref": source_ref, "actor": actor,
            "reason": reason})
        revoked, degraded = self._propagate_revocation(
            cause=f"source_revoked:{source_ref}", actor=actor,
            reason=reason)
        return {"source_ref": source_ref,
                "already_revoked": False,
                "revoked": revoked, "degraded": degraded}

    def revoke_memory(self, memory_id, actor=None,
                      provenance=None, reason=""):
        """Hard-revoke one memory regardless of other supports,
        then propagate to derived children by support rules."""
        actor, reason = self._check_revoke_actor(actor, reason)
        if not is_human(
                provenance, "memory_revoke", target=str(memory_id),
                payload={"action": "revoke_memory",
                         "memory_id": memory_id, "actor": actor}):
            raise MemoryGateError(
                "human authority stamp + named actor required "
                "to revoke a memory")
        mem = self.get(memory_id)
        if mem is None:
            raise MemoryGateError(f"memory not found: {memory_id}")
        if mem["status"] == "revoked":
            return {"memory_id": memory_id,
                    "already_revoked": True,
                    "revoked": [], "degraded": []}
        if mem["status"] != "active":
            raise MemoryGateError(
                f"only an active memory can be revoked "
                f"(this one is {mem['status']})")
        now = time.time()
        self.db.execute(
            "UPDATE memories SET status='revoked' WHERE id=?",
            (memory_id,))
        self.db.execute(
            "INSERT OR REPLACE INTO memory_revocations "
            "VALUES (?,?,?,?,?)",
            (memory_id, "direct", actor, reason, now))
        self.db.execute(
            "DELETE FROM memory_fts WHERE memory_id=?",
            (memory_id,))
        self.db.commit()
        self.log.append("memory_revoked", {
            "id": memory_id, "cause": "direct", "actor": actor,
            "reason": reason})
        revoked, degraded = self._propagate_revocation(
            cause=f"parent_revoked:{memory_id}", actor=actor,
            reason=reason)
        return {"memory_id": memory_id, "already_revoked": False,
                "revoked": [memory_id, *revoked],
                "degraded": degraded}

    def revoked_sources(self):
        return [dict(r) for r in self.db.execute(
            "SELECT source_ref, actor, reason, revoked_at FROM "
            "revoked_sources ORDER BY revoked_at")]

    # -- audit / export -------------------------------------------------
    def audit(self):
        problems = []
        # C-02 tamper audit: every live memory must match the
        # claim hash + citation hashes pinned in the audit log
        # at add time. A claim edited directly in SQLite, or a
        # row planted without a log entry, fails audit.
        added = {}
        for entry in self.log.entries():
            if entry.get("event") == "memory_added":
                added[(entry.get("detail") or {}).get("id")] = \
                    entry.get("detail") or {}
        for mem in self._list_raw():
            detail = added.get(mem["id"])
            if detail is None:
                problems.append(
                    f"{mem['id']}: no memory_added audit entry "
                    "(planted or log truncated)")
            else:
                digest = hashlib.sha256(
                    mem["claim"].encode()).hexdigest()
                if detail.get("claim_sha256") != digest:
                    problems.append(
                        f"{mem['id']}: claim hash mismatch vs "
                        "audit log (claim tampered)")
                logged_quotes = {
                    c.get("quote_sha256")
                    for c in detail.get("citations") or []}
                live_quotes = {c["quote_sha256"]
                               for c in mem["citations"]}
                if logged_quotes != live_quotes:
                    problems.append(
                        f"{mem['id']}: citation hashes disagree "
                        "with audit log")
            if not mem["citations"]:
                problems.append(f"{mem['id']}: no citations")
            for cit in mem["citations"]:
                digest = hashlib.sha256(
                    cit["quote"].encode()).hexdigest()
                if digest != cit["quote_sha256"]:
                    problems.append(
                        f"{mem['id']}: quote hash mismatch "
                        f"({cit['source_ref']})")
            if mem["status"] == "superseded" and \
                    not mem["superseded_by"]:
                problems.append(f"{mem['id']}: superseded without "
                                "successor label")
        # Revocation audit: status must agree with the Proof
        # log and with the re-derived support graph. A revoked
        # row with no memory_revoked event is planted; an active
        # row whose supports are all dead means propagation was
        # skipped or the status was edited back.
        revoked_events, source_events = set(), set()
        for entry in self.log.entries():
            detail = entry.get("detail") or {}
            if entry.get("event") == "memory_revoked":
                revoked_events.add(detail.get("id"))
            elif entry.get("event") == "source_revoked":
                source_events.add(detail.get("source_ref"))
        for ref in sorted(self._revoked_source_refs()):
            if ref not in source_events:
                problems.append(
                    f"source {ref}: revoked without a "
                    "source_revoked audit event")
        state = self._support_state()
        for mem in self._list_raw():
            if mem["status"] == "revoked" \
                    and mem["id"] not in revoked_events:
                problems.append(
                    f"{mem['id']}: revoked without a "
                    "memory_revoked audit event")
            dead, total, fully_dead = state.get(
                mem["id"], (0, 0, False))
            if mem["status"] == "active" and fully_dead and total:
                problems.append(
                    f"{mem['id']}: active but every support is "
                    "dead (revocation propagation missed or "
                    "status edited)")
        counts = {s: len(self._list_raw(status=s))
                  for s in STATUSES}
        return {"ok": not problems and self.log.verify(),
                "counts": counts, "problems": problems,
                "audit_log_verified": self.log.verify(),
                "audit_events": len(self.log.entries())}

    def export(self):
        return {"schema": "neugi-memory-export/v1",
                "exported_at": _now_iso(),
                "memories": self.list(),
                "revoked_sources": self.revoked_sources(),
                "audit": self.audit()}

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
