"""Decision Provenance Capsule (v0.5.6, Lane D).

The unique aspect this adds
---------------------------
Counterfactual replay (v0.5.5) proves a verdict *follows from*
policy + facts, and proof certificates prove quotes exist in a
pinned corpus. Neither proves the decision actually happened that
way: facts, learned/valid times, policy, decision time and the
recorded verdict are all unauthenticated input an auditor is
handed after the fact. A bundle can be fabricated wholesale --
self-pinned corpus, threshold quote laundered as a value, times
backdated -- and replay will happily call it consistent. That is
exactly what the v0.5.5 adversarial audit demonstrated (P0-1
self-pin via a ``provenance: "human"`` string, P0-2 semantic
substring laundering, P1 unauthenticated input / empty ledger
binding / unkeyed report hash / suppressed rejected proof /
added-fact-with-cert proven).

The capsule closes it with an *ex-ante commitment*: at decision
time the harness seals, under an HMAC key the input data does not
hold, a commitment binding

- the policy hash and the replay snapshot hash,
- the human-stamped pin (root, leaf count, pinner, stamp nonce),
- the verdict and recorded verdict,
- every fact's binding: id, key, value, valid/learned times,
  certificate hash, quote hash, source ref/line, proof status

and anchors that commitment in the hash-chained ledger (the
anchor entry carries the commitment; the capsule carries the
anchor's index + entry hash + head). Later, an auditor replays
from the handed-over inputs and verifies: commitment recomputes,
seal verifies, pin stamp was live at sealing, ledger chain
verifies and the anchor entry still sits at its index carrying
this commitment. Swap a fact value, a time, the policy, the pin
or the verdict after the fact and verification fails closed.
Truncate the ledger past the anchor and it fails closed.

Assurance levels, stated plainly:

- **capsule-anchored** -- capsule verified as above and sealed
  within the ex-ante window of the decision. Only then may a
  report say ``proven: True`` (and only if the evidence itself
  was proven: stamped pin + semantically bound certificates).
- **self-consistent only** -- everything else, including a
  capsule sealed late (a late commitment proves what was sealed
  late, not what was known then) and any audit with no capsule.
  Quotes may verify; the decision's provenance does not.

Honest boundary: the seal key is harness-held (authority key
env/file, mode 0600). Code inside the harness process with key
access can seal a fabricated capsule, exactly as it can mint a
human stamp -- the capsule separates *data handed to an auditor*
from *harness-sealed commitments*, it is not a sandbox against
the harness itself. Against a harness that rewrites its whole
ledger, the anchor head must be pinned externally (published /
held by the auditor); ``anchor.head`` is exported for that.
Snap never seals, anchors or verifies. Deterministic code only.
"""
import copy
import hashlib
import hmac
import json
import math
import re
import time

from mothership_counterfactual.counterfactual import (
    ASSURANCE_CAPSULE, ASSURANCE_SELF_CONSISTENT, ReplayError,
    _canonical, _finalise_report, _hash, _proof_status,
    _report_seal, _validate_facts, _validate_policy,
    attach_pin_stamp, audit_decision, counterfactual, pin_payload,
    replay, verify_ledger_entries, verify_pin_stamp,
    verify_report)

CAPSULE_VERSION = "neugi-decision-capsule-v1"
DEFAULT_MAX_SEAL_DELAY = 3600.0  # sealed within 1h of decision

_CAPSULE_KEYS = {
    "version", "capsule_id", "decision_id", "decision_at",
    "sealed_at", "ex_ante", "seal_delay_seconds", "policy_hash",
    "policy_version", "snapshot_hash", "verdict",
    "evidence_proven", "recorded_verdict", "pin", "bindings",
    "bindings_hash", "used_fact_ids", "rejected_fact_ids",
    "excluded", "commitment", "anchor", "seal",
}


class CapsuleError(ReplayError):
    """Fail-closed capsule failure; the reason is always named."""


