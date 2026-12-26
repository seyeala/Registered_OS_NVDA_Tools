"""How rights build on each other, and the statements made of them."""

from dataclasses import dataclass

LADDER = ("read", "write", "manage")  # each includes those before it


def included(right):
    """The rights that somebody with this right has."""
    if right in LADDER:
        return set(LADDER[: LADDER.index(right) + 1])
    return {right}


@dataclass(frozen=True)
class Statement:
    who: str
    allows: bool
    rights: frozenset

    def matters_for(self, right):
        if not self.allows:
            return any(own in included(right) for own in self.rights)
        return any(right in included(own) for own in self.rights)
