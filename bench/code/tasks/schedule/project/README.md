# schedule

Events that come again and again, with exceptions. Everything is in whole days (`datetime.date`).

## Rules

A `Rule` says on which dates an event takes place. It has a `start`, a `kind`, and `every`: 1 for each
day, week or month, 2 for every second one, and so on. No date is ever before `start`.

- `"daily"`: `start` and every `every`-th day after it.
- `"weekly"`: on the given `weekdays` (0 is Monday, 6 is Sunday), or on that of `start` if none are
  given. Weeks begin on Monday. The week that holds `start` is the first one that counts, also if
  some of the weekdays in it are before `start`; with `every` 2 the next one that counts is the week
  after the next, and so on.
- `"monthly"`: on `day` of the month, or on that of `start` if `day` is `None`. In a month that is too
  short for it, on the last of the month. The month that holds `start` is the first one that counts,
  also if the day in it is before `start`.

`until` is the last date allowed, `count` the greatest number of dates; if both are given, whichever
ends the event first holds. If neither is given, the event never ends.

## Agenda

- `add(title, rule)` adds an event and returns its id: 1, 2, 3 and so on.
- Each date of the rule is one occurrence. It is known by that date, its original date, for ever,
  also when it is moved.
- `cancel(event_id, date)` cancels the occurrence with this original date. It counts towards `count`
  all the same: the event does not become longer.
- `move(event_id, date, new_date)` moves the occurrence with this original date to another date, which
  may be any, also one before the start or after the end of the event. It can be moved again, and
  back to its original date. An event never has two occurrences on one date: moving to a date on
  which another occurrence of the event is at that time is refused. A date whose own occurrence was
  cancelled or moved away is free.
- `between(first, last)` lists the occurrences that take place from `first` to `last`, both included,
  as `Occurrence(event_id, title, date, original)`, where `date` is the date on which it really takes
  place. They are sorted by date, then by title, then by event id.

`ScheduleError` is raised for an unknown event, for an original date that has no occurrence or whose
occurrence is cancelled, and for a move that is refused. A call that raises it changes nothing.
