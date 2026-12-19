"""Hypothesis-evidence debugging loop (Lane I).

Absorbed patterns: Cursor Debug mode (hypotheses -> instrumentation
-> evidence -> fix), SWE-agent trajectory discipline, and
MotherShip's own proof-carrying rule: a root cause is a claim, and
claims need evidence. A hypothesis must state a falsifiable
prediction before any experiment runs; an experiment result must
quote its evidence verbatim; "root cause confirmed" requires a
reproduced failure, a supporting experiment, and a post-fix
verification run. Budget caps hypotheses and experiments so the
loop terminates honestly instead of thrashing.
"""
from ._common import CodingError

__all__ = ["DebugSession"]

OUTCOMES = ("supports", "refutes", "inconclusive")


class DebugSession:
    def __init__(self, symptom, max_hypotheses=5, max_experiments=20):
        if not isinstance(symptom, str) or not symptom.strip():
            raise CodingError("symptom statement required")
        if max_hypotheses < 1 or max_experiments < 1:
            raise CodingError("debug budgets must be positive")
        self.symptom = symptom.strip()
        self.max_hypotheses = max_hypotheses
        self.max_experiments = max_experiments
        self.reproduction = None      # verbatim evidence of failure
        self.hypotheses = {}          # id -> record
        self.experiments = []
        self._seq = 0

    def reproduce(self, evidence):
        """Record verbatim reproduction evidence (failing output).
        Without it, no hypothesis work starts — debugging an
        unreproduced symptom is guessing."""
        if not isinstance(evidence, str) or len(evidence.strip()) < 10:
            raise CodingError(
                "reproduction needs verbatim failing evidence "
                "(>=10 chars of actual output)")
        self.reproduction = evidence
        return {"reproduced": True}

    def add_hypothesis(self, statement, prediction):
        if self.reproduction is None:
            raise CodingError("reproduce the failure first")
        if len(self.hypotheses) >= self.max_hypotheses:
            raise CodingError(
                f"hypothesis budget exhausted ({self.max_hypotheses}); "
                "narrow down before adding more")
        if not (statement or "").strip() or not (prediction or "").strip():
            raise CodingError(
                "hypothesis needs a statement AND a falsifiable "
                "prediction ('if true, experiment X shows Y')")
        self._seq += 1
        hid = f"h{self._seq}"
        self.hypotheses[hid] = {
            "id": hid, "statement": statement.strip(),
            "prediction": prediction.strip(), "status": "open",
            "supporting": 0, "refuting": 0}
        return hid

    def record_experiment(self, hypothesis_id, description, outcome,
                          evidence):
        if hypothesis_id not in self.hypotheses:
            raise CodingError(f"unknown hypothesis: {hypothesis_id}")
        if outcome not in OUTCOMES:
            raise CodingError(f"outcome must be one of {OUTCOMES}")
        if len(self.experiments) >= self.max_experiments:
            raise CodingError("experiment budget exhausted")
        if not (description or "").strip() \
                or not isinstance(evidence, str) \
                or len(evidence.strip()) < 5:
            raise CodingError(
                "experiment needs a description and verbatim evidence")
        hyp = self.hypotheses[hypothesis_id]
        if hyp["status"] == "refuted":
            raise CodingError("hypothesis already refuted; do not "
                              "keep spending experiments on it")
        self.experiments.append({
            "hypothesis": hypothesis_id,
            "description": description.strip(), "outcome": outcome,
            "evidence": evidence})
        if outcome == "supports":
            hyp["supporting"] += 1
        elif outcome == "refutes":
            hyp["refuting"] += 1
            hyp["status"] = "refuted"
        return dict(hyp)

    def confirm_root_cause(self, hypothesis_id, fix_verification):
        """Root cause = reproduced + supported + never refuted +
        post-fix verification evidence. Anything less is a guess
        and is refused as a confirmed claim."""
        hyp = self.hypotheses.get(hypothesis_id)
        if hyp is None:
            raise CodingError(f"unknown hypothesis: {hypothesis_id}")
        if self.reproduction is None:
            raise CodingError("no reproduction on record")
        if hyp["status"] == "refuted" or hyp["refuting"]:
            raise CodingError("a refuted hypothesis cannot be the "
                              "confirmed root cause")
        if hyp["supporting"] < 1:
            raise CodingError(
                "no supporting experiment; root cause unproven")
        if not isinstance(fix_verification, str) \
                or len(fix_verification.strip()) < 10:
            raise CodingError(
                "fix verification needs verbatim passing evidence "
                "(test/lint loop output after the fix)")
        hyp["status"] = "confirmed"
        return {"root_cause": hyp["statement"],
                "hypothesis": hypothesis_id,
                "supporting_experiments": hyp["supporting"],
                "fix_verification": fix_verification,
                "symptom": self.symptom}

    def summary(self):
        return {"symptom": self.symptom,
                "reproduced": self.reproduction is not None,
                "hypotheses": list(self.hypotheses.values()),
                "experiments": len(self.experiments),
                "budget": {"hypotheses": self.max_hypotheses,
                           "experiments": self.max_experiments}}
