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


def holds(value, sign, wanted):
    """Whether `value sign wanted` is true."""
    if isinstance(value, list):
        return any(holds(one, sign, wanted) for one in value)
    if sign == "=":
        return value == wanted
    if sign == "!=":
        return value != wanted
    if isinstance(value, str) and isinstance(wanted, str):
        if sign == "~":
            return wanted.lower() in value.lower()
        return ORDER[sign](value, wanted)
    if isinstance(value, (int, float)) and isinstance(wanted, (int, float)) and sign != "~":
        return ORDER[sign](value, wanted)
    return False
