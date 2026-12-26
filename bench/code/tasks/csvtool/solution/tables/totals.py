"""One value for many."""

from decimal import ROUND_HALF_UP, Decimal


class TableError(Exception):
    """A text that is no table, or a question that a table cannot answer."""

    def __init__(self, message, line=None):
        super().__init__(message)
        self.line = line


def total(how, values):
    there = [value for value in values if value is not None]
    if how == "count":
        return len(there)
    if how not in ("sum", "min", "max", "mean"):
        raise TableError(f"cannot do {how!r}")
    if how in ("sum", "mean") and not all(isinstance(v, (int, Decimal)) for v in there):
        raise TableError(f"{how} needs numbers")
    if not there:
        return None
    if how == "min":
        return min(there)
    if how == "max":
        return max(there)
    if how == "sum":
        return sum(there)
    mean = Decimal(sum(there)) / len(there)
    return mean.quantize(Decimal("0.0001"), ROUND_HALF_UP)
