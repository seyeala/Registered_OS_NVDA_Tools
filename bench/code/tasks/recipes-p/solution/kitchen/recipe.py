"""Recipes, which may have other recipes as parts."""

import math
from dataclasses import dataclass, field, replace
from fractions import Fraction

from .amounts import RecipeError


@dataclass(frozen=True)
class Ingredient:
    name: str
    amount: Fraction
    unit: str = ""
    fixed: bool = False

    def times(self, factor):
        return replace(self, amount=Fraction(self.amount) * factor)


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
    batch: Fraction | None = None

    def scaled(self, servings):
        if servings <= 0:
            raise RecipeError("a recipe is for somebody")
        factor = Fraction(servings) / Fraction(self.servings)
        ingredients = [i if i.fixed else i.times(factor) for i in self.ingredients]
        parts = [Part(p.recipe, p.servings * factor) for p in self.parts]
        return Recipe(self.name, Fraction(servings), ingredients, parts, self.batch)

    def needs(self):
        times = 1
        if self.batch is not None:
            times = math.ceil(Fraction(self.servings) / Fraction(self.batch))
        out = [i.times(times) if i.fixed else i for i in self.ingredients]
        for part in self.parts:
            out += part.recipe.scaled(part.servings).needs()
        return out
