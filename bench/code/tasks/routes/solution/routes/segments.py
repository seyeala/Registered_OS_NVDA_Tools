"""The kinds of segments a pattern is made of."""

from dataclasses import dataclass

from .errors import RouteError

LITERAL, INT, PLAIN, REST = range(4)
KINDS = {"int": INT, "": PLAIN, "rest": REST}


@dataclass(frozen=True)
class Segment:
    kind: int
    text: str  # of a literal, or the name of a parameter


def read_segment(source):
    if not source:
        raise RouteError("a segment is empty")
    if not (source.startswith("{") and source.endswith("}")):
        return Segment(LITERAL, source)
    name, _, kind = source[1:-1].partition(":")
    if not name.isidentifier() or kind not in KINDS:
        raise RouteError(f"bad parameter {source}")
    return Segment(KINDS[kind], name)


def read_int(text):
    """The value of an int parameter, or None."""
    return int(text) if text.isascii() and text.isdigit() else None
