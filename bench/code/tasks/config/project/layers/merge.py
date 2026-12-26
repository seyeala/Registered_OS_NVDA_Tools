"""Applying the values of one profile to the settings so far."""

from .errors import ConfigError


def apply(settings, values):
    """The settings with the values over them."""
    out = dict(settings)
    for key, value in values.items():
        if value is None:
            out.pop(key, None)
        elif key.endswith("+"):
            extend(out, key[:-1], value)
        elif isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = apply(out[key], value)
        else:
            out[key] = value
    return out


def extend(settings, key, items):
    """Add the items that are new to a list."""
    there = settings.setdefault(key, [])
    if not isinstance(there, list) or not isinstance(items, list):
        raise ConfigError(f"{key} and {key}+ must be lists")
    for item in items:
        if item not in there:
            there.append(item)
