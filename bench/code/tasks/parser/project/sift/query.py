"""What other programs use."""

from .grammar import Parser

_known = {}


class Query:
    """A query that has been read."""

    def __init__(self, text):
        self.text = text
        key = " ".join(text.split())
        if key not in _known:
            _known[key] = Parser(text).parse()
        self._test = _known[key]

    def run(self, records):
        return [record for record in records if self._test(record)]


def sift(records, text):
    """The records for which the query is true."""
    return Query(text).run(records)
