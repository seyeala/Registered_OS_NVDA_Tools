import unittest

from pins import Index, PinError, Range, Version, resolve


class PinsTest(unittest.TestCase):
    def setUp(self):
        self.index = Index()
        self.index.add("web", "1.0.0", {"http": "^1.0"})
        self.index.add("web", "1.1.0", {"http": "^1.2", "log": "*"})
        self.index.add("http", "1.0.0")
        self.index.add("http", "1.2.0")
        self.index.add("http", "2.0.0")
        self.index.add("log", "0.3.0")

    def picked(self, wants):
        return {name: str(version) for name, version in resolve(self.index, wants).items()}

    def test_order(self):
        texts = ["1.0.0-alpha", "1.0.0-beta", "1.0.0", "1.0.1", "1.2.0", "1.10.0"]
        self.assertEqual([str(v) for v in sorted(map(Version.parse, reversed(texts)))], texts)
        for text in ("", "1.", "1.2.3.4", "1.0-", "v1"):
            with self.assertRaises(PinError):
                Version.parse(text)

    def test_ranges(self):
        wanted = Range.parse(">=1.2.0, <2.0.0 | ==3.0.0")
        for text, answer in (("1.1.9", False), ("1.2.0", True), ("2.0.0", False), ("3.0.0", True)):
            self.assertEqual(wanted.accepts(Version.parse(text)), answer)

    def test_the_newest_is_picked(self):
        self.assertEqual(self.picked({"web": "*"}), {"web": "1.1.0", "http": "1.2.0", "log": "0.3.0"})
        self.assertEqual(self.picked({"web": "<1.1.0"}), {"web": "1.0.0", "http": "1.2.0"})

    def test_withdrawn(self):
        self.index.withdraw("web", "1.1.0")
        self.assertEqual(self.picked({"web": "*"})["web"], "1.0.0")

    def test_nothing_fits(self):
        with self.assertRaises(PinError):
            resolve(self.index, {"web": "==1.1.0", "http": "^2.0"})


if __name__ == "__main__":
    unittest.main()
