"""Counterfactual replay / time-travel audit (v0.5.5 leap, staging).

The gap this closes
-------------------
MotherShip can already prove *what a source said* (proof
certificates, v0.5.4), *what was believed when* (bi-temporal claim
graph, v0.5.0) and *what happened* (hash-chained outcome ledger).
None of those answer the auditor's actual question about a past
decision:

    "Given only what was known and provable at the moment of the
     decision, was the verdict justified -- and which single fact,
     if it had been different, would have flipped it?"

Worse, naive post-hoc review commits hindsight leakage: facts
learned *after* the decision silently rewrite its justification, so
a lucky guess looks principled and a principled call looks like an
error. Every agent harness that logs decisions has this hole; a
log alone cannot close it.

The leap: deterministic counterfactual replay over proven facts
----------------------------------------------------------------
A decision is replayed as a pure function of (policy, facts,
decision time):

- **Ex-ante replay** admits only facts that were valid at the
  decision time *and* learned by then. Later-learned facts are
  excluded and named, never silently used.
- **Proof gate**: with a corpus root pinned by a *verified human
  HMAC stamp* bound to that root (a ``provenance: "human"`` string
  in data is not a pin; v0.5.6 audit P0-1), a fact is only usable
  as evidence if its proof certificate verifies offline against
  that root *and* the certified quote semantically asserts this
  fact's key = value: the subject named in the quote must match
  the fact key, the value must be predicated (``is``/``=``/...),
  and a negated, threshold/limit, comparator, conditional or
  hypothetical mention is not a value (P0-2: "threshold is 650"
  does not prove a score of 650, "is not false" does not prove
  false). Tampered or value-mismatched proof excludes the fact
  and forces ``escalate`` on any rule that needed its key, even
  when a clean fact for the same key exists -- rejected proof is
  never suppressed by a corroborating fact. Fail closed, never
  ``allow`` on missing proof.
- **Assurance levels**: replay inputs (facts, times, policy,
  recorded verdict) are unauthenticated data. Without a verified
  Decision Provenance Capsule (``mothership_capsule``: ex-ante
  commitment sealed under HMAC and anchored in the ledger,
  binding policy + snapshot + pin + verdict + every fact's
  key/value/times/cert), every report is labelled
  ``assurance: "self-consistent only"`` and ``proven: False`` --
  certificate checks may still pass (``evidence_proven``), but
  that proves quotes, not that this decision happened this way.
  ``report_hash`` is likewise unkeyed: it detects edits against a
  hash held elsewhere, anyone can recompute it; authenticity
  needs the capsule seal or a keyed ``report_seal``.
- **Contested facts** (two proven, different values for one key,
  both eligible) escalate; replay never silently picks a winner,
  mirroring the claim graph.
- **Counterfactuals** apply explicit interventions -- remove a
  fact, replace a value, add a fact, change a rule threshold,
  shift the decision time -- and diff verdict and rule trace
  against the baseline. A replaced/added value is *hypothetical*:
  it cannot inherit the original fact's certificate, and an added
  fact is hypothetical even when it carries a certificate that
  verifies -- it was not in the ex-ante snapshot, so any verdict
  resting on it is labelled unproven.
- **Pivotal facts**: leave-one-out ablation finds the facts whose
  removal alone flips the verdict, each returned with its verbatim
  quote and ``source_ref:line`` -- the minimal explanation an
  auditor actually needs.
- **Hindsight audit** contrasts ex-ante replay with ex-post replay
  (everything learned by audit time about what was valid then).
  If they differ, the late-learned facts that are pivotal ex-post
  are named as the leakage set, and a recorded verdict is judged
  ``justified_ex_ante`` only against what was knowable then.
- **Ledger binding**: a report can bind to a hash-chained ledger
  only when an entry actually binds this decision (snapshot or
  capsule commitment in its detail); an empty or unrelated chain
  binds nothing and is refused, a tampered chain fails closed.
  Every report carries a SHA-256
  ``report_hash`` over its canonical form, so the audit itself is
  tamper-evident and reproducible: same inputs, same hash, no
  wall clock unless the caller stamps one.

What this does NOT prove, stated plainly: that the policy was the
*right* policy (replay proves the verdict follows from policy +
proven facts, not that either was wise), that the fact set is
complete (a fact nobody recorded cannot be replayed; absence is
shown as ``missing``, and policy decides what missing means), or
causality in the world (pivotal means pivotal *in this policy*,
which is exactly the decision being audited). Snap may rank which
decisions to audit first; it never replays, intervenes, or judges.
Replay is deterministic code only.
"""
import copy
import hashlib
import hmac
import json
import math
import re
import time

from mothership_organism._log import redact
from mothership_gateway.proofcert import ProofError, verify_certificate

AUDIT_VERSION = "neugi-counterfactual-v1"
VERDICTS = ("allow", "deny", "escalate")
OPS = ("eq", "ne", "gt", "gte", "lt", "lte", "in", "exists", "absent")
ASSURANCE_SELF_CONSISTENT = "self-consistent only"
ASSURANCE_CAPSULE = "capsule-anchored"
ASSURANCES = (ASSURANCE_SELF_CONSISTENT, ASSURANCE_CAPSULE)
MAX_FACTS = 10_000
MAX_RULES = 1_000
MAX_INTERVENTIONS = 100


class ReplayError(ValueError):
    """Fail-closed replay failure; the reason is always named."""


# -- validation -------------------------------------------------------

