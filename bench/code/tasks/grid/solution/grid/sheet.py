"""The sheet: contents of cells and their values."""

from .names import Error, read_cell
from .reading import Unreadable, cells_of, read, with_rows
from .working import work_out


class Sheet:
    def __init__(self):
        self._contents = {}
        self._trees = {}  # of the formulas that can be read
        self._values = {}  # of formulas, as far as they are known

    def set(self, cell, content):
        self._put(read_cell(cell), content)
        self._values.clear()

    def insert_rows(self, row, count=1):
        self._check(row, count)

        def moved(rows):
            return [one + count if one >= row else one for one in rows]

        self._move(moved)

    def delete_rows(self, row, count=1):
        self._check(row, count)
        end = row + count

        def moved(rows):
            if min(rows) >= row and max(rows) < end:
                return None
            out = []
            for one in rows:
                if one >= end:
                    out.append(one - count)
                elif one >= row:
                    # The nearest row that is left, on the side where the other corner is.
                    out.append(row if one == min(rows) else row - 1)
                else:
                    out.append(one)
            return out

        self._move(moved)

    def _check(self, row, count):
        if row < 1 or count < 1:
            raise ValueError("rows are counted from 1")

    def _move(self, moved):
        """Put all contents where they belong, given the new rows for a list of rows."""
        before, trees = self._contents, self._trees
        self._contents, self._trees = {}, {}
        self._values.clear()
        for (row, column), content in before.items():
            rows = moved([row])
            if rows is not None:
                if (row, column) in trees:
                    content = with_rows(content, moved)
                self._put((rows[0], column), content)

    def _put(self, at, content):
        self._contents.pop(at, None)
        self._trees.pop(at, None)
        if content is not None and content != "":
            self._contents[at] = content
            if is_formula(content):
                try:
                    self._trees[at] = read(content[1:])
                except Unreadable:
                    pass

    def content(self, cell):
        return self._contents.get(read_cell(cell))

    def value(self, cell):
        return self._value(read_cell(cell))

    def _value(self, at):
        content = self._contents.get(at)
        if not is_formula(content):
            return content
        if at not in self._trees:
            return Error("#SYNTAX!")
        if at not in self._values:
            if self._in_circle(at):
                value = Error("#CYCLE!")
            else:
                value = work_out(self._trees[at], self._value)
            self._values[at] = 0 if value is None else value
        return self._values[at]

    def _in_circle(self, at):
        """Whether a formula refers to its own cell in the end."""
        seen, ahead = set(), [at]
        while ahead:
            tree = self._trees.get(ahead.pop())
            for cell in cells_of(tree) - seen if tree else ():
                if cell == at:
                    return True
                seen.add(cell)
                ahead.append(cell)
        return False


def is_formula(content):
    return isinstance(content, str) and content.startswith("=")
