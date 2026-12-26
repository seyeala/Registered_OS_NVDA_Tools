"""People and their leave."""

from dataclasses import dataclass
from datetime import date


class LeaveError(Exception):
    """Leave that cannot be granted or found."""


@dataclass(frozen=True)
class Person:
    name: str
    yearly: int
    first: date
    last: date | None = None
    weekdays: tuple[int, ...] = (0, 1, 2, 3, 4)

    def employed(self, day):
        return self.first <= day and (self.last is None or day <= self.last)


@dataclass(frozen=True)
class Leave:
    id: int
    person: str
    first: date
    last: date
    from_noon: bool = False
    until_noon: bool = False

    def halves(self):
        """Begin and end, counted in half days since the year 1."""
        return (
            self.first.toordinal() * 2 + self.from_noon,
            self.last.toordinal() * 2 + 2 - self.until_noon,
        )
