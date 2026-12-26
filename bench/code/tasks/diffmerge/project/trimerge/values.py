"""Comparing states of a field or a record."""

from .model import MISSING


def same(a, b):
    if a is MISSING or b is MISSING:
        return a is b
    return type(a) is type(b) and a == b


def unique(names):
    """The names without repetitions, in the order they first appear."""
    return list(dict.fromkeys(names))
