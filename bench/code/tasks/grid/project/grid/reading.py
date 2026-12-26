"""Reading formulas into trees of tuples."""

import re

from .names import cells_between, read_cell

FUNCTIONS = ("SUM", "COUNT", "MIN", "MAX")
RANKS = ("&", "+-", "*/")
CELL = r"\$?[A-Za-z]+\$?[1-9][0-9]*(?![A-Za-z0-9])"
TOKEN = re.compile(
    rf"""(?P<space>\s+)|(?P<text>"[^"]*")|(?P<range>{CELL}:{CELL})|(?P<cell>{CELL})"""
    r"""|(?P<name>[A-Za-z]+)|(?P<number>[0-9]+(?:\.[0-9]+)?)|(?P<sign>[-+*/&(),])"""
)


class Unreadable(Exception):
    pass


def split(source):
    """The (kind, text) of all tokens but spaces."""
    out = []
    at = 0
    while at < len(source):
        match = TOKEN.match(source, at)
        if not match:
            raise Unreadable(source)
        if match.lastgroup != "space":
            out.append((match.lastgroup, match[0]))
        at = match.end()
    return out


def read(source):
    """The tree of a formula, given without its equals sign."""
    reader = Reader(split(source))
    tree = reader.joined(0)
    if reader.tokens:
        raise Unreadable(source)
    return tree


class Reader:
    def __init__(self, tokens):
        self.tokens = tokens

    def next(self, *wanted):
        """Take the next token, if it is one of the wanted signs or none are given."""
        if self.tokens and (not wanted or self.tokens[0][1] in wanted):
            return self.tokens.pop(0)
        return None

    def joined(self, rank):
        """Values joined by operators of this rank or a closer one."""
        if rank == len(RANKS):
            return self.single()
        left = self.joined(rank + 1)
        sign = self.next(*RANKS[rank])
        if sign:
            return ("operator", sign[1], left, self.joined(rank))
        return left

    def single(self):
        kind, text = self.next() or ("end", "")
        if kind == "number":
            return ("value", float(text) if "." in text else int(text))
        if kind == "text":
            return ("value", text[1:-1])
        if kind == "cell":
            return ("cell", read_cell(text))
        if text == "-":
            return ("operator", "-", ("value", 0), self.single())
        if text == "(":
            tree = self.joined(0)
        elif kind == "name" and text.upper() in FUNCTIONS and self.next("("):
            arguments = [self.argument()]
            while self.next(","):
                arguments.append(self.argument())
            tree = ("function", text.upper(), arguments)
        else:
            raise Unreadable(text)
        if not self.next(")"):
            raise Unreadable(text)
        return tree

    def argument(self):
        if self.tokens and self.tokens[0][0] == "range":
            first, last = self.next()[1].split(":")
            return ("range", cells_between(read_cell(first), read_cell(last)))
        return self.joined(0)


def cells_of(tree):
    """All cells a tree refers to."""
    if tree[0] == "cell":
        return {tree[1]}
    if tree[0] == "range":
        return set(tree[1])
    if tree[0] == "operator":
        return cells_of(tree[2]) | cells_of(tree[3])
    if tree[0] == "function":
        return set().union(*map(cells_of, tree[2]))
    return set()
