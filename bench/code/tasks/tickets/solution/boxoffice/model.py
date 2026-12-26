"""Shows, holds and orders."""

from dataclasses import dataclass


class TicketError(Exception):
    """Something that cannot be sold, bought or given back."""


@dataclass(frozen=True)
class Show:
    name: str
    starts: int
    seats: dict[str, int]
    prices: dict[str, int]
    rules: tuple = ()
    limit: int | None = None


@dataclass(frozen=True)
class Hold:
    id: int
    show: str
    category: str
    count: int
    expires: int
    price: int
    customer: str | None = None


@dataclass(frozen=True)
class Order:
    id: int
    show: str
    category: str
    count: int
    total: int
    returned: int = 0
    customer: str | None = None
