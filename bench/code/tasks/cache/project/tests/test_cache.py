import unittest

from shelf import Cache, CacheFull


class CacheTest(unittest.TestCase):
    def test_put_and_get(self):
        cache = Cache(3, 10)
        cache.put("a", 1, 0)
        self.assertEqual(cache.get("a", 5), 1)
        self.assertEqual(cache.get("b", 5, "none"), "none")
        self.assertEqual(
            cache.stats(5), {"hits": 1, "misses": 1, "evicted": 0, "expired": 0}
        )

    def test_the_least_recently_used_goes_first(self):
        cache = Cache(2, 10)
        cache.put("a", 1, 0)
        cache.put("b", 2, 1)
        cache.get("a", 2)
        cache.put("c", 3, 3)
        self.assertEqual(cache.keys(3), ["a", "c"])

    def test_sizes(self):
        cache = Cache(10, 10)
        for now, key in enumerate("abcd"):
            cache.put(key, key, now, size=3)
        self.assertEqual(cache.keys(4), ["b", "c", "d"])
        cache.put("e", "e", 5, size=7)
        self.assertEqual(cache.keys(5), ["d", "e"])

    def test_expiry(self):
        cache = Cache(3, 10)
        cache.put("a", 1, 100, ttl=10)
        self.assertEqual(cache.peek("a", 109), 1)
        self.assertIsNone(cache.peek("a", 111))
        self.assertEqual(cache.stats(111)["expired"], 1)

    def test_pinned_entries_stay(self):
        cache = Cache(2, 10)
        cache.put("a", 1, 0, pinned=True)
        cache.put("b", 2, 1)
        cache.put("c", 3, 2)
        self.assertEqual(cache.keys(2), ["a", "c"])
        cache.put("c", 3, 3, pinned=True)
        with self.assertRaises(CacheFull):
            cache.put("d", 4, 4)

    def test_tags(self):
        cache = Cache(5, 10)
        cache.put("a", 1, 0, tags=["x", "y"])
        cache.put("b", 2, 0, tags=["y"])
        cache.put("c", 3, 0)
        self.assertEqual(cache.drop_tag("y", 1), 2)
        self.assertEqual(cache.keys(1), ["c"])


if __name__ == "__main__":
    unittest.main()
