"""Anti-collapse consensus (v0.5.0 leap 3).

Multi-agent debate often collapses into sycophantic agreement: the
minority view disappears and consensus looks stronger than the
evidence warrants. This guard makes disagreement measurable and
impossible to erase:

- disagreement metrics per key and overall (dissent rate, unanimity
  rate, evidence diversity);
- every dissent carrying verified evidence is pinned as a minority
  report on the blackboard record — pinned entries are immutable in
  the returned structure and survive consensus;
- consensus for a key is allowed only when each dissent is either
  answered by verified counter-evidence (an adjudication record with
  a verbatim citation) or explicitly recorded as contested.
  Unanswered dissent blocks that key, fail-closed;
- unanimous agreement backed by a single identical citation from
  every role is flagged ``possible_collapse`` (agreement without
  independent evidence) and BLOCKS consensus for that key
  (v0.5.3): a flag nobody acts on is not a guard. Independent
  evidence (a second distinct verified citation) unblocks it.
"""
import hashlib
import json
import posixpath
import re

from ._patterns import PatternError, verify_citations
from .firewall import normalize_key


def _norm_key(key):
    return normalize_key(key) if isinstance(key, str) else key


def _source_alias(source_ref):
    """Normalised source identity: "./f.md", "a/../f.md" and
    "f.md" are one source, not independent evidence (v0.7.1
    lane C P1-5)."""
    ref = normalize_key(source_ref).replace("\\", "/")
    if not ref:
        return ref
    return posixpath.normpath(ref)


def _quote_overlap(a, b):
    """True when two normalised quotes cover the same text:
    one contains the other, or their token sets mostly agree.
    Overlapping quotes of one source are one piece of
    evidence, however the slice is trimmed."""
    if not a or not b:
        return a == b
    if a in b or b in a:
        return True
    tokens_a = set(re.findall(r"[a-z0-9]+", a))
    tokens_b = set(re.findall(r"[a-z0-9]+", b))
    if not tokens_a or not tokens_b:
        return False
    return len(tokens_a & tokens_b) / min(
        len(tokens_a), len(tokens_b)) >= 0.75


def _evidence_count(citations):
    """Distinct evidence locations among verified citations.

    Identity is (normalised source, overlapping quote): the
    same source cited with overlapping slices, or under an
    alias path, is one piece of evidence (P1-5). Different
    sources remain distinct even for identical quotes.
    """
    groups = []
    for cit in citations:
        source = _source_alias(cit.get("source_ref"))
        quote = normalize_key(cit.get("quote"))
        if any(source == known_source
               and _quote_overlap(quote, known_quote)
               for known_source, known_quote in groups):
            continue
        groups.append((source, quote))
    return len(groups)


def _citation_ids(vote):
    """Identity of the verified evidence itself, not its wording.

    Lane N probe B1: diversity used to key on (claim, position), so
    two roles paraphrasing the SAME verified quote counted as two
    independent pieces of evidence and unblocked a collapse. A
    citation is (source_ref, quote) normalized; paraphrases of one
    quote are one piece of evidence however they are worded.
    """
    return {(_source_alias(c.get("source_ref")),
             normalize_key(c.get("quote")))
            for c in vote.get("_verified") or []}


def _verified(vote, trusted_registry, allow_unpinned_sources):
    """Citations verified by THIS module; a caller bool counts for
    nothing (v0.5.4 P0-2). Returns pinned citation list or []."""
    citations = vote.get("citations") or []
    if not citations:
        return []
    try:
        return verify_citations(
            citations, trusted_registry=trusted_registry,
            allow_unpinned_sources=allow_unpinned_sources)
    except (PatternError, ValueError):
        return []


def _claim_value(claim):
    """Value asserted by a DECISION/key=value claim, else None."""
    if not isinstance(claim, str):
        return None
    m = re.search(
        r"(?:decision|constraint)?\s*[\w.-]+"
        r"(?:\s*=\s*|\s+is\s+)([^\s(]+)",
        claim.strip(), re.I)
    return m.group(1).strip(".,") if m else None


