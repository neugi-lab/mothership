#!/usr/bin/env python3
"""Full agent execution loop for the NeuGI MotherShip.

Planner output (one giant-context Savant request, see harness.py) is not
trusted. This loop executes the plan step by step against a simulated
project state, and deterministic NeuGI machinery guards every step:

  planner -> schema-valid action (FIX FINISH) -> verification gate
  (verbatim exact-line citations, position repair, evidence tiers A/B/C,
  exact-value gate) -> self-correction when verification fails
  (re-ground the citation from the workspace line index by key, then
  re-verify) -> loop guard (step cap, duplicate keys, dependency order,
  blocked dependents) -> grounded final summary.

Memory + skills, NeuGI style: every step outcome is recorded as a lesson;
per-skill success/failure counters promote a skill to "trusted" after 3
successes and demote it after 2 failures. All deterministic, all logged.
The model proposes; the framework disposes.
"""
import re
import threading

import harness

PROMOTE_AFTER = 3
DEMOTE_AFTER = 2
SKILLS = ("cite-decision", "cite-constraint", "exact-value",
          "respect-dependency")


class CancelToken:
    """Cooperative stop signal for execute_plan (fondasi lane).

    The loop checks the token before every step; a step already
    inside on_apply finishes, no later step starts. Thread-safe:
    a UI/CLI thread calls cancel() while the loop thread runs.
    A plain threading.Event or a zero-arg callable returning bool
    is accepted anywhere a CancelToken is.
    """

    def __init__(self):
        self._event = threading.Event()

    def cancel(self):
        self._event.set()

    @property
    def is_cancelled(self):
        return self._event.is_set()


def _cancelled(cancel_token):
    if cancel_token is None:
        return False
    if isinstance(cancel_token, CancelToken):
        return cancel_token.is_cancelled
    is_set = getattr(cancel_token, "is_set", None)
    if callable(is_set):
        return bool(is_set())
    if callable(cancel_token):
        return bool(cancel_token())
    return bool(getattr(cancel_token, "is_cancelled", False))


class SkillMemory:
    """Deterministic lesson + skill promotion/demotion ledger."""

    def __init__(self):
        self.lessons = []
        self.skills = {name: {"success": 0, "failure": 0,
                              "consecutive_failure": 0,
                              "consecutive_success": 0,
                              "state": "learning"} for name in SKILLS}

    def record(self, skill, ok, detail):
        entry = self.skills[skill]
        entry["success" if ok else "failure"] += 1
        entry["consecutive_failure"] = 0 if ok else \
            entry["consecutive_failure"] + 1
        entry["consecutive_success"] = \
            entry["consecutive_success"] + 1 if ok else 0
        before = entry["state"]
        if entry["consecutive_failure"] >= DEMOTE_AFTER and \
                entry["state"] == "trusted":
            entry["state"] = "demoted"
        elif ok and entry["consecutive_success"] >= PROMOTE_AFTER and \
                entry["state"] != "trusted":
            entry["state"] = "trusted"
        self.lessons.append({
            "skill": skill, "ok": ok, "detail": detail,
            "state_after": entry["state"],
            "transition": f"{before}->{entry['state']}"
            if before != entry["state"] else None,
        })

    def summary(self):
        return {name: dict(entry) for name, entry in self.skills.items()}


def _evidence_map(files):
    """Index approved decisions/current constraints; detect ambiguity.

    Returns (decisions, constraints, ambiguous_keys). A key is ambiguous
    when the workspace carries conflicting approved values or conflicting
    dependency sets for it; identical duplicate lines are not a conflict.
    """
    decisions, constraints, ambiguous = {}, {}, set()
    for name, lines in files:
        for i, line in enumerate(lines, 1):
            decision = harness.parse_decision_line(line)
            if decision:
                key, value = decision
                prior = decisions.get(key)
                if prior and prior[2] != value:
                    ambiguous.add(key)
                elif not prior:
                    decisions[key] = (line, f"{name}:L{i}", value)
            constraint = harness.parse_constraint_line(line)
            if constraint:
                key, deps = constraint
                prior = constraints.get(key)
                if prior and prior[2] != deps:
                    ambiguous.add(key)
                elif not prior:
                    constraints[key] = (line, f"{name}:L{i}", deps)
    return decisions, constraints, ambiguous


def _reground(decisions, constraints, ambiguous, key, kind):
    """Self-correction lookup: unique, unambiguous evidence only."""
    if key in ambiguous:
        return None, None
    source = decisions if kind == "decision" else constraints
    entry = source.get(key)
    return (entry[0], entry[1]) if entry else (None, None)


