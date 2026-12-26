"""From usages to a bill."""

from fractions import Fraction

from .amounts import fill, price, whole
from .clock import DAY, pieces
from .model import Bill, Line, TariffError


def make_bill(tariff, usages, days):
    """The bill of a month of `days` days."""
    used = 0
    energies, cents = {}, {}
    for usage in usages:
        if usage.start < 0 or usage.end > days * DAY:
            raise TariffError("a usage lies outside the month")
        for band, start, end in pieces(tariff, usage.start, usage.end):
            energy = Fraction(usage.energy * (end - start), usage.end - usage.start)
            for number, part in fill(tariff.tiers, used, energy):
                key = (band.name, number)
                cost = whole(price(part, tariff.tiers[number - 1], band.percent))
                energies[key] = energies.get(key, 0) + part
                cents[key] = cents.get(key, 0) + cost
            used += energy
    lines = tuple(Line(*key, energies[key], cents[key]) for key in sorted(energies))
    standing = tariff.daily * days
    topup = max(0, tariff.minimum - standing - sum(cents.values()))
    return Bill(lines, standing, topup)
