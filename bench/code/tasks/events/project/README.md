# stock

What lies in which place, worked out from everything that has happened there. All times are whole
numbers, and so are all amounts.

## Entries

A `Store` takes three sorts of entries. They are numbered 1, 2, 3, ... in the order in which they are
made, all places together; `Store.last` is the number of the last one, 0 at the beginning.

- `record(place, kind, item, amount, at)` records that something happened at the time `at` and returns
  the `Event`, whose `id` is the number of this entry. The kinds are `received`, which adds the amount,
  `shipped`, which takes it away, and `counted`: somebody has counted, and from there on the amount is
  what was counted, whatever it was before. An amount is at least 1, but 0 may be counted.
- `correct(event_id, amount)` says that the amount of an event was wrong. The event keeps its id, its
  kind and its time and counts with the new amount from the beginning; the last correction holds. It
  returns the event as it is now.
- `cancel(event_id)` says that an event never happened. It cannot be corrected or cancelled after that.

Entries may be late: `at` can be before the times of events that are there already. The events of a
place are always taken in the order of their times, and those of the same time in the order of their
ids.

There can never be less than nothing: an entry is refused if it would make the amount of an item
fall below zero at any point, that is after any one event of the place, be it before or after the
one that the entry is about. For a refused entry, an unknown or cancelled event, an unknown kind and
an amount that is not allowed `StockError` is raised. The store is then as it was before, and the
number is given to the next entry.

## Questions

- `level(place, at=None)` is a dict of items and amounts after all events up to and including the time
  `at`, or after all events there are. Items of which nothing is there are not in it. The dict belongs to
  the caller, who may change it.
- `events(place)` lists the events of a place in their order, as they are now, without those that are
  cancelled.

For a place without events both are empty.

## Snapshots

Going through all events for every question would take long, so for each place the level after every
`every` events is kept (`Store(every=50)`). This must never make a difference to any answer.
