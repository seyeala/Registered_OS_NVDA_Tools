"""Finding out what the texts in a column are."""

import datetime
from decimal import Decimal, InvalidOperation

from .table import Table

KINDS = (int, Decimal, datetime.date.fromisoformat, str)


def typed(table):
    columns = [_convert(table.column(name)) for name in table.names]
    return Table(table.names, zip(*columns))


def _convert(values):
    for kind in KINDS:
        try:
            return [None if value is None else kind(value) for value in values]
        except (ValueError, InvalidOperation):
            continue
    return values
