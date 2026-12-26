"""Rules about lots."""

from math import inf


def usable(lot, day):
    """Whether a lot can be used on a day."""
    return lot.expires is None or day <= lot.expires


def in_order(lots):
    """Lots in pick order."""
    return sorted(
        lots,
        key=lambda lot: (inf if lot.expires is None else lot.expires, lot.received, lot.name),
    )


def allot(lots, free, quantity):
    """(lot, part) in pick order, up to the quantity; `free` gives what a lot has to give."""
    out = []
    for lot in in_order(lots):
        part = min(quantity, free(lot))
        if part > 0:
            out.append((lot, part))
            quantity -= part
    return out
