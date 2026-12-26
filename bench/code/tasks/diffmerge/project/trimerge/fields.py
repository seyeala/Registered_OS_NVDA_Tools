"""Merging one record field by field."""

from .lists import merge_lists
from .model import MISSING, Conflict
from .values import same, unique


def merge_field(base, ours, theirs):
    """The merged state, and whether there is a conflict."""
    if isinstance(ours, list) and isinstance(theirs, list):
        if base is MISSING:
            return merge_lists([], ours, theirs), False
        if isinstance(base, list):
            return merge_lists(base, ours, theirs), False
    if same(ours, theirs) or same(theirs, base):
        return ours, False
    if same(ours, base):
        return theirs, False
    return ours, True


def merge_fields(id, base, ours, theirs):
    """The merged record and its conflicts."""
    record, conflicts = {}, []
    for name in unique([*base, *ours, *theirs]):
        states = [side.get(name, MISSING) for side in (base, ours, theirs)]
        value, clash = merge_field(*states)
        if clash:
            conflicts.append(Conflict(id, name, *states))
        if value is not MISSING:
            record[name] = value
    return record, conflicts
