"""From usages to a bill."""

from fractions import Fraction

from .amounts import fill, price, whole
from .clock import DAY, pieces
from .model import Bill, Line, TariffError


def make_bill(tariff, usages, days):
    """The bill of a month of `days` days."""
    return _bill(tariff, _checked(usages, days), 0, days, days)


def make_bills(old, new, day, usages, days):
    """The bills of a month in which `new` takes the place of `old` when `day` begins."""
    if not 0 <= day <= days:
        raise TariffError("the change lies outside the month")
    usages = _checked(usages, days)
    return _bill(old, usages, 0, day, days), _bill(new, usages, day, days, days)


def _checked(usages, days):
    usages = sorted(usages, key=lambda usage: usage.start)
    if any(usage.start < 0 or usage.end > days * DAY for usage in usages):
        raise TariffError("a usage lies outside the month")
    return usages


def _bill(tariff, usages, first, last, days):
    """The bill for the days from `first` up to `last` of a month of `days` days."""
    used = Fraction(0)
    energies, cents = {}, {}
    for usage in usages:
        rate = Fraction(usage.energy, usage.end - usage.start)
        left = min(max(usage.start, first * DAY), usage.end)
        right = max(min(usage.end, last * DAY), left)
        used += rate * (left - usage.start)
        for band, start, end in pieces(tariff, left, right):
            energy = rate * (end - start)
            for number, part in fill(tariff.tiers, used, energy):
                key = (band.name, number)
                cost = price(part, tariff.tiers[number - 1], band.percent)
                energies[key] = energies.get(key, 0) + part
                cents[key] = cents.get(key, 0) + cost
            used += energy
    lines = tuple(Line(*key, energies[key], whole(cents[key])) for key in sorted(energies))
    minimum = whole(Fraction(tariff.minimum * (last - first), days)) if days else 0
    topup = max(0, minimum - sum(line.cents for line in lines))
    return Bill(lines, tariff.daily * (last - first), topup)
