"""The things a calendar is about."""

from dataclasses import dataclass


class BookingError(Exception):
    """A booking that cannot be made or found."""


@dataclass(frozen=True)
class Room:
    name: str
    seats: int
    cleaning: int = 0


@dataclass(frozen=True)
class Closure:
    start: int
    end: int
    room: str | None = None


@dataclass(frozen=True)
class Booking:
    id: int
    room: str
    start: int
    end: int
    people: int
