"""Comparing states of a field or a record."""

from .model import MISSING


def same(a, b):
    if a is MISSING or b is MISSING:
        return a is b
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[name], b[name]) for name in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(map(same, a, b))
    return a == b


def among(value, values):
    return any(same(value, other) for other in values)


def unique(names):
    """The names without repetitions, in the order they first appear."""
    return list(dict.fromkeys(names))
