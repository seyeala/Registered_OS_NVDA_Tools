"""From a source to a tree."""

import re
from dataclasses import dataclass

from .errors import TemplateError
from .filters import FILTERS
from .scan import scan

NAME = r"[A-Za-z_]\w*"
PATH = rf"{NAME}(?:\.\w+)*"


@dataclass(frozen=True)
class Value:
    path: tuple
    filters: tuple


@dataclass(frozen=True)
class Each:
    name: str
    path: tuple
    body: tuple
    between: tuple
    none: tuple


@dataclass(frozen=True)
class If:
    path: tuple
    wanted: bool
    body: tuple
    other: tuple


def parse(source):
    """A tuple of texts and nodes."""
    tokens = iter(scan(source))
    nodes, _ = _block(tokens, ())
    return nodes


def _block(tokens, stops):
    """The nodes up to one of the tags `stops`, and that tag."""
    out = []
    for kind, value in tokens:
        if kind == "text":
            out.append(value)
        elif value in stops:
            return tuple(out), value
        elif found := re.fullmatch(rf"#each\s+({NAME})\s+in\s+({PATH})", value):
            parts = {"#between": (), "#none": ()}
            left = [*parts, "/each"]
            body, stop = _block(tokens, left)
            while stop != "/each":
                left.remove(stop)
                part = stop
                parts[part], stop = _block(tokens, left)
            out.append(Each(found[1], _path(found[2]), body, parts["#between"], parts["#none"]))
        elif found := re.fullmatch(rf"#if\s+(not\s+)?({PATH})", value):
            body, stop = _block(tokens, ("#else", "/if"))
            other = _block(tokens, ("/if",))[0] if stop == "#else" else ()
            out.append(If(_path(found[2]), not found[1], body, other))
        else:
            out.append(_value(value))
    if stops:
        raise TemplateError(f"no {{{stops[-1]}}}")
    return tuple(out), None


def _path(text):
    return tuple(text.split("."))


def _value(tag):
    path, *filters = (part.strip() for part in re.split(r'\|(?=(?:[^"]*"[^"]*")*[^"]*$)', tag))
    if not re.fullmatch(PATH, path):
        raise TemplateError(f"what is {{{tag}}}?")
    return Value(_path(path), tuple(_filter(text) for text in filters))


def _filter(text):
    name, _, argument = text.partition(" ")
    if name not in FILTERS:
        raise TemplateError(f"no filter {name!r}")
    argument, wanted = argument.strip(), FILTERS[name][0]
    if wanted is None and not argument:
        return name, ()
    if wanted is int and re.fullmatch(r"[0-9]+", argument):
        return name, (int(argument),)
    if wanted is str and re.fullmatch(r'"[^"]*"', argument):
        return name, (argument[1:-1],)
    raise TemplateError(f"{name!r} cannot take {argument!r}")
