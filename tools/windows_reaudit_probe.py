#!/usr/bin/env python3
"""Windows reaudit probe for the v6 SQLite WinError 32 fix.

On Windows runs the targeted revocation tests and reports
exit code; elsewhere reports honestly that Windows proof
needs the auditor machine. Full suite command is printed,
never silently claimed.
"""
import json
import platform
import subprocess
import sys


def probe(run_targeted=True):
    system = platform.system()
    result = {
        "platform": system,
        "targeted_command": [
            sys.executable, "-m", "unittest",
            "tests.test_fixall_v5", "-v"],
        "full_suite_command": [
            sys.executable, "-m", "unittest", "discover",
            "-s", "tests"],
        "label": "PARTIAL until run on real Windows",
    }
    if system != "Windows":
        result["windows_proof"] = False
        result["note"] = "not Windows; targeted/full suite " \
                         "must run on auditor machine"
        return result
    if run_targeted:
        proc = subprocess.run(
            result["targeted_command"], capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=600)
        result["targeted_exit"] = proc.returncode
        result["windows_proof"] = proc.returncode == 0
    return result


if __name__ == "__main__":
    print(json.dumps(probe(), indent=2, sort_keys=True))
