"""Writing delimited text."""

import datetime
from decimal import Decimal


def dump(table, delimiter=","):
    lines = [table.names, *table.rows]
    return "".join(
        delimiter.join(_field(value, delimiter) for value in line) + "\n" for line in lines
    )


def as_text(value):
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, "f")
    return str(value)


def _field(value, delimiter):
    if value is None:
        return ""
    text = as_text(value)
    if not text or any(mark in text for mark in (delimiter, '"', "\n", "\r")):
        return '"' + text.replace('"', '""') + '"'
    return text
