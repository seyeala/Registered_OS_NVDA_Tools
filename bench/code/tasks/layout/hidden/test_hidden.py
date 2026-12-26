import random
import unittest

from press import Block, Layout, render, wrap

HAN = "\u6f22"


def words(name, count):
    """A text that takes so many lines of width 3: a1 a2 ..."""
    return " ".join(f"{name}{number}" for number in range(1, count + 1))


def lines(name, first, last):
    return [f"{name}{number}" for number in range(first, last + 1)]


def slow_columns(blocks, height, gap, start=0):
    """The columns by README.md, by trying every end of every column; and whether all may end there."""
    text = []
    for block, count in blocks:
        text += [(block, number, count) for number in range(count)]

    def shown(start, end):
        out = []
        for block, number, _ in text[start:end]:
            out += [""] * gap if out and number == 0 else []
            out.append(block.text.split()[number])
        return out

    def may(end):
        if end == len(text):
            return True
        block, number, count = text[end]
        if number == 0:
            return not text[end - 1][0].with_next
        return not block.keep and number >= 2 and count - number >= 2

    columns, good = [], True
    while start < len(text):
        ends = [e for e in range(start + 1, len(text) + 1) if len(shown(start, e)) <= height]
        allowed = [end for end in ends if may(end)]
        good = good and bool(allowed)
        end = max(allowed or ends)
        columns.append((start, shown(start, end)))
        start = end
    return columns, good


