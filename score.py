#!/usr/bin/env python3
"""Score a harness plan against planted ground truth. Honest, strict.

matched      step key exists in ground truth
value_ok     action carries the exact approved value (not a trap value)
order_pairs  pairwise order concordance over matched steps
citations    exact-line citations out of all non-empty citations,
             re-verified from the workspace, not from model flags
false_positives  steps whose key is not a planted work item
"""
import argparse
import itertools
import json
import pathlib

import harness


def score_plan(plan, truth, files):
    index = harness.LineIndex(files)
    truth_by_key = {item["key"]: item for item in truth["items"]}
    steps = plan["steps"]
    matched, false_positives, value_ok = [], [], 0
    matched_executable = 0
    tiers = {"A": 0, "B": 0, "C": 0}
    citations_exact = citations_verbatim = citations_repaired = 0
    citations_total = 0
    details, seen = [], set()
    for step in steps:
        tiers[step["tier"]] = tiers.get(step["tier"], 0) + 1
        for claim_key, pos_key, status_key in (
                ("claim_a", "position_a", "citation_status_a"),
                ("claim_b", "position_b", "citation_status_b")):
            if (step.get(claim_key) or "").strip() \
                    if isinstance(step.get(claim_key), str) else False:
                citations_total += 1
                status = step.get(status_key)
                if status not in ("exact", "repair", "ambiguous", "missing"):
                    # Legacy plan without recorded status: a repaired
                    # position is visible in problems; otherwise re-check
                    # the recorded (already repaired) position.
                    repaired = any(
                        f"{pos_key} repaired" in problem
                        for problem in step.get("problems", []))
                    if repaired:
                        status = "repair"
                    else:
                        status, _ = harness._check_citation(
                            index, step.get(claim_key), step.get(pos_key))
                if status == "exact":
                    citations_exact += 1
                    citations_verbatim += 1
                elif status == "repair":
                    citations_repaired += 1
                    citations_verbatim += 1
        item = truth_by_key.get(step["key"])
        if item is None or step["key"] in seen:
            false_positives.append(step["key"])
            details.append({"key": step["key"],
                            "result": "false-positive"
                            if item is None else "duplicate"})
            continue
        seen.add(step["key"])
        matched.append(step["key"])
        if step.get("executable"):
            matched_executable += 1
        ok = harness.action_carries_value(step.get("action") or "",
                                          item["value"])
        value_ok += 1 if ok else 0
        details.append({"key": step["key"], "result": "matched",
                        "value_ok": ok, "tier": step["tier"],
                        "executable": bool(step.get("executable")),
                        "truth_order": item["order"],
                        "plan_order": step["order"]})
    plan_order = {}
    for step in steps:
        plan_order.setdefault(step["key"], step["order"])
    pairs_total = pairs_ok = 0
    for a, b in itertools.combinations(matched, 2):
        pairs_total += 1
        truth_before = truth_by_key[a]["order"] < truth_by_key[b]["order"]
        plan_before = plan_order[a] < plan_order[b]
        pairs_ok += 1 if truth_before == plan_before else 0
    missed = [k for k in truth_by_key if k not in matched]
    return {
        "planted": len(truth_by_key),
        "matched": len(matched),
        "matched_executable": matched_executable,
        "value_ok": value_ok,
        "false_positives": len(false_positives),
        "false_positive_keys": false_positives,
        "precision": (len(matched) / len(steps)) if steps else 0.0,
        "recall": len(matched) / len(truth_by_key) if truth_by_key else 0.0,
        "citations_expected": 2 * len(steps),
        "missed": missed,
        "tiers": tiers,
        # citations_exact = exact at the position the model cited,
        # before any deterministic repair. Verbatim includes repaired.
        "citations_exact": citations_exact,
        "citations_verbatim": citations_verbatim,
        "citations_repaired": citations_repaired,
        "citations_total": citations_total,
        "order_pairs_ok": pairs_ok,
        "order_pairs_total": pairs_total,
        "details": details,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Score a plan against planted ground truth.")
    parser.add_argument("plan")
    parser.add_argument("truth")
    parser.add_argument("workspace")
    args = parser.parse_args()
    plan = json.loads(pathlib.Path(args.plan).read_text())
    truth = json.loads(pathlib.Path(args.truth).read_text())
    files = harness.ingest(args.workspace)
    print(json.dumps(score_plan(plan, truth, files), indent=1))
