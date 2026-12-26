# boxoffice

Sells seats for the shows of a small theatre. Times are whole minutes on one clock and are told to every
call as `now`, which never gets smaller. Amounts of money are whole cents.

**Shows.** A `Show` has a name, the minute it `starts`, and by category the number of `seats` and the
`prices` of one seat. From the very minute it starts, nothing can be held, bought or given back any more.

**Holds.** `Office.hold(show, category, count, now)` keeps seats for a customer for 15 minutes and returns
a `Hold`: held at 100, the seats can be bought at 114, and at 115 the hold has expired. The seats of an
expired hold are free again at once. `release(hold_id, now)` gives a hold up earlier. A hold that has
expired, was released or was bought does not exist any more.

**Prices.** The price of a hold is that of the minute it was made, however late it is bought. It is the
number of seats times the price of one, less a reduction by the `rules` of the show:

- `Early(minutes, percent)` applies if the show starts in `minutes` or more.
- `Group(size, percent)` applies to `size` or more seats.

At most one rule is used, the one with the most percent of those that apply. The percentage is taken off
the sum for all seats, and what is left to pay is rounded to a cent once, half a cent upwards.

**Orders.** `buy(hold_id, now)` makes a hold an `Order`, whose `total` is what was paid for all its `count`
tickets. `order(order_id)` returns an order as it is now; `returned` is how many tickets were given back.

**Giving back.** `give_back(order_id, count, now)` takes back some tickets of an order, whose seats are
free again at once, and returns the money for them. First their value: when `r` of the `n` tickets of an
order have been given back, the value of these `r` together is `total * r / n`, rounded down to a cent.
The value of the tickets given back now is what this has grown by, so that all tickets of an order are
always worth its total. Of the value the customer gets

- all, if the show starts in 7 days or more,
- half, rounded down to a cent, if it starts in a day or more,
- nothing later, though the tickets can still be given back.

**Free seats.** `available(show, category, now)` is the number of seats that are neither held nor sold.

Whatever cannot be done raises `TicketError` and changes nothing: a show, category, hold or order that does
not exist, a `count` below 1, more seats than are free, more tickets than an order has left, a show that has
started.