def _finite(label, value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ReplayError(f"{label} must be a finite timestamp")
    return float(value)


def _scalar(label, value):
    if isinstance(value, bool) or isinstance(value, str):
        return value
    if isinstance(value, (int, float)) and math.isfinite(value):
        return value
    raise ReplayError(f"{label} must be a JSON scalar "
                      "(str/number/bool), got "
                      f"{type(value).__name__}")


def _validate_fact(fact, seen_ids):
    if not isinstance(fact, dict):
        raise ReplayError("fact must be an object")
    fid = fact.get("id")
    if not isinstance(fid, str) or not fid.strip():
        raise ReplayError("fact id is required")
    if fid in seen_ids:
        raise ReplayError(f"duplicate fact id {fid!r}")
    seen_ids.add(fid)
    key = fact.get("key")
    if not isinstance(key, str) or not key.strip():
        raise ReplayError(f"fact {fid}: key is required")
    _scalar(f"fact {fid} value", fact.get("value"))
    valid_from = _finite(f"fact {fid} valid_from",
                         fact.get("valid_from"))
    valid_to = fact.get("valid_to")
    if valid_to is not None:
        valid_to = _finite(f"fact {fid} valid_to", valid_to)
        if valid_to <= valid_from:
            raise ReplayError(
                f"fact {fid}: valid_to must be after valid_from")
    learned_at = _finite(f"fact {fid} learned_at",
                         fact.get("learned_at"))
    cert = fact.get("cert")
    if cert is not None and not isinstance(cert, dict):
        raise ReplayError(f"fact {fid}: cert must be an object")
    return {
        "id": fid, "key": key, "value": fact["value"],
        "valid_from": valid_from, "valid_to": valid_to,
        "learned_at": learned_at, "cert": copy.deepcopy(cert),
        "hypothetical": bool(fact.get("hypothetical", False)),
    }


def _validate_facts(facts):
    if not isinstance(facts, list):
        raise ReplayError("facts must be a list")
    if len(facts) > MAX_FACTS:
        raise ReplayError(f"too many facts (>{MAX_FACTS})")
    seen = set()
    return [_validate_fact(f, seen) for f in facts]


def _validate_policy(policy):
    if not isinstance(policy, dict):
        raise ReplayError("policy must be an object")
    rules = policy.get("rules")
    if not isinstance(rules, list) or not rules:
        raise ReplayError("policy needs at least one rule")
    if len(rules) > MAX_RULES:
        raise ReplayError(f"too many rules (>{MAX_RULES})")
    seen, out = set(), []
    for rule in rules:
        if not isinstance(rule, dict):
            raise ReplayError("rule must be an object")
        rid = rule.get("id")
        if not isinstance(rid, str) or not rid.strip():
            raise ReplayError("rule id is required")
        if rid in seen:
            raise ReplayError(f"duplicate rule id {rid!r}")
        seen.add(rid)
        key = rule.get("key")
        if not isinstance(key, str) or not key.strip():
            raise ReplayError(f"rule {rid}: key is required")
        op = rule.get("op")
        if op not in OPS:
            raise ReplayError(f"rule {rid}: op must be one of {OPS}")
        on_match = rule.get("on_match", "allow")
        on_miss = rule.get("on_miss", "escalate")
        for label, v in (("on_match", on_match), ("on_miss", on_miss)):
            if v not in VERDICTS:
                raise ReplayError(
                    f"rule {rid}: {label} must be one of {VERDICTS}")
        expected = rule.get("expected")
        if op == "in":
            if not isinstance(expected, list) or not expected:
                raise ReplayError(
                    f"rule {rid}: 'in' needs a non-empty list")
            for item in expected:
                _scalar(f"rule {rid} expected item", item)
        elif op not in ("exists", "absent"):
            _scalar(f"rule {rid} expected", expected)
        out.append({"id": rid, "key": key, "op": op,
                    "expected": copy.deepcopy(expected),
                    "on_match": on_match, "on_miss": on_miss})
    return {"version": str(policy.get("version") or "unversioned"),
            "rules": out}


# -- proof gate ---------------------------------------------------------

def pin_payload(pinned):
    """The exact payload a human stamp must bind to pin a corpus.

    Changing root, leaf_count, pinned_by or pinned_at after the
    stamp was minted invalidates it -- a pin cannot be re-pointed
    at another corpus under the same stamp."""
    if not isinstance(pinned, dict):
        raise ReplayError("pinned must be an object")
    return {"root": pinned.get("root"),
            "leaf_count": pinned.get("leaf_count"),
            "pinned_by": pinned.get("pinned_by"),
            "pinned_at": pinned.get("pinned_at")}


def verify_pin_stamp(pinned, at_time=None):
    """True only for a pin carrying a verified human HMAC stamp.

    The stamp must be scope ``proofcert_pin``, target = the pinned
    root, payload = :func:`pin_payload`. A bare
    ``provenance: "human"`` string, a wildcard stamp, a stamp for
    another root/payload, or a forged stamp all fail. The stamp is
    an attestation, not a single-use action, so it is verified
    without consuming its nonce (the same pin legitimately backs
    many audits). ``at_time`` judges expiry historically -- capsule
    verification asks "was this stamp live when the capsule was
    sealed", not "is it live at audit time"; the capsule seal and
    ledger anchor are what prove the sealing moment. Without
    ``at_time``, expiry is judged by the wall clock.
    """
    if not isinstance(pinned, dict):
        return False
    stamp = pinned.get("stamp")
    if not isinstance(stamp, dict):
        return False  # provenance string in data is not authority
    if pinned.get("provenance") != "human":
        return False
    root = pinned.get("root")
    if not isinstance(root, str) \
            or not re.fullmatch(r"[0-9a-f]{64}", root):
        return False
    count = pinned.get("leaf_count")
    if isinstance(count, bool) or not isinstance(count, int) \
            or count < 1:
        return False
    if not isinstance(pinned.get("pinned_by"), str) \
            or not pinned["pinned_by"].strip():
        return False
    if stamp.get("scope") != "proofcert_pin":
        return False  # wildcard / other-scope stamps cannot pin
    if stamp.get("target") != root:
        return False
    expires_at = stamp.get("expires_at")
    if isinstance(expires_at, bool) \
            or not isinstance(expires_at, (int, float)) \
            or not math.isfinite(expires_at):
        return False
    judged_at = time.time() if at_time is None else at_time
    if expires_at <= judged_at:
        return False
    try:
        from mothership_trust.authority import (
            _material, _payload_hash, _resolve_key, _seal)
        if stamp.get("payload_hash") != _payload_hash(
                pin_payload(pinned)):
            return False
        key = _resolve_key(create=False)
        if key is None:
            return False
        material = _material(stamp.get("scope"), stamp.get("target"),
                             stamp.get("payload_hash"),
                             stamp.get("actor"), expires_at,
                             stamp.get("nonce"),
                             break_glass=stamp.get("break_glass")
                             is True)
        return hmac.compare_digest(str(stamp.get("stamp") or ""),
                                   _seal(key, material))
    except Exception:
        return False


def attach_pin_stamp(pinned, stamp):
    """Return a copy of ``pinned`` carrying ``stamp``, verified.

    Harness-side helper for the human pinning path: mint the stamp
    (``mint_human_stamp("proofcert_pin", target=root,
    payload=pin_payload(pin))``) only after a verified human act,
    then attach it here. Raises ReplayError if the stamp does not
    verify against this exact pin."""
    candidate = copy.deepcopy(pinned)
    if not isinstance(candidate, dict):
        raise ReplayError("pinned must be an object")
    candidate["provenance"] = "human"
    candidate["stamp"] = copy.deepcopy(stamp)
    if not verify_pin_stamp(candidate):
        raise ReplayError(
            "human stamp does not verify for this pin (scope, "
            "target root, payload and expiry are all bound)")
    return candidate


# Semantic value binding: a quote proves key=value only when it
# (marker tuples below include Indonesian semantic vocabulary --
# negation/threshold/conditional words the binder must recognize).
# *asserts* that value for that subject. Substring presence is
# laundering: thresholds, limits, comparators, negations,
# conditionals and hypotheticals mention values they do not assert.
_NEGATION = ("not", "no", "never", "n't", "isn't", "aren't",
             "wasn't", "weren't", "cannot", "can't", "bukan",
             "tidak", "belum", "tanpa")
_THRESHOLD = ("threshold", "minimum", "maximum", "min", "max",
              "limit", "cutoff", "cut-off", "ceiling", "floor",
              "required", "requirement", "requires", "must",
              "at least", "at most", "more than", "less than",
              "greater than", "fewer than", "above", "below",
              "over", "under", "exceeds", "exceed", "ambang",
              "batas", "minimal", "maksimal", "setidaknya",
              "paling sedikit", "paling banyak", "wajib",
              "syarat", "target", "expected", "goal",
              # v0.6.0 lane C (C-01): markers AFTER the value count
              # too ("650 minimum required", "650 or higher").
              "or higher", "or lower", "or more", "or less",
              "and above", "and below", "higher", "lower",
              "no less than", "no more than", "at minimum",
              "at maximum", "qualifies", "qualify", "eligible",
              "eligibility", "lebih dari", "kurang dari",
              "di atas", "di bawah", "atau lebih", "atau kurang",
              "memenuhi syarat")
_HYPOTHETICAL = ("if", "would", "hypothetical", "example",
                 "sample", "demo", "planted", "suppose",
                 "assuming", "seandainya", "misalnya", "contoh",
                 # C-01: projected/conditional/future mentions do
                 # not assert a current value, wherever they sit
                 # in the clause ("is projected 650", "650 if
                 # approved", "650 in this example").
                 "projected", "projection", "forecast",
                 "forecasted", "estimated", "estimate",
                 "reportedly", "anticipated", "planned", "pending",
                 "unless", "provided", "subject to", "could",
                 "might", "may", "will", "shall", "going to",
                 "in this example", "for example", "e.g",
                 "jika", "apabila", "akan", "mungkin",
                 "diproyeksikan", "proyeksi", "perkiraan",
                 "estimasi", "dilaporkan", "rencana")
# C-01: explicitly historical markers assert a past value, not
# the fact being proven. Bare past tense (was/were) is NOT a
# marker: facts about a past decision are naturally past-tense
# and bi-temporal valid_from/learned_at governs their timing.
_HISTORICAL = ("previously", "formerly",
               "used to", "in the past", "last year", "last month",
               "dulu", "sebelumnya", "dahulu", "tahun lalu")
_PREDICATES = ("is", "are", "was", "were", "equals", "equal",
               "adalah", "sebesar", "=", ":")
# v0.7.1 lane C (P0-2): approximation and framing markers the
# binder missed -- "about/near/circa 100" bound as proven, and
# false/rumor/draft/starting/deprecated/testing framing in a
# comma-separated neighbour clause asserted nothing yet bound.
_APPROXIMATION = ("about", "around", "roughly", "near", "nearly",
                  "circa", "close", "almost", "approximately",
                  "approx", "sekitar", "kira-kira")
_FRAMING = ("false", "rumor", "rumour", "draft", "proposal",
            "proposed", "allegedly", "supposedly", "deprecated",
            "starting", "effective", "testing", "stood")
# Closed qualifier allowlist between predicate and value: a
# free word there ("is about 100") laundered approximations.
_QUALIFIER = (r"(?:currently|exactly|precisely|now|actually|set\s+to|"
              r"recorded\s+as|equal\s+to)")
_PREDICATE_RE = (r"(?:recorded\s+as|set\s+to|equal\s+to|is|are|"
                 r"was|were|equals|adalah|sebesar|=|:)")
# Generic subject nouns that may precede the key subject without
# naming a different entity ("applicant region is jakarta").
_GENERIC_SUBJECTS = {"the", "a", "an", "this", "that", "current",
                     "applicant", "customer", "client", "user",
                     "account", "record", "file", "case", "total",
                     "overall", "reported", "decision",
                     "constraint", "note"}
_GENERIC_KEY_TOKENS = {"value", "state", "status", "flag", "is",
                       "the", "of", "a", "an"}


def _key_tokens(key):
    tokens = [t for t in re.split(r"[^a-z0-9]+", key.lower()) if t]
    distinctive = [t for t in tokens
                   if t not in _GENERIC_KEY_TOKENS and len(t) >= 2]
    return distinctive or tokens


def _value_occurrences(value, clause):
    """(start, end) spans where ``value`` occurs as a whole token."""
    spans = []
    if isinstance(value, bool):
        pattern = r"\b" + ("true" if value else "false") + r"\b"
        spans = [(m.start(), m.end())
                 for m in re.finditer(pattern, clause)]
    elif isinstance(value, (int, float)):
        for m in re.finditer(
                r"(?<![0-9.,])-?\d[\d,]*(?:\.\d+)?(?![0-9.])",
                clause):
            try:
                found = float(m.group(0).replace(",", ""))
            except ValueError:
                continue
            if found == float(value):
                spans.append((m.start(), m.end()))
    else:
        pattern = r"(?<![a-z0-9_])" + re.escape(str(value).lower()) \
            + r"(?![a-z0-9_])"
        spans = [(m.start(), m.end())
                 for m in re.finditer(pattern, clause)]
    return spans


def _marker_before(clause, start, markers, window=64):
    head = clause[max(0, start - window):start]
    return any(re.search(r"(?<![a-z])" + re.escape(marker)
                         + r"(?![a-z])", head)
               for marker in markers)


def _marker_anywhere(clause, markers, exempt=()):
    """C-01: threshold/conditional/hypothetical/historical
    markers govern the value wherever they sit in the clause --
    "650 minimum required" and "650 if approved" laundered past
    the old before-the-value-only check. A marker word that is
    itself part of the key subject ("budget ceiling is 100" for
    key budget_ceiling) names the subject, not a threshold, and
    is exempt (v0.6.8 lane D)."""
    exempt = set(exempt)
    return any(re.search(r"(?<![a-z])" + re.escape(marker)
                         + r"(?![a-z])", clause)
               for marker in markers if marker not in exempt)


def _named_entity_before_subject(raw_clause, subjects, value):
    """C-01 entity binding: "Alice credit score is 650" does not
    prove an unqualified ``credit_score`` fact -- a capitalised
    name directly before the subject names a different entity
    than the key does. Generic subject nouns ("applicant region
    is jakarta") and key/value tokens are allowed."""
    words = re.findall(r"[A-Za-z][A-Za-z'-]*", raw_clause)
    lowered = [w.lower() for w in words]
    value_tokens = set(re.split(r"[^a-z0-9]+",
                                 str(value).lower()))
    for i, word in enumerate(lowered):
        if word in subjects:
            if i == 0:
                return None
            prev_raw, prev = words[i - 1], lowered[i - 1]
            if prev in _GENERIC_SUBJECTS or prev in subjects \
                    or prev in value_tokens:
                return None
            # the auditor v0.6.0 P2: a lowercase qualifier names a
            # different entity too ("beta quota", "alice credit
            # score"); capitalisation is not the boundary.
            return prev_raw
    return None


def _predication_ok(clause, subjects, start):
    """Key phrase -> predicate -> value, in that order, adjacent.

    v0.7.1 lane C (P0-2): token presence in a clause bound a
    value predicated of a different subject ("auth ttl is 60,
    budget is 100" proved auth.ttl=100). The value occurrence
    must be immediately preceded by a predicate (plus a closed
    qualifier allowlist), immediately preceded by the full key
    phrase in order, with no naming entity before the phrase.
    """
    head = clause[:start].rstrip()
    key_re = r"[\s_.\-]+".join(map(re.escape, subjects))
    match = re.search(
        r"(?<![a-z0-9])" + key_re
        + r"(?:\s+(?:value|setting|currently|now|entity|flag|"
        r"status|state)){0,3}\s*"
        + _PREDICATE_RE
        + r"(?:\s+" + _QUALIFIER + r")?\s*[\"'(\[]?\s*$", head)
    if not match:
        return False
    prev = re.findall(r"[a-z][a-z'-]*", head[:match.start()])
    if prev and prev[-1] not in _GENERIC_SUBJECTS \
            and prev[-1] not in subjects \
            and prev[-1] not in ("is", "are", "was", "were",
                                 "and", "or", "but", "dan"):
        return False
    return True


_UNIT_SUFFIX_SUBJECTS = {
    "s": {"second", "seconds", "sec", "ttl", "timeout",
          "duration"},
    "sec": {"second", "seconds", "sec", "ttl", "timeout",
            "duration"},
    "secs": {"second", "seconds", "sec", "ttl", "timeout",
             "duration"},
    "second": {"second", "seconds", "sec"},
    "seconds": {"second", "seconds", "sec"},
    "ms": {"millisecond", "milliseconds", "ms"},
    "millisecond": {"millisecond", "milliseconds", "ms"},
    "milliseconds": {"millisecond", "milliseconds", "ms"},
    "min": {"minute", "minutes", "min"},
    "mins": {"minute", "minutes", "min"},
    "minute": {"minute", "minutes", "min"},
    "minutes": {"minute", "minutes", "min"},
    "hr": {"hour", "hours", "hr"},
    "hrs": {"hour", "hours", "hr"},
    "hour": {"hour", "hours", "hr"},
    "hours": {"hour", "hours", "hr"},
    "kg": {"kg", "kilogram", "kilograms", "weight"},
    "mb": {"mb", "megabyte", "megabytes", "size"},
    "gb": {"gb", "gigabyte", "gigabytes", "size"},
    "kb": {"kb", "kilobyte", "kilobytes", "size"},
    "tb": {"tb", "terabyte", "terabytes", "size"},
    "percent": {"percent", "pct"},
    "pct": {"percent", "pct"},
    "usd": {"usd", "dollar", "dollars"},
    "dollar": {"usd", "dollar", "dollars"},
    "dollars": {"usd", "dollar", "dollars"},
}


def _suffix_ok(subjects, value, clause, end):
    """Reject value suffixes that change the assertion.

    "100ish"/"100th"/"100%"/"100+"/"100-plus"/"100 percent"
    (for a non-percent key) mention an approximation, ordinal,
    percentage or lower bound, not the value 100 (P0-2). An
    attached unit that matches the key ("900s" for a ttl) is
    the one allowed letter suffix.
    """
    numeric = isinstance(value, (int, float)) \
        and not isinstance(value, bool) or (
            isinstance(value, str)
            and re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()))
    if not numeric:
        return True
    after = clause[end:]
    attached = re.match(r"([A-Za-z%+]+)", after)
    if attached:
        suffix = attached.group(1).lower()
        if suffix == "%":
            return bool({"percent", "pct", "ratio", "rate"}
                        & set(subjects))
        if suffix == "+":
            return False
        allowed = _UNIT_SUFFIX_SUBJECTS.get(suffix)
        return bool(allowed and allowed & set(subjects))
    if re.match(r"\s*(?:%|percent\b|pct\b)", after):
        return bool({"percent", "pct", "ratio", "rate"}
                    & set(subjects))
    if re.match(r"\s*-\s*plus\b|\s+\+|\s+plus\b", after):
        return False
    return True


