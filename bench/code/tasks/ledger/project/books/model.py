"""Accounts and entries."""

from dataclasses import dataclass

KINDS = ("asset", "expense", "liability", "equity", "income")
YEARLY = ("income", "expense")


class LedgerError(Exception):
    """Something the books do not allow."""


@dataclass(frozen=True)
class Account:
    name: str
    kind: str

    def __post_init__(self):
        if self.kind not in KINDS:
            raise LedgerError(f"no kind {self.kind!r}")


@dataclass(frozen=True)
class Entry:
    number: int
    day: int
    text: str
    lines: tuple[tuple[str, int], ...]
    kind: str = "normal"
    undoes: int | None = None
