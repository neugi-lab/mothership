#!/usr/bin/env python3
"""Surface discipline patterns, clean-room implementations.

Five patterns absorbed as ideas only (no third-party code copied;
context-mode is Elastic-licensed, so its concept is reimplemented
from scratch here):

1. Doubt cycle + anti-rationalization (agent-skills idea): a claim
   must survive named doubts and carry evidence; hand-waving phrases
   without evidence are rejected, not debated.
2. Experiment ledger (autoresearch idea): baseline first, every run
   recorded as keep/discard/crash; crashes are rows, not deletions.
3. Output cap with intent (context-mode idea, clean-room): tool
   output entering a context is capped head+tail with an explicit
   omission marker and the hash of the full text, so truncation is
   labelled, never silent.
4. Evidence labels (graphify idea): EXTRACTED vs INFERRED, and a
   chain's confidence is its weakest hop.
5. Versioned gate registry (openai/evals idea): every gate has a
   name, a version, and a declared kind (deterministic or
   model-graded); a model-graded gate alone never settles a factual
   claim. Results are recorded in one JSONL schema.

Stdlib only. Nothing here opens a gate by itself; these are record
and labelling primitives for the existing evidence gate.
"""
import hashlib
import json
import pathlib
import re
import time

# ---------------------------------------------------------------- doubt

_RATIONALIZATIONS = (
    "probably fine", "should work", "likely ok", "likely fine",
    "seems fine", "looks fine", "trust me", "obviously",
    "in theory", "should be ok", "probably works", "no need to test",
    "works on my machine", "edge case, ignore", "ignore the edge case",
)


def anti_rationalization_check(text, evidence):
    """Return list of hand-waving phrases used without evidence.

    A phrase is only a violation when no evidence is attached; with
    verbatim evidence the same words are harmless commentary.
    """
    if evidence:
        return []
    low = " " + re.sub(r"\s+", " ", str(text).lower()) + " "
    return [p for p in _RATIONALIZATIONS if p in low]


class DoubtCycle:
    """claim -> doubts -> evidence per doubt -> verdict.

    A doubt is closed only by attached evidence (a citation string),
    never by the claimant restating the claim.
    """

    def __init__(self, claim):
        self.claim = str(claim)
        self.doubts = {}  # doubt -> evidence or None

    def doubt(self, question):
        self.doubts[str(question)] = None
        return self

    def answer(self, question, evidence):
        if question not in self.doubts:
            raise KeyError(f"unknown doubt: {question!r}")
        if not str(evidence).strip():
            raise ValueError("a doubt closes only with evidence")
        if str(evidence).strip() == self.claim.strip():
            raise ValueError("restating the claim is not evidence")
        self.doubts[question] = str(evidence)
        return self

    def verdict(self):
        open_doubts = [q for q, e in self.doubts.items() if e is None]
        waves = anti_rationalization_check(
            self.claim, [e for e in self.doubts.values() if e])
        return {
            "claim": self.claim,
            "doubts_total": len(self.doubts),
            "doubts_open": open_doubts,
            "rationalizations": waves,
            "accepted": not open_doubts and not waves
            and len(self.doubts) > 0,
        }


# ------------------------------------------------------- experiment ledger

_STATUSES = ("baseline", "keep", "discard", "crash")


class ExperimentLedger:
    """Append-only JSONL ledger; baseline before any keep claim."""

    def __init__(self, path):
        self.path = pathlib.Path(path)

    def _rows(self):
        if not self.path.exists():
            return []
        return [json.loads(line) for line in
                self.path.read_text(encoding="utf-8").splitlines()
                if line.strip()]

    def record(self, run_id, status, metric=None, cost=None,
               description=""):
        if status not in _STATUSES:
            raise ValueError(f"status must be one of {_STATUSES}")
        rows = self._rows()
        if status == "keep" and not any(
                r["status"] == "baseline" for r in rows):
            raise ValueError(
                "no keep claim without a recorded baseline first")
        if status != "crash" and metric is None:
            raise ValueError("metric is required unless status=crash")
        row = {
            "run_id": str(run_id), "status": status,
            "metric": metric, "cost": cost,
            "description": str(description)[:200],
            "ts": int(time.time()),
        }
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        return row

    def summary(self):
        rows = self._rows()
        counts = {s: 0 for s in _STATUSES}
        for r in rows:
            counts[r["status"]] += 1
        return {"rows": len(rows), "counts": counts}


