"""Cuts a query into its parts."""

import re
from dataclasses import dataclass
from typing import Any


class QueryError(Exception):
    """A query that cannot be read."""

    def __init__(self, message, position):
        super().__init__(f"{message} at {position}")
        self.position = position


@dataclass(frozen=True)
class Token:
    kind: str  # "word", "literal", "operator", "sign" or "end"
    value: Any
    position: int


KEYWORDS = {"and", "or", "not"}
CONSTANTS = {"true": True, "false": False, "null": None}
PATTERN = re.compile(
    r"""(?P<space>\s+)
    | (?P<number>-?\d+(\.\d+)?)
    | (?P<word>[^\W\d]\w*(\.[^\W\d]\w*)*)
    | (?P<operator>!=|<=|>=|[=<>~])
    | (?P<sign>[(),])""",
    re.VERBOSE,
)


def tokens(text):
    out = []
    at = 0
    while at < len(text):
        if text[at] in "\"'":
            value, end = read_string(text, at)
            out.append(Token("literal", value, at))
            at = end
            continue
        match = PATTERN.match(text, at)
        if match is None:
            raise QueryError("not understood", at)
        kind, part = match.lastgroup, match.group()
        if match["number"]:
            out.append(Token("literal", float(part) if "." in part else int(part), at))
        elif match["word"]:
            low = part.lower()
            if low in CONSTANTS:
                out.append(Token("literal", CONSTANTS[low], at))
            elif low in KEYWORDS:
                out.append(Token("sign", low, at))
            else:
                out.append(Token("word", part, at))
        elif kind != "space":
            out.append(Token(kind, part, at))
        at = match.end()
    out.append(Token("end", None, len(text)))
    return out


def read_string(text, start):
    """The string that begins here, and where it ends."""
    quote, value, at = text[start], "", start + 1
    while at < len(text):
        if text[at] == quote:
            return value, at + 1
        if text[at] == "\\":
            if text[at + 1 : at + 2] not in ("\\", '"', "'"):
                raise QueryError("a wrong escape", at)
            at += 1
        value += text[at]
        at += 1
    raise QueryError("the string does not end", start)