def value_binding_status(key, value, quote):
    """(ok, detail): does ``quote`` assert ``key`` = ``value``?

    Fail-closed semantic check, per clause of the quote:
    the clause must name the fact's subject (a distinctive key
    token), predicate the value (``is``/``=``/``:``/... immediately
    before it, allowing a short qualifier), and carry no negation,
    threshold/limit/comparator or hypothetical marker governing
    that occurrence. One clean asserting clause suffices; a quote
    whose only mentions are thresholds/negations does not bind.
    This is deliberately conservative: unusual phrasings that a
    human would accept fail closed to escalate, never to allow.
    """
    if not isinstance(quote, str) or not quote.strip():
        return False, "certified quote is empty"
    if "?" in quote:
        return False, "certified quote is a question, not an assertion"
    subjects = _key_tokens(key)
    saw_value = False
    reasons = []
    # C-01: never split a decimal point -- "credit score is
    # 650.5" must not truncate into a clause asserting 650.
    # A dot inside a dotted key (deploy.day) is not a sentence
    # boundary; only a dot ending a sentence splits (lane D).
    # v0.7.1 lane C (P0-2): commas (not between digits) and
    # subordinate conjunctions split clauses too -- "auth ttl
    # is 60, budget is 100" pooled both subjects into one
    # clause and bound the wrong value. Framing/negation
    # markers govern the whole sentence (a comma-separated
    # "suppose," / "isn't it" asserts nothing); threshold and
    # historical markers govern the value clause plus any
    # neighbouring clause carrying no predication of its own
    # ("auth ttl is 100, minimum required").
    clause_rows = []
    for sentence in re.split(
            r"(?<!\d)\.(?!\d)(?=\s|$)|[;\n]", quote):
        clauses = []
        for raw_clause in re.split(
                r"(?<!\d),|,(?!\d)|\b(?:because|since|when|"
                r"until|unless|although|though|while|whereas|"
                r"but|however|sedangkan|tetapi|namun)\b",
                sentence, flags=re.I):
            # A leading DECISION/CONSTRAINT marker is record
            # syntax, not a named entity before the subject
            # (v0.6.8 lane D: temporal/consensus quotes are
            # DECISION lines).
            raw_clause = re.sub(
                r"^\s*(?:[-*]\s*)?(?:decision|constraint)"
                r"\b[:\s]*", "", raw_clause.strip(), flags=re.I)
            clauses.append(raw_clause.strip().lower())
        for index, clause in enumerate(clauses):
            governing = [clause]
            for neighbour in (index - 1, index + 1):
                if 0 <= neighbour < len(clauses) and not re.search(
                        r"\b(?:is|are|was|were|equals|adalah|"
                        r"sebesar)\b|[=:]", clauses[neighbour]):
                    governing.append(clauses[neighbour])
            list_next = index + 1 < len(clauses) and bool(
                re.match(r"-?\d", clauses[index + 1]))
            clause_rows.append((clause, sentence.lower(),
                                " ".join(governing), list_next))
    for clause, sentence, governing, list_next in clause_rows:
        if not clause:
            continue
        for start, end in _value_occurrences(value, clause):
            saw_value = True
            # the auditor v0.6.0 P2: every distinctive key token must
            # be named -- any-token matching let key "alpha
            # quota" bind a quote about "beta quota" via the
            # shared generic token.
            if not all(re.search(r"(?<![a-z0-9])" + re.escape(tok)
                                 + r"(?![a-z0-9])", clause[:start])
                       for tok in subjects):
                reasons.append(
                    "quote does not name the fact subject "
                    f"({'/'.join(subjects)}) before the value")
                continue
            entity = _named_entity_before_subject(
                clause, subjects, value)
            if entity is not None:
                reasons.append(
                    f"quote names entity {entity!r} before the "
                    "subject; it does not assert this unqualified "
                    "key")
                continue
            if _marker_anywhere(sentence, _NEGATION):
                reasons.append("value mention is negated")
                continue
            if clause[:start].rstrip().endswith(
                    (">", "<", ">=", "<=", "≠", "≥", "≤")) \
                    or re.search(r"[<>≥≤≠]", clause) \
                    or _marker_anywhere(
                        governing, _THRESHOLD + _APPROXIMATION,
                        exempt=subjects):
                reasons.append(
                    "value mention is a threshold/limit/"
                    "comparator, not an asserted value")
                continue
            if _marker_anywhere(
                    sentence,
                    tuple(m for m in _HYPOTHETICAL + _FRAMING
                          if m != str(value).lower())):
                reasons.append(
                    "value mention is conditional/hypothetical/"
                    "projected")
                continue
            if _marker_anywhere(governing, _HISTORICAL):
                reasons.append(
                    "value mention is historical (past tense), "
                    "not a current assertion")
                continue
            # D-14 (v0.6.8): arithmetic expressions, disjunctions
            # and dated mentions mention a value without asserting
            # it as the current key value ("600+50", "650 or 700",
            # "650 in the year 2020").
            before = clause[:start].rstrip()
            after = clause[end:]
            if before.endswith(("+", "-", "*", "/", "\u00d7")) \
                    or re.match(r"\s*[+*/\u00d7]\s*\d", after) \
                    or re.match(r"\s*-\s*\d", after) \
                    or not _suffix_ok(subjects, value, clause,
                                      end) \
                    or (list_next and not after.strip()):
                reasons.append(
                    "value is part of an arithmetic expression, "
                    "not an asserted value")
                continue
            if re.search(r"(?<![a-z])or\s+-?\d", clause) \
                    or re.match(r"\s+or\s+\S", after):
                reasons.append(
                    "value is one side of a disjunction, not an "
                    "asserted value")
                continue
            years = re.findall(
                r"(?<![0-9])(?:19|20)\d{2}(?![0-9])", clause)
            if re.search(r"\bin\s+(?:the\s+year\s+)?"
                         r"(?:19|20)\d{2}\b", sentence) \
                    and str(value) not in sentence:
                years = years or ["dated"]
            if years and not (len(years) == 1
                              and str(value) == years[0]
                              and clause[start:end] == years[0]):
                reasons.append(
                    "value mention is dated (explicit year), not "
                    "a current assertion")
                continue
            tail = clause[end:end + 24]
            if re.match(r"\s+(is|are|was|were)\s+(not|n't|no)\b",
                        tail):
                reasons.append("value mention is negated")
                continue
            if not _predication_ok(clause, subjects, start):
                reasons.append(
                    "value is mentioned but not predicated "
                    "(no is/=/: assertion)")
                continue
            return True, None
    if not saw_value:
        return False, ("fact value does not appear as a whole "
                       "token in its certified quote "
                       "(laundering refused)")
    return False, ("certified quote does not assert this "
                   "key=value: " + "; ".join(sorted(set(reasons)))
                   + " (laundering refused)")


