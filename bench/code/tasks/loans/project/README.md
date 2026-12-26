# loans

Repayment plans for loans. Money is whole cents, months are numbered from 1, rates are whole
hundredths of a percent per year: 450 is 4.5 percent.

`Loan(amount, rate, months, extras, pauses)` describes a loan: `extras` is a list of
`Extra(month, amount)`, `pauses` a list of months. Both may be in any order; a month listed twice in
`pauses` is paused once. `LoanError` is raised if `amount`, `months`, a month or the amount of an extra
payment is below 1, or the rate below 0.

`make_plan(loan)` returns the `Plan`. It can be called as often as one likes and does not change the
loan. `Plan.rows` has one `Row` for each month from 1 to the one in which the balance becomes 0; extra
payments and pauses after that do not matter. This is how a month goes:

1. The interest for the month is the balance at its start times the yearly rate, divided by 12,
   rounded to a whole cent, half a cent up. It is added to the balance.
2. Then the regular payment is made, unless the month is paused. If the balance is less than the
   regular payment, only the balance is paid.
3. Then the extra payments of the month are taken, all of them if there are several, in paused months
   too. What is more than the balance is not taken.

## The regular payment

The regular payment is the smallest whole number of cents with which the balance becomes 0 with at
most as many regular payments as are left, if every month goes as in 1 and 2 without pauses. At the
start as many payments are left as the loan has months, and each regular payment made takes one away.

- After an extra payment the regular payment stays as it is, and the loan ends sooner. The number of
  payments left is then the number still needed with this regular payment at the present rate, but
  never more than were left before. In a paused month this is reckoned with the regular payment as it
  was before the pause.
- A pause takes no payment away: the plan becomes a month longer. Because interest was added, the
  regular payment is worked out again before the next regular payment, for the balance at the start
  of that month and the number of payments left.

## Rows

A `Row` has the `month`, the `interest`, the `payment` (the regular payment made, 0 in a paused month),
the `extra` (what was taken of the month's extra payments) and the `balance` at the end of the month.
`Plan.total_interest` and `Plan.total_paid` (regular and extra payments) are sums over all rows.
