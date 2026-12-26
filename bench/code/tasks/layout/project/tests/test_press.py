import unittest

from press import Block, Layout, LayoutError, display_width, render, wrap


class PressTest(unittest.TestCase):
    def test_wrapping(self):
        text = "The well-known  printer\nsets a line."
        self.assertEqual(wrap(text, 10), ["The well-", "known", "printer", "sets a", "line."])
        self.assertEqual(wrap("one two three", 9, indent=2), ["  one two", "three"])
        self.assertEqual(wrap("abcdefghij kl", 4), ["abcd", "efgh", "ij", "kl"])
        self.assertEqual(wrap(" \n", 10), [])
        with self.assertRaises(LayoutError):
            wrap("a", 5, indent=4)

    def test_width(self):
        self.assertEqual(display_width("ab\u6f22e\u0301"), 5)

    def test_columns(self):
        blocks = [Block("a b c"), Block("d e"), Block("f g h", keep=True)]
        pages = Layout(2, 6, columns=2).pages(blocks)
        self.assertEqual(pages, [[["a", "b", "c", "", "d", "e"], ["f", "g", "h"]]])

    def test_a_heading_stays_with_its_text(self):
        blocks = [Block("a b c"), Block("H", with_next=True), Block("d e")]
        self.assertEqual(Layout(2, 6).pages(blocks), [[["a", "b", "c"]], [["H", "", "d", "e"]]])

    def test_render(self):
        layout = Layout(4, 2, columns=2)
        pages = layout.pages([Block("one two six"), Block("ten")])
        self.assertEqual(render(pages, layout), "one   six\ntwo\n\f\nten\n")


if __name__ == "__main__":
    unittest.main()
