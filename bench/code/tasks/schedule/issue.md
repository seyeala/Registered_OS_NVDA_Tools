Three things are wanted.

1. The choir sings every second week on Monday and Wednesday, and its dates are wrong. The rent, due
   on the 31st, is shown on the 28th for the rest of the year once February is over. And an
   occurrence could not be moved to a day that had become free. Make the agenda behave as README.md
   says.

2. Add a method `Agenda.rename_from(event_id, date, title)`, for events that get a new title from
   some day on. `date` is the original date of an occurrence. This occurrence and all of the event
   with a later original date go to a new event with the new title, whose id is returned; those with
   an earlier original date stay with the old event and title. Apart from id and title nothing
   changes: there are exactly the same occurrences on the same dates and with the same original
   dates as before, what was moved stays moved and what was cancelled stays cancelled. Afterwards
   both events can be changed on their own like any other, and be split again. If `date` is the first
   date that the event's rule gives, no new event is made: the event gets the new title, and its own
   id is returned. An unknown event, or a date on which there is no occurrence by its original date
   (cancelled ones included), raises `ScheduleError`.

3. Add a method `Agenda.upcoming(after, number)`. It returns the first `number` occurrences whose
   date is later than `after`, in the order in which `between` lists them, or fewer if there are no
   more. `number` is 0 or more.
