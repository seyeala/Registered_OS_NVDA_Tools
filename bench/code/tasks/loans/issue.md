Three things are wanted.

1. Customers who take a pause pay longer than agreed: somebody with twelve months and one paused month
   was still paying a small rest in the month after the thirteenth. Others say that an extra payment
   they had announced is missing in the plan. And our sums sometimes differ from the bank's by a
   cent. Make the plans behave as README.md says.

2. Some customers want to pay less each month after an extra payment instead of being done sooner.
   Give `Extra` a third field `lower`, `False` if not given. An extra payment with `lower=True` is
   taken like any other and cut to the balance like any other, but the number of payments left stays
   as it was, and the regular payment is worked out again before the next regular payment. If a month
   has extra payments of both sorts, those without `lower` are taken first, with all that README.md
   says about them, and then those with `lower`.

3. The interest rate may change on the way. Give `Loan` a further argument `rates`, after `pauses` and
   empty if not given: pairs `(month, rate)` in any order, never two for the same month. From that
   month on the new rate holds, for the interest of that month already. The regular payment is worked
   out again with the new rate before the next regular payment, which may be that of the same month.
   Changes to come are not reckoned with before their month. A rate below 0 or a month below 1 raises
   `LoanError`.
