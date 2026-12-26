import unittest
from datetime import date, timedelta

from schedule import Agenda, Occurrence, Rule, ScheduleError

FIRST, LAST = date(2023, 1, 1), date(2025, 12, 31)


def d(month, day, year=2024):
    return date(year, month, day)


class HiddenTest(unittest.TestCase):
    def setUp(self):
        self.agenda = Agenda()

    def dates(self, first=FIRST, last=LAST):
        return [found.date for found in self.agenda.between(first, last)]

    def pairs(self, event=None):
        """(date, original) of everything, or of one event."""
        found = self.agenda.between(FIRST, LAST)
        return [(o.date, o.original) for o in found if event in (None, o.event_id)]

    def test_every_second_week(self):
        # 1 May 2024 is a Wednesday: the Monday of its week is over.
        self.agenda.add("choir", Rule(d(5, 1), "weekly", every=2, weekdays=(2, 0), count=5))
        self.assertEqual(self.dates(), [d(5, 1), d(5, 13), d(5, 15), d(5, 27), d(5, 29)])

    def test_a_start_that_is_not_on_a_weekday_of_the_rule(self):
        # A Sunday: nothing is left of the first week.
        self.agenda.add("market", Rule(d(5, 5), "weekly", every=3, weekdays=(1, 5), until=d(6, 11)))
        self.assertEqual(self.dates(), [d(5, 21), d(5, 25), d(6, 11)])

    def test_short_months(self):
        self.agenda.add("rent", Rule(d(12, 31, 2022), "monthly", count=6))
        self.assertEqual(
            self.dates(),
            [d(1, 31, 2023), d(2, 28, 2023), d(3, 31, 2023), d(4, 30, 2023), d(5, 31, 2023)],
        )

    def test_a_day_after_a_short_first_month(self):
        self.agenda.add("pay", Rule(d(2, 10), "monthly", every=2, day=30, count=3))
        self.assertEqual(self.dates(), [d(2, 29), d(4, 30), d(6, 30)])

    def test_moved_into_and_out_of_the_time_asked_for(self):
        run = self.agenda.add("run", Rule(d(5, 1), "weekly", count=4))
        self.agenda.move(run, d(5, 22), d(4, 20))
        self.agenda.move(run, d(5, 8), d(7, 1))
        self.assertEqual(self.agenda.between(d(4, 20), d(5, 8)), [
            Occurrence(run, "run", d(4, 20), d(5, 22)), Occurrence(run, "run", d(5, 1), d(5, 1)),
        ])
        self.assertEqual(self.agenda.between(d(7, 1), d(7, 1)),
                         [Occurrence(run, "run", d(7, 1), d(5, 8))])

    def test_which_dates_are_free(self):
        run = self.agenda.add("run", Rule(d(5, 1), "weekly", count=5))
        self.agenda.cancel(run, d(5, 8))
        self.agenda.move(run, d(5, 15), d(5, 8))
        self.agenda.move(run, d(5, 22), d(5, 15))
        self.agenda.move(run, d(5, 29), d(6, 9))
        before = self.pairs()
        for original, new in (
            (d(5, 15), d(5, 15)), (d(5, 1), d(5, 8)), (d(5, 22), d(6, 9)), (d(5, 15), d(5, 1)),
            (d(5, 8), d(5, 9)),
        ):
            with self.assertRaises(ScheduleError):
                self.agenda.move(run, original, new)
        self.assertEqual(self.pairs(), before)
        self.agenda.move(run, d(5, 22), d(5, 22))
        self.agenda.move(run, d(5, 15), d(5, 15))
        self.agenda.cancel(run, d(5, 29))
        self.agenda.move(run, d(5, 1), d(6, 9))
        self.assertEqual(
            self.pairs(), [(d(5, 15), d(5, 15)), (d(5, 22), d(5, 22)), (d(6, 9), d(5, 1))]
        )

    def split(self, rule, at):
        """Splits an event with exceptions on every side; nothing but id and title changes."""
        self.agenda = Agenda()
        old = self.agenda.add("old", rule)
        plain = [original for _, original in self.pairs()]
        at = plain[at]
        early = [found for found in plain if found < at]
        late = [found for found in plain if found > at]
        self.agenda.cancel(old, early[0])
        self.agenda.cancel(old, late[0])
        self.agenda.move(old, early[1], late[-1] + timedelta(days=200))
        self.agenda.move(old, late[1], early[0])
        before = self.agenda.between(FIRST, LAST)
        new = self.agenda.rename_from(old, at, "new")
        self.assertNotEqual(new, old)
        wanted = [
            Occurrence(*((new, "new") if o.original >= at else (old, "old")), o.date, o.original)
            for o in before
        ]
        self.assertEqual(self.agenda.between(FIRST, LAST), wanted)
        return old, new, early, late

    def test_a_split_changes_no_dates(self):
        end = d(4, 30)
        for rule, at in (
            (Rule(d(1, 1), "daily", every=3, count=9), 4),
            (Rule(d(1, 1), "daily", until=end), 31),
            (Rule(d(1, 3), "weekly", every=2, weekdays=(0, 2, 6), count=20), 6),
            (Rule(d(1, 3), "weekly", every=2, weekdays=(0, 2, 6), count=20, until=end), 7),
            (Rule(d(8, 31, 2023), "monthly", count=9), 6),
            (Rule(d(1, 15, 2023), "monthly", every=2, day=31, until=d(12, 31)), 5),
        ):
            with self.subTest(rule=rule, at=at):
                self.split(rule, at)

    def test_both_parts_can_be_changed(self):
        old, new, early, late = self.split(Rule(d(8, 31, 2023), "monthly", count=10), 6)
        for event, original in ((old, late[2]), (new, early[2]), (new, late[0]), (old, early[0])):
            with self.assertRaises(ScheduleError):
                self.agenda.cancel(event, original)
        self.agenda.move(new, late[1], late[1])
        self.agenda.cancel(old, early[2])
        before = self.pairs()
        third = self.agenda.rename_from(new, late[1], "newer")
        self.assertEqual(self.pairs(), before)
        self.assertEqual(self.pairs(third), [(d(4, 30), d(4, 30)), (d(5, 31), d(5, 31))])

    def test_renaming_from_the_first_date(self):
        run = self.agenda.add("run", Rule(d(5, 2), "weekly", weekdays=(0,), count=3))
        self.agenda.move(run, d(5, 6), d(5, 7))
        self.assertEqual(self.agenda.rename_from(run, d(5, 6), "walk"), run)
        self.assertEqual({o.title for o in self.agenda.between(FIRST, LAST)}, {"walk"})
        self.assertEqual(
            self.pairs(run),
            [(d(5, 7), d(5, 6)), (d(5, 13), d(5, 13)), (d(5, 20), d(5, 20))],
        )
        self.agenda.cancel(run, d(5, 13))
        for event, day in ((run, d(5, 13)), (run, d(5, 7)), (run, d(5, 27)), (run + 1, d(5, 6))):
            with self.assertRaises(ScheduleError):
                self.agenda.rename_from(event, day, "swim")

    def test_upcoming(self):
        b = self.agenda.add("b", Rule(d(5, 1), "weekly"))
        a = self.agenda.add("a", Rule(d(5, 1), "monthly", count=2))
        self.agenda.move(b, d(7, 31), d(5, 9))
        self.agenda.move(b, d(5, 8), d(5, 1, 2023))
        self.agenda.cancel(b, d(5, 15))
        self.assertEqual(self.agenda.upcoming(d(4, 30), 5), [
            Occurrence(a, "a", d(5, 1), d(5, 1)), Occurrence(b, "b", d(5, 1), d(5, 1)),
            Occurrence(b, "b", d(5, 9), d(7, 31)), Occurrence(b, "b", d(5, 22), d(5, 22)),
            Occurrence(b, "b", d(5, 29), d(5, 29)),
        ])
        self.assertEqual([o.date for o in self.agenda.upcoming(d(5, 1), 2)], [d(5, 9), d(5, 22)])
        self.assertEqual(self.agenda.upcoming(d(5, 1), 0), [])

    def test_upcoming_when_there_are_not_enough(self):
        self.assertEqual(self.agenda.upcoming(d(5, 1), 3), [])
        run = self.agenda.add("run", Rule(d(5, 1), "daily", every=400, count=4))
        self.agenda.move(run, d(5, 1), d(5, 1, 2040))
        found = self.agenda.upcoming(d(5, 2), 9)
        self.assertEqual(
            [o.date for o in found],
            [d(6, 5, 2025), d(7, 10, 2026), d(8, 14, 2027), d(5, 1, 2040)],
        )


if __name__ == "__main__":
    unittest.main()
