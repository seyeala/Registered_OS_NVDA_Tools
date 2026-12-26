"""Makes a test for records out of the parts of a query."""

from .tokens import QueryError, tokens
from .values import holds, lookup


class Parser:
    def __init__(self, text):
        self._tokens = tokens(text)
        self._at = 0

    def parse(self):
        """A function from record to whether the query is true for it."""
        if self._next.kind == "end":
            return lambda record: True
        test = self._either()
        if self._next.kind != "end":
            self._fail()
        return test

    @property
    def _next(self):
        return self._tokens[self._at]

    def _fail(self):
        raise QueryError("not expected", self._next.position)

    def _take(self, kind, *values):
        """The next part if it is of this kind, and one of these values if there are any."""
        token = self._next
        if token.kind != kind or (values and token.value not in values):
            return None
        self._at += 1
        return token

    def _must(self, kind, *values):
        return self._take(kind, *values) or self._fail()

    def _either(self):
        left = self._both()
        if self._take("sign", "or"):
            right = self._either()
            return lambda record: left(record) or right(record)
        return left

    def _both(self):
        if self._take("sign", "not"):
            test = self._both()
            return lambda record: not test(record)
        left = self._single()
        if self._take("sign", "and"):
            right = self._both()
            return lambda record: left(record) and right(record)
        return left

    def _single(self):
        if self._take("sign", "("):
            test = self._either()
            self._must("sign", ")")
            return test
        field = self._must("word").value
        sign = self._must("operator").value
        wanted = self._must("literal").value
        return lambda record: holds(lookup(record, field), sign, wanted)
