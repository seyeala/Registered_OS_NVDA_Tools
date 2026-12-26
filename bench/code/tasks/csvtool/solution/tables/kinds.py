"""Finding out what the texts in a column are."""

import datetime
import re
from decimal import Decimal

from .table import Table

_WHOLE = "-?(0|[1-9][0-9]*)"
KINDS = (
    (_WHOLE, int),
    (_WHOLE + r"(\.[0-9]+)?", Decimal),
    ("[0-9]{4}-[0-9]{2}-[0-9]{2}", datetime.date.fromisoformat),
)


def typed(table):
    columns = [_convert(table.column(name)) for name in table.names]
    return Table(table.names, zip(*columns))


def _convert(values):
    there = [value for value in values if value is not None]
    if not there:
        return values
    for pattern, kind in KINDS:
        if all(re.fullmatch(pattern, value) for value in there):
            try:
                return [None if value is None else kind(value) for value in values]
            except ValueError:  # no such day
                continue
    return values
