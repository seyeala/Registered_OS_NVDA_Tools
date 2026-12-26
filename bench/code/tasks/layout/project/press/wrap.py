"""Breaking a text into lines."""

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
    for word in text.split():
        space = " "
        for piece in _pieces(word):
            if not empty and len(line + space + piece) <= width:
                line += space + piece
            elif empty and len(line + piece) <= width:
                line += piece
            else:
                if not empty:
                    lines.append(line)
                while len(piece) > width:
                    lines.append(piece[:width])
                    piece = piece[width:]
                line = piece
            empty = False
            space = ""
    if not empty:
        lines.append(line)
    return lines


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
