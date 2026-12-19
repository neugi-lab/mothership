"""End-to-end demo: structured plan fixes a failing test in the sandbox.

Run: python3 examples/executor_demo_workflow.py
(prints JSON evidence, exit 0 on success)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mothership_executor import (
    ExecPolicy, FirewallPolicy, GitSandbox,
    PrivilegedActionFirewall)

# Demo runs its own trusted code: explicit opt-in (P0 gate) plus
# a strict firewall whose approver approves each exact action
# digest (the library default denies privileged actions).
def _approver(action):
    return {"approved_by": "demo human",
            "action_digest": action.digest()}


_fw = PrivilegedActionFirewall(
    FirewallPolicy.strict(approver=_approver))
with GitSandbox(task_id="demo-fix",
                policy=ExecPolicy(allow_code_execution=True),
                firewall=_fw) as sb:
    setup = sb.execute_plan([
        {"op": "write", "path": "calc.py",
         "content": "def add(a, b):\n    return a - b  # bug\n"},
        {"op": "write", "path": "tests/test_calc.py",
         "content": "import unittest\nfrom calc import add\n"
                    "class T(unittest.TestCase):\n"
                    " def test_add(self): self.assertEqual(add(2, 3), 5)\n"},
        {"op": "commit", "message": "seed buggy calc"},
    ])
    before = sb.run_tests()
    fix = sb.execute_plan([
        {"op": "write", "path": "calc.py",
         "content": "def add(a, b):\n    return a + b\n"},
        {"op": "test", "framework": "unittest", "target": "tests"},
        {"op": "commit", "message": "fix add"},
    ])
    evidence = {
        "network_isolation": sb.network_isolation,
        "tests_before_fix_ok": before.ok,
        "tests_after_fix_ok": fix[1]["ok"],
        "commit_sha": fix[2]["sha"],
        "status": sb.status(),
    }
    print(json.dumps(evidence, indent=2))
    sys.exit(0 if (not before.ok and fix[1]["ok"]) else 1)
