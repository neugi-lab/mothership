# Fixture findings (human-checked analog)

These four findings describe the planted bugs in
`target/ledger.py`. They play the role the four findings played
in the recorded MotherShip self-audit (docs/MEASURED.md): each
one was checked against the source by hand, and the fix in
`fix/ledger.py` is approved only because the check holds. The
deterministic `audit_checks.py` re-derives the same four
findings from source patterns, offline, so a reviewer can see
the findings step replay without an API key. It is a stand-in
written for this fixture, not the model that produced the
recorded run's findings.

| ID | Location | Finding | Covering tests |
| --- | --- | --- | --- |
| F1 | `target/ledger.py`, `apply_discount` | Returns the discount amount instead of the discounted price; a 0 percent discount returns 0 | `test_discount_returns_discounted_price`, `test_zero_discount_keeps_price` |
| F2 | `target/ledger.py`, `split_bill` | Integer division drops the remainder; shares sum to less than the bill | `test_split_bill_sums_to_total`, `test_split_bill_remainder_goes_first` |
| F3 | `target/ledger.py`, `is_overdue` | `<=` marks a bill due today as overdue | `test_due_today_is_not_overdue` |
| F4 | `target/ledger.py`, `mask_account` | Keeps the first four digits (branch-identifying) and hides the last four, the reverse of the stated contract | `test_mask_keeps_last_four` |

Verdict shape: 6 tests, RED 0/6 against the buggy target,
GREEN 6/6 after the approved fix. Same shape as the recorded
run, at fixture scale. The recorded run's prompt size
(1,071,526 provider-reported tokens), its codebase snapshot,
and its findings are not reproduced here and cannot be replayed
from this repository; see docs/MEASURED.md.
