import unittest

from loans import Extra, Loan, LoanError, Row, make_plan


def lasts(balance, rate, payment):
    """How many payments it takes, by the rules of README.md."""
    number = 0
    while balance > 0:
        balance += (balance * rate + 60_000) // 120_000
        balance -= min(balance, payment)
        number += 1
        if number > 1000:
            break
    return number


class HiddenTest(unittest.TestCase):
    def payments(self, *args, **kwargs):
        plan = make_plan(Loan(*args, **kwargs))
        self.assertEqual([row.month for row in plan.rows], list(range(1, len(plan.rows) + 1)))
        self.assertEqual(plan.rows[-1].balance, 0)
        self.assertEqual(plan.total_paid, args[0] + plan.total_interest)
        return [row.payment for row in plan.rows]

    def assert_smallest(self, payment, balance, rate, left):
        self.assertLessEqual(lasts(balance, rate, payment), left)
        self.assertGreater(lasts(balance, rate, payment - 1), left)

    def test_half_a_cent_goes_up(self):
        for amount, rate, wanted in ((100, 600, 1), (500, 600, 3), (99, 600, 0), (300, 600, 2)):
            self.assertEqual(
                make_plan(Loan(amount, rate, 1)).rows, (Row(1, wanted, amount + wanted, 0, 0),)
            )

    def test_extra_payments_in_any_order(self):
        extras = [Extra(5, 30), Extra(2, 100), Extra(40, 9), Extra(2, 50)]
        plan = make_plan(Loan(1200, 0, 12, extras))
        self.assertEqual([row.extra for row in plan.rows], [0, 150, 0, 0, 30, 0, 0, 0, 0, 0, 0])
        self.assertEqual([row.payment for row in plan.rows], [100] * 10 + [20])
        plan = make_plan(Loan(1200, 0, 12, [Extra(3, 800), Extra(3, 800), Extra(1, 50)]))
        self.assertEqual([row.extra for row in plan.rows], [50, 0, 850])

    def test_a_loan_has_the_same_plan_each_time(self):
        loan = Loan(50_000, 700, 24, [Extra(3, 5000), Extra(9, 100)], [6])
        first = make_plan(loan)
        self.assertEqual(first.rows[2].extra, 5000)
        self.assertEqual(make_plan(loan), first)
        self.assertEqual(loan.extras, [Extra(3, 5000), Extra(9, 100)])

    def test_a_pause_makes_it_one_month_longer(self):
        plan = make_plan(Loan(100_000, 600, 12, pauses=[4]))
        self.assertEqual(len(plan.rows), 13)
        third, paused, after = plan.rows[2:5]
        self.assertEqual(paused.payment, 0)
        self.assertEqual(paused.balance, third.balance + paused.interest)
        self.assert_smallest(after.payment, paused.balance, 600, 9)
        self.assertEqual({row.payment for row in plan.rows[4:12]}, {after.payment})
        self.assertGreater(after.payment, third.payment)

    def test_several_pauses(self):
        self.assertEqual(self.payments(1200, 0, 3, pauses=[1, 9, 1]), [0, 400, 400, 400])
        plan = make_plan(Loan(100_000, 1200, 6, pauses=[6, 3, 4]))
        self.assertEqual(len(plan.rows), 9)
        self.assert_smallest(plan.rows[4].payment, plan.rows[3].balance, 1200, 4)
        self.assert_smallest(plan.rows[6].payment, plan.rows[5].balance, 1200, 3)

    def test_a_pause_after_an_extra_payment(self):
        # 450 are left after month 2, which is five payments of 100, not ten.
        self.assertEqual(
            self.payments(1200, 0, 12, [Extra(2, 550)], [3]), [100, 100, 0, 90, 90, 90, 90, 90]
        )

    def test_an_extra_payment_in_a_paused_month(self):
        self.assertEqual(
            self.payments(1200, 0, 12, [Extra(3, 450)], [3]), [100, 100, 0, 92, 92, 92, 92, 92, 90]
        )
        self.assertEqual(self.payments(1200, 0, 12, [Extra(3, 2000)], [3]), [100, 100, 0])
        # So little that the payments left would not do: there are not more of them.
        plan = make_plan(Loan(100_000, 1200, 10, [Extra(5, 1)], [5]))
        self.assertEqual(len(plan.rows), 11)
        self.assert_smallest(plan.rows[5].payment, plan.rows[4].balance, 1200, 6)

    def test_lower_payments(self):
        self.assertEqual(Extra(1, 5), Extra(1, 5, False))
        self.assertEqual(
            self.payments(1200, 0, 12, [Extra(2, 550, True)]), [100, 100] + [45] * 10
        )
        plan = make_plan(Loan(100_000, 600, 12, [Extra(5, 20_000, lower=True)]))
        self.assertEqual(len(plan.rows), 12)
        self.assert_smallest(plan.rows[5].payment, plan.rows[4].balance, 600, 7)
        plan = make_plan(Loan(1200, 0, 12, [Extra(2, 800, True), Extra(2, 800)]))
        self.assertEqual(plan.rows[1:], (Row(2, 0, 100, 1000, 0),))

    def test_both_sorts_of_extra_payments(self):
        extras = [Extra(2, 100, True), Extra(2, 500)]
        self.assertEqual(self.payments(1200, 0, 12, extras), [100, 100] + [80] * 5)
        extras = [Extra(3, 90, True), Extra(2, 550)]
        self.assertEqual(self.payments(1200, 0, 12, extras), [100, 100, 100] + [65] * 4)

    def test_new_rates(self):
        plan = make_plan(Loan(120_000, 0, 12, rates=[(9, 0), (4, 1200)]))
        rows = plan.rows
        self.assertEqual(len(rows), 12)
        self.assertEqual([row.payment for row in rows[:3]], [10_000] * 3)
        self.assertEqual([row.interest for row in rows[:4]], [0, 0, 0, 900])
        self.assert_smallest(rows[3].payment, 90_000, 1200, 9)
        self.assertEqual({row.payment for row in rows[3:8]}, {rows[3].payment})
        self.assertEqual(rows[8].payment, -(-rows[7].balance // 4))
        self.assertEqual(sum(row.interest for row in rows[8:]), 0)
        plan = make_plan(Loan(120_000, 0, 12, rates=[(1, 1200)]))
        self.assertEqual(plan, make_plan(Loan(120_000, 1200, 12)))

    def test_a_new_rate_in_a_paused_month(self):
        plan = make_plan(Loan(120_000, 0, 12, [Extra(2, 30_000)], [4], [(4, 1200)]))
        self.assertEqual(plan.rows[3], Row(4, 600, 0, 0, 60_600))
        self.assertEqual(len(plan.rows), 10)
        self.assert_smallest(plan.rows[4].payment, 60_600, 1200, 6)

    def test_what_makes_no_sense(self):
        for rates in ([(0, 100)], [(3, 100), (2, -1)]):
            with self.assertRaises(LoanError):
                Loan(1000, 100, 12, rates=rates)


if __name__ == "__main__":
    unittest.main()
