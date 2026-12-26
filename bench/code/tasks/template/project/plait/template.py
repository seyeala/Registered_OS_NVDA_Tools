"""Filling a template."""

from .filters import apply
from .parse import Each, If, parse


class Template:
    def __init__(self, source):
        self._nodes = parse(source)

    def render(self, data):
        return _render(self._nodes, data)


def _render(nodes, names):
    out = []
    for node in nodes:
        if isinstance(node, str):
            out.append(node)
        elif isinstance(node, If):
            chosen = node.body if bool(_find(node.path, names)) == node.wanted else node.other
            out.append(_render(chosen, names))
        elif isinstance(node, Each):
            out.append(_each(node, names))
        else:
            out.append(apply(_find(node.path, names), node.filters))
    return "".join(out)


def _each(node, names):
    items = _find(node.path, names)
    if not isinstance(items, (list, tuple)) or not items:
        return _render(node.none, names)
    out = []
    for number, item in enumerate(items, start=1):
        names[node.name] = item
        names["loop"] = {"number": number, "last": number == len(items)}
        out.append(_render(node.body, names))
    return "".join(out)


def _find(path, names):
    """The value of a path, None if it is missing."""
    value = names
    for name in path:
        if isinstance(value, dict):
            value = value.get(name)
        elif isinstance(value, (list, tuple)) and name.isdecimal() and int(name) < len(value):
            value = value[int(name)]
        else:
            return None
    return value
