"""What to buy."""

from dataclasses import dataclass
from fractions import Fraction

from .units import KINDS, convert, kind_of


@dataclass(frozen=True)
class Item:
    name: str
    amount: Fraction
    unit: str = ""


def _key(name, unit):
    return name.strip().lower(), KINDS.index(kind_of(unit))


def shopping_list(recipes, pantry=()):
    items = {}
    for recipe in recipes:
        for need in recipe.needs():
            key = _key(need.name, need.unit)
            if key in items:
                old = items[key]
                more = convert(need.amount, need.unit, old.unit)
                items[key] = Item(old.name, old.amount + more, old.unit)
            else:
                items[key] = Item(need.name.strip(), Fraction(need.amount), need.unit)
    for stock in pantry:
        key = _key(stock.name, stock.unit)
        if key in items:
            old = items[key]
            left = old.amount - convert(stock.amount, stock.unit, old.unit)
            if left > 0:
                items[key] = Item(old.name, left, old.unit)
            else:
                del items[key]
    return [items[key] for key in sorted(items)]
