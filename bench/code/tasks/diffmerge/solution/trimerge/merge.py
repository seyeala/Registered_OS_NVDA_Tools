"""Merging whole tables."""

from copy import deepcopy

from .fields import merge_fields
from .model import MISSING, Conflict, Result
from .values import same, unique


def merge(base, ours, theirs, counters=()):
    """Merge two edited copies of a table."""
    result = Result()
    for id in unique([*base, *ours, *theirs]):
        record, conflicts = merge_record(
            id, base.get(id, MISSING), ours.get(id, MISSING), theirs.get(id, MISSING),
            counters,
        )
        if record is not MISSING:
            result.records[id] = deepcopy(record)
        result.conflicts += deepcopy(conflicts)
    result.conflicts.sort(key=lambda conflict: (conflict.id, conflict.field or ""))
    return result


def merge_record(id, base, ours, theirs, counters=()):
    """The merged record, or MISSING, and its conflicts."""
    if ours is not MISSING and theirs is not MISSING:
        return merge_fields(id, {} if base is MISSING else base, ours, theirs, counters)
    if ours is MISSING and theirs is MISSING:
        return MISSING, []
    left = theirs if ours is MISSING else ours
    if base is MISSING:
        return dict(left), []
    if same(left, base):
        return MISSING, []
    return dict(left), [Conflict(id, None, base, ours, theirs)]