def _value_in_quote(value, quote, key=""):
    return value_binding_status(key, value, quote)[0]


def _proof_status(fact, pinned, pin_verified=None):
    """('proven'|'unproven'|'rejected', detail). A fact with a cert
    that fails verification, or whose quote does not semantically
    assert its key=value, is rejected -- never downgraded to
    unproven, because presenting bad proof is worse than none.
    Without a verified human-stamped pin nothing is proven: the
    pin is the trust act, and a provenance string is not it."""
    if fact["hypothetical"]:
        return "unproven", "hypothetical fact (no proof inherited)"
    cert = fact["cert"]
    if pinned is None:
        return "unproven", "no pinned root supplied"
    if pin_verified is None:
        pin_verified = verify_pin_stamp(pinned)
    if not pin_verified:
        return "unproven", ("pin carries no verified human HMAC "
                            "stamp bound to its root; a provenance "
                            "string cannot pin a corpus")
    if cert is None:
        return "unproven", "fact carries no proof certificate"
    try:
        verify_certificate(cert, pinned)
    except ProofError as exc:
        return "rejected", f"certificate failed: {exc}"
    ok, detail = value_binding_status(
        fact["key"], fact["value"], cert.get("quote") or "")
    if not ok:
        return "rejected", detail
    return "proven", None


