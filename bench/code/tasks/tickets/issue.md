Our cashiers and our bookkeeper keep a list of things that are not as README.md says. README.md is what we
have agreed on, so please make the code follow all of it. From the list:

- A customer held seats on the last day of the early price and paid ten minutes later, after the early
  price had ended. She was asked for the full price.
- A large group that bought early got two reductions.
- Three tickets were sold for 100.00 together and all given back in time, but only 99.99 was paid out.

Two things are new.

1. A show can limit how many seats one customer gets: `Show` has a new last field `limit`, which is `None`
   (no limit) if it is not given, and `Office.hold` a new last parameter `customer=None`, a name. For a show
   with a limit, the seats that a customer holds and the tickets she has bought and not given back, in all
   categories of this show together, may never be more than `limit`; `hold` raises `TicketError` if they
   would be, or if no customer is named. Expired and released holds do not count. An order belongs to the
   customer of its hold. For shows without a limit nothing changes.

2. `Office.exchange(order_id, hold_id, now)` lets a customer change to other seats, of the same or of
   another show. All tickets of the order that she still has are given back, and the hold is bought. The
   tickets count with their full value (as README.md defines it), however soon the show starts. The method
   returns `(new order, to pay)`: the new order is as if the hold had been bought with `buy`, so its `total`
   is the price of the hold, and `to pay` is this total less the value of the tickets given back, or 0 if
   they are worth more; the rest is not paid out. It raises `TicketError`, and changes nothing, if the order
   has no tickets left, if either show has started, if the hold does not exist (any more), or if the order
   and the hold are not of the same customer. Two without a named customer count as the same.
