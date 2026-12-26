# rooms

Booking of meeting rooms. All times are whole minutes since the start of a week; a span
`(start, end)` holds `start` but not `end`.

- A `Room` has a name, a number of seats and `cleaning`: the minutes it is cleaned after every
  booking. A room cannot be used while it is cleaned, but cleaning may fall into a closure and may
  overlap nothing else: the next booking starts at the earliest when cleaning is done.
- A `Closure` makes one room, or every room if its room is `None`, unusable during its span.
  Closures of a room may overlap.
- `Calendar.book(room, start, end, people)` books a room and returns the booking. It raises
  `BookingError` if the span is empty or backwards, the room does not exist or has too few seats, or
  the room is not free.
- `Calendar.cancel(booking_id)` removes a booking. It raises `BookingError` for an unknown id. Ids are
  never used again.
- `Calendar.bookings(room)` lists a room's bookings by start.
