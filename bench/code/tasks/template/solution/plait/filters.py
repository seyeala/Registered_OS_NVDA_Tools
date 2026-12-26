"""The filters, and how values become text."""


def as_text(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (list, tuple)):
        return ", ".join(as_text(item) for item in value)
    return str(value)


def escape(text):
    for char, entity in (("&", "&amp;"), ("<", "&lt;"), (">", "&gt;"), ('"', "&quot;")):
        text = text.replace(char, entity)
    return text


def _join(value, between):
    if isinstance(value, (list, tuple)):
        return between.join(as_text(item) for item in value)
    return value


# Name -> (type of the argument or None, function).
FILTERS = {
    "upper": (None, lambda value: as_text(value).upper()),
    "lower": (None, lambda value: as_text(value).lower()),
    "trim": (None, lambda value: as_text(value).strip()),
    "cut": (int, lambda value, size: as_text(value)[:size]),
    "join": (str, _join),
    "default": (str, lambda value, other: other if value is None else value),
    "raw": (None, lambda value: value),
}


def apply(value, filters):
    """The text of a value after (name, arguments) filters."""
    for name, arguments in filters:
        if value is not None or name == "default":
            value = FILTERS[name][1](value, *arguments)
    text = as_text(value)
    return text if any(name == "raw" for name, _ in filters) else escape(text)
