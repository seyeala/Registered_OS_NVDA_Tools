We cook for groups from this and the lists come out wrong. A few things we have seen: three recipes
that need half an egg each make us buy three eggs; when a stew is for forty people instead of four,
the sauce in it suddenly asks for ten bay leaves although the bay leaf is `fixed`; and `0.1` kg of
something, ten times, is not 1 kg. Make it all behave as README.md says. There may be more.

Two things are new.

1. Our pots are only so big. `Recipe` gets one more optional field at the end, `batch=None`: the
   greatest number of servings that can be made at once. For more servings than that the recipe is
   made several times, as few times as possible, and `needs()` lists each fixed ingredient with its
   amount for all these times together (the other amounts do not depend on it). This holds for a
   recipe that is a part of another one just as well. A scaled recipe has the same batch, and its
   `ingredients` still give the amount of a fixed ingredient for one time. A `batch` of `None` means
   there is no limit.

2. `purchases(items, packs)`, importable from `kitchen` together with `Pack` and `Purchase`, tells
   which packs to buy for a shopping list. `Pack(name, amount, unit, price)` is something the shop
   sells, as often as one likes; amount and price (a whole number of cents) are above zero.
   `Purchase(pack, count)` says how many of it to buy. Both are frozen dataclasses. For every item,
   taken for itself, only packs of the same thing and the same kind of unit will do (names compared
   as in a shopping list, units may differ). Buy at least the amount of the item at the lowest total
   price; if there are several ways, the one that buys the smallest amount; and if there are still
   several, the one with the fewest packs. (If even that leaves several, any of them is right.) The
   result is one list of purchases in the order of the items, and for one item the pack with the
   greater amount first. Packs that are not bought are not listed. An item that no pack fits raises
   `RecipeError`.
