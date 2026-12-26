import unittest

from books import Account, Ledger, LedgerError, profit, trial_balance


def sale(ledger, day, amount):
    return ledger.post(day, "Sale", [("cash", amount), ("sales", -amount)])


def rent(ledger, day, amount):
    return ledger.post(day, "Rent", [("rent", amount), ("cash", -amount)])


class HiddenTest(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(
            [
                Account("cash", "asset"),
                Account("sales", "income"),
                Account("rent", "expense"),
                Account("kept", "equity"),
            ],
            "kept",
        )

    def refused(self, call, *args):
        """The call raises, and changes nothing."""
        before = self.ledger.entries(), trial_balance(self.ledger)
        with self.assertRaises(LedgerError):
            call(*args)
        self.assertEqual((self.ledger.entries(), trial_balance(self.ledger)), before)

    def test_numbers_have_no_gaps(self):
        sale(self.ledger, 1, 10)
        post = self.ledger.post
        self.refused(post, 2, "", [("cash", 5), ("sales", -4)])
        self.refused(post, 2, "", [("cash", 5), ("bank", -5)])
        self.refused(post, 2, "", [("cash", 5), ("sales", -5), ("rent", 0)])
        self.refused(post, 2, "", [])
        self.assertEqual(self.ledger.reverse(1).number, 2)
        self.refused(self.ledger.reverse, 1)
        self.refused(self.ledger.reverse, 9)
        self.ledger.close(3)
        self.refused(self.ledger.reverse, 2, 3)
        self.assertEqual(sale(self.ledger, 4, 1).number, 3)

    def test_an_entry_does_not_change(self):
        lines = [("cash", 10), ("sales", -10)]
        entry = self.ledger.post(1, "Sale", lines)
        lines[0] = ("cash", 99)
        lines.append(("rent", 5))
        self.assertEqual([tuple(line) for line in entry.lines], [("cash", 10), ("sales", -10)])
        self.assertEqual(trial_balance(self.ledger), [("cash", 10), ("sales", -10)])
        self.ledger.reverse(entry.number)
        self.assertEqual(trial_balance(self.ledger), [])

    def test_balances_are_never_old(self):
        sale(self.ledger, 5, 10)
        self.assertEqual([self.ledger.balance("cash", day) for day in (4, 5, 6)], [0, 10, 10])
        sale(self.ledger, 5, 1)
        self.assertEqual([self.ledger.balance("cash", day) for day in (4, 5, 6)], [0, 11, 11])
        sale(self.ledger, 4, 100)
        self.assertEqual([self.ledger.balance("cash", day) for day in (4, 5, 6)], [100, 111, 111])
        self.assertEqual(self.ledger.balance("cash"), 111)

    def test_the_closed_day_is_closed(self):
        sale(self.ledger, 10, 10)
        self.ledger.close(10)
        self.refused(sale, self.ledger, 10, 1)
        self.refused(self.ledger.close, 10)
        self.refused(self.ledger.reverse, 1, 10)
        self.assertEqual(self.ledger.reverse(1).day, 11)
        later = sale(self.ledger, 15, 7)
        self.refused(self.ledger.reverse, later.number, 14)
        self.assertEqual(self.ledger.reverse(later.number).day, 15)

    def test_closing_leaves_later_days_out(self):
        sale(self.ledger, 10, 100)
        sale(self.ledger, 11, 40)
        rent(self.ledger, 9, 30)
        entry = self.ledger.close(10)
        self.assertEqual((entry.kind, entry.day, entry.number), ("closing", 10, 4))
        self.assertEqual(sorted(entry.lines), [("kept", -70), ("rent", -30), ("sales", 100)])
        self.assertEqual(self.ledger.balance("sales", 10), 0)
        self.assertEqual(self.ledger.balance("sales"), -40)
        self.assertEqual(sorted(self.ledger.close(20).lines), [("kept", -40), ("sales", 40)])

    def test_a_closing_without_a_difference(self):
        sale(self.ledger, 1, 50)
        rent(self.ledger, 1, 50)
        self.assertEqual(sorted(self.ledger.close(1).lines), [("rent", -50), ("sales", 50)])
        self.assertIsNone(self.ledger.close(2))
        self.refused(sale, self.ledger, 2, 1)

    def test_profit_does_not_care_about_closings(self):
        sale(self.ledger, 10, 100)
        rent(self.ledger, 12, 30)
        self.ledger.close(10)
        self.assertEqual(profit(self.ledger, 1, 10), 100)
        self.ledger.close(20)
        self.assertEqual([profit(self.ledger, *days) for days in ((1, 20), (11, 20))], [70, -30])
        self.ledger.reverse(1)
        self.assertEqual([profit(self.ledger, *days) for days in ((1, 20), (21, 21))], [70, -100])

    def test_a_reversal_taken_back(self):
        first = sale(self.ledger, 1, 10).number
        for _ in range(2):
            undo = self.ledger.reverse(first).number
            self.refused(self.ledger.reverse, first)
            self.assertEqual(self.ledger.balance("sales"), 0)
            again = self.ledger.reverse(undo)
            self.assertEqual(again.kind, "reversal")
            self.refused(self.ledger.reverse, undo)
            self.assertEqual(self.ledger.balance("sales"), -10)
        self.ledger.reverse(again.number)
        self.assertEqual(self.ledger.balance("sales"), 0)
        self.refused(self.ledger.reverse, first)

    def test_reopen_and_close_again(self):
        sale(self.ledger, 5, 100)
        closing = self.ledger.close(10)
        opening = self.ledger.reopen()
        self.assertEqual((opening.kind, opening.day, opening.number), ("reopening", 10, 3))
        self.assertEqual(sorted(opening.lines), [("kept", 100), ("sales", -100)])
        self.assertEqual(self.ledger.balance("kept"), 0)
        self.assertEqual(profit(self.ledger, 1, 10), 100)
        sale(self.ledger, 10, 1)
        for number in (closing.number, opening.number):
            self.refused(self.ledger.reverse, number)
        self.assertEqual(sorted(self.ledger.close(10).lines), [("kept", -101), ("sales", 101)])
        self.assertEqual(profit(self.ledger, 1, 10), 101)
        self.assertEqual([entry.number for entry in self.ledger.entries()], [1, 2, 3, 4, 5])

    def test_reopen_goes_back_one_closing_at_a_time(self):
        self.refused(self.ledger.reopen)
        sale(self.ledger, 5, 100)
        self.ledger.close(10)
        self.assertIsNone(self.ledger.close(20))
        sale(self.ledger, 25, 7)
        self.ledger.close(30)
        self.assertEqual(self.ledger.reopen().day, 30)
        self.refused(sale, self.ledger, 20, 1)
        self.assertEqual(self.ledger.reverse(1).day, 21)
        self.assertIsNone(self.ledger.reopen())
        self.refused(sale, self.ledger, 10, 1)
        self.assertEqual(sale(self.ledger, 11, 1).day, 11)
        self.assertEqual(self.ledger.reopen().day, 10)
        sale(self.ledger, 1, 1)
        self.refused(self.ledger.reopen)

    def test_reopen_after_closing_again(self):
        sale(self.ledger, 5, 100)
        self.ledger.close(4)
        self.ledger.close(10)
        self.ledger.reopen()
        self.ledger.close(6)
        sale(self.ledger, 7, 1)
        self.assertEqual(self.ledger.reopen().day, 6)
        self.refused(sale, self.ledger, 4, 1)
        self.assertIsNone(self.ledger.reopen())
        self.refused(self.ledger.reopen)
        self.assertEqual(trial_balance(self.ledger), [("cash", 101), ("sales", -101)])


if __name__ == "__main__":
    unittest.main()
