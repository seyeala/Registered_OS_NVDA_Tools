import itertools
import unittest
from fractions import Fraction

from kitchen import (
    Ingredient,
    Item,
    Part,
    Recipe,
    RecipeError,
    convert,
    parse_amount,
    shopping_list,
)

HALF = Fraction(1, 2)


class HiddenTest(unittest.TestCase):
    def test_decimal_amounts_are_exact(self):
        self.assertEqual(parse_amount("0.1"), Fraction(1, 10))
        self.assertEqual(parse_amount("2.35") * 20, 47)

    def test_scaling_does_not_round(self):
        cake = Recipe("Cake", 4, [Ingredient("egg", 3), Ingredient("tin butter", 5, "g", True)])
        small = cake.scaled(2)
        self.assertEqual([i.amount for i in small.ingredients], [Fraction(3, 2), 5])
        self.assertEqual(small.scaled(4).ingredients, cake.ingredients)
        self.assertEqual(cake.scaled(Fraction(4, 3)).ingredients[0].amount, 1)

    def test_counted_things_are_rounded_once(self):
        thirds = [Recipe(n, 1, [Ingredient("Egg", Fraction(1, 3))]) for n in "abcd"]
        self.assertEqual(shopping_list(thirds), [Item("Egg", 2)])
        self.assertEqual(shopping_list(thirds, [Item("egg", Fraction(1, 3))]), [Item("Egg", 1)])
        self.assertEqual(shopping_list(thirds, [Item(" EGG ", HALF), Item("egg", 1)]), [])
        pan = Recipe("Pan", 1, [Ingredient("egg", HALF)])
        both = Recipe("Both", 1, [], [Part(pan, 1), Part(pan, 2)])
        self.assertEqual(shopping_list([both]), [Item("egg", 2)])

    def test_fixed_ingredients_of_parts(self):
        stock = Recipe("Stock", 2, [Ingredient("bay leaf", 1, fixed=True), Ingredient("leek", 1)])
        sauce = Recipe("Sauce", 1, [Ingredient("clove", 2, fixed=True)], [Part(stock, 1)])
        stew = Recipe("Stew", 4, [Ingredient("beef", 1, "kg")], [Part(sauce, 4), Part(stock, 6)])
        needs = [(n.name, n.amount) for n in stew.scaled(40).needs()]
        self.assertEqual(
            needs,
            [("beef", 10), ("clove", 2), ("bay leaf", 1), ("leek", 20), ("bay leaf", 1), ("leek", 30)],
        )

    def test_batches(self):
        waffles = Recipe(
            "Waffles", 4, [Ingredient("oil", 1, "tsp", True), Ingredient("flour", 200, "g")], [], 6
        )
        for servings, times in ((4, 1), (6, 1), (7, 2), (12, 2), (Fraction(25, 2), 3)):
            scaled = waffles.scaled(servings)
            self.assertEqual(scaled.batch, 6)
            self.assertEqual(scaled.ingredients[0].amount, 1)
            self.assertEqual([n.amount for n in scaled.needs()], [times, 50 * servings])
        self.assertEqual(waffles.scaled(13).scaled(5).needs()[0].amount, 1)
        self.assertEqual(waffles.ingredients[0].amount, 1)
        self.assertEqual(Recipe("Big", 9, waffles.ingredients, [], 2).needs()[0].amount, 5)

    def test_batches_of_parts(self):
        dough = Recipe("Dough", 2, [Ingredient("tin butter", 10, "g", True)], batch=3)
        pie = Recipe("Pie", 4, [Ingredient("salt", 1, "g", True)], [Part(dough, 4)], 5)
        # Ten servings of pie are two pies, but the dough is made for ten at once: four times.
        self.assertEqual([n.amount for n in pie.scaled(10).needs()], [2, 40])
        twice = Recipe("Feast", 1, [], [Part(dough, 2), Part(dough, 2)])
        self.assertEqual(shopping_list([twice]), [Item("tin butter", 20, "g")])

    def test_kinds_units_and_order(self):
        first = Recipe("a", 1, [Ingredient("onion", 200, "g"), Ingredient(" Milk", 1, "cup")])
        second = Recipe(
            "b", 1, [Ingredient("Onion ", HALF), Ingredient("milk", 1, "l"), Ingredient("apple", 1)]
        )
        self.assertEqual(
            shopping_list([first, second], [Item("onion", 50, "g"), Item("MILK", 2, "tbsp")]),
            [
                Item("apple", 1),
                Item("Milk", 1 + Fraction(970, 240), "cup"),
                Item("Onion", 1),
                Item("onion", 150, "g"),
            ],
        )

    def test_nothing_of_something_is_not_bought(self):
        soup = Recipe("Soup", 1, [Ingredient("salt", 0, "g"), Ingredient("egg", 0)])
        self.assertEqual(shopping_list([soup]), [])
        self.assertEqual(shopping_list([]), [])

    def test_cheapest_packs(self):
        from kitchen import Pack, Purchase, purchases

        small, middle, big = (Pack("Flour", *p) for p in ((300, "g", 90), (500, "g", 140), (1, "kg", 290)))
        packs = [small, big, middle]
        self.assertEqual(purchases([Item("flour", 1100, "g")], packs), [
            Purchase(middle, 1), Purchase(small, 2),
        ])
        self.assertEqual(purchases([Item(" FLOUR", 1, "kg")], packs), [Purchase(middle, 2)])
        # A pack that is too big may be the cheapest.
        sack = Pack("flour", 5, "kg", 80)
        self.assertEqual(purchases([Item("flour", 1, "g")], [*packs, sack]), [Purchase(sack, 1)])

    def test_ties_between_packs(self):
        from kitchen import Pack, Purchase, purchases

        one, two, five = Pack("rice", 1, "kg", 100), Pack("rice", 2000, "g", 200), Pack("rice", 5, "kg", 300)
        # Three for 300, or five for 300: buy less, in fewer packs.
        self.assertEqual(purchases([Item("rice", 3, "kg")], [five, one, two]), [
            Purchase(two, 1), Purchase(one, 1),
        ])
        self.assertEqual(purchases([Item("rice", 3001, "g")], [one, two, five]), [Purchase(five, 1)])

    def test_purchases_of_several_items(self):
        from kitchen import Pack, Purchase, purchases

        packs = [Pack("egg", 6, "", 200), Pack("milk", HALF, "l", 80), Pack("egg", 10, "", 310)]
        items = [Item("milk", 3, "cup"), Item("Egg", 12)]
        self.assertEqual(purchases(items, packs), [Purchase(packs[1], 2), Purchase(packs[0], 2)])
        self.assertEqual(purchases([], packs), [])
        for item in (Item("egg", 100, "g"), Item("bread", 1)):
            with self.assertRaises(RecipeError):
                purchases([item], packs)

    def test_packs_against_trying_everything(self):
        from kitchen import Pack, purchases

        packs = [Pack("oil", a, u, p) for a, u, p in ((1, "tbsp", 7), (2, "tsp", 5), (Fraction(7, 2), "tsp", 8))]
        sizes = [convert(p.amount, p.unit, "tsp") for p in packs]
        for need in range(1, 30):
            wanted = Fraction(need, 3)
            best = min(
                (sum(c * p.price for c, p in zip(counts, packs)), amount, sum(counts))
                for counts in itertools.product(range(7), repeat=3)
                if (amount := sum(c * s for c, s in zip(counts, sizes))) >= wanted
            )
            made = purchases([Item("oil", wanted, "tsp")], packs)
            self.assertEqual(best, (
                sum(m.count * m.pack.price for m in made),
                sum(m.count * convert(m.pack.amount, m.pack.unit, "tsp") for m in made),
                sum(m.count for m in made),
            ))


if __name__ == "__main__":
    unittest.main()
