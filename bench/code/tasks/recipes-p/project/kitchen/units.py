"""Units and what they are worth."""

from fractions import Fraction

from .amounts import RecipeError

KINDS = ("count", "mass", "volume")

_UNITS = {
    "": ("count", 1),
    "g": ("mass", 1),
    "kg": ("mass", 1000),
    "ml": ("volume", 1),
    "l": ("volume", 1000),
    "tsp": ("volume", 5),
    "tbsp": ("volume", 15),
    "cup": ("volume", 240),
}


def _find(unit):
    if unit not in _UNITS:
        raise RecipeError(f"no unit {unit!r}")
    return _UNITS[unit]


def kind_of(unit):
    """One of KINDS."""
    return _find(unit)[0]


def convert(amount, unit, to):
    kind, size = _find(unit)
    other, other_size = _find(to)
    if kind != other:
        raise RecipeError(f"{unit!r} cannot be given in {to!r}")
    return Fraction(amount) * size / other_size
