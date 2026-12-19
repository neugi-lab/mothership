"""Six tests covering the four planted bugs in ledger.py.

Against the buggy target all six fail (RED 0/6). Against
../fix/ledger.py all six pass (GREEN 6/6). That ratio mirrors the
shape of the recorded MotherShip self-audit verdict (see
docs/MEASURED.md); it is not the same code or the same tests.
"""

import unittest

from ledger import apply_discount, is_overdue, mask_account, split_bill


class TestLedger(unittest.TestCase):
    def test_discount_returns_discounted_price(self):
        self.assertEqual(apply_discount(20000, 10), 18000)

    def test_zero_discount_keeps_price(self):
        self.assertEqual(apply_discount(5000, 0), 5000)

    def test_split_bill_sums_to_total(self):
        shares = split_bill(10000, 3)
        self.assertEqual(shares, [3334, 3333, 3333])
        self.assertEqual(sum(shares), 10000)

    def test_split_bill_remainder_goes_first(self):
        self.assertEqual(split_bill(1000, 4), [250, 250, 250, 250])
        self.assertEqual(split_bill(1001, 4), [251, 250, 250, 250])

    def test_due_today_is_not_overdue(self):
        self.assertFalse(is_overdue(19, 19))
        self.assertTrue(is_overdue(18, 19))
        self.assertFalse(is_overdue(20, 19))

    def test_mask_keeps_last_four(self):
        self.assertEqual(mask_account("12345678"), "****5678")


if __name__ == "__main__":
    unittest.main()
