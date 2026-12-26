import unittest
from itertools import permutations

from routes import Found, NotAllowed, NotFound, RouteError, Router


def router(*patterns, **options):
    made = Router()
    for pattern in patterns:
        made.add(pattern, pattern, **options)
    return made


class HiddenTest(unittest.TestCase):
    def missing(self, made, *paths, method="GET"):
        for path in paths:
            with self.assertRaises(NotFound, msg=path):
                made.find(method, path)

    def test_the_first_different_segment_decides(self):
        patterns = [
            "/{a}/list/all", "/shop/{b}/{c}", "/shop/{b:int}/{c}", "/{a}/{b:rest}", "/shop/{b:rest}",
        ]
        wanted = {
            "/shop/list/all": "/shop/{b}/{c}",
            "/shop/7/all": "/shop/{b:int}/{c}",
            "/7/list/all": "/{a}/list/all",
            "/shop/7": "/shop/{b:rest}",
            "/shop/7/all/x": "/shop/{b:rest}",
            "/7/list": "/{a}/{b:rest}",
        }
        for order in permutations(patterns):
            made = router(*order)
            for path, pattern in wanted.items():
                self.assertEqual(made.find("GET", path).handler, pattern)

    def test_only_routes_with_the_method_take_part(self):
        made = Router()
        made.add("/books/new", "form")
        made.add("/books/{word}", "store", methods=["PUT", "DELETE"])
        made.add("/{any:rest}", "log", methods=["DELETE", "HEAD"])
        self.assertEqual(made.find("PUT", "/books/new"), Found("store", {"word": "new"}))
        self.assertEqual(made.find("HEAD", "/books/new").handler, "form")
        self.assertEqual(made.find("HEAD", "/books/old").handler, "log")
        with self.assertRaises(NotAllowed) as caught:
            made.find("POST", "/books/new")
        self.assertEqual(caught.exception.allowed, ["DELETE", "GET", "HEAD", "PUT"])

    def test_decoding(self):
        made = router("/say/{word}", "/say/{word}/twice", "/old books/{id:int}")
        self.assertEqual(made.find("GET", "/say/either%2For").params, {"word": "either/or"})
        self.assertEqual(made.find("GET", "/say/a%2Ftwice").params, {"word": "a/twice"})
        self.assertEqual(made.find("GET", "/say/100%2525").params, {"word": "100%25"})
        self.assertEqual(made.find("GET", "/old%20books/007").params, {"id": 7})

    def test_int_takes_only_plain_digits(self):
        made = router("/n/{id:int}")
        self.missing(made, "/n/%C2%B2", "/n/%D9%A3", "/n/-1", "/n/+1", "/n/1_0", "/n/%201", "/n/")
        made.add("/n/{word}", "word")
        self.assertEqual(made.find("GET", "/n/%C2%B2"), Found("word", {"word": "\u00b2"}))

    def test_empty_segments_fit_nothing(self):
        made = router("/", "/a", "/files/{where:rest}", "/{x}/{y}")
        self.missing(made, "//", "/a/", "/files/", "/files/a/", "/files/a//b", "/files//b", "//a")

    def test_written_paths_are_found_again(self):
        made = Router()
        made.add("/old books/{title}/{id:int}", "book", name="book")
        made.add("/files/{where:rest}", "file", name="file")
        params = {"title": "a/b c%2F?\u00e9~", "id": 0}
        path = made.path("book", params)
        self.assertEqual(path, "/old%20books/a%2Fb%20c%252F%3F%C3%A9~/0")
        self.assertEqual(made.find("GET", path).params, params)
        self.assertEqual(made.path("file", {"where": "a b/c&d"}), "/files/a%20b/c%26d")
        for where in ("", "/a", "a/", "a//b", 7):
            with self.assertRaises(RouteError):
                made.path("file", {"where": where})

    def test_a_failed_add_leaves_nothing(self):
        made = Router()
        made.add("/a/{x}", "first", name="a")
        with self.assertRaises(RouteError):
            made.add("/b", "second", name="a")
        self.missing(made, "/b")
        with self.assertRaises(RouteError):
            made.add("/a/{y}", "second", methods=["HEAD", "PUT"], name="b")
        with self.assertRaises(RouteError):
            made.path("b", {"y": "1"})
        made.add("/a/{y}", "third", methods=["PUT"], name="b")
        made.add("/a/{y:int}", "fourth")
        self.assertEqual(made.find("PUT", "/a/1"), Found("third", {"y": "1"}))
        self.assertEqual(made.find("GET", "/a/1"), Found("fourth", {"y": 1}))

    def test_mount(self):
        shop = Router()
        shop.add("/", "front", name="front")
        shop.add("/items/{id:int}", "item", methods=["PUT"], name="item")
        shop.add("/help", "help")
        made = Router()
        made.add("/", "home", name="front")
        made.mount("/shops/{shop}", shop, name="shop")
        made.mount("/", Router())
        shop.add("/late", "late")
        self.assertEqual(made.find("GET", "/shops/x"), Found("front", {"shop": "x"}))
        self.assertEqual(
            made.find("PUT", "/shops/x%2Fy/items/3"), Found("item", {"shop": "x/y", "id": 3})
        )
        self.assertEqual(made.find("GET", "/shops/x/help").handler, "help")
        self.missing(made, "/shops/x/", "/shops/x/late", "/help")
        self.assertEqual(made.path("front"), "/")
        self.assertEqual(made.path("shop.front", {"shop": "a b"}), "/shops/a%20b")
        self.assertEqual(made.path("shop.item", {"shop": "x", "id": 3}), "/shops/x/items/3")
        self.assertEqual(shop.path("item", {"id": 3}), "/items/3")

    def test_mounted_and_other_routes_together(self):
        part = router("/{page}", "/about")
        made = router("/shop/{thing}")
        made.mount("/{area}", part)
        self.assertEqual(made.find("GET", "/shop/about").handler, "/shop/{thing}")
        self.assertEqual(made.find("GET", "/club/about").handler, "/about")
        self.assertEqual(made.find("GET", "/club/x").params, {"area": "club", "page": "x"})
        made.add("/{a}/{b}", "store", methods=["PUT"])
        with self.assertRaises(NotAllowed) as caught:
            made.find("POST", "/club/about")
        self.assertEqual(caught.exception.allowed, ["GET", "HEAD", "PUT"])

    def test_mount_twice_and_in_steps(self):
        inner = Router()
        inner.add("/{id:int}", "one", name="one")
        middle = Router()
        middle.mount("/things", inner, name="things")
        made = Router()
        made.mount("/a", middle, name="a")
        made.mount("/b", middle, name="b")
        made.mount("/", middle)
        self.assertEqual(made.path("a.things.one", {"id": 1}), "/a/things/1")
        self.assertEqual(made.path("b.things.one", {"id": 1}), "/b/things/1")
        self.assertEqual(made.path("things.one", {"id": 1}), "/things/1")
        for path in ("/a/things/1", "/b/things/1", "/things/1"):
            self.assertEqual(made.find("GET", path), Found("one", {"id": 1}))

    def test_mount_adds_all_or_nothing(self):
        part = Router()
        part.add("/new", "new", name="new")
        part.add("/{id}", "one", name="one")
        made = Router()
        made.add("/taken/{x}", "old")
        made.add("/old", "old", name="p.one")
        for prefix, name in (
            ("/taken", "t"), ("/fine", "p"), ("/fine/{id}", "f"), ("/fine/{all:rest}", "f"),
            ("fine", "f"), ("/fine/", "f"),
        ):
            with self.assertRaises(RouteError, msg=prefix):
                made.mount(prefix, part, name=name)
        self.missing(made, "/fine/new", "/fine/x/new", "/fine/7")
        self.assertEqual(made.find("GET", "/taken/new"), Found("old", {"x": "new"}))
        with self.assertRaises(RouteError):
            made.path("t.new")
        made.mount("/fine", part, name="t")
        self.assertEqual(made.path("t.new"), "/fine/new")
        with self.assertRaises(RouteError):
            made.mount("/{all:rest}", Router())


if __name__ == "__main__":
    unittest.main()
