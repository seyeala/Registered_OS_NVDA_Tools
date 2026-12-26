import unittest

from tariff import Band, Line, Tariff, TariffError, Tier, Usage, make_bill
import tariff as package

HOUR = 60
DAY = 24 * HOUR
FLAT = (Tier(None, 100),)
WORKDAYS = (0, 1, 2, 3, 4)


def make_bills(*args):
    return package.make_bills(*args)


def seen(bill):
    return [(line.band, line.tier, line.energy, line.cents) for line in bill.lines]


class HiddenTest(unittest.TestCase):
    def test_a_night_belongs_to_the_day_it_began(self):
        night = Tariff("t1", FLAT, (Band("night", 22 * HOUR, 6 * HOUR, -50, WORKDAYS),))
        for day, cheap in ((0, False), (1, True), (5, True), (6, False), (7, False), (8, True)):
            bill = make_bill(night, [Usage(day * DAY + HOUR, day * DAY + 2 * HOUR, 1000)], 30)
            expected = ("night", 1, 1000, 50) if cheap else ("base", 1, 1000, 100)
            self.assertEqual(seen(bill), [expected], day)
        sunday = Tariff("t2", FLAT, (Band("night", 22 * HOUR, 6 * HOUR, -50, (6,)),))
        self.assertEqual(
            seen(make_bill(sunday, [Usage(0, 12 * HOUR, 12_000)], 30)),
            [("base", 1, 6000, 600), ("night", 1, 6000, 300)],
        )

    def test_tiers_fill_in_order_of_time(self):
        tariff = Tariff(
            "t3", (Tier(1000, 10), Tier(None, 40)), (Band("peak", 12 * HOUR, 24 * HOUR, 100),)
        )
        usages = [Usage(13 * HOUR, 14 * HOUR, 1000), Usage(0, HOUR, 1000)]
        bill = make_bill(tariff, usages, 30)
        self.assertEqual(seen(bill), [("base", 1, 1000, 10), ("peak", 2, 1000, 80)])
        self.assertEqual(usages[0].energy, 1000)
        self.assertEqual(usages[0].start, 13 * HOUR)

    def test_half_a_cent_goes_up(self):
        tariff = Tariff("t4", (Tier(None, 1),))
        for energy, cents in ((499, 0), (500, 1), (1500, 2), (2500, 3), (2499, 2)):
            bill = make_bill(tariff, [Usage(0, HOUR, energy)], 30)
            self.assertEqual(bill.total, cents, energy)

    def test_a_line_is_rounded_once(self):
        tariff = Tariff("t5", (Tier(None, 1),))
        usages = [Usage(hour * HOUR, hour * HOUR + 30, 400) for hour in range(10)]
        self.assertEqual(make_bill(tariff, usages, 30).lines, (Line("base", 1, 4000, 4),))
        usages = [Usage(hour * HOUR, hour * HOUR + 30, 600) for hour in range(10)]
        self.assertEqual(make_bill(tariff, usages, 30).total, 6)

    def test_the_minimum_is_about_the_lines(self):
        tariff = Tariff("t6", FLAT, daily=10, minimum=250)
        bill = make_bill(tariff, [Usage(0, HOUR, 1000)], 30)
        self.assertEqual((bill.standing, bill.topup, bill.total), (300, 150, 550))
        self.assertEqual(make_bill(tariff, [], 30).total, 550)
        self.assertEqual(make_bill(tariff, [Usage(0, HOUR, 2600)], 30).topup, 0)

    def test_tariffs_may_share_a_name(self):
        usage = [Usage(0, HOUR, 1000)]
        first = Tariff("same", FLAT, (Band("early", 0, 6 * HOUR, 10),))
        second = Tariff("same", FLAT, (Band("early", 0, 6 * HOUR, 20),))
        totals = [make_bill(tariff, usage, 30).total for tariff in (first, second, first)]
        self.assertEqual(totals, [110, 120, 110])

    def test_a_change_divides_a_usage_and_keeps_the_tiers(self):
        old = Tariff("t7", (Tier(5000, 10), Tier(None, 20)), daily=3)
        new = Tariff("t7", (Tier(4000, 100), Tier(8000, 200), Tier(None, 300)), daily=5)
        usages = [Usage(12 * DAY, 13 * DAY, 3000), Usage(9 * DAY + 22 * HOUR, 10 * DAY + 4 * HOUR, 9000)]
        before, after = make_bills(old, new, 10, usages, 30)
        self.assertEqual(seen(before), [("base", 1, 3000, 30)])
        self.assertEqual(
            seen(after), [("base", 1, 1000, 100), ("base", 2, 4000, 800), ("base", 3, 4000, 1200)]
        )
        self.assertEqual((before.standing, after.standing), (30, 100))

    def test_a_change_during_a_night(self):
        old = Tariff("t8", FLAT, (Band("night", 22 * HOUR, 6 * HOUR, -50, (4,)),))
        new = Tariff("t8", FLAT, (Band("night", 23 * HOUR, 2 * HOUR, -20, (4,)),))
        before, after = make_bills(old, new, 5, [Usage(5 * DAY - 3 * HOUR, 5 * DAY + 3 * HOUR, 6000)], 30)
        self.assertEqual(seen(before), [("base", 1, 1000, 100), ("night", 1, 2000, 100)])
        self.assertEqual(seen(after), [("base", 1, 1000, 100), ("night", 1, 2000, 160)])

    def test_a_change_shares_the_minimum(self):
        old = Tariff("t9", FLAT, daily=1, minimum=101)
        new = Tariff("t9", FLAT, daily=2, minimum=300)
        before, after = make_bills(old, new, 15, [Usage(20 * DAY, 21 * DAY, 1000)], 30)
        self.assertEqual((seen(before), before.topup, before.total), ([], 51, 66))
        self.assertEqual((after.topup, after.total), (50, 180))

    def test_a_change_at_the_ends_of_the_month(self):
        old = Tariff("t10", FLAT, daily=1, minimum=300)
        new = Tariff("t10", (Tier(500, 10), Tier(None, 20)), daily=2, minimum=30)
        usages = [Usage(29 * DAY, 30 * DAY, 1000), Usage(0, HOUR, 1000)]
        for day in (0, 30):
            before, after = make_bills(old, new, day, usages, 30)
            unused, whole, tariff = (before, after, new) if day == 0 else (after, before, old)
            self.assertEqual((seen(unused), unused.total), ([], 0))
            self.assertEqual(whole, make_bill(tariff, usages, 30))

    def test_bad_changes(self):
        tariff = Tariff("t11", FLAT)
        for day in (-1, 31):
            with self.assertRaises(TariffError):
                make_bills(tariff, tariff, day, [], 30)
        for usage in (Usage(-1, 5, 1), Usage(30 * DAY - 1, 30 * DAY + 1, 1)):
            with self.assertRaises(TariffError):
                make_bills(tariff, tariff, 10, [usage], 30)


if __name__ == "__main__":
    unittest.main()
