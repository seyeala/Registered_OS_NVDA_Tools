"""Which item goes into which box."""

from .model import Parcel, ParcelError


def fits(item, box):
    """Whether an item goes into an empty box, turned as needed."""
    sides = sorted((item.length, item.width, item.height))
    room = sorted((box.length, box.width, box.height))
    return all(side <= space for side, space in zip(sides, room))


def can_hold(box, items):
    if sum(item.weight for item in items) > box.limit:
        return False
    if len({item.fragile for item in items}) > 1:
        return False
    return sum(item.volume for item in items) <= box.volume and all(fits(i, box) for i in items)


def largest_box(item, boxes):
    """The box in which a new parcel is opened."""
    able = [box for box in boxes if can_hold(box, [item])]
    if not able:
        raise ParcelError(f"no box can hold {item.sku}")
    return min(able, key=lambda box: (-box.volume, box.name))


def smallest_box(items, boxes):
    """The box in which a full parcel is sent."""
    volume = sum(item.volume for item in items)
    able = [box for box in boxes if box.volume >= volume and all(fits(i, box) for i in items)]
    return min(able, key=lambda box: (box.volume, box.name))


def pack(items, boxes):
    parcels = []
    for item in sorted(items, key=lambda item: (item.volume, item.weight))[::-1]:
        for parcel in parcels:
            if can_hold(parcel.box, [*parcel.items, item]):
                parcel.items.append(item)
                break
        else:
            parcels.append(Parcel(largest_box(item, boxes), [item]))
    for parcel in parcels:
        parcel.box = smallest_box(parcel.items, boxes)
    return parcels
