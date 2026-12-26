"""Merging two versions of a list."""


def merge_lists(base, ours, theirs):
    """Our list with what they added and without what they removed."""
    out = ours
    for value in base:
        if value not in theirs and value in out:
            out.remove(value)
    for value in theirs:
        if value not in base and value not in out:
            out.append(value)
    return out
