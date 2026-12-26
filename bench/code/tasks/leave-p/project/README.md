# leave

Keeps the paid leave of a small company's staff. Days are `datetime.date`. Every amount is a whole
number of **half days**: 50 means 25 days.

**People.** A `Person` has a name, `yearly` (the leave earned in a full year), the `first` and, if
known, the `last` day of employment, and the `weekdays` worked (Monday is 0).

**Free days.** `Holidays(whole, afternoons)` holds the public holidays, and the days on which only the
afternoon is free, such as Christmas Eve.

**Earning.** A month earns a twelfth of `yearly`, on its last day, if the person was employed on all
of its days. Twelfths are added up within a calendar year and only the sum is rounded down to a whole
half day, so a full year earns exactly `yearly`.

**Carrying over.** What is left at the end of 31 December is carried into the next year, but at most
the office's `carry`. Leave taken from January to March uses what was carried first. What is then
still left of it can be used up to and including 31 March and lapses on 1 April.

**Leave.** `Office.book(name, first, last, from_noon, until_noon)` grants leave and returns it as a
`Leave`. With `from_noon` it begins at noon of its first day, with `until_noon` it ends at noon of its
last day. It costs one half day for every morning and every afternoon in it that the person would
otherwise have worked, and each belongs to the day, and so the year, it falls on. `book` raises
`LeaveError` and grants nothing if

- there is no such person, `last` is before `first`, or part of it is outside the employment;
- it costs nothing;
- it has a morning or an afternoon in common with other leave of that person (one leave may end at
  noon and another begin at that noon);
- the person's balance would then be below zero on any day, be it during this leave or later, when
  leave that is already granted needs it.

`Office.cancel(leave_id)` takes leave back, past or future. It raises `LeaveError` for an unknown id.

**Balance.** `Office.balance(name, day)` is what the person has at the end of that day: carried and
not lapsed, plus earned, less the cost of leave up to and including that day. It is 0 before the
employment, and always follows from the leave granted at the moment of asking.
