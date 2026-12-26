"""Reading delimited text."""

from .table import Table, TableError


def parse(text, delimiter=","):
    names = None
    rows = []
    for line, fields in _records(text, delimiter):
        if names is None:
            if None in fields:
                raise TableError("a column has no name", line)
            names = fields
        elif len(fields) != len(names):
            raise TableError(f"{len(fields)} fields, not {len(names)}", line)
        else:
            rows.append(fields)
    if names is None:
        raise TableError("there are no names", 1)
    return Table(names, rows)


def _records(text, delimiter):
    """The number of the line and the fields of every record."""
    at = 0
    line = 0
    while at < len(text):
        line += 1
        fields = []
        more = True
        while more:
            if text.startswith('"', at):
                value, at = _quoted(text, at + 1, line)
            else:
                value, at = _plain(text, at, delimiter)
            fields.append(value or None)
            more = text.startswith(delimiter, at)
            if more:
                at += len(delimiter)
            elif at < len(text):
                end = _line_end(text, at)
                if not end:
                    raise TableError("something follows a closing quote", line)
                at += end
        if fields != [None]:
            yield line, fields


def _line_end(text, at):
    """How long the line end is that begins here, 0 if there is none."""
    if text.startswith("\n", at):
        return 1
    return 2 if text.startswith("\r\n", at) else 0


def _plain(text, at, delimiter):
    start = at
    while at < len(text) and not text.startswith(delimiter, at) and not _line_end(text, at):
        at += 1
    return text[start:at], at


def _quoted(text, at, line):
    value = ""
    while True:
        end = text.find('"', at)
        if end < 0:
            raise TableError("a quote is not closed", line)
        value += text[at:end]
        if not text.startswith('""', end):
            return value, end + 1
        value += '"'
        at = end + 2
