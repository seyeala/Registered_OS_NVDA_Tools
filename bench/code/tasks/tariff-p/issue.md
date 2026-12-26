Two things are wanted.

1. Customers complain about their bills. Somebody whose cheap nights are Monday to Friday paid the
   full price in the small hours of Saturday, and got Monday's small hours cheap although Sunday is not
   among the days. Some bills are a cent or two off when checked by hand. A bill changed after a
   reading that had arrived late was added at the end of the list. And when we print the bills for last year's
   and this year's tariff in one run, the second is sometimes wrong, but right when printed alone. There
   may be more: make the bills come out as README.md says.

2. Prices can change within a month. Add a function `make_bills(old, new, day, usages, days)`, exported
   by the package like `make_bill`. The tariff `new` takes the place of `old` at the very start of day `day`
   (counted from 0). It returns a tuple of two `Bill`s: one by `old` for what was used before that moment,
   one by `new` for what was used from then on. Each is made as README.md says for its own part of the
   month, with these additions:
   - A usage that spans the change is divided, its energy being spread evenly.
   - The tiers do not start again: energy used before the change counts towards the limits of `new`.
   - From the change on only the bands of `new` count, also one that began on the evening before.
   - Each bill has the standing charge for its own days only, and as minimum its tariff's `minimum`
     times its own days divided by `days`, rounded to whole cents, half a cent up.
   - `day` may be 0 or `days`; the bill for the part without days then has no lines and costs nothing.
     Any other `day` outside the month raises `TariffError`, and so does a usage outside the month.
