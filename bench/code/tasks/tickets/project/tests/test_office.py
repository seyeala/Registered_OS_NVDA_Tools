import unittest

from boxoffice import Early, Group, Office, Show, TicketError

DAY = 24 * 60


class OfficeTest(unittest.TestCase):
    def setUp(self):
        self.office = Office([
            Show("Faust", 30 * DAY, {"stalls": 10, "box": 2}, {"stalls": 2000, "box": 5000}),
            Show("Medea", 30 * DAY, {"stalls": 10}, {"stalls": 2000},
                 (Early(20 * DAY, 10), Group(8, 20))),
        ])

    def test_hold_and_buy(self):
        hold = self.office.hold("Faust", "stalls", 3, 0)
        self.assertEqual(self.office.available("Faust", "stalls", 5), 7)
        order = self.office.buy(hold.id, 5)
        self.assertEqual((order.count, order.total), (3, 6000))
        self.assertEqual(self.office.available("Faust", "stalls", 60), 7)
        with self.assertRaises(TicketError):
            self.office.buy(hold.id, 6)

    def test_a_hold_expires(self):
        hold = self.office.hold("Faust", "box", 2, 0)
        with self.assertRaises(TicketError):
            self.office.hold("Faust", "box", 1, 10)
        self.assertEqual(self.office.available("Faust", "box", 20), 2)
        with self.assertRaises(TicketError):
            self.office.buy(hold.id, 20)

    def test_reductions(self):
        early = self.office.hold("Medea", "stalls", 2, 0)
        self.assertEqual(self.office.buy(early.id, 1).total, 3600)
        group = self.office.hold("Medea", "stalls", 8, 15 * DAY)
        self.assertEqual(self.office.buy(group.id, 15 * DAY).total, 12800)

    def test_giving_back(self):
        order = self.office.buy(self.office.hold("Faust", "stalls", 4, 0).id, 0)
        self.assertEqual(self.office.give_back(order.id, 1, 10 * DAY), 2000)
        self.assertEqual(self.office.give_back(order.id, 2, 25 * DAY), 2000)
        self.assertEqual(self.office.available("Faust", "stalls", 25 * DAY), 9)
        with self.assertRaises(TicketError):
            self.office.give_back(order.id, 2, 25 * DAY)

    def test_nothing_after_the_start(self):
        with self.assertRaises(TicketError):
            self.office.hold("Faust", "stalls", 1, 31 * DAY)


if __name__ == "__main__":
    unittest.main()
