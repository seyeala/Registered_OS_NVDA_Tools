import unittest

from shelf import Cache, CacheFull


class HiddenTest(unittest.TestCase):
    def counts(self, cache, now, **wanted):
        zero = {"hits": 0, "misses": 0, "evicted": 0, "expired": 0}
        self.assertEqual(cache.stats(now), zero | wanted)

    def test_order_of_use_within_one_second(self):
        cache = Cache(3, 10)
        for key in "abc":
            cache.put(key, key, 7)
        cache.get("a", 7)
        cache.peek("b", 7)
        self.assertEqual(cache.keys(7), ["b", "c", "a"])
        cache.put("d", "d", 7)
        cache.put("c", "again", 7)
        cache.put("e", "e", 7)
        self.assertEqual(cache.keys(7), ["d", "c", "e"])
        self.counts(cache, 7, hits=1, evicted=2)

    def test_expired_at_the_very_second(self):
        cache = Cache(2, 10)
        cache.put("a", 1, 100, size=5, ttl=10, tags=["t"], pinned=True)
        cache.put("b", 2, 100, size=5)
        self.assertEqual(cache.get("a", 109), 1)
        cache.put("c", 3, 110, size=5)
        self.assertEqual(cache.keys(110), ["b", "c"])
        self.assertEqual(cache.drop_tag("t", 110), 0)
        self.counts(cache, 110, hits=1, expired=1)
        cache.put("d", 4, 120, ttl=5)
        self.assertFalse(cache.drop("d", 125))
        self.counts(cache, 125, hits=1, expired=2, evicted=1)

    def test_none_is_a_value(self):
        cache = Cache(2, 10)
        cache.put("a", None, 0)
        cache.put("b", 0, 0)
        self.assertIsNone(cache.get("a", 1, "missing"))
        self.assertEqual(cache.get("c", 1, "missing"), "missing")
        self.assertEqual(cache.keys(1), ["b", "a"])
        self.counts(cache, 1, hits=1, misses=1)

    def test_a_replaced_entry_is_replaced_altogether(self):
        cache = Cache(3, 10)
        cache.put("a", 1, 0, size=8, ttl=5, tags=["x", "y"], pinned=True)
        cache.put("a", 2, 1, size=9, tags=["y", "z"])
        self.assertEqual(cache.drop_tag("x", 6), 0)
        self.assertEqual(cache.peek("a", 6), 2)
        self.counts(cache, 6)
        cache.put("b", 3, 6, size=2)
        self.assertEqual(cache.keys(6), ["b"])
        self.assertEqual(cache.drop_tag("y", 6), 0)
        self.counts(cache, 6, evicted=1)

    def test_a_refused_put_changes_nothing(self):
        cache = Cache(4, 10)
        cache.put("a", 1, 0, size=2, tags=["t"])
        cache.put("b", 2, 0, size=4, pinned=True)
        cache.put("c", 3, 0, size=2, tags=["t"])
        for key, size in (("d", 7), ("a", 7), ("c", 11)):
            with self.assertRaises(CacheFull):
                cache.put(key, "new", 0, size=size, tags=["u"])
        self.assertEqual(cache.keys(0), ["a", "b", "c"])
        self.assertEqual([cache.peek(key, 0) for key in "abc"], [1, 2, 3])
        self.counts(cache, 0)
        self.assertEqual(cache.drop_tag("u", 0), 0)
        self.assertEqual(cache.drop_tag("t", 0), 2)

    def test_a_tag_limit(self):
        limits = {"img": 2}
        cache = Cache(5, 10, tag_limits=limits)
        limits["img"] = 9
        cache.put("page", 0, 0, tags=["html"])
        cache.put("a", 1, 0, tags=["img"], pinned=True)
        cache.put("b", 2, 0, tags=["img", "big"])
        cache.put("c", 3, 0, tags=["img"])
        self.assertEqual(cache.keys(0), ["page", "a", "c"])
        self.counts(cache, 0, evicted=1)
        cache.put("c", 4, 0, tags=["img"])
        self.assertEqual(cache.keys(0), ["page", "a", "c"])
        self.counts(cache, 0, evicted=1)
        cache.put("page", 5, 0, tags=["img"])
        self.assertEqual(cache.keys(0), ["a", "page"])
        self.assertEqual(cache.drop_tag("img", 0), 2)

    def test_tags_in_order_then_the_whole(self):
        cache = Cache(4, 10, tag_limits={"y": 1, "x": 2})
        cache.put("a", 1, 0, size=2, tags=["y"])
        cache.put("b", 2, 0, size=3)
        cache.put("c", 3, 0, size=2, tags=["x", "y"])
        self.assertEqual(cache.keys(0), ["b", "c"])
        cache.put("d", 4, 0, size=1, tags=["x"])
        cache.get("c", 0)
        # x: d goes. y: c goes. Then 3 + 8 is too much, so b goes too.
        cache.put("e", 5, 0, size=8, tags=["y", "x"])
        self.assertEqual(cache.keys(0), ["e"])
        self.counts(cache, 0, hits=1, evicted=4)

    def test_room_made_for_a_tag_is_room_in_the_whole(self):
        cache = Cache(3, 10, tag_limits={"x": 1})
        cache.put("a", 1, 0, size=1)
        cache.put("b", 2, 0, size=8, tags=["x"])
        cache.put("c", 3, 0, size=1)
        cache.put("d", 4, 0, size=8, tags=["x"])
        self.assertEqual(cache.keys(0), ["a", "c", "d"])
        self.counts(cache, 0, evicted=1)

    def test_a_refusal_after_the_first_step(self):
        cache = Cache(4, 10, tag_limits={"x": 1, "y": 1, "never": 0})
        cache.put("a", 1, 0, size=2, tags=["x"])
        cache.put("b", 2, 0, size=2, tags=["y"], pinned=True)
        cache.put("c", 3, 0, size=5)
        for size, tags in ((1, ["x", "y"]), (9, ["x"]), (1, ["never"])):
            with self.assertRaises(CacheFull):
                cache.put("d", 4, 0, size=size, tags=tags)
        with self.assertRaises(CacheFull):
            cache.put("c", 4, 0, size=1, tags=["x", "y"])
        self.assertEqual(cache.keys(0), ["a", "b", "c"])
        self.assertEqual(cache.peek("c", 0), 3)
        self.counts(cache, 0)

    def test_expired_entries_do_not_use_up_a_tag(self):
        cache = Cache(5, 10, tag_limits={"x": 2})
        cache.put("a", 1, 0, tags=["x"])
        cache.put("b", 2, 0, ttl=5, tags=["x"], pinned=True)
        cache.put("c", 3, 5, tags=["x"])
        self.assertEqual(cache.keys(5), ["a", "c"])
        self.counts(cache, 5, expired=1)

    def test_resize(self):
        cache = Cache(4, 20, tag_limits={"x": 1})
        cache.put("a", 1, 0, size=5, pinned=True)
        cache.put("b", 2, 0, size=5)
        cache.put("c", 3, 0, size=1, tags=["x"])
        cache.put("d", 4, 0, size=5, ttl=3)
        cache.get("b", 0)
        cache.resize(3, 10, 3)
        self.assertEqual(cache.keys(3), ["a", "b"])
        self.counts(cache, 3, hits=1, evicted=1, expired=1)
        cache.put("c", 3, 3, size=0, tags=["x"])
        cache.put("d", 3, 3, size=0, tags=["x"])
        self.assertEqual(cache.keys(3), ["a", "b", "d"])

    def test_a_refused_resize_changes_nothing(self):
        cache = Cache(3, 10)
        cache.put("a", 1, 0, size=4)
        cache.put("b", 2, 0, size=5, pinned=True)
        for limits in ((3, 4), (0, 10)):
            with self.assertRaises(CacheFull):
                cache.resize(*limits, 0)
        cache.put("c", 3, 0, size=1)
        self.assertEqual(cache.keys(0), ["a", "b", "c"])
        self.counts(cache, 0)


if __name__ == "__main__":
    unittest.main()
