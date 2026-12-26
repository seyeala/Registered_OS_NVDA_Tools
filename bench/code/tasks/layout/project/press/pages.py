"""Putting lines into columns and columns into pages."""

from .blocks import LayoutError
from .wrap import wrap


class Layout:
    def __init__(self, width, height, columns=1, gap=1):
        if height < 1 or columns < 1 or gap < 0:
            raise LayoutError("a page needs room")
        self.width = width
        self.height = height
        self.columns = columns
        self.gap = gap

    def pages(self, blocks):
        columns = self._fill(blocks)
        return [columns[at : at + self.columns] for at in range(0, len(columns), self.columns)]

    def _fill(self, blocks):
        columns = []
        column = []
        for block in blocks:
            lines = wrap(block.text, self.width, block.indent)
            if column:
                room = self.height - len(column) - self.gap
                if room < self._least(block, len(lines)):
                    columns.append(column)
                    column = []
                else:
                    column += [""] * self.gap
            while len(column) + len(lines) > self.height:
                take = self.height - len(column)
                if len(lines) - take < 2 < take:
                    take -= 1
                columns.append(column + lines[:take])
                column = []
                lines = lines[take:]
            column += lines
        if column:
            columns.append(column)
        return columns

    def _least(self, block, count):
        """The room without which a block is not begun."""
        if block.with_next:
            return count + self.gap + 1
        if block.keep:
            return count
        return min(count, 2)
