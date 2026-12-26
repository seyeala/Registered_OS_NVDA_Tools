"""What a merge returns."""

from dataclasses import dataclass, field
from typing import Any


class MergeError(Exception):
    """Something was asked for that cannot be done."""


class _Missing:
    def __repr__(self):
        return "MISSING"

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


MISSING = _Missing()


@dataclass(frozen=True)
class Conflict:
    id: str
    field: str | None
    base: Any
    ours: Any
    theirs: Any


@dataclass
class Result:
    records: dict = field(default_factory=dict)
    conflicts: list = field(default_factory=list)
