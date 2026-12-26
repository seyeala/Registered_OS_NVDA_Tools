"""Settling conflicts."""

from copy import deepcopy

from .model import MISSING, MergeError, Result


def resolve(result, choices):
    """A new result in which the conflicts chosen for are settled."""
    known = {(conflict.id, conflict.field) for conflict in result.conflicts}
    for key, side in choices.items():
        if key not in known:
            raise MergeError(f"no conflict {key}")
        if side not in ("base", "ours", "theirs"):
            raise MergeError(f"no side {side!r}")
    new = Result(deepcopy(result.records))
    for conflict in result.conflicts:
        key = (conflict.id, conflict.field)
        if key not in choices:
            new.conflicts.append(deepcopy(conflict))
            continue
        state = deepcopy(getattr(conflict, choices[key]))
        place, name = (
            (new.records, conflict.id)
            if conflict.field is None
            else (new.records[conflict.id], conflict.field)
        )
        if state is MISSING:
            place.pop(name, None)
        else:
            place[name] = state
    return new