class HiddenTest(unittest.TestCase):
    def test_wide_and_combining_characters(self):
        self.assertEqual(wrap(f"ab {HAN}{HAN} c", 6), ["ab", f"{HAN}{HAN} c"])
        self.assertEqual(wrap(HAN * 5, 5), [HAN * 2, HAN * 2, HAN])
        self.assertEqual(wrap(f"a{HAN * 3} b", 4), [f"a{HAN}", HAN * 2, "b"])
        accented = "e\u0301"
        self.assertEqual(wrap(accented * 5 + " x", 4), [accented * 4, f"{accented} x"])
        self.assertEqual(wrap(f"{accented}{accented} ab", 5), [f"{accented}{accented} ab"])

    def test_only_some_spaces_separate_words(self):
        self.assertEqual(wrap("about 10\u00a0km\taway\r\nnow", 9), ["about", "10 km", "away now"])
        self.assertEqual(wrap("a\u00a0b c\u00a0d", 4), ["a b", "c d"])
        self.assertEqual(wrap("a\u3000b c", 4), ["a\u3000b", "c"])

    def test_cutting_behind_an_indent(self):
        self.assertEqual(wrap("abcdefghij kl", 5, indent=2), ["  abc", "defgh", "ij kl"])
        self.assertEqual(wrap("abcde f", 5, indent=2), ["  abc", "de f"])
        self.assertEqual(wrap("a bcdefgh", 5, indent=2), ["  a", "bcdef", "gh"])
        self.assertEqual(wrap(HAN * 3, 5, indent=2), [f"  {HAN}", HAN * 2])

    def test_hyphens(self):
        self.assertEqual(wrap("re-enter-ing -5 a--b", 6), ["re-", "enter-", "ing -5", "a--b"])
        self.assertEqual(wrap("abcdefg-hi jk", 5), ["abcde", "fg-hi", "jk"])
        self.assertEqual(wrap("ab-cd", 4, indent=2), ["  ab", "-cd"])

    def test_two_lines_on_either_side(self):
        for count, height, right in (
            (5, 4, [3, 2]), (5, 3, [3, 2]), (4, 3, [2, 2]), (3, 3, [3]), (7, 3, [3, 2, 2]), (6, 5, [4, 2]),
        ):
            pages = Layout(3, height).pages([Block(words("a", count))])
            self.assertEqual([len(page[0]) for page in pages], right, (count, height))
        # Three lines stay together, two lines of four may stay behind.
        pages = Layout(3, 6).pages([Block(words("a", 3)), Block(words("b", 3)), Block(words("c", 4))])
        self.assertEqual(pages, [
            [lines("a", 1, 3)], [[*lines("b", 1, 3), "", *lines("c", 1, 2)]], [lines("c", 3, 4)],
        ])

    def test_headings(self):
        # Two headings and the first two lines of a text that may be broken only after them.
        blocks = [
            Block(words("a", 4)), Block("H", with_next=True), Block("h", with_next=True),
            Block(words("b", 5)),
        ]
        self.assertEqual(Layout(3, 9, gap=0).pages(blocks)[0], [
            [*lines("a", 1, 4), "H", "h", *lines("b", 1, 3)],
        ])
        for height in (7, 6):
            pages = Layout(3, height, gap=0).pages(blocks)
            self.assertEqual(pages[0], [lines("a", 1, 4)])
            self.assertEqual(pages[1][0][:4], ["H", "h", "b1", "b2"])
        # The block after the heading stays whole, so the heading goes with all of it.
        kept = [Block(words("a", 2)), Block("H", with_next=True), Block(words("b", 4), keep=True)]
        self.assertEqual(Layout(3, 8).pages(kept), [
            [lines("a", 1, 2)], [["H", "", *lines("b", 1, 4)]],
        ])
        # A block without words between them does not part them; at the end there is no next.
        gone = [Block(words("a", 2)), Block("H", with_next=True), Block(" \n"), Block(words("b", 2)),
                Block("I", with_next=True), Block("")]
        self.assertEqual(Layout(3, 5).pages(gone), [
            [lines("a", 1, 2)], [["H", "", *lines("b", 1, 2)]], [["I"]],
        ])

    def test_what_is_too_long_to_be_kept(self):
        blocks = [Block(words("a", 2)), Block(words("b", 9), keep=True), Block(words("c", 1))]
        self.assertEqual(Layout(3, 4).pages(blocks), [
            [lines("a", 1, 2)], [lines("b", 1, 4)], [lines("b", 5, 8)], [["b9", "", "c1"]],
        ])
        # Cut in the gap: the blank lines are in neither column.
        blocks = [Block(words("a", 3), with_next=True), Block(words("b", 3))]
        self.assertEqual(Layout(3, 4, gap=2).pages(blocks), [[lines("a", 1, 3)], [lines("b", 1, 3)]])

    def test_a_gap_at_the_end_of_a_column(self):
        blocks = [Block(words("a", 4)), Block(words("b", 2)), Block(words("c", 1))]
        self.assertEqual(Layout(3, 5, columns=2).pages(blocks), [
            [lines("a", 1, 4), [*lines("b", 1, 2), "", "c1"]],
        ])
        self.assertEqual(Layout(3, 5).pages([Block(""), Block("  ")]), [])

    def test_render_with_wide_characters(self):
        layout = Layout(5, 2, columns=2, gap=0)
        pages = layout.pages([Block(f"{HAN}{HAN} e\u0301"), Block("ab c\u00a0def"), Block("x")])
        self.assertEqual(
            render(pages, layout, gutter=1), f"{HAN}{HAN}  ab\ne\u0301     c def\n\f\nx\n"
        )
        self.assertEqual(render([[[HAN, "a"], ["b", "e\u0301"], ["c", "d"]]], Layout(3, 2, 3), 1),
                         f"{HAN}  b   c\na   e\u0301   d\n")
        self.assertEqual(render([], layout), "")

    def test_balance(self):
        def lengths(blocks, *layout):
            return [
                [len(column) for column in page]
                for page in Layout(3, *layout, balance=True).pages(blocks)
            ]

        self.assertEqual(lengths([Block(words("a", 9))], 20, 3), [[3, 3, 3]])
        self.assertEqual(lengths([Block(words("a", 7))], 20, 3), [[3, 2, 2]])
        self.assertEqual(lengths([Block(words("a", 30))], 10, 2), [[10, 10], [5, 5]])
        self.assertEqual(lengths([Block(words("a", 3)), Block(words("b", 3))], 20, 2), [[3, 3]])
        # What is kept together makes the columns longer.
        blocks = [Block(words("a", 2)), Block("H", with_next=True), Block(words("b", 5), keep=True)]
        self.assertEqual(lengths(blocks, 20, 2), [[2, 7]])
        self.assertEqual(lengths([Block("a1")], 20, 3), [[1]])
        self.assertEqual(lengths([], 20, 3), [])

    def test_balance_that_cannot_be(self):
        blocks = [Block(words("a", 7), keep=True)]
        plain = Layout(3, 5, 2).pages(blocks)
        self.assertEqual(plain, [[lines("a", 1, 5), lines("a", 6, 7)]])
        self.assertEqual(Layout(3, 5, 2, 1, True).pages(blocks), plain)
        # The last page begins in the middle of a block, whose lines before that still count.
        blocks = [Block(words("a", 10)), Block(words("b", 1))]
        self.assertEqual(Layout(3, 4, 2, 1, True).pages(blocks), [
            [lines("a", 1, 4), lines("a", 5, 8)], [lines("a", 9, 10), ["b1"]],
        ])
        blocks = [Block(words("a", 11))]
        self.assertEqual(Layout(3, 4, 2, 1, True).pages(blocks), [
            [lines("a", 1, 4), lines("a", 5, 8)], [["a9"], lines("a", 10, 11)],
        ])

    def test_against_trying_every_end(self):
        chance = random.Random(3)
        balanced = 0
        for _ in range(400):
            blocks = []
            for name in "abcdef"[: chance.randint(1, 6)]:
                count = chance.randint(1, 7)
                keep, with_next = chance.random() < 0.3, chance.random() < 0.3
                blocks.append((Block(words(name, count), 0, keep, with_next), count))
            height, across, gap = chance.randint(1, 9), chance.randint(1, 3), chance.randint(0, 2)
            given = [block for block, _ in blocks]
            columns, _ = slow_columns(blocks, height, gap)
            right = [column for _, column in columns]
            right = [right[at : at + across] for at in range(0, len(right), across)]
            self.assertEqual(Layout(3, height, across, gap).pages(given), right)
            made = Layout(3, height, across, gap, True).pages(given)
            self.assertEqual(made[:-1], right[:-1])
            last = right[-1]
            for low in range(1, height + 1):
                begin = columns[across * (len(right) - 1)][0]
                found, good = slow_columns(blocks, low, gap, begin)
                if good and len(found) <= across:
                    last = [column for _, column in found]
                    balanced += last != right[-1]
                    break
            self.assertEqual(made[-1], last)
        self.assertGreater(balanced, 50)


if __name__ == "__main__":
    unittest.main()
