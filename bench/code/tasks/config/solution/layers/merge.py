"""Applying the values of one profile to the settings so far."""

from copy import deepcopy

from .errors import ConfigError

MARKS = ("", "-", "+")


def apply(settings, values):
    """The settings with the values over them; neither is changed, nor shared with the result."""
    out = deepcopy(settings)
    # Plain keys first, then what is taken out of lists, then what is added.
    for key, value in sorted(values.items(), key=lambda item: MARKS.index(mark(item[0]))):
        if mark(key):
            change(out, key[:-1], mark(key), value)
        elif value is None:
            out.pop(key, None)
        elif isinstance(value, dict):
            there = out.get(key)
            out[key] = apply(there if isinstance(there, dict) else {}, value)
        else:
            out[key] = deepcopy(value)
    return out


def mark(key):
    return key[-1] if key.endswith(("-", "+")) else ""


def change(settings, key, how, items):
    """Take items out of a list or add those that are new to it."""
    there = settings.get(key, [])
    if not isinstance(there, list) or not isinstance(items, list):
        raise ConfigError(f"{key} and {key}{how} must be lists")
    if how == "-":
        if key in settings:
            settings[key] = [item for item in there if item not in items]
        return
    there = settings.setdefault(key, [])
    for item in items:
        if item not in there:
            there.append(deepcopy(item))
