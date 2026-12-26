import unittest

from tariff import Band, Line, Tariff, TariffError, Tier, Usage, make_bill

HOUR = 60
DAY = 24 * HOUR


class BillingTest(unittest.TestCase):
    def test_tiers(self):
        tariff = Tariff("plain", (Tier(1000, 20), Tier(None, 30)), daily=10)
        bill = make_bill(tariff, [Usage(0, 60, 600), Usage(60, 120, 1400)], 30)
        self.assertEqual(bill.lines, (Line("base", 1, 1000, 20), Line("base", 2, 1000, 30)))
        self.assertEqual((bill.standing, bill.topup, bill.total), (300, 0, 350))

    def test_a_band_by_day(self):
        tariff = Tariff("noon", (Tier(None, 100),), (Band("noon", 12 * HOUR, 14 * HOUR, 50),))
        bill = make_bill(tariff, [Usage(11 * HOUR, 13 * HOUR, 2000)], 30)
        self.assertEqual(bill.lines, (Line("base", 1, 1000, 100), Line("noon", 1, 1000, 150)))

    def test_a_band_by_night(self):
        tariff = Tariff("night", (Tier(None, 100),), (Band("night", 22 * HOUR, 6 * HOUR, -50),))
        bill = make_bill(tariff, [Usage(DAY + 21 * HOUR, 2 * DAY + 7 * HOUR, 10_000)], 30)
        self.assertEqual(bill.lines, (Line("base", 1, 2000, 200), Line("night", 1, 8000, 400)))

    def test_the_minimum(self):
        tariff = Tariff("small", (Tier(None, 20),), minimum=500)
        self.assertEqual(make_bill(tariff, [Usage(0, 60, 5000)], 30).topup, 400)

    def test_outside_the_month(self):
        with self.assertRaises(TariffError):
            make_bill(Tariff("plain", (Tier(None, 20),)), [Usage(0, DAY + 1, 10)], 1)


if __name__ == "__main__":
    unittest.main()
