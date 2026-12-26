"""Lots and reservations."""

from dataclasses import dataclass, field


class StockError(Exception):
    """Something the warehouse cannot do."""


@dataclass
class Lot:
    name: str
    sku: str
    quantity: int
    received: int
    expires: int | None


@dataclass
class Reservation:
    ref: str
    sku: str
    until: int
    holds: dict[str, int] = field(default_factory=dict)  # lot name -> quantity