def _resolve_seal_key(seal_key=None):
    if seal_key is not None:
        if not isinstance(seal_key, (bytes, bytearray)) \
                or len(seal_key) < 16:
            raise CapsuleError("capsule seal key must be >=16 bytes")
        return bytes(seal_key)
    try:
        from mothership_trust.authority import _resolve_key
        key = _resolve_key(create=False)
    except Exception as exc:
        raise CapsuleError(
            f"capsule seal key unavailable: {exc}") from exc
    if key is None:
        raise CapsuleError(
            "no capsule seal key (authority key env/file); "
            "refusing to seal or verify unkeyed -- an unkeyed "
            "capsule would be forgeable by the input bundle")
    return key


def _seal(body, seal_key):
    subkey = hmac.new(seal_key, b"neugi-capsule-v1",
                      hashlib.sha256).digest()
    blob = json.dumps({"domain": "decision-capsule", "body": body},
                      sort_keys=True, ensure_ascii=False,
                      separators=(",", ":")).encode()
    return hmac.new(subkey, blob, hashlib.sha256).hexdigest()


def fact_bindings(facts, pinned=None, at_time=None):
    """Per-fact binding: key/value/times/cert, hash-committed.

    This is what stops post-hoc swapping: the capsule commits to
    exactly which value, for which key, valid and learned when,
    backed by which certificate -- not just to a snapshot of the
    facts that happened to be eligible."""
    validated = _validate_facts(copy.deepcopy(facts))
    pin_verified = verify_pin_stamp(pinned, at_time=at_time) \
        if pinned is not None else False
    bindings = []
    for fact in sorted(validated, key=lambda f: f["id"]):
        cert = fact["cert"]
        bindings.append({
            "id": fact["id"], "key": fact["key"],
            "value": fact["value"],
            "valid_from": fact["valid_from"],
            "valid_to": fact["valid_to"],
            "learned_at": fact["learned_at"],
            "hypothetical": fact["hypothetical"],
            "cert_hash": _hash(cert) if cert else None,
            "quote_hash": hashlib.sha256(
                ((cert or {}).get("quote") or "")
                .encode()).hexdigest() if cert else None,
            "source_ref": (cert or {}).get("source_ref"),
            "line_no": (cert or {}).get("line_no"),
            "cert_root": (cert or {}).get("root"),
            "proof": _proof_status(
                fact, pinned, pin_verified=pin_verified)[0],
        })
    return bindings


def _finite(label, value):
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise CapsuleError(f"{label} must be a finite timestamp")
    return float(value)


def _commitment_body(facts, policy, decision_at, pinned,
                     recorded_verdict, decision_id, sealed_at,
                     max_seal_delay):
    result = replay(facts, policy, decision_at, pinned=pinned,
                    pin_at_time=sealed_at)
    validated_policy = _validate_policy(copy.deepcopy(policy))
    bindings = fact_bindings(facts, pinned=pinned,
                             at_time=sealed_at)
    delay = sealed_at - decision_at
    body = {
        "version": CAPSULE_VERSION,
        "decision_id": decision_id,
        "decision_at": float(decision_at),
        "sealed_at": sealed_at,
        "ex_ante": 0 <= delay <= max_seal_delay,
        "seal_delay_seconds": delay,
        "policy_hash": _hash(validated_policy),
        "policy_version": validated_policy["version"],
        "snapshot_hash": result["snapshot_hash"],
        "verdict": result["verdict"],
        "evidence_proven": result["evidence_proven"],
        "recorded_verdict": recorded_verdict,
        "pin": {
            "root": (pinned or {}).get("root"),
            "leaf_count": (pinned or {}).get("leaf_count"),
            "pinned_by": (pinned or {}).get("pinned_by"),
            "pinned_at": (pinned or {}).get("pinned_at"),
            "stamp_nonce": ((pinned or {}).get("stamp") or {}).get(
                "nonce"),
            "stamp_expires_at": ((pinned or {}).get("stamp")
                                 or {}).get("expires_at"),
        },
        "bindings": bindings,
        "bindings_hash": _hash(bindings),
        "used_fact_ids": result["used_fact_ids"],
        "rejected_fact_ids": result["rejected_fact_ids"],
        "excluded": result["excluded"],
    }
    return body, result


