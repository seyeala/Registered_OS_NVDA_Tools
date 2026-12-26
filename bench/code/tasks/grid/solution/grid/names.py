"""Names of cells, and errors. Inside, a cell is (row, column), both from 1."""

import re
from dataclasses import dataclass

CELL = re.compile(r"\$?([A-Za-z]+)\$?([1-9][0-9]*)")


@dataclass(frozen=True)
class Error:
    code: str


def read_cell(name):
    match = CELL.fullmatch(name)
    if not match:
        raise ValueError(f"{name!r} is no cell")
    column = 0
    for letter in match[1].upper():
        column = column * 26 + ord(letter) - ord("A") + 1
    return int(match[2]), column


def cells_between(first, last):
    """The cells of a range between two opposite corners, row by row."""
    rows, columns = sorted((first[0], last[0])), sorted((first[1], last[1]))
    return [
        (row, column)
        for row in range(rows[0], rows[1] + 1)
        for column in range(columns[0], columns[1] + 1)
    ]
