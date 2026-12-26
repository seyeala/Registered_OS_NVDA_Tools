"""One thing in the cache."""

from dataclasses import dataclass
from typing import Any


@dataclass
class Entry:
    key: Any
    value: Any
    size: int
    expires: float | None
    tags: frozenset
    pinned: bool
    used: float

    def expired(self, now):
        return self.expires is not None and now > self.expires
