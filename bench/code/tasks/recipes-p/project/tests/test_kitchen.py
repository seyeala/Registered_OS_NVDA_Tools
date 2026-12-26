import unittest
from fractions import Fraction

from kitchen import (
    Ingredient,
    Item,
    Part,
    Recipe,
    RecipeError,
    convert,
    format_amount,
    parse_amount,
    shopping_list,
)


class KitchenTest(unittest.TestCase):
    def setUp(self):
        self.sauce = Recipe("Sauce", 2, [Ingredient("Tomato", 4), Ingredient("oil", 1, "tbsp")])
        self.pasta = Recipe(
            "Pasta",
            4,
            [Ingredient("spaghetti", 500, "g"), Ingredient("bay leaf", 1, fixed=True)],
            [Part(self.sauce, 4)],
        )

    def test_amounts(self):
        self.assertEqual(parse_amount("1 1/2"), Fraction(3, 2))
        self.assertEqual(parse_amount("0.25"), Fraction(1, 4))
        self.assertEqual(format_amount(Fraction(7, 4)), "1 3/4")
        for text in ("", "-1", "1/0", "a cup"):
            with self.assertRaises(RecipeError):
                parse_amount(text)

    def test_units(self):
        self.assertEqual(convert(2, "tbsp", "tsp"), 6)
        with self.assertRaises(RecipeError):
            convert(1, "g", "ml")

    def test_scaling(self):
        double = self.pasta.scaled(8)
        self.assertEqual([i.amount for i in double.ingredients], [1000, 1])
        self.assertEqual(double.parts[0].servings, 8)
        self.assertEqual(self.pasta.ingredients[0].amount, 500)

    def test_shopping(self):
        self.assertEqual(
            shopping_list([self.pasta], [Item("tomato", 3)]),
            [
                Item("bay leaf", 1),
                Item("oil", 2, "tbsp"),
                Item("spaghetti", 500, "g"),
                Item("Tomato", 5),
            ],
        )


if __name__ == "__main__":
    unittest.main()