def _structured_assignments(claim):
    """All key=value / key_is_value assignments in a claim."""
    if not isinstance(claim, str):
        return []
    found = []
    for m in re.finditer(
            r"([\w.-]+)\s*=\s*([^\s()]+)", claim):
        key = normalize_key(m.group(1)).replace(".", "_") \
            .replace("-", "_").replace(" ", "_")
        found.append((key, m.group(2).strip(".,")))
    for m in re.finditer(
            r"([\w.-]*[_.-][\w.-]*)\s+is\s+([^\s()]+)",
            claim, re.I):
        key = normalize_key(m.group(1)).replace(".", "_") \
            .replace("-", "_").replace(" ", "_")
        found.append((key, m.group(2).strip(".,")))
    return found


def _structured_claim(claim):
    """(normalised key, value) for a DECISION/key=value claim.

    Returns (None, None) for free text. The key is the token
    immediately before ``=``/``is`` with any DECISION/CONSTRAINT
    marker dropped, normalised like consensus keys (dots and
    underscores equivalent)."""
    if not isinstance(claim, str):
        return None, None
    if len(_structured_assignments(claim)) > 1:
        # Compound claim ("auth_ttl = 100 auth_ttl = 60", or a
        # rival value in a parenthetical) asserts two values;
        # taking the first match laundered the second (P1-5).
        return None, None
    m = re.search(
        r"(?:decision|constraint)?\s*([\w.-]+)"
        r"(?:\s*=\s*|\s+is\s+)([^\s(]+)",
        claim.strip(), re.I)
    if not m:
        return None, None
    key = normalize_key(m.group(1)).replace(".", "_") \
        .replace("-", "_").replace(" ", "_")
    return key, m.group(2).strip(".,")


def _bound_citations(vote):
    """Verified citations that semantically assert the vote claim.

    D-02 (v0.6.8): citation existence is not support -- two
    confirms citing a ferry timetable and a cafeteria menu used
    to allow db_engine. Reuses the organism memory claim binder
    (key/value tokens in the same quote, negation screened;
    free-text claims through the citation-support gate), lazily
    imported to avoid a package cycle. Unbound citations count
    for nothing: no diversity, no confirm, no answered dissent.
    """
    claim = vote.get("claim")
    verified = vote.get("_verified") or []
    if not isinstance(claim, str) or not claim.strip() or not verified:
        return []
    try:
        from mothership_organism.memory import MemoryStore
    except Exception:
        return []
    bound = []
    for cit in verified:
        try:
            MemoryStore._check_claim_binding(claim.strip(), [cit])
        except Exception:
            continue
        bound.append(cit)
    return bound


def _pin_id(entry):
    return "minority_" + hashlib.sha256(json.dumps(
        entry, sort_keys=True).encode()).hexdigest()[:12]


