"""Writing delimited text."""

import datetime


def dump(table, delimiter=","):
    lines = [table.names, *table.rows]
    return "".join(
        delimiter.join(_field(value, delimiter) for value in line) + "\n" for line in lines
    )


def as_text(value):
    if isinstance(value, datetime.date):
        return value.isoformat()
    return str(value)


def _field(value, delimiter):
    if value is None:
        return ""
    text = as_text(value)
    if any(mark in text for mark in (delimiter, '"', "\n")):
        return '"' + text.replace('"', '""') + '"'
    return text
