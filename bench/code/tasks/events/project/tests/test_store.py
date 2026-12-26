import unittest

from stock import StockError, Store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.store = Store()
        self.nails = self.store.record("Hall", "received", "nails", 100, at=10)
        self.store.record("Hall", "shipped", "nails", 30, at=20)

    def test_levels(self):
        self.assertEqual(self.store.level("Hall"), {"nails": 70})
        self.assertEqual(self.store.level("Hall", at=19), {"nails": 100})
        self.assertEqual(self.store.level("Hall", at=9), {})
        self.assertEqual(self.store.level("Shed"), {})

    def test_late_events(self):
        self.store.record("Hall", "counted", "nails", 90, at=15)
        self.assertEqual(self.store.level("Hall"), {"nails": 60})
        self.assertEqual([event.at for event in self.store.events("Hall")], [10, 15, 20])

    def test_corrections(self):
        self.assertEqual(self.store.correct(self.nails.id, 120).amount, 120)
        self.assertEqual(self.store.level("Hall"), {"nails": 90})
        self.assertEqual(self.store.last, 3)

    def test_cancelled_events(self):
        self.store.cancel(2)
        self.assertEqual(self.store.level("Hall"), {"nails": 100})
        with self.assertRaises(StockError):
            self.store.cancel(2)

    def test_there_is_not_enough(self):
        with self.assertRaises(StockError):
            self.store.record("Hall", "shipped", "nails", 71, at=30)
        self.assertEqual(self.store.level("Hall"), {"nails": 70})

    def test_many_events(self):
        store = Store(every=5)
        for number in range(1, 24):
            store.record("Shed", "received", f"box {number}", number, at=number)
        self.assertEqual(sum(store.level("Shed").values()), 276)


if __name__ == "__main__":
    unittest.main()