def _evidence(fact):
    cert = fact["cert"] or {}
    quote = cert.get("quote")
    shown = redact(quote) if isinstance(quote, str) else quote
    return {
        "fact_id": fact["id"], "key": fact["key"],
        "value": redact(fact["value"]) if isinstance(
            fact["value"], str) else fact["value"],
        "quote": shown,
        "quote_redacted": shown != quote,
        "source_ref": cert.get("source_ref"),
        "line_no": cert.get("line_no"),
        "hypothetical": fact["hypothetical"],
    }


# -- replay core --------------------------------------------------------

def _compare(op, value, expected):
    """True/False, or None for a type mismatch (never coerced:
    '20' is not 20, True is not 1 -- a mismatch escalates)."""
    if op in ("exists", "absent"):
        return True
    def kind(v):
        if isinstance(v, bool):
            return "bool"
        if isinstance(v, (int, float)):
            return "number"
        return "str"
    if op == "in":
        return any(kind(value) == kind(e) and value == e
                   for e in expected)
    if kind(value) != kind(expected):
        return None
    if op == "eq":
        return value == expected
    if op == "ne":
        return value != expected
    if kind(value) == "bool":
        return None  # ordering booleans is meaningless
    return {"gt": value > expected, "gte": value >= expected,
            "lt": value < expected, "lte": value <= expected}[op]


def _canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, default=str).encode("utf-8")


def _hash(obj):
    return hashlib.sha256(_canonical(obj)).hexdigest()


def _check_assurance(assurance, capsule_id, capsule_hash):
    if assurance not in ASSURANCES:
        raise ReplayError(
            f"assurance must be one of {ASSURANCES}")
    if assurance == ASSURANCE_CAPSULE and not (
            isinstance(capsule_id, str) and capsule_id
            and isinstance(capsule_hash, str)
            and re.fullmatch(r"[0-9a-f]{64}", capsule_hash)):
        raise ReplayError(
            "capsule-anchored assurance requires the verified "
            "capsule id + commitment hash (harness-internal: "
            "never taken from audit input data)")


def replay(facts, policy, decision_at, pinned=None,
           learned_by=None, assurance=ASSURANCE_SELF_CONSISTENT,
           capsule_id=None, capsule_hash=None, pin_at_time=None):
    """Replay one decision ex-ante.

    Eligible facts: valid at ``decision_at`` and learned by
    ``learned_by`` (default: ``decision_at`` itself -- the ex-ante
    cutoff; the hindsight audit passes a later ``learned_by``).
    Returns verdict, per-rule trace with verbatim evidence, every
    excluded fact with its reason, and a snapshot hash binding
    policy + cutoff + eligible proven facts.
    """
    _check_assurance(assurance, capsule_id, capsule_hash)
    facts = _validate_facts(copy.deepcopy(facts))
    policy = _validate_policy(copy.deepcopy(policy))
    decision_at = _finite("decision_at", decision_at)
    cutoff = decision_at if learned_by is None else _finite(
        "learned_by", learned_by)
    if cutoff < decision_at:
        raise ReplayError("learned_by precedes decision_at")
    # pin_at_time judges the stamp historically (capsule sealing
    # moment); a stamp that expired after sealing does not
    # retroactively unprove a capsule anchored while it was live.
    pin_verified = verify_pin_stamp(pinned, at_time=pin_at_time) \
        if pinned is not None else False

    eligible, excluded = [], []
    for fact in facts:
        if fact["learned_at"] > cutoff:
            excluded.append({"fact_id": fact["id"],
                             "reason": "learned_after_cutoff"})
            continue
        if fact["valid_from"] > decision_at:
            excluded.append({"fact_id": fact["id"],
                             "reason": "not_yet_valid"})
            continue
        if fact["valid_to"] is not None \
                and fact["valid_to"] <= decision_at:
            excluded.append({"fact_id": fact["id"],
                             "reason": "expired_before_decision"})
            continue
        status, detail = _proof_status(
            fact, pinned, pin_verified=pin_verified)
        fact["_proof"] = status
        if status == "rejected":
            excluded.append({"fact_id": fact["id"],
                             "reason": "proof_rejected",
                             "detail": detail})
            # Kept aside: a rule needing this key must escalate,
            # not fall through to its on_miss verdict.
            fact["_rejected"] = True
            eligible.append(fact)
            continue
        eligible.append(fact)

    by_key = {}
    for fact in eligible:
        by_key.setdefault(fact["key"], []).append(fact)

    trace, used = [], []
    for rule in policy["rules"]:
        candidates = by_key.get(rule["key"], [])
        rejected = [f for f in candidates if f.get("_rejected")]
        live = [f for f in candidates if not f.get("_rejected")]
        entry = {"rule_id": rule["id"], "key": rule["key"],
                 "op": rule["op"], "expected": rule["expected"]}
        if rejected:
            # Rejected proof is never suppressed by a clean fact
            # for the same key: presenting bad proof for a key the
            # decision rests on escalates, full stop.
            entry.update(outcome="escalate", status="proof_rejected",
                         evidence=[_evidence(f)
                                   for f in rejected + live])
            used.extend(live)
        elif not live:
            if rule["op"] == "absent":
                entry.update(outcome=rule["on_match"],
                             status="absent_as_required",
                             evidence=[])
            elif rule["op"] == "exists":
                entry.update(outcome=rule["on_miss"],
                             status="missing", evidence=[])
            else:
                entry.update(outcome=rule["on_miss"],
                             status="missing", evidence=[])
        else:
            values = {json.dumps(f["value"], sort_keys=True)
                      for f in live}
            if len(values) > 1:
                entry.update(outcome="escalate", status="contested",
                             evidence=[_evidence(f) for f in live])
                used.extend(live)
            elif rule["op"] == "absent":
                entry.update(outcome=rule["on_miss"],
                             status="present_but_forbidden",
                             evidence=[_evidence(f) for f in live])
                used.extend(live)
            elif rule["op"] == "exists":
                entry.update(outcome=rule["on_match"],
                             status="present",
                             evidence=[_evidence(f) for f in live])
                used.extend(live)
            else:
                matched = _compare(rule["op"], live[0]["value"],
                                   rule["expected"])
                if matched is None:
                    entry.update(outcome="escalate",
                                 status="type_mismatch",
                                 evidence=[_evidence(f)
                                           for f in live])
                else:
                    entry.update(
                        outcome=rule["on_match"] if matched
                        else rule["on_miss"],
                        status="matched" if matched else "not_matched",
                        evidence=[_evidence(f) for f in live])
                used.extend(live)
        trace.append(entry)

    outcomes = [t["outcome"] for t in trace]
    if "deny" in outcomes:
        verdict = "deny"
    elif "escalate" in outcomes:
        verdict = "escalate"
    else:
        verdict = "allow"

    used_ids = sorted({f["id"] for f in used})
    rejected_ids = sorted(f["id"] for f in eligible
                          if f.get("_rejected"))
    evidence_proven = pin_verified and all(
        f["_proof"] == "proven" for f in used) and bool(used) \
        and not rejected_ids \
        and not any(t["status"] in ("proof_rejected", "contested",
                                    "type_mismatch", "missing",
                                    # D-14: absence from the supplied
                                    # input is not proven absence
                                    # without a completeness
                                    # attestation.
                                    "absent_as_required")
                    for t in trace)
    # Decision-level proof additionally requires the capsule:
    # without it the inputs themselves are unauthenticated, so the
    # report is self-consistent only however good the quotes are.
    proven = evidence_proven and assurance == ASSURANCE_CAPSULE
    snapshot = {
        "policy": policy, "decision_at": decision_at,
        "learned_by": cutoff,
        "eligible": sorted(
            ({"id": f["id"], "key": f["key"], "value": f["value"],
              "valid_from": f["valid_from"],
              "valid_to": f["valid_to"],
              "learned_at": f["learned_at"], "proof": f["_proof"],
              "quote_sha256": hashlib.sha256(
                  ((f["cert"] or {}).get("quote") or "")
                  .encode()).hexdigest()
              if f["cert"] else None}
             for f in eligible),
            key=lambda d: d["id"]),
        "pinned_root": (pinned or {}).get("root"),
        "pinned_leaf_count": (pinned or {}).get("leaf_count"),
        "pinned_by": (pinned or {}).get("pinned_by"),
        "pin_stamp_nonce": ((pinned or {}).get("stamp") or {}).get(
            "nonce") if pin_verified else None,
        "pin_verified": pin_verified,
    }
    return {
        "version": AUDIT_VERSION,
        "verdict": verdict,
        "proven": proven,
        "evidence_proven": evidence_proven,
        "assurance": assurance,
        "capsule_id": capsule_id if assurance == ASSURANCE_CAPSULE
        else None,
        "capsule_hash": capsule_hash
        if assurance == ASSURANCE_CAPSULE else None,
        "pin_verified": pin_verified,
        "rejected_fact_ids": rejected_ids,
        "decision_at": decision_at,
        "learned_by": cutoff,
        "policy_version": policy["version"],
        "trace": trace,
        "used_fact_ids": used_ids,
        "eligible_fact_ids": sorted(
            f["id"] for f in eligible if not f.get("_rejected")),
        "excluded": sorted(excluded, key=lambda d: d["fact_id"]),
        "contested_keys": sorted(
            t["key"] for t in trace if t["status"] == "contested"),
        "snapshot_hash": _hash(snapshot),
    }


