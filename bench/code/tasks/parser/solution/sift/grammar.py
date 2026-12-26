"""Makes a test for records out of the parts of a query."""

from .tokens import QueryError, tokens
from .values import between, holds, lookup


class Parser:
    def __init__(self, text):
        self._tokens = tokens(text)
        self._at = 0

    def parse(self):
        """A function from record to whether the query is true for it, and what to sort by: pairs of
        a field and whether it is turned round."""
        if self._next.kind == "end":
            return (lambda record: True), []
        only_sorts = self._is_word("order") and self._is_word("by", 1)
        test = (lambda record: True) if only_sorts else self._either()
        order = self._order() if self._word("order") else []
        if self._next.kind != "end":
            self._fail()
        return test, order

    def _order(self):
        self._word("by") or self._fail()
        out = []
        while True:
            field = self._must("word").value
            down = self._word("desc")
            if not down:
                self._word("asc")
            out.append((field, down))
            if not self._take("sign", ","):
                return out

    def _is_word(self, word, ahead=0):
        token = self._tokens[min(self._at + ahead, len(self._tokens) - 1)]
        return token.kind == "word" and token.value.lower() == word

    def _word(self, word):
        """Whether the next part is this word, which is then taken."""
        found = self._is_word(word)
        self._at += found
        return found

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
        left = self._single()
        if self._take("sign", "and"):
            right = self._both()
            return lambda record: left(record) and right(record)
        return left

    def _single(self):
        if self._take("sign", "not"):
            test = self._single()
            return lambda record: not test(record)
        if self._take("sign", "("):
            test = self._either()
            self._must("sign", ")")
            return test
        field = self._must("word").value
        if self._take("sign", "not"):
            test = self._special(field) or self._fail()
            return lambda record: not test(record)
        test = self._special(field)
        if test:
            return test
        sign = self._must("operator").value
        wanted = self._must("literal").value
        return lambda record: holds(lookup(record, field), sign, wanted)

    def _special(self, field):
        """What follows a field if it is `in` or `between`."""
        if self._word("in"):
            self._must("sign", "(")
            wanted = [self._must("literal").value]
            while self._take("sign", ","):
                wanted.append(self._must("literal").value)
            self._must("sign", ")")
            return lambda record: any(holds(lookup(record, field), "=", one) for one in wanted)
        if self._word("between"):
            low = self._must("literal").value
            self._must("sign", "and")
            high = self._must("literal").value
            return lambda record: between(lookup(record, field), low, high)
        return None
