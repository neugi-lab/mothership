#!/usr/bin/env python3
"""Replay the self-audit shape offline: RED 0/6, findings, GREEN 6/6.

Deterministic, standard library only, no API key, no network.
The buggy target in this folder is copied to a temporary
directory, so the repository copy is never modified:

  1. RED    run the 6 fixture tests against target/ledger.py
  2. AUDIT  run audit_checks.py (deterministic stand-in; in the
            recorded run this step was one Savant request plus
            human verification, see docs/MEASURED.md)
  3. FIX    copy fix/ledger.py over the temp copy, the analog
            of approving the hash-bound fix
  4. GREEN  run the same 6 tests again

Exit code 0 only if RED is exactly 0/6, the audit finds 4/4,
and GREEN is exactly 6/6. Anything else exits 1 and says why.

Usage: python3 examples/self-audit/run_fixture.py [--json]
"""

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run_tests(workdir):
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "test_ledger", "-v"],
        cwd=workdir,
        capture_output=True,
        text=True,
        timeout=120,
     encoding="utf-8", errors="replace")
    output = proc.stdout + proc.stderr
    total = output.count(" ... ok") + output.count(" ... FAIL") \
        + output.count(" ... ERROR")
    passed = output.count(" ... ok")
    return passed, total, output


def main(argv):
    as_json = "--json" in argv
    result = {
        "fixture": "examples/self-audit",
        "target_sha256": sha256(HERE / "target" / "ledger.py"),
        "fix_sha256": sha256(HERE / "fix" / "ledger.py"),
    }
    with tempfile.TemporaryDirectory(prefix="mothership-self-audit-") as tmp:
        work = Path(tmp)
        shutil.copy(HERE / "target" / "ledger.py", work / "ledger.py")
        shutil.copy(HERE / "target" / "test_ledger.py",
                    work / "test_ledger.py")

        red_passed, red_total, red_out = run_tests(work)
        result["red"] = f"{red_passed}/{red_total}"

        audit = subprocess.run(
            [sys.executable, str(HERE / "audit_checks.py"),
             str(work / "ledger.py")],
            capture_output=True, text=True, timeout=60,
         encoding="utf-8", errors="replace")
        result["findings"] = audit.stdout.strip().splitlines()[-1] \
            if audit.stdout.strip() else "findings: 0/4"
        result["audit_exit"] = audit.returncode

        shutil.copy(HERE / "fix" / "ledger.py", work / "ledger.py")
        green_passed, green_total, green_out = run_tests(work)
        result["green"] = f"{green_passed}/{green_total}"

    ok = (
        result["red"] == "0/6"
        and result["findings"] == "findings: 4/4"
        and result["green"] == "6/6"
    )
    result["verdict"] = "PASS" if ok else "FAIL"
    if as_json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"RED    {result['red']}  (buggy target, as planted)")
        print(f"AUDIT  {result['findings']}  (deterministic stand-in, "
              "no API key)")
        print(f"GREEN  {result['green']}  (after fix/ledger.py)")
        print(f"target sha256 {result['target_sha256']}")
        print(f"fix    sha256 {result['fix_sha256']}")
        print(f"verdict: {result['verdict']}")
        if not ok:
            print("\n--- RED output ---\n" + red_out)
            print("\n--- GREEN output ---\n" + green_out)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