# -- pivotal facts (leave-one-out ablation) ----------------------------

MAX_ABLATIONS = 1_000


def pivotal_facts(facts, policy, decision_at, pinned=None,
                  learned_by=None, max_ablations=MAX_ABLATIONS,
                  assurance=ASSURANCE_SELF_CONSISTENT,
                  capsule_id=None, capsule_hash=None):
    """Facts whose removal alone flips the verdict, with evidence.

    Only eligible facts are ablated; each ablation is a full replay,
    so pivotality is measured, not asserted. Cost is O(F) replays,
    so eligible sets above ``max_ablations`` fail closed with a
    named reason instead of silently sampling -- an auditor must
    narrow the fact set explicitly, never get a partial pivotal
    list dressed as complete.
    """
    if isinstance(max_ablations, bool) or not isinstance(
            max_ablations, int) or max_ablations < 0:
        raise ReplayError("max_ablations must be an int >= 0")
    baseline = replay(facts, policy, decision_at, pinned=pinned,
                      learned_by=learned_by, assurance=assurance,
                      capsule_id=capsule_id,
                      capsule_hash=capsule_hash)
    # v0.6.3 P1: rejected-proof facts drive the escalate verdict
    # but were never ablated, so the fact whose removal flips
    # escalate->allow was missing from the pivotal list.
    ablate_ids = sorted(set(baseline["eligible_fact_ids"])
                        | set(baseline["rejected_fact_ids"]))
    if len(ablate_ids) > max_ablations:
        raise ReplayError(
            f"pivotal ablation over "
            f"{len(ablate_ids)} eligible facts "
            f"exceeds max_ablations={max_ablations}; narrow the "
            "fact set or raise the cap explicitly")
    by_id = {f["id"]: f for f in _validate_facts(
        copy.deepcopy(facts))}
    pivotal = []
    for fid in ablate_ids:
        reduced = [f for f in facts if f.get("id") != fid]
        outcome = replay(reduced, policy, decision_at, pinned=pinned,
                         learned_by=learned_by)
        if outcome["verdict"] != baseline["verdict"]:
            fact = by_id[fid]
            pivotal.append({
                **_evidence(fact),
                "verdict_without": outcome["verdict"],
                "proof": _proof_status(
                    fact, pinned,
                    pin_verified=verify_pin_stamp(pinned)
                    if pinned is not None else False)[0],
            })
    return {"baseline_verdict": baseline["verdict"],
            "assurance": assurance,
            "proven": baseline["proven"],
            "capsule_id": baseline["capsule_id"],
            "capsule_hash": baseline["capsule_hash"],
            "evidence_proven": baseline["evidence_proven"],
            "rejected_fact_ids": baseline["rejected_fact_ids"],
            "pivotal": pivotal,
            "ablated": len(ablate_ids)}


# -- counterfactual interventions ---------------------------------------

