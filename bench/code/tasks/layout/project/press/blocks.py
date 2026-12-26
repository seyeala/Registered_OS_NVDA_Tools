"""What is to be set."""

from dataclasses import dataclass


class LayoutError(Exception):
    """Measures that make no sense."""


@dataclass(frozen=True)
class Block:
    text: str
    indent: int = 0
    keep: bool = False
    with_next: bool = False
