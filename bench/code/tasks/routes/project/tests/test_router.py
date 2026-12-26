import unittest

from routes import Found, NotAllowed, NotFound, RouteError, Router


class RouterTest(unittest.TestCase):
    def setUp(self):
        self.router = Router()
        self.router.add("/", "home", name="home")
        self.router.add("/books/{id:int}", "book", name="book")
        self.router.add("/books/{id:int}", "change book", methods=["PUT"])
        self.router.add("/books/new", "new book")
        self.router.add("/books/{word}", "search")
        self.router.add("/files/{where:rest}", "file", name="file")

    def test_find(self):
        for path, found in (
            ("/", Found("home")),
            ("/books/12", Found("book", {"id": 12})),
            ("/books/new", Found("new book")),
            ("/books/old%20ones", Found("search", {"word": "old ones"})),
            ("/files/a/b.txt", Found("file", {"where": "a/b.txt"})),
        ):
            self.assertEqual(self.router.find("GET", path), found)

    def test_methods(self):
        self.assertEqual(self.router.find("HEAD", "/books/new").handler, "new book")
        with self.assertRaises(NotAllowed) as caught:
            self.router.find("POST", "/books/new")
        self.assertEqual(caught.exception.allowed, ["GET", "HEAD"])

    def test_nothing_fits(self):
        for path in ("/books", "/books/", "/books/1/2", "/files", "/Books/new"):
            with self.assertRaises(NotFound):
                self.router.find("GET", path)

    def test_path(self):
        self.assertEqual(self.router.path("home"), "/")
        self.assertEqual(self.router.path("book", {"id": 12}), "/books/12")
        self.assertEqual(self.router.path("file", {"where": "a b/c"}), "/files/a%20b/c")
        for name, params in (("book", {}), ("book", {"id": -1}), ("none", {}), ("home", {"x": 1})):
            with self.assertRaises(RouteError):
                self.router.path(name, params)

    def test_bad_patterns(self):
        for pattern in ("books", "/books/", "/{a}/{a}", "/{a:date}", "/{a:rest}/b", ""):
            with self.assertRaises(RouteError):
                self.router.add(pattern, "x")


if __name__ == "__main__":
    unittest.main()
