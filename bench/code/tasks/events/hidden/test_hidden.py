import random
import unittest
from dataclasses import replace

from stock import StockError, Store


class Plain:
    """The same rules without anything clever: every question goes through all entries."""

    def __init__(self):
        self.entries = []

    def events(self, place, known=None):
        found = {}
        for number, (target, event) in enumerate(self.entries[:known], 1):
            found[target or number] = event
        mine = [event for event in found.values() if event is not None and event.place == place]
        return sorted(mine, key=lambda event: (event.at, event.id))

    def level(self, place, at=None, known=None):
        level = {}
        for event in self.events(place, known):
            if at is None or event.at <= at:
                before = level.get(event.item, 0)
                level[event.item] = {
                    "received": before + event.amount,
                    "shipped": before - event.amount,
                    "counted": event.amount,
                }[event.kind]
                if level[event.item] < 0:
                    raise ValueError
        return {item: amount for item, amount in level.items() if amount}


class HiddenTest(unittest.TestCase):
    def filled(self, every):
        store = Store(every)
        for at in range(10, 90, 10):
            store.record("Hall", "received", "nails", 10, at)
        return store

    def test_asking_changes_nothing(self):
        for every in (1, 2, 3, 4, 8):
            store = self.filled(every)
            for _ in range(3):
                self.assertEqual(store.level("Hall"), {"nails": 80})
                self.assertEqual(store.level("Hall", 45), {"nails": 40})
                store.level("Hall").clear()
                store.level("Hall", 40)["nails"] = 7
                store.level("Shed")["nails"] = 7
                store.events("Hall").clear()
            self.assertEqual(store.level("Shed"), {})

    def test_late_entries_and_snapshots(self):
        for every in (1, 2, 3, 5):
            store = self.filled(every)
            store.record("Hall", "received", "nails", 1, 15)
            self.assertEqual(store.level("Hall", 40), {"nails": 41})
            store.correct(1, 5)
            self.assertEqual([store.level("Hall", at)["nails"] for at in (10, 60, 99)], [5, 56, 76])
            store.cancel(3)
            self.assertEqual([store.level("Hall", at)["nails"] for at in (20, 30, 80)], [16, 16, 66])
            store.record("Hall", "counted", "nails", 3, 5)
            self.assertEqual(store.level("Hall"), {"nails": 69})

    def test_never_below_zero_in_between(self):
        store = Store()
        first = store.record("Hall", "received", "nails", 10, 10)
        store.record("Hall", "shipped", "nails", 8, 20)
        last = store.record("Hall", "received", "nails", 50, 30)
        count = store.record("Hall", "counted", "nails", 40, 40)
        for refused in (
            lambda: store.record("Hall", "shipped", "nails", 3, 15),
            lambda: store.record("Hall", "shipped", "nails", 11, 10),
            lambda: store.record("Hall", "shipped", "nails", 1, 9),
            lambda: store.record("Hall", "counted", "nails", 7, 10),
            lambda: store.correct(first.id, 7),
            lambda: store.correct(2, 11),
            lambda: store.cancel(first.id),
        ):
            with self.assertRaises(StockError):
                refused()
            self.assertEqual(store.level("Hall", 20), {"nails": 2})
            self.assertEqual(store.last, 4)
            self.assertEqual([event.id for event in store.events("Hall")], [1, 2, 3, 4])
        store.cancel(last.id)
        store.cancel(count.id)
        self.assertEqual(store.level("Hall"), {"nails": 2})
        self.assertEqual(store.record("Hall", "shipped", "nails", 2, 15).id, 7)

    def test_same_time_in_the_order_of_ids(self):
        store = Store()
        store.record("Hall", "received", "nails", 5, 10)
        store.record("Hall", "counted", "nails", 3, 10)
        store.record("Hall", "received", "nails", 1, 10)
        store.correct(1, 9)
        self.assertEqual(store.level("Hall"), {"nails": 4})
        self.assertEqual([event.id for event in store.events("Hall")], [1, 2, 3])
        with self.assertRaises(StockError):
            store.record("Hall", "shipped", "nails", 5, 10)
        store.record("Shed", "received", "bolts", 2, 11)
        with self.assertRaises(StockError):
            store.record("Shed", "shipped", "bolts", 2, 10)
        store.record("Shed", "shipped", "bolts", 2, 11)
        with self.assertRaises(StockError):
            store.correct(6, 3)
        store.record("Shed", "received", "bolts", 1, 11)
        # The third event makes up for it only after the second one.
        with self.assertRaises(StockError):
            store.correct(6, 3)

    def test_refused_entries_leave_no_trace(self):
        store = Store(1)
        store.record("Hall", "received", "nails", 5, 10)
        for refused in (
            lambda: store.record("Hall", "lost", "nails", 1, 10),
            lambda: store.record("Hall", "received", "nails", 0, 10),
            lambda: store.record("Hall", "counted", "nails", -1, 10),
            lambda: store.record("Shed", "shipped", "nails", 1, 10),
            lambda: store.correct(1, 0),
            lambda: store.correct(1, -3),
            lambda: store.correct(2, 1),
            lambda: store.cancel(0),
        ):
            with self.assertRaises(StockError):
                refused()
            self.assertEqual((store.last, store.level("Hall")), (1, {"nails": 5}))
        self.assertEqual((store.events("Shed"), store.level("Shed")), ([], {}))
        self.assertEqual(store.record("Shed", "counted", "nails", 0, 1).id, 2)
        self.assertEqual(store.correct(2, 4).amount, 4)
        self.assertEqual(store.correct(2, 0).amount, 0)
        self.assertEqual(store.level("Shed"), {})
        store.cancel(2)
        self.assertEqual(store.last, 5)
        for refused in (lambda: store.correct(2, 1), lambda: store.cancel(2)):
            with self.assertRaises(StockError):
                refused()
        self.assertEqual(store.last, 5)

    def test_what_was_known(self):
        store = Store(2)
        store.record("Hall", "received", "nails", 10, 10)
        store.record("Hall", "received", "bolts", 4, 30)
        store.correct(1, 20)
        store.record("Hall", "shipped", "nails", 15, 20)
        store.cancel(2)
        store.correct(1, 16)
        levels = [store.level("Hall", known=known) for known in range(7)]
        self.assertEqual(levels, [
            {}, {"nails": 10}, {"nails": 10, "bolts": 4}, {"nails": 20, "bolts": 4},
            {"nails": 5, "bolts": 4}, {"nails": 5}, {"nails": 1},
        ])
        self.assertEqual(store.level("Hall", 10, 4), {"nails": 20})
        self.assertEqual(store.level("Hall", 9, 4), {})
        self.assertEqual(store.level("Hall"), {"nails": 1})
        for place in ("Hall", "Shed"):
            for known in (-1, 7):
                with self.assertRaises(StockError):
                    store.level(place, known=known)
                with self.assertRaises(StockError):
                    store.restated(place, known)

    def test_restated(self):
        store = Store(2)
        store.record("Hall", "received", "nails", 10, 10)
        store.record("Hall", "received", "bolts", 4, 30)
        store.record("Shed", "received", "nails", 1, 15)
        store.record("Hall", "counted", "nails", 7, 40)
        self.assertEqual(store.restated("Hall", 4), [])
        store.correct(1, 12)
        store.cancel(2)
        store.record("Hall", "received", "ants", 1, 20)
        self.assertEqual(store.restated("Hall", 4), [
            (10, "nails", 10, 12),
            (20, "ants", 0, 1), (20, "nails", 10, 12),
            (30, "ants", 0, 1), (30, "bolts", 4, 0), (30, "nails", 10, 12),
            (40, "ants", 0, 1), (40, "bolts", 4, 0),
        ])
        # Came and went after entry 5, but its time still counts.
        store.record("Hall", "shipped", "nails", 1, 35)
        store.cancel(store.last)
        self.assertEqual([row[0] for row in store.restated("Hall", 6)], [20, 30, 35, 40])
        self.assertEqual(store.restated("Shed", 0), [(15, "nails", 0, 1)])
        self.assertEqual(store.restated("Shed", 3), [])
        self.assertEqual(store.restated("Attic", 0), [])

    def test_against_plain_bookkeeping(self):
        for seed in range(12):
            chance = random.Random(seed)
            store, plain, times = Store(seed % 4 + 1), Plain(), {"Hall": set(), "Shed": set()}
            for _ in range(60):
                target = chance.randint(1, max(1, len(plain.entries)))
                place = chance.choice(["Hall", "Shed"])
                old = next((e for p in times for e in plain.events(p) if e.id == target), None)
                what = chance.choice(["record"] * 4 + ["correct", "cancel"])
                amount = chance.randint(1, 9)
                kind = chance.choice(["received", "received", "shipped", "counted"])
                entry = (what, place, kind, chance.choice("xy"), amount, chance.randint(0, 12))
                made = None
                try:
                    if what == "record":
                        made = store.record(*entry[1:])
                    elif what == "correct":
                        made = store.correct(target, amount)
                    else:
                        store.cancel(target)
                    refused = False
                except StockError:
                    refused = True
                if what != "record" and old is None:
                    self.assertTrue(refused)
                    continue
                if what == "record" and refused:
                    # Nothing came back: borrow an event to see whether it was right.
                    made = Store().record(place, "counted", entry[3], amount, entry[5])
                    made = replace(made, kind=kind, id=len(plain.entries) + 1)
                elif what == "correct":
                    made = replace(old, amount=amount)
                plain.entries.append((None if what == "record" else target, made))
                try:
                    for name in times:
                        plain.level(name)
                    possible = True
                except ValueError:
                    possible = False
                    plain.entries.pop()
                self.assertEqual(refused, not possible, entry)
                if possible and what == "record":
                    times[place].add(entry[5])
                self.assertEqual(store.last, len(plain.entries))
                known = chance.randint(0, store.last)
                for name in times:
                    at = chance.randint(0, 12)
                    self.assertEqual(store.events(name), plain.events(name))
                    self.assertEqual(store.level(name), plain.level(name))
                    self.assertEqual(store.level(name, at), plain.level(name, at))
                    self.assertEqual(store.level(name, at, known), plain.level(name, at, known))
            for name in times:
                rows = []
                for at in sorted(times[name]):
                    then, now = plain.level(name, at, known), plain.level(name, at)
                    rows += [
                        (at, item, then.get(item, 0), now.get(item, 0))
                        for item in "xy"
                        if then.get(item, 0) != now.get(item, 0)
                    ]
                self.assertEqual(store.restated(name, known), rows)


if __name__ == "__main__":
    unittest.main()
