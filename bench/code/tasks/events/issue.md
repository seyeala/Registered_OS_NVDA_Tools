The numbers from our big places cannot be trusted, while the small ones with a few events are
mostly fine. In the big ones a level sometimes changes only because a script has worked with the
dict it got before, and after a correction or a late delivery the level is often what it was. In
all places, big and small, we have seen levels of the past that are below zero, and gaps in the
numbers of the entries after something was refused. Please make the store do what README.md says,
whatever `every` is.

New: we must be able to explain what we told people earlier.

1. `level(place, at=None, known=None)`: with `known` it gives the level as the store would have given
   it when entry number `known` was the last one: only events recorded by then count, with the
   corrections and cancellations made by then and none of the later ones. `known=0` is the time before
   the first entry, and `None` means that everything is known. A `known` below 0 or above `last` raises
   `StockError`, for a place without events too.

2. `restated(place, known)` lists where today's answers are different from those that were given then.
   Look at every time at which any event of the place was recorded to have happened, whether it is known
   since then or since later, cancelled or not. For each of these times `at` and each item whose amount
   in `level(place, at, known)` is not the one in `level(place, at)`, the list has one tuple
   `(at, item, amount then, amount now)`, with 0 for an item that is not in the level. It is sorted by
   time, then by item. The rules for `known` are the same as above, except that it must be given.