def execute_plan(plan, files, allow_chain_repair=True,
                 require_plan_executable=False, on_apply=None,
                 cancel_token=None):
    """Execute a verified plan with self-correction and fail-closed guards.

    Steps apply only when evidence verifies (tier A/B), semantics pass the
    gate, the action carries the exact approved value, and every
    dependency has applied. Execution follows the dependency graph read
    from workspace CONSTRAINT lines (multi-parent supported), not model
    order alone. Cycles, conflicting workspace evidence, quarantined
    dependencies and ambiguous evidence all fail closed.

    Chain repair (allow_chain_repair=True): a dependency omitted by the
    planner but present as unique approved workspace evidence is recovered
    and labelled framework-recovered. Consensus mode passes False so a
    recovered step can never bypass reviewer consensus.
    """
    index = harness.LineIndex(files)
    memory = SkillMemory()
    state, log, applied, quarantined = {}, [], set(), set()
    applied_planner, applied_recovered, regrounded_keys = set(), set(), set()
    decisions, constraints, ambiguous = _evidence_map(files)
    dependency = {k: list(v[2]) for k, v in constraints.items()}

    plan_steps = list(plan.get("steps", []))
    plan_keys = {s["key"] for s in plan_steps}
    # Completeness audit (v6, wired into the loop): approved keys the
    # planner omitted entirely, incl. tail steps chain-repair cannot see.
    audit_missing = harness.completeness_audit(files, {"steps": plan_steps})
    recovered = []
    if allow_chain_repair:
        queue = [dep for s in plan_steps
                 for dep in dependency.get(s["key"], [])]
        seen_queue = set()
        while queue:
            dep = queue.pop()
            if dep in plan_keys or dep in seen_queue:
                continue
            seen_queue.add(dep)
            d_line, d_pos = _reground(decisions, constraints, ambiguous,
                                      dep, "decision")
            c_line, c_pos = _reground(decisions, constraints, ambiguous,
                                      dep, "constraint")
            if d_line is None or c_line is None:
                continue
            value = decisions[dep][2]
            candidate = {
                "order": 1, "key": dep,
                "action": f"Set {dep} to {value} "
                          "per approved decision (framework-recovered step).",
                "claim_a": d_line, "position_a": d_pos,
                "claim_b": c_line, "position_b": c_pos}
            verified, _ = harness.verify_plan([candidate], files)
            if verified and verified[0]["executable"]:
                verified[0]["recovered_by_framework"] = True
                recovered.append(verified[0])
                plan_keys.add(dep)
                queue.extend(dependency.get(dep, []))

    audit_recovered = []
    if allow_chain_repair:
        for dep in audit_missing:
            if dep in plan_keys:
                continue
            d_line, d_pos = _reground(decisions, constraints, ambiguous,
                                      dep, "decision")
            c_line, c_pos = _reground(decisions, constraints, ambiguous,
                                      dep, "constraint")
            if d_line is None or c_line is None:
                continue
            value = decisions[dep][2]
            candidate = {
                "order": 1, "key": dep,
                "action": f"Set {dep} to {value} "
                          "per approved decision "
                          "(completeness-audit recovered step).",
                "claim_a": d_line, "position_a": d_pos,
                "claim_b": c_line, "position_b": c_pos}
            verified, _ = harness.verify_plan([candidate], files)
            if verified and verified[0]["executable"]:
                verified[0]["recovered_by_framework"] = True
                verified[0]["recovered_via"] = "completeness_audit"
                recovered.append(verified[0])
                audit_recovered.append(dep)
                plan_keys.add(dep)
    all_steps = recovered + plan_steps
    by_key = {s["key"]: s for s in all_steps}
    # Iterative topological order (deep DAGs must not hit recursion
    # limits); stable by planner order. Cycle members are collected.
    ordered, cycle_keys = [], set()
    state_mark = {}  # key -> 1 visiting, 2 done
    for root in sorted(all_steps, key=lambda s: (s["order"], s["key"])):
        if state_mark.get(root["key"]) == 2:
            continue
        stack = [(root["key"], iter(dependency.get(root["key"], [])))]
        path = [root["key"]]
        state_mark[root["key"]] = 1
        while stack:
            key, deps_iter = stack[-1]
            advanced = False
            for dep in deps_iter:
                if dep not in by_key:
                    continue
                mark = state_mark.get(dep, 0)
                if mark == 1:
                    cycle_keys.update(path[path.index(dep):])
                    continue
                if mark == 2:
                    continue
                state_mark[dep] = 1
                path.append(dep)
                stack.append((dep, iter(dependency.get(dep, []))))
                advanced = True
                break
            if not advanced:
                stack.pop()
                path.pop()
                state_mark[key] = 2
                ordered.append(by_key[key])

    cancelled = False
    skipped_cancelled = []
    for step in ordered:
        key = step["key"]
        # Cooperative stop: checked before any gate/write work for
        # this step, so a cancel landing during the previous
        # step's on_apply prevents every later step. Skipped is
        # not quarantined: cancel is a user decision, not a defect.
        if _cancelled(cancel_token):
            cancelled = True
            skipped_cancelled.append(key)
            log.append({"key": key, "result": "skipped_cancelled",
                        "events": ["cancel token set before step "
                                   "started; step not executed"]})
            continue
        events = []
        if step.get("recovered_via") == "completeness_audit":
            events.append("completeness-audit: planner omitted this "
                          "approved step; deterministic sweep recovered "
                          "it from workspace evidence and gate-verified it")
        elif step.get("recovered_by_framework"):
            events.append("self-correction: planner omitted this chain "
                          "step; coordinator recovered it from workspace "
                          "evidence and gate-verified it")
        deps = dependency.get(key, [])
        blockers = []
        if key in cycle_keys:
            blockers.append("dependency cycle detected")
        if key in ambiguous:
            blockers.append("conflicting approved workspace evidence")
        missing_deps = [d for d in deps if d not in applied]
        if missing_deps:
            blockers.append(
                "dependencies not applied: " + ", ".join(missing_deps))
        if blockers:
            quarantined.add(key)
            memory.record("respect-dependency", False,
                          f"{key} blocked: {'; '.join(blockers)}")
            log.append({"key": key, "result": "blocked",
                        "events": events + blockers})
            continue
        memory.record("respect-dependency", True, f"{key} order ok")

        # Evidence-repair path (capstone v8 round 6): a step the
        # coordinator marked regroundable (reviewer-confirmed with
        # accepted exact evidence, planner citation not verbatim)
        # may be re-grounded below and applied labelled
        # framework-recovered. All other non-executable steps in
        # consensus mode still fail closed here.
        regroundable = bool(step.get("regroundable"))
        if require_plan_executable and not step.get("executable") \
                and not regroundable:
            quarantined.add(key)
            log.append({"key": key, "result": "quarantined",
                        "tier": step.get("tier"),
                        "problems": ["not consensus-approved"],
                        "events": events})
            continue
        if regroundable and not step.get("executable"):
            events.append(
                "evidence-repair: planner citation not verbatim but "
                "reviewer confirmed with accepted evidence; "
                "re-grounding from unique workspace evidence")
        corrected = dict(step)
        for claim_key, pos_key, kind, skill in (
                ("claim_a", "position_a", "decision", "cite-decision"),
                ("claim_b", "position_b", "constraint", "cite-constraint")):
            status, _ = harness._check_citation(
                index, corrected.get(claim_key), corrected.get(pos_key))
            if status in ("missing", "ambiguous"):
                line, pos = _reground(decisions, constraints, ambiguous,
                                      key, kind)
                if line is not None:
                    regrounded_keys.add(key)
                    events.append(
                        f"self-correction: {claim_key} re-grounded to {pos}")
                    corrected[claim_key], corrected[pos_key] = line, pos
                    status, _ = harness._check_citation(index, line, pos)
            memory.record(skill, status in ("exact", "repair"),
                          f"{key} {claim_key} {status}")

        reverified, _ = harness.verify_plan([corrected], files)
        final = reverified[0] if reverified else corrected
        decision = harness.parse_decision_line(final.get("claim_a"))
        value = decision[1] if decision and decision[0] == key else None
        value_ok = bool(value) and harness.action_carries_value(
            final.get("action") or "", value)
        memory.record("exact-value", value_ok, f"{key} value gate")

        if final["tier"] in ("A", "B") and value_ok and final["executable"]:
            if on_apply is not None:
                try:
                    on_apply(key, value, final)
                except Exception as exc:  # real-tool write failed: fail closed
                    quarantined.add(key)
                    log.append({"key": key, "result": "quarantined",
                                "tier": final["tier"],
                                "problems": [f"executor tool failed: {exc}"],
                                "events": events})
                    continue
            state[key] = value
            applied.add(key)
            if step.get("recovered_by_framework") or (
                    regroundable and not step.get("executable")):
                applied_recovered.add(key)
            else:
                applied_planner.add(key)
            log.append({"key": key, "result": "applied",
                        "tier": final["tier"], "value": state[key],
                        "events": events})
        else:
            quarantined.add(key)
            log.append({"key": key, "result": "quarantined",
                        "tier": final["tier"],
                        "problems": final["problems"], "events": events})

    summary = {
        "applied": sorted(applied),
        "applied_planner": sorted(applied_planner),
        "applied_framework_recovered": sorted(applied_recovered),
        "regrounded": sorted(regrounded_keys),
        "quarantined": sorted(quarantined),
        "final_state": state,
        "skills": memory.summary(),
        "lessons_recorded": len(memory.lessons),
        "completeness_audit": {
            "missing_from_planner": audit_missing,
            "recovered": sorted(audit_recovered),
            # Recovered-but-quarantined is still missing: only applied
            # steps close the audit.
            "missing_after": sorted(set(audit_missing) - applied),
        },
        "cycle_keys": sorted(cycle_keys),
        "ambiguous_keys": sorted(ambiguous),
        "cancelled": cancelled,
        "skipped_cancelled": sorted(skipped_cancelled),
    }
    return log, summary, memory
