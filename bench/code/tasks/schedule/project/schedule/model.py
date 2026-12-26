"""Rules, events and occurrences."""

from dataclasses import dataclass, field
from datetime import date

KINDS = ("daily", "weekly", "monthly")


class ScheduleError(Exception):
    """An event or occurrence that is not there, or a change that is not possible."""


@dataclass(frozen=True)
class Rule:
    start: date
    kind: str
    every: int = 1
    weekdays: tuple = ()
    day: int | None = None
    until: date | None = None
    count: int | None = None

    def __post_init__(self):
        if self.kind not in KINDS or self.every < 1:
            raise ScheduleError("no such rule")


@dataclass
class Event:
    id: int
    title: str
    rule: Rule
    cancelled: set = field(default_factory=set)
    moved: dict = field(default_factory=dict)  # original date -> date


@dataclass(frozen=True)
class Occurrence:
    event_id: int
    title: str
    date: date
    original: date
