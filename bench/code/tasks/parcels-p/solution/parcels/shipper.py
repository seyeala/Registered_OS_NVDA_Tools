"""Quotes for whole shipments."""

from .model import ParcelError, Quote
from .packing import pack
from .tariff import base_price, charged_weight, is_oversize, percent, with_fuel

FURTHER = 85  # percent of the base price for all parcels but the dearest


class Shipper:
    def __init__(self, boxes, zones, fuel=0, oversize=0):
        self._boxes = list(boxes)
        self._zones = {zone.name: zone for zone in zones}
        self._fuel = fuel
        self._oversize = oversize

    def quote(self, items, zone):
        found = self._zones.get(zone)
        if found is None:
            raise ParcelError(f"no zone {zone!r}")
        items = list(items)
        if not items:
            raise ParcelError("nothing to send")
        return self._quote(items, found, self._boxes)

    def cheapest(self, items, zone):
        items = list(items)
        best = self.quote(items, zone)
        for box in sorted(self._boxes, key=lambda box: box.name):
            try:
                other = self._quote(items, self._zones[zone], [box])
            except ParcelError:
                continue
            if (other.total, len(other.parcels)) < (best.total, len(best.parcels)):
                best = other
        return best

    def _quote(self, items, found, boxes):
        parcels = pack(items, boxes)
        bases = [base_price(found, charged_weight(parcel)) for parcel in parcels]
        full = bases.index(max(bases))
        prices = [
            self._price(parcel, base if n == full else percent(base, FURTHER))
            for n, (parcel, base) in enumerate(zip(parcels, bases))
        ]
        return Quote(tuple(parcels), tuple(prices), sum(prices) + found.remote)

    def _price(self, parcel, cents):
        if is_oversize(parcel.box):
            cents += self._oversize
        return with_fuel(cents, self._fuel)
