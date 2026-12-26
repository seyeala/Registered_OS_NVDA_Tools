import unittest

from stock import StockError, Warehouse


class WarehouseTest(unittest.TestCase):
    def setUp(self):
        self.house = Warehouse()
        self.house.receive("A", "milk", 10, 1, expires=20)
        self.house.receive("B", "milk", 10, 1, expires=15)
        self.house.receive("C", "milk", 10, 1)

    def test_first_expired_first_out(self):
        self.assertEqual(self.house.pick("milk", 25, 2), [("B", 10), ("A", 10), ("C", 5)])
        self.assertEqual(self.house.on_shelf("milk"), [("C", 5)])

    def test_expired_lots_are_not_picked(self):
        self.assertEqual(self.house.available("milk", 16), 20)
        self.assertEqual(self.house.available("milk", 10, keep=7), 20)

    def test_not_enough(self):
        with self.assertRaises(StockError):
            self.house.pick("milk", 31, 2)

    def test_reserve_and_ship(self):
        self.house.reserve("order", "milk", 12, 2, until=5)
        self.assertEqual(self.house.available("milk", 2), 18)
        self.assertEqual(self.house.held("order", 3), [("B", 10), ("A", 2)])
        self.assertEqual(self.house.ship("order", 5), [("B", 10), ("A", 2)])
        with self.assertRaises(StockError):
            self.house.ship("order", 5)

    def test_release(self):
        self.house.reserve("order", "milk", 12, 2, until=5)
        self.house.release("order", 3)
        self.assertEqual(self.house.available("milk", 3), 30)

    def test_a_lot_is_one_thing(self):
        self.house.receive("A", "milk", 5, 3, expires=20)
        self.assertEqual(self.house.on_shelf("milk"), [("B", 10), ("A", 15), ("C", 10)])
        with self.assertRaises(StockError):
            self.house.receive("A", "eggs", 5, 3, expires=20)


if __name__ == "__main__":
    unittest.main()