def _apply_interventions(facts, policy, decision_at, interventions):
    if not isinstance(interventions, list) or not interventions:
        raise ReplayError("at least one intervention is required")
    if len(interventions) > MAX_INTERVENTIONS:
        raise ReplayError(
            f"too many interventions (>{MAX_INTERVENTIONS})")
    facts = _validate_facts(copy.deepcopy(facts))
    policy = _validate_policy(copy.deepcopy(policy))
    decision_at = _finite("decision_at", decision_at)
    applied = []
    for step in interventions:
        if not isinstance(step, dict):
            raise ReplayError("intervention must be an object")
        kind = step.get("type")
        if kind == "remove_fact":
            fid = step.get("fact_id")
            if fid not in {f["id"] for f in facts}:
                raise ReplayError(
                    f"remove_fact: unknown fact {fid!r}")
            facts = [f for f in facts if f["id"] != fid]
            applied.append({"type": kind, "fact_id": fid})
        elif kind == "replace_value":
            fid = step.get("fact_id")
            target = next((f for f in facts if f["id"] == fid), None)
            if target is None:
                raise ReplayError(
                    f"replace_value: unknown fact {fid!r}")
            _scalar("replace_value value", step.get("value"))
            # A hypothetical value cannot inherit proof: the
            # certificate attests the original quote, not this one.
            target["value"] = step["value"]
            target["cert"] = None
            target["hypothetical"] = True
            applied.append({"type": kind, "fact_id": fid,
                            "value": step["value"],
                            "hypothetical": True})
        elif kind == "add_fact":
            new = _validate_fact(copy.deepcopy(step.get("fact") or {}),
                                 {f["id"] for f in facts})
            # Added facts are always hypothetical, even with a
            # certificate that verifies: the intervention was not
            # in the ex-ante snapshot, so it cannot carry proof
            # for the counterfactual verdict (audit P1).
            new["hypothetical"] = True
            facts.append(new)
            applied.append({"type": kind, "fact_id": new["id"],
                            "hypothetical": new["hypothetical"]})
        elif kind == "set_expected":
            rid = step.get("rule_id")
            target = next((r for r in policy["rules"]
                           if r["id"] == rid), None)
            if target is None:
                raise ReplayError(
                    f"set_expected: unknown rule {rid!r}")
            if target["op"] in ("exists", "absent"):
                raise ReplayError(
                    f"set_expected: rule {rid} has no expected value")
            if target["op"] == "in":
                if not isinstance(step.get("expected"), list) \
                        or not step["expected"]:
                    raise ReplayError(
                        "set_expected: 'in' needs a non-empty list")
                for item in step["expected"]:
                    _scalar("set_expected item", item)
            else:
                _scalar("set_expected expected", step.get("expected"))
            target["expected"] = copy.deepcopy(step["expected"])
            policy["version"] += "+counterfactual"
            applied.append({"type": kind, "rule_id": rid,
                            "expected": step["expected"]})
        elif kind == "shift_time":
            decision_at = _finite("shift_time decision_at",
                                  step.get("decision_at"))
            applied.append({"type": kind,
                            "decision_at": decision_at})
        else:
            raise ReplayError(f"unknown intervention type {kind!r}")
    return facts, policy, decision_at, applied


def _report_seal(report, seal_key):
    if not isinstance(seal_key, (bytes, bytearray)) \
            or len(seal_key) < 16:
        raise ReplayError("report seal key must be >=16 bytes")
    body = {k: v for k, v in report.items()
            if k not in ("report_hash", "report_seal")}
    blob = json.dumps({"domain": "decision-audit-report",
                       "body": body}, sort_keys=True,
                      ensure_ascii=False,
                      separators=(",", ":")).encode()
    return hmac.new(bytes(seal_key), blob,
                    hashlib.sha256).hexdigest()


def _finalise_report(report, seal_key=None):
    report["report_hash"] = _hash(
        {k: v for k, v in report.items()
         if k not in ("report_hash", "report_seal")})
    if seal_key is not None:
        report["report_seal"] = _report_seal(report, seal_key)
    return report


def counterfactual(facts, policy, decision_at, interventions,
                   pinned=None,
                   assurance=ASSURANCE_SELF_CONSISTENT,
                   capsule_id=None, capsule_hash=None,
                   seal_key=None):
    """Baseline vs intervened replay, with a rule-level diff."""
    baseline = replay(facts, policy, decision_at, pinned=pinned,
                      assurance=assurance, capsule_id=capsule_id,
                      capsule_hash=capsule_hash)
    cf_facts, cf_policy, cf_at, applied = _apply_interventions(
        facts, policy, decision_at, interventions)
    cf = replay(cf_facts, cf_policy, cf_at, pinned=pinned)
    base_trace = {t["rule_id"]: t for t in baseline["trace"]}
    rule_diffs = []
    for entry in cf["trace"]:
        before = base_trace.get(entry["rule_id"])
        if before is None or before["outcome"] != entry["outcome"] \
                or before["status"] != entry["status"]:
            rule_diffs.append({
                "rule_id": entry["rule_id"],
                "before": None if before is None else {
                    "outcome": before["outcome"],
                    "status": before["status"]},
                "after": {"outcome": entry["outcome"],
                          "status": entry["status"]},
            })
    report = {
        "version": AUDIT_VERSION,
        "kind": "counterfactual",
        "assurance": assurance,
        "proven": False,  # a counterfactual verdict is never proven
        "capsule_id": capsule_id
        if assurance == ASSURANCE_CAPSULE else None,
        "capsule_hash": capsule_hash
        if assurance == ASSURANCE_CAPSULE else None,
        "interventions": applied,
        "baseline": baseline,
        "counterfactual": cf,
        "diff": {
            "verdict_before": baseline["verdict"],
            "verdict_after": cf["verdict"],
            "verdict_flipped": baseline["verdict"] != cf["verdict"],
            "rule_diffs": rule_diffs,
            "facts_gained": sorted(set(cf["eligible_fact_ids"])
                                   - set(baseline[
                                       "eligible_fact_ids"])),
            "facts_lost": sorted(set(baseline["eligible_fact_ids"])
                                 - set(cf["eligible_fact_ids"])),
        },
        "pivotal_baseline": pivotal_facts(
            facts, policy, decision_at, pinned=pinned)["pivotal"],
    }
    return _finalise_report(report, seal_key=seal_key)


# -- ledger binding -------------------------------------------------------

def verify_ledger_entries(entries):
    """Recompute a HashChainLog chain; fail closed on any break.

    Returns {count, head}. The audit binds to this head so the
    decision record it judged cannot be swapped afterwards.
    """
    if not isinstance(entries, list):
        raise ReplayError("ledger entries must be a list")
    if not entries:
        raise ReplayError(
            "empty ledger binds nothing; omit ledger_entries "
            "for no binding instead of binding to an empty chain")
    prev = "0" * 64
    for i, record in enumerate(entries):
        if not isinstance(record, dict) \
                or record.get("prev") != prev \
                or not isinstance(record.get("hash"), str):
            raise ReplayError(f"ledger chain broken at entry {i}")
        digest = hashlib.sha256(json.dumps(
            {k: v for k, v in record.items() if k != "hash"},
            sort_keys=True).encode()).hexdigest()
        if digest != record["hash"]:
            raise ReplayError(
                f"ledger entry {i} hash mismatch (tampered)")
        prev = record["hash"]
    return {"count": len(entries), "head": prev}


def ledger_binding(entries, snapshot_hash=None, capsule_hash=None):
    """Verify the chain AND that an entry binds this decision.

    A chain that merely verifies binds nothing (audit P1: ledger
    empty binding). At least one entry's detail must carry this
    decision's ``snapshot_hash`` or capsule ``commitment`` /
    ``capsule_hash``. Returns count/head plus the binding entry
    index+hash so truncation past it is visible."""
    bound = verify_ledger_entries(entries)
    wanted = {v for v in (snapshot_hash, capsule_hash) if v}
    if not wanted:
        raise ReplayError(
            "ledger binding needs a snapshot or capsule hash "
            "to bind to")
    for i, record in enumerate(entries):
        detail = record.get("detail")
        if not isinstance(detail, dict):
            continue
        carried = {detail.get("snapshot_hash"),
                   detail.get("decision_snapshot_hash"),
                   detail.get("capsule_hash"),
                   detail.get("commitment"),
                   detail.get("capsule_commitment")}
        if carried & wanted:
            # D-14: an unkeyed SHA-256 chain proves only
            # self-consistency; anyone can fabricate one. Label
            # it as such (authenticity needs the ledger anchor /
            # HMAC, e.g. OutcomeLedger.verify on the live store).
            return {**bound, "binding_index": i,
                    "binding_hash": record["hash"],
                    "bound_to": sorted(carried & wanted),
                    "assurance": ASSURANCE_SELF_CONSISTENT,
                    "proven": False}
    raise ReplayError(
        "ledger chain verifies but no entry binds this decision "
        "(no snapshot/capsule hash in any entry detail); "
        "an unrelated chain is not a binding")


