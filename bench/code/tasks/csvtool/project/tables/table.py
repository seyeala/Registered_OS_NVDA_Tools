"""Tables and the questions one can ask them."""

from .totals import TableError, total


class Table:
    def __init__(self, names, rows=()):
        self.names = list(names)
        self.rows = [tuple(row) for row in rows]
        if len(set(self.names)) != len(self.names):
            raise TableError("two columns have the same name")

    def __eq__(self, other):
        if not isinstance(other, Table):
            return NotImplemented
        return self.names == other.names and self.rows == other.rows

    def __repr__(self):
        return f"Table({self.names!r}, {self.rows!r})"

    def _place(self, name):
        if name not in self.names:
            raise TableError(f"no column {name!r}")
        return self.names.index(name)

    def column(self, name):
        place = self._place(name)
        return [row[place] for row in self.rows]

    def sorted_by(self, name, reverse=False):
        place = self._place(name)
        there = [row for row in self.rows if row[place] is not None]
        missing = [row for row in self.rows if row[place] is None]
        rows = sorted(there, key=lambda row: row[place]) + missing
        return Table(self.names, rows[::-1] if reverse else rows)

    def group(self, by, totals):
        places = [self._place(name) for name in by]
        wanted = [(how, self._place(name)) for how, name in totals]
        groups = {} if by else {(): []}
        for row in self.rows:
            groups.setdefault(tuple(row[place] for place in places), []).append(row)
        names = [*by, *(f"{how}({name})" for how, name in totals)]
        return Table(
            names,
            [
                (*key, *(total(how, [row[place] for row in rows]) for how, place in wanted))
                for key, rows in groups.items()
            ],
        )
