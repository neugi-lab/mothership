"""Tiny billing helpers, corrected version of the fixture target.

Each fix maps to one finding in ../FINDINGS.md. The fixture runner
copies this file over target/ledger.py in a temporary directory
only; the buggy original in the repo is never modified.
"""


def apply_discount(price_cents, percent):
    """Return the price after a percent discount, in cents."""
    return price_cents - price_cents * percent // 100


def split_bill(total_cents, people):
    """Split a bill into per-person shares that sum to the total."""
    share, remainder = divmod(total_cents, people)
    return [share + 1 if i < remainder else share for i in range(people)]


def is_overdue(due_day, today):
    """True when the due day is strictly before today."""
    return due_day < today


def mask_account(account):
    """Mask an account number, keeping only the last four digits."""
    return "****" + account[-4:]
