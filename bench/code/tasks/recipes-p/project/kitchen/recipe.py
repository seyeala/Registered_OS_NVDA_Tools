"""Recipes, which may have other recipes as parts."""

import math
from dataclasses import dataclass, field, replace
from fractions import Fraction

from .amounts import RecipeError
from .units import kind_of


@dataclass(frozen=True)
class Ingredient:
    name: str
    amount: Fraction
    unit: str = ""
    fixed: bool = False

    def times(self, factor):
        amount = Fraction(self.amount) * factor
        if kind_of(self.unit) == "count":
            amount = Fraction(math.ceil(amount))
        return replace(self, amount=amount)


@dataclass(frozen=True)
class Part:
    recipe: "Recipe"
    servings: Fraction


@dataclass
class Recipe:
    name: str
    servings: Fraction
    ingredients: list = field(default_factory=list)
    parts: list = field(default_factory=list)

    def scaled(self, servings):
        if servings <= 0:
            raise RecipeError("a recipe is for somebody")
        factor = Fraction(servings) / Fraction(self.servings)
        ingredients = [i if i.fixed else i.times(factor) for i in self.ingredients]
        parts = [Part(p.recipe, p.servings * factor) for p in self.parts]
        return Recipe(self.name, Fraction(servings), ingredients, parts)

    def needs(self):
        out = list(self.ingredients)
        for part in self.parts:
            factor = Fraction(part.servings) / Fraction(part.recipe.servings)
            out += [need.times(factor) for need in part.recipe.needs()]
        return out
