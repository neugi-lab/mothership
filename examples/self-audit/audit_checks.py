#!/usr/bin/env python3
"""Deterministic stand-in audit for the self-audit fixture.

In the recorded MotherShip run (docs/MEASURED.md) the findings
came from one Savant request over the whole codebase, then a
human checked each finding against the source. This script is
NOT that. It is a small set of source-pattern checks written for
this fixture so the findings step can be replayed offline, with
no API key and no network, and produce the same four findings
every time. Treat it as a shape demo, not as an audit tool: the
patterns match this fixture's planted bugs and nothing else.

Usage: python3 audit_checks.py [path/to/ledger.py]
Exit code 0 when all four planted patterns are found, 1 otherwise.
"""

import sys
from pathlib import Path

CHECKS = [
    (
        "F1",
        "apply_discount returns the discount amount, not the price",
        "return price_cents * percent // 100",
    ),
    (
        "F2",
        "split_bill drops the remainder; shares sum below the total",
        "return [share] * people",
    ),
    (
        "F3",
        "is_overdue treats due-today as overdue (<= instead of <)",
        "return due_day <= today",
    ),
    (
        "F4",
        "mask_account exposes the first four digits, hides the last",
        'return "****" + account[:4]',
    ),
]


def audit(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    findings = []
    for fid, title, pattern in CHECKS:
        for number, line in enumerate(lines, start=1):
            if pattern in line:
                findings.append((fid, title, number, line.strip()))
                break
    return findings


def main(argv):
    target = argv[1] if len(argv) > 1 else str(
        Path(__file__).resolve().parent / "target" / "ledger.py"
    )
    findings = audit(target)
    for fid, title, number, evidence in findings:
        print(f"{fid} {target}:{number}: {title}")
        print(f"   evidence: {evidence}")
    print(f"findings: {len(findings)}/4")
    return 0 if len(findings) == 4 else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
