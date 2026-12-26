"""Picking versions that fit together."""

from .ranges import Range
from .version import PinError


def resolve(index, wants):
    ranges = [(name, Range.parse(text)) for name, text in wants.items()]
    picked = {}
    if not _pick(index, ranges, picked):
        raise PinError("no versions fit together")
    return picked


def _pick(index, todo, picked):
    """Pick a version for everything in todo, the newest that will do."""
    if not todo:
        return True
    (name, wanted), rest = todo[0], todo[1:]
    if name in picked:
        return wanted.accepts(picked[name]) and _pick(index, rest, picked)
    for version in index.versions(name):
        if wanted.accepts(version):
            picked[name] = version
            if _pick(index, rest + list(index.needs(name, version).items()), picked):
                return True
    return False
