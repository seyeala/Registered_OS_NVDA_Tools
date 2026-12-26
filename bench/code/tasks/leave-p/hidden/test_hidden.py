import unittest
from datetime import date

from leave import Holidays, LeaveError, Office, Person

START = date(2023, 1, 1)  # a Sunday


def office(yearly=50, carry=10, first=START, last=None, **more):
    holidays = Holidays([date(2023, 5, 1), date(2024, 1, 1)], [date(2023, 12, 22)])
    return Office([Person("Ana", yearly, first, last, **more)], holidays, carry)


class HiddenTest(unittest.TestCase):
    def test_only_the_sum_of_a_year_is_rounded(self):
        ana = office()
        found = [ana.balance("Ana", date(2023, month, 28)) for month in range(3, 13)]
        self.assertEqual(found, [8, 12, 16, 20, 25, 29, 33, 37, 41, 45])
        self.assertEqual(ana.balance("Ana", date(2023, 12, 31)), 50)
        self.assertEqual(office(yearly=5).balance("Ana", date(2023, 6, 30)), 2)

    def test_part_of_a_year(self):
        ana = office(first=date(2023, 2, 2), last=date(2023, 8, 30))
        self.assertEqual(ana.balance("Ana", date(2023, 3, 31)), 4)
        self.assertEqual(ana.balance("Ana", date(2023, 12, 31)), 20)

    def test_noon_on_a_day_that_is_free_anyway(self):
        for span in (
            (date(2023, 9, 2), date(2023, 9, 5), True, False),
            (date(2023, 9, 4), date(2023, 9, 9), False, True),
            (date(2023, 4, 27), date(2023, 5, 1), False, True),
        ):
            ana, half = office(yearly=120), office(yearly=120)
            ana.book("Ana", *span[:2])
            half.book("Ana", *span)
            day = date(2023, 9, 30)
            self.assertEqual(half.balance("Ana", day), ana.balance("Ana", day))
        with self.assertRaises(LeaveError):
            office().book("Ana", date(2023, 9, 2), date(2023, 9, 3), True, True)

    def test_noon_on_a_day_with_a_free_afternoon(self):
        day = date(2023, 12, 22)
        ana = office()
        with self.assertRaises(LeaveError):
            ana.book("Ana", day, day, from_noon=True)
        ana.book("Ana", day, day, until_noon=True)
        self.assertEqual(ana.balance("Ana", day), 44)
        ana = office()
        ana.book("Ana", date(2023, 12, 21), day, from_noon=True, until_noon=True)
        self.assertEqual(ana.balance("Ana", day), 43)

    def test_later_leave_keeps_what_it_needs(self):
        ana = office(yearly=48)
        ana.book("Ana", date(2023, 8, 7), date(2023, 8, 24))  # 28 half days, all there is
        with self.assertRaises(LeaveError):
            ana.book("Ana", date(2023, 5, 9), date(2023, 5, 9), until_noon=True)
        self.assertEqual(ana.balance("Ana", date(2023, 8, 24)), 0)
        self.assertEqual(len(ana.leave("Ana")), 1)
        ana.book("Ana", date(2023, 9, 4), date(2023, 9, 5))

    def test_later_leave_needs_what_is_carried_over(self):
        ana = office(yearly=48, carry=10)
        ana.book("Ana", date(2024, 1, 8), date(2024, 1, 12))
        ana.book("Ana", date(2023, 12, 1), date(2023, 12, 22), until_noon=True)  # 31 of 44
        self.assertEqual(ana.balance("Ana", date(2023, 12, 31)), 17)
        ana.book("Ana", date(2023, 11, 6), date(2023, 11, 9), from_noon=True)
        with self.assertRaises(LeaveError):
            ana.book("Ana", date(2023, 11, 20), date(2023, 11, 20), from_noon=True)
        self.assertEqual(ana.balance("Ana", date(2024, 1, 12)), 0)

    def test_leave_cannot_use_what_is_earned_while_it_lasts(self):
        ana = office(yearly=48)
        with self.assertRaises(LeaveError):
            ana.book("Ana", date(2023, 1, 30), date(2023, 2, 1), from_noon=True, until_noon=True)
        with self.assertRaises(LeaveError):
            ana.book("Ana", date(2023, 3, 24), date(2023, 3, 31))  # 10 of 8 before the 31st
        self.assertEqual(ana.leave("Ana"), [])
        # On 31 January the month's leave is there.
        ana.book("Ana", date(2023, 1, 31), date(2023, 2, 1))
        self.assertEqual(ana.balance("Ana", date(2023, 2, 1)), 0)

    def test_the_end_of_march(self):
        ana = office(yearly=48, carry=10)
        self.assertEqual(ana.balance("Ana", date(2024, 3, 30)), 18)
        self.assertEqual(ana.balance("Ana", date(2024, 3, 31)), 22)
        self.assertEqual(ana.balance("Ana", date(2024, 4, 1)), 12)
        ana.book("Ana", date(2025, 3, 31), date(2025, 4, 1))
        self.assertEqual(ana.balance("Ana", date(2025, 3, 31)), 20)
        self.assertEqual(ana.balance("Ana", date(2025, 4, 1)), 10)

    def test_leave_over_the_end_of_a_year(self):
        ana = office(yearly=48, carry=6)
        ana.book("Ana", date(2023, 12, 28), date(2024, 1, 3), from_noon=True, until_noon=True)
        self.assertEqual(ana.balance("Ana", date(2023, 12, 31)), 45)
        self.assertEqual(ana.balance("Ana", date(2024, 1, 3)), 3)
        with self.assertRaises(LeaveError):
            ana.book("Ana", date(2024, 1, 4), date(2024, 1, 5))

    def test_a_change_in_the_past(self):
        ana = office(yearly=48, carry=100)
        autumn = ana.book("Ana", date(2023, 11, 6), date(2023, 11, 10))
        self.assertEqual(ana.balance("Ana", date(2025, 1, 15)), 48)
        self.assertEqual(ana.balance("Ana", date(2024, 1, 15)), 38)
        ana.cancel(autumn.id)
        self.assertEqual(ana.balance("Ana", date(2024, 1, 15)), 48)
        ana.book("Ana", date(2023, 11, 6), date(2023, 11, 6))
        self.assertEqual(ana.balance("Ana", date(2024, 1, 15)), 46)
        ana.book("Ana", date(2024, 2, 5), date(2024, 2, 5))
        ana.book("Ana", date(2024, 6, 5), date(2024, 6, 5))
        self.assertEqual(ana.balance("Ana", date(2025, 1, 15)), 46)

    def test_statement(self):
        ana = office(yearly=50, carry=10)
        ana.book("Ana", date(2024, 2, 29), date(2024, 3, 1), from_noon=True)
        ana.book("Ana", date(2024, 3, 29), date(2024, 4, 2))
        self.assertEqual(
            ana.statement("Ana", 2024),
            [
                (1, 4, 0, 0, 14), (2, 4, 1, 0, 17), (3, 4, 4, 0, 17), (4, 4, 4, 5, 12),
                (5, 4, 0, 0, 16), (6, 5, 0, 0, 21), (7, 4, 0, 0, 25), (8, 4, 0, 0, 29),
                (9, 4, 0, 0, 33), (10, 4, 0, 0, 37), (11, 4, 0, 0, 41), (12, 5, 0, 0, 46),
            ],
        )

    def test_statement_when_more_than_the_carried_is_taken(self):
        ana = office(yearly=48, carry=2)
        ana.book("Ana", date(2024, 3, 4), date(2024, 3, 6))
        rows = ana.statement("Ana", 2024)
        self.assertEqual(rows[2:4], [(3, 4, 6, 0, 8), (4, 4, 0, 0, 12)])

    def test_statement_of_an_unusual_year(self):
        ana = office(yearly=24, first=date(2023, 3, 1), last=date(2023, 11, 29))
        rows = ana.statement("Ana", 2023)
        self.assertEqual([row[0] for row in rows], list(range(1, 13)))
        self.assertEqual([row[1] for row in rows], [0, 0] + [2] * 8 + [0, 0])
        self.assertEqual([row[4] for row in rows], [0, 0, 2, 4, 6, 8, 10, 12, 14, 16, 16, 16])
        for question in (("Ana", 2022), ("Bob", 2023)):
            with self.assertRaises(LeaveError):
                ana.statement(*question)


if __name__ == "__main__":
    unittest.main()