# ------------------------------------------------------------- output cap

def cap_output(text, max_chars=4000, intent=""):
    """Cap tool output for context entry, labelled, never silent.

    Keeps head and tail, marks the omission with its size and the
    sha256 of the full text so the full output stays addressable.
    """
    text = str(text)
    if max_chars < 200:
        raise ValueError("max_chars too small to label honestly")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    if len(text) <= max_chars:
        return {"text": text, "capped": False, "omitted": 0,
                "sha256": digest, "intent": str(intent)}
    marker = (f"\n[... capped: {len(text)} chars total, "
              f"sha256 {digest[:16]}..., intent: {intent or 'n/a'}"
              f" ...]\n")
    budget = max_chars - len(marker)
    head = budget * 2 // 3
    tail = budget - head
    capped = text[:head] + marker + text[len(text) - tail:]
    return {"text": capped, "capped": True,
            "omitted": len(text) - head - tail,
            "sha256": digest, "intent": str(intent)}


# ---------------------------------------------------------- evidence labels

EXTRACTED = "EXTRACTED"   # verbatim from a source, citation attached
INFERRED = "INFERRED"     # derived by a model or a chain of hops


def label_evidence(kind, confidence):
    if kind not in (EXTRACTED, INFERRED):
        raise ValueError("kind must be EXTRACTED or INFERRED")
    conf = float(confidence)
    if conf != conf or conf < 0.0 or conf > 1.0:  # NaN fails closed
        raise ValueError("confidence must be a number in [0, 1]")
    if kind == INFERRED and conf >= 1.0:
        raise ValueError("inferred evidence is never confidence 1.0")
    return {"kind": kind, "confidence": conf}


def chain_confidence(hops):
    """A chain is its weakest hop; any INFERRED hop makes the chain
    INFERRED no matter how strong the extracted hops are."""
    if not hops:
        raise ValueError("empty chain proves nothing")
    weakest = min(h["confidence"] for h in hops)
    kind = INFERRED if any(h["kind"] == INFERRED for h in hops) \
        else EXTRACTED
    return {"kind": kind, "confidence": weakest, "hops": len(hops)}


# ------------------------------------------------------------ gate registry

_GATE_KINDS = ("deterministic", "model-graded")


class GateRegistry:
    """Named, versioned gates; results in one JSONL schema."""

    def __init__(self):
        self.gates = {}

    def register(self, name, version, kind):
        if kind not in _GATE_KINDS:
            raise ValueError(f"kind must be one of {_GATE_KINDS}")
        key = (str(name), str(version))
        if key in self.gates and self.gates[key] != kind:
            raise ValueError(f"gate {key} already registered "
                             f"as {self.gates[key]}")
        self.gates[key] = kind
        return {"name": key[0], "version": key[1], "kind": kind}

    def record_result(self, path, name, version, passed,
                      factual_claim=False, detail=""):
        key = (str(name), str(version))
        if key not in self.gates:
            raise KeyError(f"unregistered gate {key}; register first")
        kind = self.gates[key]
        if factual_claim and passed and kind == "model-graded":
            raise ValueError(
                "a model-graded gate alone never settles a "
                "factual claim; pair it with a deterministic gate")
        row = {"gate": key[0], "version": key[1], "kind": kind,
               "passed": bool(passed),
               "factual_claim": bool(factual_claim),
               "detail": str(detail)[:200], "ts": int(time.time())}
        with pathlib.Path(path).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, sort_keys=True) + "\n")
        return row
