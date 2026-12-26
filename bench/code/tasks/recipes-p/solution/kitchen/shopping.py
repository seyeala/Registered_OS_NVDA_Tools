"""What to buy."""

import math
from dataclasses import dataclass
from fractions import Fraction

from .amounts import RecipeError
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
    out = []
    for key in sorted(items):
        item = items[key]
        if kind_of(item.unit) == "count":
            item = Item(item.name, Fraction(math.ceil(item.amount)), item.unit)
        if item.amount > 0:
            out.append(item)
    return out


@dataclass(frozen=True)
class Pack:
    name: str
    amount: Fraction
    unit: str
    price: int


@dataclass(frozen=True)
class Purchase:
    pack: Pack
    count: int


def purchases(items, packs):
    out = []
    for item in items:
        key = _key(item.name, item.unit)
        fitting = [pack for pack in packs if _key(pack.name, pack.unit) == key]
        if not fitting:
            raise RecipeError(f"no pack of {item.name}")
        out += _cheapest(item, fitting)
    return out


def _cheapest(item, packs):
    sizes = [convert(pack.amount, pack.unit, item.unit) for pack in packs]
    # Count in the greatest step that every pack is a multiple of.
    bottom = math.lcm(*(size.denominator for size in sizes))
    step = Fraction(math.gcd(*(int(size * bottom) for size in sizes)), bottom)
    steps = [int(size / step) for size in sizes]
    need = math.ceil(Fraction(item.amount) / step)
    # For each amount still needed: (price, amount bought, packs) and the pack to take first.
    best = [((0, 0, 0), None)]
    for left in range(1, need + 1):
        ways = []
        for number, (pack, size) in enumerate(zip(packs, steps)):
            price, amount, count = best[max(0, left - size)][0]
            ways.append(((price + pack.price, amount + size, count + 1), number))
        best.append(min(ways))
    counts = [0] * len(packs)
    left = need
    while left > 0:
        number = best[left][1]
        counts[number] += 1
        left -= steps[number]
    order = sorted(range(len(packs)), key=lambda n: -steps[n])
    return [Purchase(packs[n], counts[n]) for n in order if counts[n]]
