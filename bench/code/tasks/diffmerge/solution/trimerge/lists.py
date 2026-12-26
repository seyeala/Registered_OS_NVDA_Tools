"""Merging two versions of a list."""

from .values import among


def merge_lists(base, ours, theirs):
    """Our list with what they added and without what they removed."""
    out = [value for value in ours if among(value, theirs) or not among(value, base)]
    return out + [value for value in theirs if not among(value, base) and not among(value, ours)]