def analyze(verdicts, adjudications=None, contested_keys=(),
            trusted_registry=None, allow_unpinned_sources=False):
    """``verdicts``: [{role, key, verdict: confirm|reject, claim,
    position, citations: [{quote, source_ref, source_text}]}].
    Citations are verified here against the trusted registry
    (required unless explicit dev opt-out); any caller-supplied
    ``evidence_verified`` bool is ignored.
    ``adjudications``: {key: {claim, position, citation}} —
    counter-evidence answering dissent on that key.
    ``contested_keys``: keys already recorded contested (e.g. by the
    temporal claim graph); the contest itself blocks the key
    (D-02: displayed *and* blocking -- a caller trusting
    ``consensus_allowed``/``gate_consensus`` must not decide a
    contested key).
    """
    # v0.6.9 lane D: malformed containers fail closed, never
    # crash open -- a string adjudication used to raise
    # AttributeError out of analyze(), and a string
    # contested_keys iterated into single-character keys.
    if adjudications is not None \
            and not isinstance(adjudications, dict):
        adjudications = {}
    adjudications = {_norm_key(k): v
                     for k, v in (adjudications or {}).items()}
    if isinstance(contested_keys, (str, bytes)) \
            or contested_keys is None:
        contested_keys = ()
    contested = {_norm_key(k) for k in contested_keys}
    by_key, invalid = {}, []
    seen_role_key = {}
    for v in verdicts or []:
        # Malformed verdicts fail closed (audit P1-4): a dissent that
        # cannot be parsed must block, never silently disappear.
        # Keys/roles/verdicts are normalized (NFKC+casefold+strip):
        # "Planner" and " planner " are one role, not two votes.
        if not isinstance(v, dict) or not _norm_key(v.get("key")) or \
                normalize_key(v.get("verdict")) not in \
                ("confirm", "reject") or \
                not isinstance(v.get("role"), str) \
                or not normalize_key(v["role"]):
            invalid.append(_norm_key(v.get("key"))
                           if isinstance(v, dict) else None)
            continue
        v = dict(v, key=_norm_key(v["key"]),
                 role=normalize_key(v["role"]).strip(
                     ".,;:!?"),
                 verdict=normalize_key(v["verdict"]))
        role_key = (v["key"], v["role"])
        if role_key in seen_role_key:
            if seen_role_key[role_key] != v["verdict"]:
                invalid.append(v["key"])  # same role, both sides
            continue  # duplicate role counts once
        seen_role_key[role_key] = v["verdict"]
        v["_verified"] = _verified(v, trusted_registry,
                                    allow_unpinned_sources)
        v["_bound"] = _bound_citations(v)
        by_key.setdefault(v["key"], []).append(v)

    minority_reports, blocked, answered, per_key = [], [], [], {}
    unproven_reject_keys = []
    collapse_keys = []
    total = dissent = unanimous_keys = 0
    for key in sorted(by_key, key=str):
        votes = by_key[key]
        confirms = [v for v in votes if v["verdict"] == "confirm"]
        rejects = [v for v in votes if v["verdict"] == "reject"]
        total += len(votes)
        dissent += len(rejects)
        if not rejects or not confirms:
            unanimous_keys += 1
        # Citation identity is the verified (source_ref, quote),
        # normalized: case/unicode variants -- and paraphrased
        # claims citing the same quote -- are one piece of
        # evidence, not diversity.
        bound_citations = [c for v in votes
                           for c in (v.get("_bound") or [])]
        citation_count = _evidence_count(bound_citations)
        per_key[key] = {
            "confirm": len(confirms), "reject": len(rejects),
            "roles": sorted({v.get("role") for v in votes}),
            "evidence_diversity": citation_count,
            "unanimous": not rejects or not confirms,
            "possible_collapse": bool(
                confirms and not rejects and len(confirms) >= 2
                and citation_count <= 1),
            # Labelled, not silently quorum: one bound confirm
            # from one role is not multi-role consensus; a
            # quorum rule, if wanted, lives in the caller and
            # must read this label (v0.7.0 lane C).
            "confirm_roles": sorted(
                {v.get("role") for v in confirms
                 if v.get("_bound")}),
            "single_role": len({v.get("role") for v in confirms
                                if v.get("_bound")}) < 2,
        }
        if per_key[key]["possible_collapse"]:
            # Agreement without independent evidence BLOCKS, it is
            # not merely flagged (v0.5.3).
            collapse_keys.append(key)
            blocked.append(key)
        if not any(v.get("_bound") for v in confirms):
            # No semantically bound confirm, no consensus (D-02).
            blocked.append(key)
        confirm_values = {_claim_value(v.get("claim"))
                          for v in confirms if v.get("_bound")}
        confirm_values.discard(None)
        if len(confirm_values) > 1:
            blocked.append(key)  # confirms assert rival values
        if any(len(_structured_assignments(v.get("claim"))) > 1
               for v in votes if v.get("_bound")):
            blocked.append(key)  # compound claim, two values
        for v in rejects:
            # Bare/unbound reject blocks, labelled unproven (the
            # consensus_guard dissent policy; swarm's proof-carrying
            # block is the documented exception -- see swarm.py).
            proven = bool(v.get("_bound"))
            if not proven:
                unproven_reject_keys.append(key)
            entry = {"key": key, "role": v.get("role"),
                     "claim": v.get("claim"),
                     "position": v.get("position"),
                     "pinned": True,
                     "dissent": "proven" if proven else "unproven"}
            entry["id"] = _pin_id(entry)
            minority_reports.append(entry)
        if rejects:
            adj = adjudications.get(key) or {}
            if not isinstance(adj, dict):
                adj = {}  # malformed adjudication answers nothing
            adj_citation = adj.get("citation") or {}
            if not isinstance(adj_citation, dict):
                adj_citation = {}
            adj_verified_list = _verified(
                {"citations": [adj_citation]}, trusted_registry,
                allow_unpinned_sources) if adj_citation else []
            # D-02 + v0.7.0 lane C (P0-2): an adjudication
            # answers dissent only when (a) its citation
            # semantically asserts its claim, AND (b) either it
            # carries a structured key=value claim for THIS key
            # whose value equals a bound confirm's value, or it
            # carries a valid human stamp for this key. A
            # free-text claim ("the sixty second reading
            # stands") with a free-text position ("trust me")
            # is not provenance and answers no valued dissent;
            # an adjudication asserting a rival structured
            # value answers nothing even with a stamp, because
            # it sides with the dissent, not the confirms.
            adj_bound = bool(_bound_citations(
                {"claim": adj.get("claim"),
                 "_verified": adj_verified_list}))
            adj_key, adj_value = _structured_claim(
                adj.get("claim"))
            norm_key = normalize_key(key).replace(".", "_") \
                .replace("-", "_").replace(" ", "_")
            confirm_values = {
                _structured_claim(v.get("claim"))[1]
                for v in confirms if v.get("_bound")}
            confirm_values.discard(None)
            structured_agrees = bool(
                adj_key == norm_key and adj_value is not None
                and confirm_values
                and adj_value in confirm_values)
            rival_value = bool(
                adj_value is not None and confirm_values
                and adj_value not in confirm_values)
            human = False
            stamp = adj.get("provenance") \
                or adj.get("human_stamp") \
                or adj.get("actor_provenance")
            if stamp is not None and not rival_value:
                try:
                    from .authority import is_human
                    human = is_human(
                        stamp, "consensus_adjudication",
                        target=str(key),
                        payload={"key": key,
                                 "claim_sha256": hashlib.sha256(
                                     str(adj.get("claim") or "")
                                     .encode()).hexdigest()})
                except Exception:
                    human = False
            # P1-5: adjudication evidence must be independent
            # of the confirm/dissent evidence it answers, and
            # a compound adjudication claim answers nothing.
            vote_citations = [c for v in votes
                              for c in (v.get("_bound") or [])]
            adj_independent = bool(adj_verified_list) and \
                _evidence_count(vote_citations
                                + adj_verified_list) > \
                _evidence_count(vote_citations)
            compound_adj = len(
                _structured_assignments(adj.get("claim"))) > 1
            if adj_bound and adj_independent \
                    and not compound_adj \
                    and (structured_agrees or human):
                answered.append(key)
            else:
                blocked.append(key)

    for key in contested & set(by_key):
        if key not in blocked:
            blocked.append(key)  # contest itself blocks (D-02)
    roles = sorted({v.get("role") for votes in by_key.values()
                    for v in votes})
    all_citation_count = _evidence_count(
        [c for votes in by_key.values() for v in votes
         for c in (v.get("_verified") or [])])
    possible_collapse = any(
        info["possible_collapse"] for info in per_key.values())
    for key in invalid:
        if key and key not in blocked:
            blocked.append(key)
    return {
        "keys": len(by_key),
        "verdicts": total,
        "dissent": dissent,
        "disagreement_rate": round(dissent / total, 4) if total else 0.0,
        "unanimity_rate": (round(unanimous_keys / len(by_key), 4)
                           if by_key else 0.0),
        "roles": roles,
        "evidence_diversity": all_citation_count,
        "possible_collapse": possible_collapse,
        "collapse_keys": sorted(set(collapse_keys), key=str),
        "minority_reports": minority_reports,
        "answered_dissent_keys": sorted(answered, key=str),
        "unproven_reject_keys": sorted(
            set(unproven_reject_keys), key=str),
        "contested_keys": sorted(contested & set(by_key), key=str),
        "blocked_keys": sorted(set(blocked), key=str),
        "invalid_verdicts": len(invalid),
        # v0.6.9 lane D: an invalid verdict with no usable key
        # cannot be attributed to one key, so it must hold
        # every key at the gate (it used to vanish from
        # blocked_keys and gate_consensus allowed clean keys
        # while consensus_allowed was False).
        "unattributed_invalid_verdicts": sum(
            1 for k in invalid if not k),
        # No verdicts at all is not consensus (vacuous truth
        # used to report consensus_allowed=True on empty input).
        "consensus_allowed": bool(by_key) and not blocked
        and not invalid and not possible_collapse,
        "per_key": per_key,
    }


