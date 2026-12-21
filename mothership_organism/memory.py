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
STATUSES = ("active", "superseded", "archived")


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
            created_at=None, halflife_days=90, provenance=None):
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
            "citations": [{"source_ref": c["source_ref"],
                           "quote_sha256": c["quote_sha256"]}
                          for c in verified]}, ts=ts)
        return memory_id

    # -- read ---------------------------------------------------------
    def _row(self, row):
        if row is None:
            return None
        mem = dict(row)
        mem["created_iso"] = _now_iso(mem["created_at"])
        mem["citations"] = [dict(r) for r in self.db.execute(
            "SELECT source_ref, quote, quote_sha256, source_sha256 "
            "FROM citations WHERE memory_id=?", (mem["id"],))]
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
        if detail.get("claim_sha256") != hashlib.sha256(
                mem["claim"].encode()).hexdigest():
            return False
        logged = {c.get("quote_sha256")
                  for c in detail.get("citations") or []}
        live = {c["quote_sha256"] for c in mem["citations"]}
        if logged != live or not live:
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
               include_archived=False):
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
        self.db.execute(
            "UPDATE memories SET reinforce_count=reinforce_count+1, "
            "last_reinforced_at=? WHERE id=?",
            (time.time(), memory_id))
        self.db.commit()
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
                self.db.execute(
                    "UPDATE memories SET status='archived' WHERE id=?",
                    (mem["id"],))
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
        self.db.commit()
        self.log.append("memory_deleted", {
            "id": memory_id, "actor": actor,
            "claim_sha256": hashlib.sha256(
                mem["claim"].encode()).hexdigest()})
        return True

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
        counts = {s: len(self._list_raw(status=s))
                  for s in STATUSES}
        return {"ok": not problems and self.log.verify(),
                "counts": counts, "problems": problems,
                "audit_log_verified": self.log.verify(),
                "audit_events": len(self.log.entries())}

    def export(self):
        return {"schema": "neugi-memory-export/v1",
                "exported_at": _now_iso(),
                "memories": self.list(), "audit": self.audit()}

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
