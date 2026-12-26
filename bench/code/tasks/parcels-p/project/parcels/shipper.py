"""Quotes for whole shipments."""

from .model import ParcelError, Quote
from .packing import pack
from .tariff import base_price, charged_weight, is_oversize, with_fuel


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
        parcels = pack(items, self._boxes)
        prices = [self._price(parcel, found) for parcel in parcels]
        return Quote(tuple(parcels), tuple(prices), sum(prices) + found.remote)

    def _price(self, parcel, zone):
        cents = base_price(zone, charged_weight(parcel))
        if is_oversize(parcel.box):
            cents += self._oversize
        return with_fuel(cents, self._fuel)