def seal_capsule(facts, policy, decision_at, pinned=None,
                 recorded_verdict=None, decision_id=None,
                 sealed_at=None, ledger_log=None,
                 ledger_entries=None, allow_late=False,
                 max_seal_delay=DEFAULT_MAX_SEAL_DELAY,
                 seal_key=None):
    """Seal an ex-ante commitment and anchor it in the ledger.

    Anchoring is mandatory: pass ``ledger_log`` (a HashChainLog;
    the anchor entry is appended at ``sealed_at``) or
    ``ledger_entries`` already containing an entry whose detail
    carries this commitment. A capsule with no anchor is refused
    -- unanchored, it could be sealed at any later time and
    backdated. Sealing later than ``max_seal_delay`` after the
    decision is refused unless ``allow_late``, which seals a
    capsule explicitly labelled not ex-ante (never proven)."""
    decision_at = _finite("decision_at", decision_at)
    sealed_at = _finite("sealed_at", sealed_at) \
        if sealed_at is not None else time.time()
    if sealed_at < decision_at:
        raise CapsuleError(
            "sealed_at precedes decision_at; a commitment cannot "
            "be sealed before the decision it commits to")
    if recorded_verdict is not None and recorded_verdict not in (
            "allow", "deny", "escalate"):
        raise CapsuleError(
            "recorded_verdict must be allow, deny or escalate")
    if pinned is not None and not verify_pin_stamp(
            pinned, at_time=sealed_at):
        raise CapsuleError(
            "pin carries no verified human HMAC stamp live at "
            "sealing time; stamp the pin first (a provenance "
            "string cannot pin a corpus)")
    if ledger_log is None and ledger_entries is None:
        raise CapsuleError(
            "capsule must be anchored in a ledger: pass "
            "ledger_log to append the anchor entry, or "
            "ledger_entries already carrying the commitment")
    body, _result = _commitment_body(
        facts, policy, decision_at, pinned, recorded_verdict,
        decision_id, sealed_at, max_seal_delay)
    if not body["ex_ante"] and not allow_late:
        raise CapsuleError(
            f"sealing {body['seal_delay_seconds']:.0f}s after the "
            f"decision exceeds the ex-ante window "
            f"({max_seal_delay:.0f}s); pass allow_late to seal a "
            "late commitment labelled not ex-ante")
    commitment = _hash(body)
    if ledger_log is not None:
        entry = ledger_log.append(
            "decision_capsule",
            {"decision_id": decision_id,
             "commitment": commitment,
             "capsule_commitment": commitment,
             "snapshot_hash": body["snapshot_hash"],
             "verdict": body["verdict"],
             "decision_at": decision_at},
            ts=sealed_at)
        entries = ledger_log.entries()
        anchor = {"count": len(entries), "head": entry["hash"],
                  "index": len(entries) - 1,
                  "entry_hash": entry["hash"]}
        # The appended entry must be the head we anchor to.
        if not entries or entries[-1].get("hash") != entry["hash"]:
            raise CapsuleError(
                "ledger anchor entry is not the chain head")
    else:
        bound = verify_ledger_entries(ledger_entries)
        anchor = None
        for i, record in enumerate(ledger_entries):
            detail = record.get("detail")
            if isinstance(detail, dict) and commitment in (
                    detail.get("commitment"),
                    detail.get("capsule_commitment"),
                    detail.get("capsule_hash")):
                anchor = {"count": i + 1, "head": record["hash"],
                          "index": i,
                          "entry_hash": record["hash"]}
                break
        if anchor is None:
            raise CapsuleError(
                "ledger entries verify but none carries this "
                "capsule commitment; anchoring is mandatory")
        _ = bound
    capsule = dict(body)
    capsule["capsule_id"] = "cap_" + commitment[:16]
    capsule["commitment"] = commitment
    capsule["anchor"] = anchor
    capsule["seal"] = _seal(
        {k: v for k, v in capsule.items() if k != "seal"},
        _resolve_seal_key(seal_key))
    return capsule