def gate_consensus(approved_keys, analysis):
    """Filter consensus-approved keys through the anti-collapse gate.

    Returns (allowed, held) — held keys keep their minority report
    and the reason; nothing is dropped silently.
    """
    if not isinstance(analysis, dict):
        analysis = {}
    if isinstance(approved_keys, (str, bytes)) \
            or approved_keys is None:
        approved_keys = []
    blocked = {_norm_key(k) for k in analysis.get("blocked_keys", [])}
    # v0.6.9 lane D: unattributed invalid verdicts hold every
    # key; a legacy analysis claiming invalid verdicts but
    # blocking nothing is likewise unattributable.
    unattributed = analysis.get("unattributed_invalid_verdicts")
    if unattributed is None:
        unattributed = analysis.get("invalid_verdicts") \
            if analysis.get("invalid_verdicts") and not blocked \
            else 0
    if unattributed:
        blocked |= {_norm_key(k) for k in approved_keys}
    collapse = {_norm_key(k)
                for k in analysis.get("collapse_keys", [])}
    for key, info in (analysis.get("per_key") or {}).items():
        if isinstance(info, dict) and info.get("possible_collapse"):
            collapse.add(_norm_key(key))
    if analysis.get("possible_collapse") and not collapse:
        # Collapse flagged without per-key detail (legacy analysis):
        # fail closed on every approved key.
        collapse = {_norm_key(k) for k in approved_keys}
    blocked |= collapse
    contested = {_norm_key(k)
                 for k in analysis.get("contested_keys", [])}
    blocked |= contested
    # P1-5: a fabricated/inconsistent analysis must not allow.
    # consensus_allowed False with nothing blocked, collapsed,
    # contested or invalid explaining it is inconsistent; an
    # analysis with no consensus_allowed field at all was not
    # produced by analyze(). Per-key entries must carry the
    # fields analyze() emits -- an empty dict checked nothing.
    explained = bool(blocked or unattributed
                     or analysis.get("invalid_verdicts"))
    if analysis.get("consensus_allowed") is not True \
            and not explained:
        blocked |= {_norm_key(k) for k in approved_keys}
    per_key = analysis.get("per_key")
    if isinstance(per_key, dict):
        for key, info in per_key.items():
            if not isinstance(info, dict) or not {
                    "confirm", "reject", "evidence_diversity",
                    "possible_collapse"} <= set(info):
                blocked.add(_norm_key(key))
    allowed, held = [], []
    known = {_norm_key(k) for k in (analysis.get("per_key") or {})}
    for k in approved_keys:
        nk = _norm_key(k)
        # Lane N probe B3: an empty/fabricated analysis (no per_key
        # at all) used to allow every approved key. No analysis of
        # a key means the key was never checked: hold, fail-closed.
        if nk not in known:
            held.append({"key": k,
                         "reason": "key absent from consensus "
                                   "analysis (fail-closed)",
                         "minority_reports": []})
            continue
        if nk not in blocked:
            allowed.append(k)
            continue
        reason = ("possible consensus collapse: unanimous agreement "
                  "without independent evidence (anti-collapse)"
                  if nk in collapse
                  else "contested key (anti-collapse): contest "
                       "must be resolved before consensus"
                  if nk in contested
                  else "unanswered dissent (anti-collapse)")
        held.append({"key": k, "reason": reason,
                     "minority_reports": [
                         m for m in analysis.get("minority_reports", [])
                         if _norm_key(m.get("key")) == nk]})
    return allowed, held
