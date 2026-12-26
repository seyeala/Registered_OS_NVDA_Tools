Two things are wanted.

1. People report that a calendar sometimes loses a booking after another one was cancelled, and that
   a room with cleaning time was booked so late before another booking that there was no time left to
   clean it. Make the calendar behave as README.md says.

2. Add a method `Calendar.free_slots(start, end, length, people=1)`. It returns a list of
   `(room name, slot start, slot end)`: every longest possible span inside `(start, end)` in which
   somebody could make a booking of any part of it that is at least `length` minutes long, in a room
   with enough seats for `people`. So `book` must accept the whole slot, and no slot of the same room
   can be made longer inside `(start, end)`. Slots shorter than `length` are left out. Sort by slot
   start, then by room name. `length` below 1 or `end` before `start` raises `BookingError`.
