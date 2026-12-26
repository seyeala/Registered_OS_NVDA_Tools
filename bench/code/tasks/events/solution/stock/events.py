"""What can happen to a stock."""

from dataclasses import dataclass


class StockError(Exception):
    """An entry or a question that makes no sense."""


KINDS = ("received", "shipped", "counted")


@dataclass(frozen=True)
class Event:
    id: int
    place: str
    kind: str
    item: str
    amount: int
    at: int


def check(kind, amount):
    if kind not in KINDS:
        raise StockError(f"no kind {kind!r}")
    if amount < (0 if kind == "counted" else 1):
        raise StockError(f"{amount} cannot be {kind}")


def apply(level, event):
    """Change the level by what happened."""
    if event.kind == "counted":
        level[event.item] = event.amount
    else:
        change = event.amount if event.kind == "received" else -event.amount
        level[event.item] = level.get(event.item, 0) + change
    if level[event.item] == 0:
        del level[event.item]
