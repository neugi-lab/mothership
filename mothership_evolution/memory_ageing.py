"""Memory provenance ageing + conflict reconciliation (Lane O).

Composes the organism ``MemoryStore`` (proof-carrying memory: verbatim
citations, supersede-never-overwrite, decay, decision-exempt archive).
This layer adds the key/value view the evolution loop needs:

- claims of the form ``key = value`` (or ``key: value``) are grouped by
  normalised key; rival active values are a *conflict*, reported with
  full provenance (origin session, age, decay score, citation count
  and quote hashes) — never silently resolved;
- ageing buckets (fresh / decaying / stale) come from the store's own
  decay score, and archive candidates mirror the store rule (stale,
  old enough, decisions exempt);
- reconciliation is explicit: the caller names the winning value and
  supplies verbatim citations; the store's proof gate verifies them,
  losers are labelled ``superseded`` (readable, auditable, out of
  default search), and the consolidated claim stays active. The
  suggested winner in a conflict report is advice with its scoring
  shown — the loop never auto-picks a winner on its own.
"""
import math
import re
import time

_CLAIM_RE = re.compile(
    r"^([A-Za-z][A-Za-z0-9 _\-]{0,63}?)\s*(?:=|:)\s*(.+)$")
_KIND_WEIGHT = {"decision": 0.20, "fact": 0.10, "preference": 0.05,
                "lesson": 0.05, "task": 0.0}


def parse_claim(claim):
    """``key = value`` -> (normalised_key, value) or None."""
    match = _CLAIM_RE.match((claim or "").strip())
    if not match:
        return None
    key = re.sub(r"[^a-z0-9]+", "_", match.group(1).lower()).strip("_")
    value = match.group(2).strip()
    if not key or not value:
        return None
    return key, value


def active_values(store):
    """{key: [distinct active values]} for key/value claims."""
    values = {}
    for mem in store.list(status="active"):
        parsed = parse_claim(mem["claim"])
        if parsed:
            key, value = parsed
            values.setdefault(key, [])
            if value not in values[key]:
                values[key].append(value)
    return values


def known_keys(store):
    """Keys that ever existed (any status), for non-vacuous
    memory_absent guards: an archived stale key is evidence,
    a never-seen key is not (C-12)."""
    keys = set()
    for status in ("active", "superseded", "archived"):
        for mem in store.list(status=status):
            parsed = parse_claim(mem["claim"])
            if parsed:
                keys.add(parsed[0])
    return keys


def _provenance(store, mem, now):
    score = store.decay_score(mem, now) \
        + 0.05 * len(mem.get("citations") or []) \
        + _KIND_WEIGHT.get(mem["kind"], 0.0)
    return {
        "id": mem["id"], "claim": mem["claim"], "kind": mem["kind"],
        "session_id": mem["session_id"],
        "created_at": mem["created_at"],
        "age_days": round(max(0.0, (now - mem["created_at"]) / 86400.0), 3),
        "decay_score": round(store.decay_score(mem, now), 4),
        "reinforce_count": mem.get("reinforce_count") or 0,
        "citations": [{"source_ref": c["source_ref"],
                       "quote_sha256": c["quote_sha256"]}
                      for c in mem.get("citations") or []],
        "provenance_score": round(score, 4),
    }


def conflicts(store, now=None):
    """Rival active values per key, with provenance + suggestion."""
    now = now if now is not None else time.time()
    by_key = {}
    for mem in store.list(status="active"):
        parsed = parse_claim(mem["claim"])
        if parsed:
            by_key.setdefault(parsed[0], []).append((parsed[1], mem))
    out = []
    for key in sorted(by_key):
        rows = by_key[key]
        values = sorted({value for value, _ in rows})
        if len(values) < 2:
            continue
        entries = [dict(_provenance(store, mem, now), value=value)
                   for value, mem in rows]
        best = max(entries, key=lambda e: e["provenance_score"])
        out.append({
            "key": key, "values": values, "entries": entries,
            # Advice only: decay + citations + kind weight. The caller
            # still has to name the winner and prove it with citations.
            "suggested_value": best["value"],
            "suggestion_basis": "highest provenance_score "
                                "(decay + 0.05/citation + kind weight)",
        })
    return out


def ageing_report(store, now=None, threshold=0.05, min_age_days=30):
    """Fresh/decaying/stale buckets + archive candidates.

    Archive candidates mirror ``MemoryStore.archive_decayed`` exactly
    (decay below threshold, at least ``min_age_days`` old, decisions
    exempt) so the report predicts the gated ageing cycle.
    """
    now = now if now is not None else time.time()
    # Mirror archive_decayed's validation (v0.6.4 lane B): the
    # report must predict the gated cycle, and threshold=2 /
    # NaN / negative min_age predicted archives that the store
    # would refuse (or silently none).
    if isinstance(now, bool) or not isinstance(now, (int, float)) \
            or not math.isfinite(now):
        raise ValueError("now must be a finite timestamp")
    if isinstance(threshold, bool) or not isinstance(
            threshold, (int, float)) \
            or not math.isfinite(threshold) \
            or not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be within [0, 1]")
    if isinstance(min_age_days, bool) or not isinstance(
            min_age_days, (int, float)) \
            or not math.isfinite(min_age_days) or min_age_days < 0:
        raise ValueError("min_age_days must be finite >= 0")
    buckets = {"fresh": [], "decaying": [], "stale": []}
    candidates, decisions_exempt = [], 0
    for mem in store.list(status="active"):
        decay = store.decay_score(mem, now)
        bucket = "fresh" if decay >= 0.5 else \
            "decaying" if decay >= threshold else "stale"
        buckets[bucket].append(mem["id"])
        age_days = (now - mem["created_at"]) / 86400.0
        if bucket == "stale" and age_days >= min_age_days:
            if mem["kind"] == "decision":
                decisions_exempt += 1
            else:
                candidates.append(mem["id"])
    counts = {s: len(store.list(status=s))
              for s in ("active", "superseded", "archived")}
    return {"buckets": {k: len(v) for k, v in buckets.items()},
            "bucket_ids": buckets,
            "archive_candidates": candidates,
            "decisions_exempt_from_archive": decisions_exempt,
            "counts": counts, "threshold": threshold,
            "min_age_days": min_age_days}


def reconcile(store, key, winning_value, citations, session_id,
              kind="decision"):
    """Supersede every rival active value for ``key`` with proof.

    One consolidated memory is added per loser (the store supersedes
    one target per add); all carry the same winning claim, so the key
    ends with exactly one distinct active value. Citations go through
    the store's verbatim proof gate — unproven reconciliation is
    refused by the store, not by convention here.
    """
    key = re.sub(r"[^a-z0-9]+", "_", (key or "").lower()).strip("_")
    winning_value = str(winning_value or "").strip()
    if not key or not winning_value:
        raise ValueError("reconcile needs a key and a winning value")
    losers, winner_present = [], False
    for mem in store.list(status="active"):
        parsed = parse_claim(mem["claim"])
        if not parsed or parsed[0] != key:
            continue
        if parsed[1] == winning_value:
            winner_present = True
        else:
            losers.append(mem["id"])
    created = []
    for loser_id in losers:
        created.append(store.add(
            f"{key} = {winning_value}", kind, session_id, citations,
            supersedes=loser_id))
    if not losers and not winner_present:
        created.append(store.add(
            f"{key} = {winning_value}", kind, session_id, citations))
    return {"key": key, "winning_value": winning_value,
            "superseded_ids": losers, "created_ids": created,
            "winner_already_present": winner_present,
            "conflicts_after": len(conflicts(store))}
