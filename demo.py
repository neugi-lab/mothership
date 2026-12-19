#!/usr/bin/env python3
"""Offline MOCK demo (fake planner, fault injection): NOT a model score.

Shows the deterministic framework catching and repairing model mistakes:
wrong citation position, a superseded value, a duplicate step, an invented
key, and a broken-JSON reply. Run: python3 demo.py
"""
import json
import pathlib

import agent_loop
import harness
import sandbox_executor
import tempfile

HERE = pathlib.Path(__file__).parent


BANNER = ("MOCK DEMO: offline fault injection with a fake "
          "planner. No model was called, no key was used, "
          "and this is not a model score.")


def main():
    print("=" * 72)
    print(BANNER)
    print("=" * 72)
    files = harness.ingest(HERE / "examples" / "small-workspace")
    content = harness.mock_response(files)
    steps, _ = harness.salvage_parse(content)
    print("== mock planner steps:", [s["key"] for s in steps])

    # Inject faults a real model makes at giant scale.
    faulty = json.loads(json.dumps(steps))
    faulty[0]["position_a"] = "01-decisions.md:L99"          # wrong citation
    faulty[1]["action"] = "Set db_engine to mysql8."          # wrong value
    faulty.append(dict(faulty[0]))                            # duplicate
    faulty.append({"order": 3, "key": "db_engine_clone",      # unrelated evidence
                   "action": "Set db_engine_clone to postgres16 and "
                             "auth_token_ttl to 3600s.",
                   "claim_a": steps[0]["claim_a"],
                   "position_a": steps[0]["position_a"],
                   "claim_b": steps[0]["claim_b"],
                   "position_b": steps[0]["position_b"]})
    faulty.append({"order": 4, "key": "negated_db",           # negated action
                   "action": "Do not set negated_db to postgres16; "
                             "set it to mysql8 instead.",
                   "claim_a": steps[1]["claim_a"],
                   "position_a": steps[1]["position_a"],
                   "claim_b": steps[1]["claim_b"],
                   "position_b": steps[1]["position_b"]})
    faulty.append({"order": 5, "key": "drone_delivery",       # hard negative
                   "action": "Set drone_delivery to enabled.",
                   "claim_a": "- [2027-03-01] [bimo] DECISION "
                              "drone_delivery = enabled (draft, not approved)",
                   "position_a": "01-decisions.md:L5",
                   "claim_b": "- [2027-09-02] [dewi] CONSTRAINT "
                              "drone_delivery must be applied exactly as "
                              "approved during migration; after=none "
                              "(compliance, current)",
                   "position_b": "02-constraints.md:L4"})
    plan = harness.fix_finish(faulty, files)
    print("== gate stats:", plan["stats"], "problems:", plan["problems"])
    for step in plan["steps"]:
        print(f"   {step['key']}: tier {step['tier']} "
              f"executable={step['executable']} {step['problems']}")

    log, summary, _memory = agent_loop.execute_plan(plan, files)
    print("== execution:", json.dumps(summary, indent=1))
    for entry in log:
        print("  ", entry["key"], entry["result"], entry.get("events"))

    # Real-tool sandbox executor (v4): materialize approved steps as
    # real files in a temp sandbox, hash-chained audit, then rollback.
    clean = harness.fix_finish(steps, files)
    with tempfile.TemporaryDirectory(prefix="neugi-demo-sandbox-") as tmp:
        _log, summary, ex = sandbox_executor.apply_plan_to_sandbox(
            clean, files, tmp)
        written = sorted(str(p.relative_to(tmp))
                           for p in pathlib.Path(tmp).rglob("*")
                           if p.is_file())
        print("== sandbox executor files:", written)
        audit_ok = ex.verify_audit()
        print("== sandbox state:", summary["sandbox_state"],
              "audit verified:", audit_ok)

    broken_steps, parse_error = harness.salvage_parse("not json at all {{{")
    broken_plan = harness.fix_finish(broken_steps, files, parse_error)
    print("== FIX FINISH on broken reply:", broken_plan["schema"],
          "steps:", broken_plan["stats"]["steps_total"],
          "parse_error:", broken_plan["parse_error"])
    ok = bool(plan["stats"]["executable"] >= 1
              and audit_ok and parse_error)
    print("=" * 72)
    print(BANNER)
    print("MOCK DEMO result:", "PASS" if ok else "FAIL",
          "(deterministic gate checks only; a real fix run "
          "needs your repo, your approval, and for live runs "
          "your own Savant key)")
    print("=" * 72)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
