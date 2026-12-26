"""The calendar: who has which room when."""

from .model import Booking, BookingError
from .spans import overlap


class Calendar:
    def __init__(self, rooms, closures=()):
        self._rooms = {room.name: room for room in rooms}
        self._closures = list(closures)
        self._bookings = {}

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
        booking = Booking(len(self._bookings) + 1, room, start, end, people)
        self._bookings[booking.id] = booking
        return booking

    def cancel(self, booking_id):
        if self._bookings.pop(booking_id, None) is None:
            raise BookingError(f"no booking {booking_id}")

    def bookings(self, room):
        mine = [b for b in self._bookings.values() if b.room == room]
        return sorted(mine, key=lambda b: b.start)

    def _is_free(self, room, start, end):
        for closure in self._closures:
            if closure.room in (None, room.name) and overlap((start, end), (closure.start, closure.end)):
                return False
        for other in self.bookings(room.name):
            if overlap((start, end), (other.start, other.end + room.cleaning)):
                return False
        return True
