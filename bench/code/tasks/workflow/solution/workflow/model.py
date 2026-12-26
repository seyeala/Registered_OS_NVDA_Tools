"""The things a flow is made of."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from .ballot import Ballot


class FlowError(Exception):
    """Something that the flow does not allow."""


@dataclass(frozen=True)
class Step:
    name: str
    source: str
    target: str
    roles: tuple = ()
    guard: Callable | None = None
    needs: Mapping = field(default_factory=dict)

    def allows(self, fields):
        return self.guard is None or bool(self.guard(fields))


@dataclass(frozen=True)
class Event:
    number: int
    user: str
    action: str
    step: str
    state: str
    fields: dict


@dataclass
class Document:
    id: int
    author: str
    state: str
    fields: dict
    ballot: Ballot = field(default_factory=Ballot)
    history: list = field(default_factory=list)
    before: list = field(default_factory=list)  # (user, state, fields, ballot) to go back to
