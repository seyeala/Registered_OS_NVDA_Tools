"""Merging whole tables."""

from .fields import merge_fields
from .model import MISSING, Conflict, Result
from .values import same, unique


def merge(base, ours, theirs):
    """Merge two edited copies of a table."""
    result = Result()
    for id in unique([*base, *ours, *theirs]):
        record, conflicts = merge_record(
            id, base.get(id, MISSING), ours.get(id, MISSING), theirs.get(id, MISSING)
        )
        if record and record is not MISSING:
            result.records[id] = record
        result.conflicts += conflicts
    result.conflicts.sort(key=lambda conflict: conflict.id)
    return result


def merge_record(id, base, ours, theirs):
    """The merged record, or MISSING, and its conflicts."""
    if ours is not MISSING and theirs is not MISSING:
        return merge_fields(id, {} if base is MISSING else base, ours, theirs)
    if ours is MISSING and theirs is MISSING:
        return MISSING, []
    left = theirs if ours is MISSING else ours
    if base is MISSING:
        return dict(left), []
    if same(left, base):
        return MISSING, []
    return dict(left), [Conflict(id, None, base, ours, theirs)]
