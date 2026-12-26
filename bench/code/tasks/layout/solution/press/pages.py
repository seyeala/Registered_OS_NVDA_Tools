"""Putting lines into columns and columns into pages."""

from dataclasses import dataclass

from .blocks import Block, LayoutError
from .wrap import wrap


@dataclass(frozen=True)
class Line:
    text: str
    block: Block
    number: int  # in its block, from 0
    count: int  # of the lines of its block


class Layout:
    def __init__(self, width, height, columns=1, gap=1, balance=False):
        if height < 1 or columns < 1 or gap < 0:
            raise LayoutError("a page needs room")
        self.width = width
        self.height = height
        self.columns = columns
        self.gap = gap
        self.balance = balance

    def pages(self, blocks):
        lines = []
        for block in blocks:
            texts = wrap(block.text, self.width, block.indent)
            lines += [Line(text, block, n, len(texts)) for n, text in enumerate(texts)]
        columns, _ = self._fill(lines, self.height)
        pages = [columns[at : at + self.columns] for at in range(0, len(columns), self.columns)]
        if self.balance and pages:
            pages[-1] = self._balanced(pages[-1])
        return [[self._texts(column) for column in page] for page in pages]

    def _balanced(self, page):
        lines = [line for column in page for line in column]
        for height in range(1, self.height + 1):
            columns, allowed = self._fill(lines, height)
            if allowed and len(columns) <= self.columns:
                return columns
        return page

    def _fill(self, lines, height):
        """The columns, and whether all of them end where they may."""
        columns = []
        allowed = True
        start = 0
        while start < len(lines):
            end, good = self._end(lines, start, height)
            columns.append(lines[start:end])
            allowed = allowed and good
            start = end
        return columns, allowed

    def _end(self, lines, start, height):
        """Where the column ends that begins here, and whether it may."""
        end = start + 1
        used = 1
        while end < len(lines):
            used += 1 if lines[end].number else 1 + self.gap
            if used > height:
                break
            end += 1
        if end == len(lines):
            return end, True
        for place in range(end, start, -1):
            if _may_end(lines[place - 1], lines[place]):
                return place, True
        return end, False

    def _texts(self, column):
        out = []
        for line in column:
            if out and line.number == 0:
                out += [""] * self.gap
            out.append(line.text)
        return out


def _may_end(last, following):
    """Whether a column may end between these two lines."""
    if following.number == 0:
        return not last.block.with_next
    return not last.block.keep and 2 <= following.number <= following.count - 2