def verify_capsule(capsule, facts, policy, decision_at,
                   pinned=None, recorded_verdict=None,
                   ledger_entries=None, seal_key=None):
    """Verify a capsule against handed-over audit inputs.

    Fail-closed on: unknown/missing fields, seal mismatch,
    commitment mismatch (any bound input changed: policy,
    snapshot, pin, verdict, fact key/value/times/cert), pin stamp
    not live at sealing, missing/truncated/reordered ledger
    anchor. Returns the assurance actually established."""
    if not isinstance(capsule, dict):
        raise CapsuleError("capsule must be an object")
    unknown = sorted(set(capsule) - _CAPSULE_KEYS)
    missing = sorted(_CAPSULE_KEYS - set(capsule))
    if unknown or missing:
        raise CapsuleError(
            f"capsule shape invalid (unknown={unknown}, "
            f"missing={missing})")
    if capsule.get("version") != CAPSULE_VERSION:
        raise CapsuleError("unknown capsule version")
    decision_at = _finite("decision_at", decision_at)
    if capsule["decision_at"] != decision_at:
        raise CapsuleError(
            "capsule decision_at does not match the audit input")
    if recorded_verdict is not None and recorded_verdict != \
            capsule["recorded_verdict"]:
        raise CapsuleError(
            "recorded_verdict does not match the capsule")
    sealed_at = _finite("capsule sealed_at", capsule["sealed_at"])
    if pinned is not None and not verify_pin_stamp(
            pinned, at_time=sealed_at):
        raise CapsuleError(
            "pin stamp was not a verified human stamp live at "
            "sealing time")
    if (pinned is None) != (capsule["pin"]["root"] is None):
        raise CapsuleError(
            "pin presence does not match the capsule")
    body, result = _commitment_body(
        facts, policy, decision_at, pinned,
        capsule["recorded_verdict"], capsule["decision_id"],
        sealed_at, DEFAULT_MAX_SEAL_DELAY)
    # ex_ante was judged against the sealer's window; recompute
    # the delay but trust only the sealed flag + delay arithmetic.
    body["ex_ante"] = capsule["ex_ante"]
    if body["seal_delay_seconds"] != capsule["seal_delay_seconds"]:
        raise CapsuleError("capsule seal delay mismatch")
    if capsule["ex_ante"] and not (
            0 <= capsule["seal_delay_seconds"]
            <= DEFAULT_MAX_SEAL_DELAY):
        raise CapsuleError(
            "capsule claims ex-ante but its seal delay is "
            "outside the ex-ante window")
    commitment = _hash(body)
    if commitment != capsule["commitment"]:
        raise CapsuleError(
            "capsule commitment mismatch: policy, snapshot, pin, "
            "verdict or a fact key/value/time/cert changed "
            "after sealing")
    if capsule["capsule_id"] != "cap_" + commitment[:16]:
        raise CapsuleError("capsule_id does not match commitment")
    expected_seal = _seal(
        {k: v for k, v in capsule.items() if k != "seal"},
        _resolve_seal_key(seal_key))
    if not hmac.compare_digest(str(capsule.get("seal") or ""),
                               expected_seal):
        raise CapsuleError(
            "capsule seal mismatch (forged capsule or wrong key)")
    if ledger_entries is None:
        raise CapsuleError(
            "ledger entries are required to verify the capsule "
            "anchor; an unanchored capsule proves nothing")
    verify_ledger_entries(ledger_entries)
    anchor = capsule["anchor"]
    if not isinstance(anchor, dict) or set(anchor) != {
            "count", "head", "index", "entry_hash"}:
        raise CapsuleError("capsule anchor shape invalid")
    index = anchor["index"]
    if isinstance(index, bool) or not isinstance(index, int) \
            or not 0 <= index < len(ledger_entries):
        raise CapsuleError(
            "ledger anchor entry missing (truncated ledger?)")
    entry = ledger_entries[index]
    if entry.get("hash") != anchor["entry_hash"] \
            or anchor["head"] != anchor["entry_hash"] \
            or anchor["count"] != index + 1:
        raise CapsuleError(
            "ledger anchor does not match the chain at its index")
    detail = entry.get("detail")
    if not isinstance(detail, dict) or commitment not in (
            detail.get("commitment"),
            detail.get("capsule_commitment"),
            detail.get("capsule_hash")):
        raise CapsuleError(
            "ledger anchor entry does not carry this capsule "
            "commitment")
    ex_ante = bool(capsule["ex_ante"])
    proven = bool(capsule["evidence_proven"]) and ex_ante
    return {
        "verified": True,
        "assurance": ASSURANCE_CAPSULE if ex_ante
        else ASSURANCE_SELF_CONSISTENT,
        "capsule_verified_late": not ex_ante,
        "proven": proven,
        "evidence_proven": capsule["evidence_proven"],
        "verdict": capsule["verdict"],
        "snapshot_hash": capsule["snapshot_hash"],
        "commitment": commitment,
        "capsule_id": capsule["capsule_id"],
        "anchor": copy.deepcopy(anchor),
        "sealed_at": sealed_at,
        "ex_ante": ex_ante,
    }


