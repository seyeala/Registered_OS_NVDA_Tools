"""Values of fields and how they compare."""

import operator

ORDER = {"<": operator.lt, "<=": operator.le, ">": operator.gt, ">=": operator.ge}


def lookup(record, path):
    """The value of the field, None if there is none."""
    value = record
    for name in path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(name)
    return value


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def one_of(value):
    """The values of which one is enough."""
    return value if isinstance(value, list) else [value]


def holds(value, sign, wanted):
    """Whether `value sign wanted` is true."""
    if sign == "!=":
        return not holds(value, "=", wanted)
    return any(compare(one, sign, wanted) for one in one_of(value))


def between(value, low, high):
    return any(compare(one, ">=", low) and compare(one, "<=", high) for one in one_of(value))


def compare(value, sign, wanted):
    """The same for a single value."""
    if sign == "=":
        return value == wanted and isinstance(value, bool) == isinstance(wanted, bool)
    if isinstance(value, str) and isinstance(wanted, str):
        if sign == "~":
            return wanted.lower() in value.lower()
        return ORDER[sign](value, wanted)
    if is_number(value) and is_number(wanted) and sign != "~":
        return ORDER[sign](value, wanted)
    return False


def rank(value):
    """What to sort a value by, None if it comes last."""
    if is_number(value):
        return 0, value
    if isinstance(value, str):
        return 1, value
    if isinstance(value, bool):
        return 2, value
    return None