# -- hindsight audit ------------------------------------------------------

def audit_decision(facts, policy, decision_at, audit_at,
                   recorded_verdict=None, pinned=None,
                   ledger_entries=None, generated_at=None,
                   assurance=ASSURANCE_SELF_CONSISTENT,
                   capsule_id=None, capsule_hash=None,
                   capsule=None, seal_key=None):
    """Ex-ante justification + hindsight-leakage audit of one decision.

    ``audit_at`` is when the audit happens; ex-post replay admits
    facts learned by then about what was valid at decision time.
    Leakage = ex-post verdict differs from ex-ante, with the
    late-learned pivotal facts named. ``justified_ex_ante`` compares
    the recorded verdict (if given) against ex-ante replay only --
    never against hindsight.
    """
    audit_at = _finite("audit_at", audit_at)
    decision_at = _finite("decision_at", decision_at)
    if audit_at < decision_at:
        raise ReplayError("audit_at precedes decision_at")
    if recorded_verdict is not None \
            and recorded_verdict not in VERDICTS:
        raise ReplayError(
            f"recorded_verdict must be one of {VERDICTS}")
    _check_assurance(assurance, capsule_id, capsule_hash)
    if assurance == ASSURANCE_CAPSULE and not isinstance(
            capsule, dict):
        raise ReplayError(
            "capsule-anchored audit must embed the verified "
            "capsule so the report carries its own provenance")
    ex_ante = replay(facts, policy, decision_at, pinned=pinned,
                     assurance=assurance, capsule_id=capsule_id,
                     capsule_hash=capsule_hash)
    ex_post = replay(facts, policy, decision_at, pinned=pinned,
                     learned_by=audit_at)
    late_ids = sorted(set(ex_post["eligible_fact_ids"])
                      - set(ex_ante["eligible_fact_ids"]))
    leakage_facts = []
    if ex_post["verdict"] != ex_ante["verdict"]:
        pivotal_post = pivotal_facts(
            facts, policy, decision_at, pinned=pinned,
            learned_by=audit_at)["pivotal"]
        leakage_facts = [p for p in pivotal_post
                         if p["fact_id"] in late_ids]
    ledger = None
    if ledger_entries is not None:
        ledger = ledger_binding(
            ledger_entries,
            snapshot_hash=ex_ante["snapshot_hash"],
            capsule_hash=capsule_hash)
    report = {
        "version": AUDIT_VERSION,
        "kind": "hindsight_audit",
        "assurance": assurance,
        "proven": ex_ante["proven"],
        "evidence_proven": ex_ante["evidence_proven"],
        "capsule_id": capsule_id
        if assurance == ASSURANCE_CAPSULE else None,
        "capsule_hash": capsule_hash
        if assurance == ASSURANCE_CAPSULE else None,
        "capsule": copy.deepcopy(capsule)
        if assurance == ASSURANCE_CAPSULE else None,
        "decision_at": decision_at,
        "audit_at": audit_at,
        "recorded_verdict": recorded_verdict,
        "ex_ante": ex_ante,
        "ex_post": ex_post,
        "justified_ex_ante": None if recorded_verdict is None
        else recorded_verdict == ex_ante["verdict"],
        "hindsight_leakage": ex_post["verdict"] != ex_ante["verdict"],
        "late_learned_fact_ids": late_ids,
        "leakage_facts": leakage_facts,
        "pivotal_ex_ante": pivotal_facts(
            facts, policy, decision_at, pinned=pinned)["pivotal"],
        "ledger": ledger,
        "generated_at": generated_at,
        "generated_at_authenticated":
            assurance == ASSURANCE_CAPSULE,
    }
    return _finalise_report(report, seal_key=seal_key)


def verify_report(report, seal_key=None):
    """Check a report's hash (and keyed seal / capsule if present).

    ``report_hash`` is unkeyed SHA-256: matching it proves only
    self-consistency -- anyone can forge a report and recompute
    the hash (audit P1). Returns a dict naming the assurance
    actually established: ``"self-consistent only"`` unless a
    keyed ``report_seal`` verifies under ``seal_key`` or an
    embedded capsule is present for the caller to verify with
    ``mothership_capsule.verify_capsule`` (this function does not
    upgrade assurance on an unverified capsule claim). Raises
    ReplayError on any mismatch."""
    if not isinstance(report, dict) \
            or report.get("version") != AUDIT_VERSION:
        raise ReplayError("unknown audit report version")
    claimed = report.get("report_hash")
    if not isinstance(claimed, str) or len(claimed) != 64:
        raise ReplayError("report_hash missing or malformed")
    body = {k: v for k, v in report.items()
            if k not in ("report_hash", "report_seal")}
    if _hash(body) != claimed:
        raise ReplayError("report_hash mismatch (tampered report)")
    seal = report.get("report_seal")
    if seal is not None and seal_key is not None:
        if not hmac.compare_digest(
                str(seal), _report_seal(report, seal_key)):
            raise ReplayError(
                "report_seal mismatch (forged report or wrong key)")
        return {"verified": True, "assurance": "keyed-seal",
                "report_hash": claimed}
    return {"verified": True,
            "assurance": ASSURANCE_SELF_CONSISTENT,
            "report_hash": claimed,
            "seal_present_unverified": seal is not None,
            "capsule_claim_unverified":
                report.get("assurance") == ASSURANCE_CAPSULE}


# -- adapters -------------------------------------------------------------

def facts_from_temporal(claims):
    """Adapt ClaimGraph rows (history/as_of output) to replay facts.

    Temporal citations carry no proof certificate, so adapted facts
    replay as unproven unless the caller attaches certs -- the
    adapter never upgrades proof it does not have.
    """
    facts = []
    for claim in claims or []:
        # v0.6.3 P2: a contested/blocked temporal claim adapted
        # into a plain replay fact erased the contest. Refuse;
        # the caller resolves or excludes it explicitly.
        if not isinstance(claim, dict) or claim.get("blocked") \
                or claim.get("status") in ("contested", "scheduled"):
            raise ReplayError(
                "contested/scheduled temporal claims cannot adapt "
                "into plain replay facts")
        facts.append({
            "id": claim["id"],
            "key": f"{claim['subject']}.{claim['predicate']}",
            "value": claim["value"],
            "valid_from": claim["valid_from"],
            "valid_to": claim.get("valid_to"),
            "learned_at": claim["learned_at"],
            "cert": claim.get("cert"),
        })
    return facts


def bench_replay(n_facts=2000, n_rules=50, repeats=3):
    """Measured replay cost at audit scale (synthetic, offline).

    Returns timings so docs quote measured numbers, not estimates.
    """
    facts = [{
        "id": f"f{i}", "key": f"key_{i % n_rules}", "value": i,
        "valid_from": 0.0, "valid_to": None, "learned_at": 0.0,
    } for i in range(n_facts)]
    # One fact per key keeps the verdict meaningful (no contests):
    facts = facts[:n_rules] + [
        {**f, "key": f"unused_{i}"}
        for i, f in enumerate(facts[n_rules:])]
    policy = {"version": "bench", "rules": [
        {"id": f"r{i}", "key": f"key_{i}", "op": "gte",
         "expected": 0, "on_match": "allow", "on_miss": "deny"}
        for i in range(n_rules)]}
    best = None
    verdict = None
    for _ in range(repeats):
        start = time.perf_counter()
        out = replay(facts, policy, decision_at=100.0)
        elapsed = time.perf_counter() - start
        best = elapsed if best is None else min(best, elapsed)
        verdict = out["verdict"]
    return {"facts": n_facts, "rules": n_rules, "repeats": repeats,
            "best_seconds": round(best, 6), "verdict": verdict}
