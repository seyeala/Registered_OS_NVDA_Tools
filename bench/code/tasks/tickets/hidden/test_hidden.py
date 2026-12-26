import unittest

from boxoffice import Early, Group, Office, Show, TicketError

DAY = 24 * 60
START = 30 * DAY


def office(*rules, price=2000, seats=20, limit=None):
    return Office([
        Show("Faust", START, {"stalls": seats, "box": 4}, {"stalls": price, "box": 5000},
             rules, limit),
        Show("Medea", START + DAY, {"stalls": 20}, {"stalls": 3000}),
    ])


def bought(where, count, now=0, show="Faust", category="stalls", customer=None):
    return where.buy(where.hold(show, category, count, now, customer).id, now)


class HiddenTest(unittest.TestCase):
    def refused(self, call, *args):
        with self.assertRaises(TicketError):
            call(*args)

    def test_a_hold_ends_at_the_very_minute(self):
        box = office(seats=2)
        hold = box.hold("Faust", "stalls", 2, 100)
        self.assertEqual(box.available("Faust", "stalls", 114), 0)
        self.assertEqual(box.available("Faust", "stalls", 115), 2)
        self.refused(box.buy, hold.id, 115)
        self.refused(box.release, hold.id, 115)
        other = box.hold("Faust", "stalls", 2, 115)
        self.assertEqual(box.buy(other.id, 129).count, 2)

    def test_the_price_is_that_of_the_hold(self):
        box = office(Early(10 * DAY, 25))
        last = box.hold("Faust", "stalls", 1, 20 * DAY)
        late = box.hold("Faust", "stalls", 1, 20 * DAY + 1)
        self.assertEqual(box.buy(last.id, 20 * DAY + 10).total, 1500)
        self.assertEqual(box.buy(late.id, 20 * DAY + 10).total, 2000)

    def test_only_the_best_rule(self):
        for rules in (
            (Early(DAY, 10), Group(3, 20), Group(6, 5)),
            (Group(6, 5), Group(3, 20), Early(DAY, 10)),
        ):
            box = office(*rules)
            self.assertEqual(bought(box, 6).total, 9600)
            self.assertEqual(bought(box, 2).total, 3600)
            self.assertEqual(bought(box, 6, START - 1).total, 9600)
            self.assertEqual(bought(box, 2, START - 1).total, 4000)

    def test_rounding(self):
        for price, count, percent, wanted in (
            (5, 1, 10, 5), (5, 1, 50, 3), (5, 3, 50, 8), (333, 3, 10, 899),
            (1005, 7, 15, 5980), (25, 1, 50, 13), (199, 10, 33, 1333),
        ):
            box = office(Group(1, percent), price=price)
            self.assertEqual(bought(box, count).total, wanted)

    def test_all_tickets_together_are_worth_the_total(self):
        box = office(Group(3, 1), price=3367)  # 3 * 3367 less 1 percent: 9999.99, so 10000
        order = bought(box, 3)
        self.assertEqual(order.total, 10000)
        self.assertEqual([box.give_back(order.id, 1, 5) for _ in range(3)], [3333, 3333, 3334])
        order = bought(box, 3)
        self.assertEqual(box.give_back(order.id, 2, 5), 6666)
        self.assertEqual(box.give_back(order.id, 1, 25 * DAY), 1667)
        self.assertEqual(box.order(order.id).returned, 3)
        self.refused(box.give_back, order.id, 1, 25 * DAY)

    def test_when_what_is_paid_back(self):
        box = office()
        order = bought(box, 6)
        for now, wanted in (
            (START - 7 * DAY, 2000), (START - 7 * DAY + 1, 1000), (START - DAY, 1000),
            (START - DAY + 1, 0), (START - 1, 0),
        ):
            self.assertEqual(box.give_back(order.id, 1, now), wanted)
        self.assertEqual(box.available("Faust", "stalls", START - 1), 19)
        self.refused(box.give_back, order.id, 1, START)

    def test_nothing_from_the_minute_of_the_start(self):
        box = office()
        hold = box.hold("Faust", "stalls", 1, START - 1)
        self.refused(box.buy, hold.id, START)
        self.refused(box.hold, "Faust", "stalls", 1, START)
        box.hold("Medea", "stalls", 1, START)

    def test_limit(self):
        box = office(limit=4)
        bought(box, 2, customer="Ann")
        box.hold("Faust", "box", 1, 0, "Ann")
        self.refused(box.hold, "Faust", "stalls", 2, 0, "Ann")
        self.refused(box.hold, "Faust", "stalls", 1, 0)
        self.assertEqual(box.available("Faust", "stalls", 0), 18)
        box.hold("Faust", "stalls", 4, 0, customer="Bob")
        box.hold("Faust", "stalls", 1, 0, "Ann")
        self.refused(box.hold, "Faust", "stalls", 1, 14, "Ann")
        box.hold("Medea", "stalls", 9, 14, "Ann")
        box.hold("Medea", "stalls", 9, 14)

    def test_what_no_longer_counts_for_the_limit(self):
        box = office(limit=4)
        order = bought(box, 3, customer="Ann")
        hold = box.hold("Faust", "stalls", 1, 0, "Ann")
        box.release(hold.id, 1)
        box.hold("Faust", "stalls", 1, 1, "Ann")
        self.refused(box.hold, "Faust", "stalls", 1, 15, "Ann")
        box.give_back(order.id, 2, 16)
        self.refused(box.hold, "Faust", "stalls", 4, 16, "Ann")
        box.hold("Faust", "stalls", 3, 16, "Ann")

    def test_exchange(self):
        box = office(Group(3, 1), Early(START - 10, 10), price=3367, limit=6)
        order = bought(box, 3, 100, customer="Ann")
        self.assertEqual(order.total, 10000)
        self.assertEqual(box.give_back(order.id, 1, 100), 3333)
        now = START - 5
        hold = box.hold("Medea", "stalls", 4, now, "Ann")
        new, pay = box.exchange(order.id, hold.id, now)
        self.assertEqual((new.show, new.count, new.total, pay), ("Medea", 4, 12000, 5333))
        self.assertEqual(box.order(new.id), new)
        self.assertEqual(box.order(order.id).returned, 3)
        self.assertEqual(box.available("Faust", "stalls", now), 20)
        self.assertEqual(box.available("Medea", "stalls", now), 16)
        self.refused(box.buy, hold.id, now)
        # The new order is one like any other, and belongs to Ann.
        self.assertEqual(box.give_back(new.id, 1, now), 1500)
        self.refused(box.exchange, new.id, box.hold("Medea", "stalls", 1, now).id, now)

    def test_exchange_for_something_cheaper(self):
        box = office(Early(20 * DAY, 50), limit=5)
        order = bought(box, 3, 10 * DAY + 1, category="box", customer="Ann")
        hold = box.hold("Faust", "stalls", 2, 10 * DAY + 1, "Ann")
        new, pay = box.exchange(order.id, hold.id, 10 * DAY + 2)
        self.assertEqual((new.total, pay), (4000, 0))
        self.assertEqual(box.give_back(new.id, 2, 10 * DAY + 2), 4000)
        box.hold("Faust", "stalls", 5, 10 * DAY + 2, "Ann")
        box = office(Early(START, 50))
        order, hold = bought(box, 1), box.hold("Faust", "stalls", 2, 0)
        self.assertEqual(box.exchange(order.id, hold.id, 9)[1], 1000)

    def test_a_refused_exchange_changes_nothing(self):
        box = office()
        order = bought(box, 2, customer="Ann")
        gone = bought(box, 1, customer="Ann")
        box.give_back(gone.id, 1, 0)
        old = box.hold("Medea", "stalls", 1, START - 15, "Ann")
        now = START - 14
        hold = box.hold("Medea", "stalls", 1, now, "Ann")
        for args in (
            (gone.id, hold.id, now),
            (order.id, box.hold("Medea", "stalls", 1, now, "Bob").id, now),
            (order.id, box.hold("Medea", "stalls", 1, now).id, now),
            (order.id, 999, now),
            (999, hold.id, now),
            (order.id, hold.id, START),
        ):
            self.refused(box.exchange, *args)
            self.assertEqual(box.order(order.id), order)
        self.refused(box.buy, old.id, START)
        self.assertEqual(box.buy(hold.id, START).total, 3000)
        # Neither may the show of the hold have started.
        soon = Office([
            Show("A", 100, {"x": 5}, {"x": 10}), Show("B", 50, {"x": 5}, {"x": 10}),
        ])
        other = soon.buy(soon.hold("A", "x", 2, 40).id, 40)
        late = soon.hold("B", "x", 1, 40)
        self.refused(soon.exchange, other.id, late.id, 50)
        self.assertEqual(soon.order(other.id).returned, 0)


if __name__ == "__main__":
    unittest.main()
