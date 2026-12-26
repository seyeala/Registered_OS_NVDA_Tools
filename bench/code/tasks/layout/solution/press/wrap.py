"""Breaking a text into lines."""

import re
import unicodedata

from .blocks import LayoutError


def display_width(text):
    return sum(_places(char) for char in text)


def _places(char):
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def wrap(text, width, indent=0):
    if width < 2 or not 0 <= indent <= width - 2:
        raise LayoutError(f"no lines of width {width} with an indent of {indent}")
    lines = []
    line = " " * indent
    empty = True
    for word in re.findall(r"[^ \t\n\r]+", text):
        space = " "
        for piece in _pieces(word):
            if not empty:
                if display_width(line + space + piece) <= width:
                    line += space + piece
                    space = ""
                    continue
                lines.append(line)
                line = ""
            while display_width(line + piece) > width:
                end = _fitting(piece, width - display_width(line))
                lines.append(line + piece[:end])
                line, piece = "", piece[end:]
            line += piece
            empty = False
            space = ""
    if not empty:
        lines.append(line)
    return [line.replace("\u00a0", " ") for line in lines]


def _fitting(text, room):
    """How many characters of a text fit."""
    for at, char in enumerate(text):
        room -= _places(char)
        if room < 0:
            return at
    return len(text)


def _pieces(word):
    """The parts of a word between which a line may end."""
    out = []
    start = 0
    for at in range(1, len(word) - 1):
        if word[at] == "-" and word[at - 1].isalnum() and word[at + 1].isalnum():
            out.append(word[start : at + 1])
            start = at + 1
    out.append(word[start:])
    return out
