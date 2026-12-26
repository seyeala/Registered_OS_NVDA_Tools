import unittest

from stock import StockError, Warehouse


def filled(*lots):
    """A warehouse with (lot, quantity, day, expires) of milk."""
    house = Warehouse()
    for lot, quantity, day, expires in lots:
        house.receive(lot, "milk", quantity, day, expires)
    return house


class HiddenTest(unittest.TestCase):
    def test_what_is_refused_changes_nothing(self):
        house = filled(("A", 5, 1, 9), ("B", 5, 1, None))
        house.reserve("one", "milk", 3, 1, 5)
        for call in (
            lambda: house.pick("milk", 8, 2),
            lambda: house.pick("milk", 0, 2),
            lambda: house.reserve("two", "milk", 8, 2, 5),
            lambda: house.reserve("one", "milk", 1, 2, 5),
            lambda: house.reserve("two", "milk", 1, 2, 1),
            lambda: house.ship("one", 2, 4),
            lambda: house.ship("one", 2, 0),
            lambda: house.ship("two", 2),
        ):
            with self.assertRaises(StockError):
                call()
            self.assertEqual(house.on_shelf("milk"), [("A", 5), ("B", 5)])
            self.assertEqual(house.held("one", 2), [("A", 3)])
            self.assertEqual(house.available("milk", 2), 7)

    def test_the_last_good_day(self):
        house = filled(("A", 5, 1, 9), ("B", 5, 1, 10))
        self.assertEqual([house.available("milk", 7, keep) for keep in (2, 3, 4)], [10, 5, 0])
        self.assertEqual(house.pick("milk", 1, 9), [("A", 1)])
        self.assertEqual(house.pick("milk", 1, 9, keep=1), [("B", 1)])
        self.assertEqual(house.available("milk", 10), 4)

    def test_pick_order_of_equal_lots(self):
        house = filled(("D", 1, 1, 9), ("C", 1, 2, 9), ("B", 1, 2, 9), ("A", 1, 4, 9))
        house.receive("Z", "milk", 1, 5)
        house.receive("Y", "milk", 1, 6)
        house.receive("D", "milk", 1, 7, 9)
        self.assertEqual([lot for lot, _ in house.on_shelf("milk")], list("DBCAZY"))
        self.assertEqual(
            house.pick("milk", 7, 8), [("D", 2), ("B", 1), ("C", 1), ("A", 1), ("Z", 1), ("Y", 1)]
        )

    def test_reserved_goods_stay_good(self):
        house = filled(("A", 5, 1, 4), ("B", 5, 1, 6), ("C", 5, 1, None))
        house.reserve("one", "milk", 7, 2, 6)
        self.assertEqual(house.held("one", 2), [("B", 5), ("C", 2)])
        with self.assertRaises(StockError):
            house.reserve("two", "milk", 4, 2, 5)
        self.assertEqual(house.available("milk", 2), 8)
        self.assertEqual(house.ship("one", 6), [("B", 5), ("C", 2)])

    def test_a_reservation_that_is_over(self):
        house = filled(("A", 5, 1, None))
        house.reserve("one", "milk", 5, 1, 3)
        self.assertEqual(house.available("milk", 3), 0)
        self.assertEqual(house.available("milk", 4), 5)
        house.reserve("one", "milk", 5, 4, 6)
        with self.assertRaises(StockError):
            house.pick("milk", 1, 6)
        self.assertEqual(house.pick("milk", 2, 7), [("A", 2)])
        with self.assertRaises(StockError):
            house.release("one", 7)

    def test_a_part_is_shipped(self):
        house = filled(("A", 5, 1, 9), ("B", 5, 1, None))
        house.reserve("one", "milk", 7, 1, 5)
        self.assertEqual(house.ship("one", 2, 3), [("A", 3)])
        self.assertEqual(house.held("one", 2), [("A", 2), ("B", 2)])
        self.assertEqual((house.available("milk", 2), house.on_shelf("milk")), (3, [("A", 2), ("B", 5)]))
        self.assertEqual(house.ship("one", 3, 3), [("A", 2), ("B", 1)])
        self.assertEqual(house.ship("one", 4), [("B", 1)])
        with self.assertRaises(StockError):
            house.held("one", 4)
        house.reserve("one", "milk", 3, 4, 5)

    def test_count_without_loss(self):
        house = filled(("A", 5, 1, 9))
        house.reserve("one", "milk", 3, 1, 5)
        self.assertEqual(house.count("A", 3, 2), [])
        self.assertEqual((house.available("milk", 2), house.held("one", 2)), (0, [("A", 3)]))
        self.assertEqual(house.count("A", 8, 2), [])
        self.assertEqual(house.available("milk", 2), 5)
        for lot, quantity in (("B", 1), ("A", -1)):
            with self.assertRaises(StockError):
                house.count(lot, quantity, 2)
        self.assertEqual(house.on_shelf("milk"), [("A", 8)])

    def test_count_takes_from_the_last(self):
        house = filled(("A", 9, 1, 9))
        for ref in ("z", "y", "x"):
            house.reserve(ref, "milk", 3, 1, 5)
        self.assertEqual(house.count("A", 4, 2), [("y", 2), ("x", 3)])
        self.assertEqual((house.held("z", 2), house.held("y", 2)), ([("A", 3)], [("A", 1)]))
        with self.assertRaises(StockError):
            house.held("x", 2)
        house.count("A", 9, 2)
        house.reserve("x", "milk", 5, 2, 5)
        self.assertEqual(house.count("A", 0, 3), [("z", 3), ("y", 1), ("x", 5)])
        self.assertEqual((house.on_shelf("milk"), house.available("milk", 3)), ([], 0))

    def test_count_finds_other_lots(self):
        house = filled(("B", 6, 1, 8), ("C", 4, 1, 9), ("A", 3, 1, 6), ("D", 1, 1, None))
        house.reserve("one", "milk", 3, 1, 8)
        house.reserve("two", "milk", 5, 1, 7)
        self.assertEqual(house.held("two", 1), [("B", 3), ("C", 2)])
        self.assertEqual(house.count("B", 1, 2), [("two", 2)])
        self.assertEqual(house.held("one", 2), [("B", 1), ("C", 2)])
        self.assertEqual(house.held("two", 2), [("C", 2), ("D", 1)])
        self.assertEqual(house.available("milk", 2), 3)

    def test_count_finds_earlier_lots(self):
        house = filled(("M", 4, 1, 9))
        house.reserve("one", "milk", 4, 1, 5)
        house.receive("K", "milk", 2, 2, 5)
        house.receive("J", "milk", 2, 2, 4)
        house.receive("L", "eggs", 9, 2, 5)
        self.assertEqual(house.count("M", 2, 3), [])
        self.assertEqual(house.held("one", 3), [("K", 2), ("M", 2)])
        self.assertEqual(house.ship("one", 3, 3), [("K", 2), ("M", 1)])
        self.assertEqual(house.on_shelf("milk"), [("J", 2), ("M", 1)])

    def test_count_finds_more_in_a_lot_held_already(self):
        house = filled(("A", 2, 1, 8), ("B", 6, 1, 9))
        house.reserve("one", "milk", 4, 1, 5)
        self.assertEqual(house.count("A", 0, 2), [])
        self.assertEqual(house.held("one", 2), [("B", 4)])
        self.assertEqual(house.available("milk", 2), 2)

    def test_count_forgets_what_is_over(self):
        house = filled(("A", 6, 1, None))
        house.reserve("one", "milk", 3, 1, 9)
        house.reserve("two", "milk", 3, 1, 3)
        self.assertEqual(house.count("A", 3, 4), [])
        self.assertEqual(house.held("one", 4), [("A", 3)])

    def test_a_reservation_keeps_its_place(self):
        house = filled(("A", 8, 1, 9))
        house.reserve("one", "milk", 4, 1, 5)
        house.reserve("two", "milk", 4, 1, 5)
        house.ship("one", 1, 1)
        self.assertEqual(house.count("A", 5, 1), [("two", 2)])
        self.assertEqual(house.held("one", 1), [("A", 3)])
        house.release("one", 1)
        house.reserve("one", "milk", 3, 1, 5)
        self.assertEqual(house.count("A", 4, 1), [("one", 1)])


if __name__ == "__main__":
    unittest.main()
