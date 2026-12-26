import unittest

from loans import Extra, Loan, LoanError, Row, make_plan


class PlanTest(unittest.TestCase):
    def test_without_interest(self):
        plan = make_plan(Loan(1000, 0, 3))
        self.assertEqual([row.payment for row in plan.rows], [334, 334, 332])
        self.assertEqual((plan.total_paid, plan.total_interest), (1000, 0))

    def test_with_interest(self):
        plan = make_plan(Loan(100_000, 600, 12))
        self.assertEqual(len(plan.rows), 12)
        self.assertEqual(plan.rows[0], Row(1, 500, 8607, 0, 91_893))
        self.assertEqual(plan.rows[-1].balance, 0)
        self.assertEqual(plan.total_paid, 100_000 + plan.total_interest)

    def test_an_extra_payment(self):
        plan = make_plan(Loan(1200, 0, 12, extras=[Extra(2, 550)]))
        self.assertEqual([row.balance for row in plan.rows], [1100, 450, 350, 250, 150, 50, 0])
        self.assertEqual(plan.rows[1], Row(2, 0, 100, 550, 450))

    def test_an_extra_payment_is_cut_to_the_balance(self):
        plan = make_plan(Loan(1200, 0, 12, extras=[Extra(2, 5000)]))
        self.assertEqual(plan.rows[-1], Row(2, 0, 100, 1000, 0))

    def test_a_pause(self):
        plan = make_plan(Loan(1200, 0, 3, pauses=[2]))
        self.assertEqual([row.payment for row in plan.rows], [400, 0, 400, 400])

    def test_what_makes_no_sense(self):
        for values in ((0, 1, 1), (1, -1, 1), (1, 1, 0), (1, 1, 1, [Extra(0, 5)]), (1, 1, 1, (), [0])):
            with self.assertRaises(LoanError):
                make_plan(Loan(*values))


if __name__ == "__main__":
    unittest.main()
