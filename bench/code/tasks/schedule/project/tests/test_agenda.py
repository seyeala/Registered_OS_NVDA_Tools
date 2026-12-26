import unittest
from datetime import date

from schedule import Agenda, Occurrence, Rule, ScheduleError


class AgendaTest(unittest.TestCase):
    def setUp(self):
        self.agenda = Agenda()

    def dates(self, first, last):
        return [found.date for found in self.agenda.between(first, last)]

    def test_daily(self):
        self.agenda.add("water", Rule(date(2024, 5, 30), "daily", every=2, count=3))
        self.assertEqual(
            self.dates(date(2024, 5, 1), date(2024, 6, 30)),
            [date(2024, 5, 30), date(2024, 6, 1), date(2024, 6, 3)],
        )

    def test_weekly(self):
        # 1 May 2024 is a Wednesday.
        self.agenda.add("run", Rule(date(2024, 5, 1), "weekly", weekdays=(0, 2)))
        self.assertEqual(
            self.dates(date(2024, 5, 1), date(2024, 5, 13)),
            [date(2024, 5, 1), date(2024, 5, 6), date(2024, 5, 8), date(2024, 5, 13)],
        )

    def test_monthly(self):
        self.agenda.add("club", Rule(date(2024, 1, 20), "monthly", day=5, until=date(2024, 4, 5)))
        self.assertEqual(
            self.dates(date(2024, 1, 1), date(2024, 12, 31)),
            [date(2024, 2, 5), date(2024, 3, 5), date(2024, 4, 5)],
        )

    def test_exceptions(self):
        run = self.agenda.add("run", Rule(date(2024, 5, 1), "weekly", count=3))
        self.agenda.cancel(run, date(2024, 5, 8))
        self.agenda.move(run, date(2024, 5, 15), date(2024, 5, 16))
        self.assertEqual(self.agenda.between(date(2024, 5, 1), date(2024, 5, 31)), [
            Occurrence(run, "run", date(2024, 5, 1), date(2024, 5, 1)),
            Occurrence(run, "run", date(2024, 5, 16), date(2024, 5, 15)),
        ])

    def test_refused(self):
        run = self.agenda.add("run", Rule(date(2024, 5, 1), "weekly"))
        with self.assertRaises(ScheduleError):
            self.agenda.move(run, date(2024, 5, 8), date(2024, 5, 15))
        with self.assertRaises(ScheduleError):
            self.agenda.cancel(run, date(2024, 5, 2))
        with self.assertRaises(ScheduleError):
            self.agenda.cancel(run + 1, date(2024, 5, 1))


if __name__ == "__main__":
    unittest.main()
