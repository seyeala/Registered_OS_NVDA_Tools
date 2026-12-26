"""What the courier takes for one parcel."""

DIVISOR = 5000  # cubic millimetres that count as one gram
LONGEST = 1200
GIRTH = 3000


def charged_weight(parcel):
    return max(parcel.weight, -(-parcel.box.volume // DIVISOR))


def base_price(zone, grams):
    for most, cents in zone.bands:
        if grams <= most:
            return cents
    most, cents = zone.bands[-1]
    return cents + zone.extra * -(-(grams - most) // 1000)


def is_oversize(box):
    short, middle, longest = sorted((box.length, box.width, box.height))
    return longest > LONGEST or longest + 2 * (short + middle) > GIRTH


def percent(cents, share):
    """A share of an amount, half a cent up."""
    return (cents * share + 50) // 100


def with_fuel(cents, fuel):
    """The amount with the fuel surcharge on top."""
    return cents + percent(cents, fuel)
