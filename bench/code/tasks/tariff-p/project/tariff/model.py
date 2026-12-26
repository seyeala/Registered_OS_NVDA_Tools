"""What a bill is made from, and the bill."""

from dataclasses import dataclass
from fractions import Fraction


class TariffError(Exception):
    """A tariff, usage or question that makes no sense."""


@dataclass(frozen=True)
class Tier:
    limit: int | None
    price: int


@dataclass(frozen=True)
class Band:
    name: str
    start: int
    end: int
    percent: int
    days: tuple[int, ...] = (0, 1, 2, 3, 4, 5, 6)


@dataclass(frozen=True)
class Tariff:
    name: str
    tiers: tuple[Tier, ...]
    bands: tuple[Band, ...] = ()
    daily: int = 0
    minimum: int = 0

    def __post_init__(self):
        limits = [tier.limit for tier in self.tiers]
        if not limits or limits[-1] is not None or None in limits[:-1]:
            raise TariffError("the last tier, and no other, has no limit")
        if limits[:-1] != sorted(set(limits[:-1])):
            raise TariffError("the limits must rise")


@dataclass(frozen=True)
class Usage:
    start: int
    end: int
    energy: int

    def __post_init__(self):
        if self.end <= self.start or self.energy < 0:
            raise TariffError("no such usage")


@dataclass(frozen=True)
class Line:
    band: str
    tier: int
    energy: Fraction
    cents: int


@dataclass(frozen=True)
class Bill:
    lines: tuple[Line, ...]
    standing: int
    topup: int

    @property
    def total(self):
        return sum(line.cents for line in self.lines) + self.standing + self.topup
