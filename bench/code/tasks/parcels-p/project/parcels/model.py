"""What is sent, in what, and where to."""

from dataclasses import dataclass, field


class ParcelError(Exception):
    """Something that cannot be packed or sent."""


@dataclass(frozen=True)
class Item:
    sku: str
    length: int
    width: int
    height: int
    weight: int
    fragile: bool = False

    @property
    def volume(self):
        return self.length * self.width * self.height


@dataclass(frozen=True)
class Box:
    name: str
    length: int
    width: int
    height: int
    weight: int
    limit: int

    @property
    def volume(self):
        return self.length * self.width * self.height


@dataclass
class Parcel:
    box: Box
    items: list = field(default_factory=list)

    @property
    def weight(self):
        return self.box.weight + sum(item.weight for item in self.items)


@dataclass(frozen=True)
class Zone:
    name: str
    bands: tuple
    extra: int
    remote: int = 0


@dataclass(frozen=True)
class Quote:
    parcels: tuple
    prices: tuple
    total: int
