"""The warehouse: what is on the shelf and for whom."""

from .lots import allot, in_order, usable
from .model import Lot, Reservation, StockError


class Warehouse:
    def __init__(self):
        self._lots = {}
        self._reservations = {}

    def receive(self, lot, sku, quantity, day, expires=None):
        self._check(quantity)
        known = self._lots.get(lot)
        if known is None:
            self._lots[lot] = Lot(lot, sku, quantity, day, expires)
        elif (known.sku, known.expires) != (sku, expires):
            raise StockError(f"lot {lot!r} is something else")
        else:
            known.quantity += quantity

    def available(self, sku, day, keep=0):
        return sum(self._free(lot) for lot in self._usable(sku, day + keep))

    def pick(self, sku, quantity, day, keep=0):
        self._check(quantity)
        out = []
        for lot, part in allot(self._usable(sku, day + keep), self._free, quantity):
            lot.quantity -= part
            quantity -= part
            out.append((lot.name, part))
        if quantity:
            raise StockError(f"not enough {sku}")
        return out

    def reserve(self, ref, sku, quantity, day, until):
        self._check(quantity)
        self._forget(day)
        if ref in self._reservations:
            raise StockError(f"there is a reservation {ref!r}")
        if until < day:
            raise StockError("the reservation is over before it begins")
        parts = allot(self._usable(sku, day), self._free, quantity)
        if sum(part for _, part in parts) < quantity:
            raise StockError(f"not enough {sku}")
        holds = {lot.name: part for lot, part in parts}
        self._reservations[ref] = Reservation(ref, sku, until, holds)

    def release(self, ref, day):
        self._find(ref, day)
        del self._reservations[ref]

    def ship(self, ref, day, quantity=None):
        reservation = self._find(ref, day)
        if quantity is None:
            quantity = sum(reservation.holds.values())
        self._check(quantity)
        if quantity > sum(reservation.holds.values()):
            raise StockError(f"{ref!r} holds less")
        out = []
        for name, held in reservation.holds.items():
            part = min(held, quantity)
            if part:
                self._lots[name].quantity -= part
                quantity -= part
                out.append((name, part))
        del self._reservations[ref]
        return out

    def held(self, ref, day):
        return list(self._find(ref, day).holds.items())

    def on_shelf(self, sku):
        lots = [lot for lot in self._lots.values() if lot.sku == sku and lot.quantity]
        return [(lot.name, lot.quantity) for lot in in_order(lots)]

    def _check(self, quantity):
        if quantity < 1:
            raise StockError("a quantity must be at least 1")

    def _usable(self, sku, day):
        return [lot for lot in self._lots.values() if lot.sku == sku and usable(lot, day)]

    def _free(self, lot):
        held = sum(r.holds.get(lot.name, 0) for r in self._reservations.values())
        return lot.quantity - held

    def _find(self, ref, day):
        self._forget(day)
        if ref not in self._reservations:
            raise StockError(f"no reservation {ref!r}")
        return self._reservations[ref]

    def _forget(self, day):
        """Drops the reservations that are over."""
        for ref in [r.ref for r in self._reservations.values() if r.until < day]:
            del self._reservations[ref]