def audit_with_capsule(facts, policy, decision_at, audit_at,
                       capsule, ledger_entries,
                       recorded_verdict=None, pinned=None,
                       generated_at=None, seal_key=None):
    """Hindsight audit whose assurance comes from the capsule.

    Without a verified ex-ante capsule this is never called --
    plain ``audit_decision`` labels itself self-consistent only."""
    check = verify_capsule(
        capsule, facts, policy, decision_at, pinned=pinned,
        recorded_verdict=recorded_verdict,
        ledger_entries=ledger_entries, seal_key=seal_key)
    recorded = recorded_verdict if recorded_verdict is not None \
        else capsule["recorded_verdict"]
    return audit_decision(
        facts, policy, decision_at, audit_at,
        recorded_verdict=recorded, pinned=pinned,
        ledger_entries=ledger_entries,
        generated_at=generated_at,
        assurance=check["assurance"],
        capsule_id=check["capsule_id"],
        capsule_hash=check["commitment"],
        capsule=capsule if check["ex_ante"] else None)


def counterfactual_with_capsule(facts, policy, decision_at,
                                interventions, capsule,
                                ledger_entries, pinned=None,
                                seal_key=None):
    """Counterfactual diff against a capsule-anchored baseline.

    The baseline may be proven; the counterfactual verdict never
    is (interventions are hypothetical by construction)."""
    check = verify_capsule(
        capsule, facts, policy, decision_at, pinned=pinned,
        ledger_entries=ledger_entries, seal_key=seal_key)
    return counterfactual(
        facts, policy, decision_at, interventions, pinned=pinned,
        assurance=check["assurance"],
        capsule_id=check["capsule_id"],
        capsule_hash=check["commitment"])


def seal_report(report, seal_key=None):
    """Add a keyed seal to an audit report (authenticity, not
    just the unkeyed report_hash self-consistency)."""
    sealed = copy.deepcopy(report)
    return _finalise_report(
        sealed, seal_key=_resolve_seal_key(seal_key))


def verify_sealed_report(report, seal_key=None):
    """verify_report with the capsule seal key resolved."""
    return verify_report(
        report, seal_key=_resolve_seal_key(seal_key))


def stamp_pin(pinned, actor=None, ttl_seconds=365 * 86400):
    """Human pinning path: mint + attach a pin stamp.

    Harness-only: call only after a verified human act (the CLI
    requires an explicit human confirmation flag; bundle data can
    never reach this). The stamp binds scope, root target and the
    exact pin payload."""
    from mothership_trust.authority import mint_human_stamp
    candidate = copy.deepcopy(pinned)
    if not isinstance(candidate, dict):
        raise CapsuleError("pinned must be an object")
    candidate["provenance"] = "human"
    stamp = mint_human_stamp(
        "proofcert_pin", target=candidate.get("root"),
        payload=pin_payload(candidate),
        actor=actor or candidate.get("pinned_by") or "human",
        ttl_seconds=ttl_seconds)
    return attach_pin_stamp(candidate, stamp)


__all__ = [
    "CAPSULE_VERSION", "DEFAULT_MAX_SEAL_DELAY", "CapsuleError",
    "attach_pin_stamp", "audit_with_capsule",
    "counterfactual_with_capsule", "fact_bindings", "pin_payload",
    "seal_capsule", "seal_report", "stamp_pin", "verify_capsule",
    "verify_pin_stamp", "verify_sealed_report",
]
