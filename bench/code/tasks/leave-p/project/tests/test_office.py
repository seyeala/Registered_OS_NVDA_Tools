import unittest
from datetime import date

from leave import Holidays, LeaveError, Office, Person


class OfficeTest(unittest.TestCase):
    def setUp(self):
        # 2 January 2023 is a Monday.
        self.office = Office(
            [Person("Ana", 48, date(2023, 1, 1)), Person("Ben", 24, date(2023, 3, 10))],
            Holidays([date(2023, 5, 1)], [date(2023, 12, 22)]),
        )

    def test_leave_is_earned_by_the_month(self):
        self.assertEqual(self.office.balance("Ana", date(2023, 1, 30)), 0)
        self.assertEqual(self.office.balance("Ana", date(2023, 1, 31)), 4)
        self.assertEqual(self.office.balance("Ana", date(2023, 12, 31)), 48)
        self.assertEqual(self.office.balance("Ben", date(2023, 4, 30)), 2)

    def test_free_days_cost_nothing(self):
        self.office.book("Ana", date(2023, 4, 28), date(2023, 5, 2))
        self.assertEqual(self.office.balance("Ana", date(2023, 5, 31)), 16)

    def test_half_days(self):
        self.office.book("Ana", date(2023, 6, 6), date(2023, 6, 7), from_noon=True)
        self.office.book("Ana", date(2023, 6, 8), date(2023, 6, 8), until_noon=True)
        self.office.book("Ana", date(2023, 6, 8), date(2023, 6, 8), from_noon=True)
        self.assertEqual(self.office.balance("Ana", date(2023, 6, 30)), 19)

    def test_too_much_is_refused(self):
        with self.assertRaises(LeaveError):
            self.office.book("Ana", date(2023, 3, 6), date(2023, 3, 13))
        self.office.book("Ana", date(2023, 3, 6), date(2023, 3, 9))

    def test_overlapping_leave_is_refused(self):
        self.office.book("Ana", date(2023, 6, 6), date(2023, 6, 7))
        with self.assertRaises(LeaveError):
            self.office.book("Ana", date(2023, 6, 7), date(2023, 6, 8))

    def test_only_some_is_carried_over(self):
        self.assertEqual(self.office.balance("Ana", date(2024, 1, 1)), 10)
        self.assertEqual(self.office.balance("Ana", date(2024, 4, 30)), 16)

    def test_cancel(self):
        leave = self.office.book("Ana", date(2023, 6, 6), date(2023, 6, 7))
        self.office.cancel(leave.id)
        self.assertEqual(self.office.balance("Ana", date(2023, 6, 30)), 24)
        with self.assertRaises(LeaveError):
            self.office.cancel(leave.id)


if __name__ == "__main__":
    unittest.main()
