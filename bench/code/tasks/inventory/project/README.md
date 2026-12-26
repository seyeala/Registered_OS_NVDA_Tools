# stock

Goods in a warehouse, by lots that expire. Days are whole numbers; the `day` given to the methods of a
`Warehouse` never goes back from one call to the next. Quantities are whole numbers. Whatever is refused raises
`StockError` and changes nothing at all.

- `receive(lot, sku, quantity, day, expires=None)` puts goods on the shelf. `lot` is the name of the lot, `sku` the
  article. A lot can be used up to and including the day `expires`; without one it never expires. A
  second delivery of the same lot is added to it, and the lot keeps the day of the first; it is refused if the
  article or `expires` differ.
- Pick order: the lot that expires first goes first, and lots that never expire go last. Of lots that expire on
  the same day, or never, the one received first goes first, then the one whose name comes first in the alphabet.
- What a reservation holds is not free: only its own `ship` can take it.
- `available(sku, day, keep=0)` is the free quantity of an article in lots that can still be used `keep` days after
  `day`.
- `pick(sku, quantity, day, keep=0)` takes that much of what `available` counts off the shelf, in pick order. It
  returns a list of `(lot, quantity)` in pick order. If there is not enough, it is refused as a whole.
- `reserve(ref, sku, quantity, day, until)` holds goods for an order called `ref` up to and including the day `until`.
  It takes them in pick order from what is free, but only from lots that can still be used on the day `until`.
  It is refused if there is not enough, if `until` is before `day`, or if there is a reservation `ref` already.
- When its day `until` is over, a reservation is gone as if it had been released, and `ref` can be used again.
- `release(ref, day)` gives up a reservation. `ship(ref, day, quantity=None)` takes goods it holds off the shelf, in pick
  order, and returns them like `pick`; without `quantity` all of them. What is not shipped stays reserved. A
  reservation that holds nothing any more is gone. Shipping more than it holds is refused, and so is any `ref`
  for which there is no reservation.
- `held(ref, day)` lists what a reservation holds as `(lot, quantity)` in pick order.
- `on_shelf(sku)` lists `(lot, quantity)` in pick order for all lots of an article that are not empty, expired and
  reserved ones included.
- A quantity to receive, pick, reserve or ship that is below 1 is refused.
