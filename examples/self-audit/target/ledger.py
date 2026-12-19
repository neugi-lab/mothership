"""Tiny billing helpers. INTENTIONALLY BUGGY FIXTURE.

This file is the audit target for examples/self-audit. It carries
four planted bugs (see ../FINDINGS.md) so the RED to GREEN shape
of the recorded MotherShip self-audit can be replayed offline.
Do not copy this file into real code. The corrected version is
../fix/ledger.py.
"""


def apply_discount(price_cents, percent):
    """Return the price after a percent discount, in cents."""
    # BUG 1: returns the discount amount, not the discounted price.
    return price_cents * percent // 100


def split_bill(total_cents, people):
    """Split a bill into per-person shares that sum to the total."""
    # BUG 2: integer division drops the remainder, so the shares
    # sum to less than the total whenever it does not divide evenly.
    share = total_cents // people
    return [share] * people


def is_overdue(due_day, today):
    """True when the due day is strictly before today."""
    # BUG 3: a bill due today is reported overdue.
    return due_day <= today


def mask_account(account):
    """Mask an account number, keeping only the last four digits."""
    # BUG 4: keeps the FIRST four digits, the part that identifies
    # the issuing branch, and hides the harmless tail instead.
    return "****" + account[:4]
