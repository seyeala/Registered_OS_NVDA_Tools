"""Reading and writing amounts."""

import re
from fractions import Fraction


class RecipeError(Exception):
    """Something in a recipe makes no sense."""


_AMOUNT = re.compile(r"(?:(?P<whole>[0-9]+) +)?(?P<top>[0-9]+)/(?P<bottom>[0-9]+)")
_DECIMAL = re.compile(r"[0-9]+(\.[0-9]+)?")


def parse_amount(text):
    text = text.strip()
    if _DECIMAL.fullmatch(text):
        return Fraction(float(text))
    found = _AMOUNT.fullmatch(text)
    if found is None or int(found["bottom"]) == 0:
        raise RecipeError(f"not an amount: {text!r}")
    return int(found["whole"] or 0) + Fraction(int(found["top"]), int(found["bottom"]))


def format_amount(amount):
    whole, rest = divmod(Fraction(amount), 1)
    if rest == 0:
        return str(whole)
    return f"{whole} {rest}" if whole else str(rest)
