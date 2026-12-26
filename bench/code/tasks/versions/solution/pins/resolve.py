"""Picking versions that fit together."""

from .ranges import Range
from .version import PinError, Version


def resolve(index, wants, locked=None):
    ranges = {name: Range.parse(text) for name, text in wants.items()}
    locks = {name: Version.parse(text) for name, text in (locked or {}).items()}
    best = None
    for picked in _all(index, {}, [ranges], locks):
        if best is None or _is_better(picked, best, ranges, locks):
            best = picked
    if best is None:
        raise PinError("no versions fit together")
    return best


def _all(index, picked, needs, locks):
    """Every right result with these picks; needs are the wants and the needs of the picks."""
    name = next((n for need in needs for n in need if n not in picked), None)
    if name is None:
        yield picked
        return
    for version in _versions(index, name, locks):
        if not all(need[name].accepts(version) for need in needs if name in need):
            continue
        now = {**picked, name: version}
        more = index.needs(name, version)
        if all(wanted.accepts(now[other]) for other, wanted in more.items() if other in now):
            yield from _all(index, now, [*needs, more], locks)


def _versions(index, name, locks):
    out = index.versions(name)
    lock = locks.get(name)
    if lock is not None and lock not in out and index.has(name, lock):
        out.append(lock)
    return out


def _is_better(one, other, wants, locks):
    kept, others = (sum(locks.get(n) == v for n, v in p.items()) for p in (one, other))
    if kept != others:
        return kept > others
    for name in [*wants, *sorted((one.keys() | other.keys()) - wants.keys())]:
        mine, theirs = one.get(name), other.get(name)
        if mine != theirs:
            return mine is None or (theirs is not None and mine > theirs)
    return False
