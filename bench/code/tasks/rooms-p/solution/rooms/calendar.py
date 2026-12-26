"""The calendar: who has which room when."""

from .model import Booking, BookingError
from .spans import gaps, overlap


class Calendar:
    def __init__(self, rooms, closures=()):
        self._rooms = {room.name: room for room in rooms}
        self._closures = list(closures)
        self._bookings = {}
        self._last_id = 0

    def book(self, room, start, end, people=1):
        if start >= end:
            raise BookingError("the span is empty")
        found = self._rooms.get(room)
        if found is None:
            raise BookingError(f"no room {room!r}")
        if people > found.seats:
            raise BookingError(f"{room} has {found.seats} seats")
        if not self._is_free(found, start, end):
            raise BookingError(f"{room} is not free")
        self._last_id += 1
        booking = Booking(self._last_id, room, start, end, people)
        self._bookings[booking.id] = booking
        return booking

    def cancel(self, booking_id):
        if self._bookings.pop(booking_id, None) is None:
            raise BookingError(f"no booking {booking_id}")

    def bookings(self, room):
        mine = [b for b in self._bookings.values() if b.room == room]
        return sorted(mine, key=lambda b: b.start)

    def free_slots(self, start, end, length, people=1):
        if length < 1 or end < start:
            raise BookingError("no such slots")
        out = []
        for room in self._rooms.values():
            if room.seats < people:
                continue
            taken = [
                (closure.start, closure.end)
                for closure in self._closures
                if closure.room in (None, room.name) and closure.start < closure.end
            ]
            # A slot must leave time to clean before the next booking.
            taken += [
                (b.start - room.cleaning, b.end + room.cleaning) for b in self.bookings(room.name)
            ]
            out += [
                (room.name, left, right)
                for left, right in gaps(taken, start, end)
                if right - left >= length
            ]
        return sorted(out, key=lambda slot: (slot[1], slot[0]))

    def _is_free(self, room, start, end):
        for closure in self._closures:
            if closure.room in (None, room.name) and overlap((start, end), (closure.start, closure.end)):
                return False
        for other in self.bookings(room.name):
            if overlap((start, end + room.cleaning), (other.start, other.end + room.cleaning)):
                return False
        return True
