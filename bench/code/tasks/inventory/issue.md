Two things are wanted.

1. The warehouse and the program do not agree. After an order that could not be picked the program showed empty
   shelves although nobody had taken anything. Goods were thrown away on their last good day. A customer who
   reserved on Monday for Friday got milk that had expired on Wednesday, and after half of an order was shipped
   the other half was sold to somebody else. Old reservations sometimes still block goods. There may be
   more: make the program behave as README.md says.

2. People count the shelves now and then. Add a method `Warehouse.count(lot, quantity, day)`, which says that
   `quantity` (0 or more) of a lot are really on the shelf on `day`, reserved ones included. An unknown lot or a
   quantity below 0 is refused like everything else. If the reservations hold more of the lot than that:
   - They lose just as much of it as is lacking. The reservation made last loses first, up to all it holds of this
     lot, then the one made before it, and so on.
   - Then each that lost something gets as much again from other lots, by the rules for `reserve` in README.md: in
     pick order, only what is free, only lots that can still be used on the day `until` of that reservation. The
     reservation made first is served first. If there is not enough, it gets what there is.
   - What it does not get again is no longer reserved. A reservation that holds nothing any more is gone.

   `count` returns a list of `(ref, quantity)`, saying how much each reservation did not get again. Those that lack
   nothing are left out; the reservation made first comes first. A reservation keeps its place in this
   order whatever `ship` or `count` do to it.
