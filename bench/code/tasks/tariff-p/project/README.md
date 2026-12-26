# tariff

Monthly electricity bills. All times are whole minutes since the start of the month, which begins on
a Monday at 00:00; days are counted from 0, so day 5 is a Saturday. Energy is in Wh, money in cents.

- A `Tariff` has a name, tiers, bands, a `daily` standing charge and a `minimum`. Names are for
  people: two tariffs may share one and still differ.
- A `Tier` has a `limit` and a `price` in cents for 1000 Wh. The first tier holds for the energy
  used in the month up to its limit, the next one from there up to its own limit, and so on; the
  last tier has the limit `None`. The tiers are filled in the order in which the energy was used,
  whatever the order in which the usages are given, by the energy of all bands together.
- A `Band` changes the price of a tier by `percent` during a part of the day, from `start` up to but
  not including `end`, both in minutes after midnight, on its `days` of the week (0 is Monday). If
  `end` is not after `start`, the band runs past midnight and ends on the next day; it then belongs
  as a whole to the day on which it began, and only that day must be among `days`. This also holds
  for the Sunday before the month. Where bands overlap, the first in the tariff wins. Outside of all
  bands the price of the tier holds unchanged, and the band is called `base`.
- A `Usage` is an amount of energy, spread evenly over the minutes from `start` to `end`. Usages
  never overlap. A usage without minutes or with negative energy raises `TariffError`.
- `make_bill(tariff, usages, days)` gives the `Bill` of a month of `days` days. A usage outside the
  month raises `TariffError`.
  - `lines`: one `Line` for each band name and tier (counted from 1) with any energy, sorted by band
    name, then tier. Bands with the same name have the same percent and share a line.
  - The cents of a line are calculated exactly for all its energy and rounded once, half a cent up.
  - `standing`: the daily charge for all days.
  - `topup`: what the lines together lack to the tariff's `minimum`, or 0. The standing charge does
    not count towards the minimum. A month without usage has a topup as well.
  - `total`: all of these together.
