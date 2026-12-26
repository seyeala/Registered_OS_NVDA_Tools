"""A job and the states it can be in."""

from dataclasses import dataclass

WAITING = "waiting"
RUNNING = "running"
DONE = "done"
DEAD = "dead"


class JobError(Exception):
    """A job that is not there or not in the right state."""


@dataclass
class Job:
    id: int
    name: str
    priority: int
    retries: int
    group: str | None
    key: str | None
    added: int
    ready: int
    state: str = WAITING
    failures: int = 0
    lease_end: int = 0
