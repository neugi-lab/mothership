# Self-audit fixture: replay the RED to GREEN shape offline

The README's "Measured, not promised" table reports one recorded
self-audit run: a single Savant request over a snapshot of this
codebase (1,071,526 provider-reported prompt tokens), 4 findings
checked against the source by hand, and the affected test slice
going from RED 0/6 to GREEN 6/6 after the approved fix. That
snapshot is not in this repository, so the exact run cannot be
replayed from a clone. docs/MEASURED.md states that plainly.

This fixture exists so a reviewer can still replay the *shape*
of that run, end to end, in under a second, with no API key and
no network:

| Recorded run | This fixture |
| --- | --- |
| Whole-codebase snapshot in one request | `target/ledger.py`, 4 planted bugs, 35 lines |
| 4 findings from Savant, human-checked | 4 findings in FINDINGS.md, re-derived by `audit_checks.py` |
| Fix through hash-bound approval | `fix/ledger.py` copied over a temp copy; SHA-256 of both versions printed |
| Test slice RED 0/6 to GREEN 6/6 | `target/test_ledger.py`, 6 tests, RED 0/6 to GREEN 6/6 |

## Run it (deterministic, no key)

```sh
python3 examples/self-audit/run_fixture.py
```

Expected output, exit code 0:

```text
RED    0/6  (buggy target, as planted)
AUDIT  findings: 4/4  (deterministic stand-in, no API key)
GREEN  6/6  (after fix/ledger.py)
target sha256 <hex>
fix    sha256 <hex>
verdict: PASS
```

`--json` prints the same result as JSON for scripting. The
runner copies the target into a temporary directory first; the
buggy file in the repo is never modified, so the fixture can be
run any number of times with the same result. The two SHA-256
lines pin exactly which buggy and fixed bytes produced the
verdict.

You can also run the pieces by hand:

```sh
cd examples/self-audit/target && python3 -m unittest test_ledger -v   # RED 0/6
python3 examples/self-audit/audit_checks.py                            # 4 findings
```

## What the audit step is, and is not

`audit_checks.py` is a deterministic stand-in: four source
patterns written for this fixture. It proves the findings step
can be replayed and checked, nothing more. It does not find
bugs in arbitrary code, and it is not the model that produced
the recorded run's findings. Anyone claiming this fixture
reproduces the 1,071,526-token run is overstating it; the
fixture reproduces the verdict shape (findings, approved fix,
tests as judge) at toy scale.

## Optional: the Savant version (needs your own key)

To run the analogous check the way the recorded run was done,
on this fixture or on your own repository:

1. Install MotherShip and connect your own Savant key
   (docs/USAGE.md). Nothing runs on a shared key, and this
   fixture never asks for one.
2. Point MotherShip at a copy of `target/` (or your own repo)
   and ask for a whole-tree audit in one request.
3. Check every finding against the source before approving
   anything. On this fixture, a correct audit should surface
   the four bugs in FINDINGS.md; treat extra or missing
   findings as data about the run, not as a fixture failure.
4. Approve or reject the proposed fix on the approval card,
   then run the tests and record the before/after counts.

That path costs whatever your provider charges for the request
and is entirely optional. The deterministic path above is the
one CI and reviewers should rely on.
