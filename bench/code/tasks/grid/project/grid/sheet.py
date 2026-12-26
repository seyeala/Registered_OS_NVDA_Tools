"""The sheet: contents of cells and their values."""

from .names import Error, read_cell
from .reading import Unreadable, cells_of, read
from .working import work_out


class Sheet:
    def __init__(self):
        self._contents = {}
        self._trees = {}  # of the formulas that can be read
        self._values = {}  # of formulas, as far as they are known
        self._working = set()

    def set(self, cell, content):
        at = read_cell(cell)
        self._contents.pop(at, None)
        self._trees.pop(at, None)
        if content is not None and content != "":
            self._contents[at] = content
            if is_formula(content):
                try:
                    self._trees[at] = read(content[1:])
                except Unreadable:
                    pass
        self._values.pop(at, None)
        for other, tree in self._trees.items():
            if at in cells_of(tree):
                self._values.pop(other, None)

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
        if at in self._working:
            return Error("#CYCLE!")
        if at not in self._values:
            self._working.add(at)
            value = work_out(self._trees[at], self._value)
            self._working.discard(at)
            self._values[at] = 0 if value is None else value
        return self._values[at]


def is_formula(content):
    return isinstance(content, str) and content.startswith("=")
