The numbers people get from the office do not agree with what we promise them in README.md. That file
is right; please make the program do what it says. What we have heard so far:

- Somebody with 25 days a year (`yearly=50`) has only 24 at the end of a year without any leave.
- Leave that begins at noon of a Saturday, or ends at noon of a holiday, is cheaper than the same leave
  without the half day.
- Somebody booked a week in May although all that was earned by August had already been granted for
  August. Now the balance in August is below zero.
- After we cancelled leave of last December, this year's balance did not change.

And something new is wanted: `Office.statement(name, year)`, a list of twelve tuples
`(month, earned, taken, lapsed, balance)`, one for each month from 1 to 12, in that order.

- `earned` is what the balance grew by through earning on the last day of the month.
- `taken` is what the leave granted so far costs in this month.
- `lapsed` is what was lost of the leave carried over on the first day of the month, so it is 0 in
  every month but April.
- `balance` is the balance at the end of the last day of the month.

So each month's balance is that of the month before, plus `earned`, less `taken` and `lapsed`; January
starts from what was carried into the year. What could not be carried over because of the office's
limit is not shown anywhere. Months in which the person is not employed are listed like the others.
For an unknown person, or a year before the one in which the person's employment begins, it raises
`LeaveError`.
