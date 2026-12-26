# kitchen

Recipes for any number of people, and what to buy for them. All amounts are exact `Fraction`s.

## Amounts and units

- `parse_amount(text)` reads a whole number (`"3"`), a decimal number (`"0.25"`), a fraction (`"3/4"`)
  or a whole number and a fraction (`"1 1/2"`), and returns exactly what is written. Anything else,
  a negative number too, raises `RecipeError`. `format_amount` writes `"1 1/2"`, `"3/4"` or `"2"`.
- A unit is of one of three kinds. Count: `""`, for things that are counted, like eggs. Mass: `g`,
  `kg`. Volume: `ml`, `l`, `tsp` (5 ml), `tbsp` (15 ml), `cup` (240 ml). `convert(amount, unit, to)`
  raises `RecipeError` for an unknown unit or if the units are of different kinds.

## Recipes

- An `Ingredient` has a name, an amount and a unit. The amount of a `fixed` ingredient (a bay leaf,
  the butter for the tin) is needed each time the recipe is made, for however many people.
- A `Recipe` makes a number of servings from ingredients and parts. `Part(recipe, servings)` says
  that so many servings of another recipe go into it (a sauce, a dough). That recipe is then made
  for just that many servings, separately for every part that asks for it. It may have parts itself.
- `Recipe.scaled(servings)` returns the recipe for another number of servings, which may be a
  fraction but must be above zero (`RecipeError`). All amounts and the servings of all parts change in
  proportion, except the amounts of fixed ingredients. Nothing is rounded, half an egg is half an
  egg. The recipe itself stays as it is.
- `Recipe.needs()` lists the ingredients for making the recipe as it stands: its own in their order,
  then those of each part, with the parts of that part, and so on.

## Shopping

`shopping_list(recipes, pantry=())` returns the `Item`s to buy for making all the recipes, when what
is in the pantry (`Item`s too) is used up first.

- Names that differ only in case or in spaces around them mean the same thing. There is one item for
  each thing and kind of unit: `2 cup` and `100 ml` of milk are added up, `1` and `200 g` of onion
  are two items. What is in the pantry only helps with needs of the same kind of unit.
- An item has the name (without spaces around it) and the unit of the first need for it, going
  through the recipes in order.
- Things that are counted can only be bought whole: the amount to buy is rounded up, once, when all
  needs have been added and the pantry has been taken off. Other amounts are not rounded.
- What need not be bought is left out.
- Items are sorted by name, ignoring case; for the same name count comes first, then mass, then volume.
