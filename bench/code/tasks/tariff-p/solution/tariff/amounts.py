"""Arithmetic on energy and money."""

from fractions import Fraction
from math import floor


def fill(tiers, used, energy):
    """(tier number, energy) for energy used after `used` Wh of the same month."""
    out = []
    for number, tier in enumerate(tiers, start=1):
        part = energy if tier.limit is None else min(energy, tier.limit - used)
        if part > 0:
            out.append((number, part))
            used += part
            energy -= part
    return out


def price(energy, tier, percent):
    """The exact cents for energy in a tier and a band."""
    return Fraction(energy) * tier.price * (100 + percent) / 100_000


def whole(cents):
    """Whole cents, half a cent up."""
    return floor(cents + Fraction(1, 2))
