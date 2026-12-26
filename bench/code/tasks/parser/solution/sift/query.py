"""What other programs use."""

from .grammar import Parser
from .values import lookup, rank


class Query:
    """A query that has been read."""

    def __init__(self, text):
        self.text = text
        self._test, self._order = Parser(text).parse()

    def run(self, records):
        out = [record for record in records if self._test(record)]
        # Sorting is stable, so the first field comes last.
        for field, down in reversed(self._order):
            ranked = [(rank(lookup(record, field)), record) for record in out]
            some = [pair for pair in ranked if pair[0] is not None]
            some.sort(key=lambda pair: pair[0], reverse=down)
            out = [pair[1] for pair in some + [pair for pair in ranked if pair[0] is None]]
        return out


def sift(records, text):
    """The records for which the query is true."""
    return Query(text).run(records)
