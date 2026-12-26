import unittest

from books import Account, Ledger, LedgerError, profit, trial_balance


class LedgerTest(unittest.TestCase):
    def setUp(self):
        self.ledger = Ledger(
            [
                Account("cash", "asset"),
                Account("capital", "equity"),
                Account("sales", "income"),
                Account("rent", "expense"),
            ],
            "capital",
        )
        self.ledger.post(1, "Start", [("cash", 1000), ("capital", -1000)])
        self.ledger.post(5, "Sale", [("cash", 300), ("sales", -300)])

    def test_balances(self):
        self.assertEqual(self.ledger.balance("cash"), 1300)
        self.assertEqual(self.ledger.balance("cash", 4), 1000)
        self.assertEqual(
            trial_balance(self.ledger), [("cash", 1300), ("capital", -1000), ("sales", -300)]
        )

    def test_an_entry_must_balance(self):
        with self.assertRaises(LedgerError):
            self.ledger.post(6, "Rent", [("cash", -200), ("rent", 100)])

    def test_reverse(self):
        entry = self.ledger.reverse(2)
        self.assertEqual((entry.number, entry.day, entry.kind), (3, 5, "reversal"))
        self.assertEqual(self.ledger.balance("sales"), 0)
        with self.assertRaises(LedgerError):
            self.ledger.reverse(2)

    def test_close(self):
        self.ledger.post(6, "Rent", [("cash", -200), ("rent", 200)])
        self.assertEqual(profit(self.ledger, 1, 10), 100)
        entry = self.ledger.close(10)
        self.assertEqual(entry.lines[-1], ("capital", -100))
        self.assertEqual(self.ledger.balance("capital"), -1100)
        with self.assertRaises(LedgerError):
            self.ledger.post(9, "Late", [("cash", 1), ("sales", -1)])


if __name__ == "__main__":
    unittest.main()
