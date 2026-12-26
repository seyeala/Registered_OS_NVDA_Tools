"""Versions and their order."""

import re
from dataclasses import dataclass
from functools import total_ordering


class PinError(Exception):
    """Something that cannot be read, found or picked."""


_VERSION = re.compile(r"([0-9]+(?:\.[0-9]+){0,2})(?:-([0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*))?")


@total_ordering
@dataclass(frozen=True)
class Version:
    numbers: tuple
    pre: tuple = ()

    @classmethod
    def parse(cls, text):
        found = _VERSION.fullmatch(text.strip())
        if found is None:
            raise PinError(f"not a version: {text!r}")
        numbers = tuple(int(part) for part in found[1].split("."))
        return cls(numbers, tuple(found[2].split(".")) if found[2] else ())

    def padded(self):
        return self.numbers + (0,) * (3 - len(self.numbers))

    def _key(self):
        return self.padded(), not self.pre, self.pre

    def __lt__(self, other):
        return self._key() < other._key()

    def __str__(self):
        text = ".".join(str(number) for number in self.padded())
        return f"{text}-{'.'.join(self.pre)}" if self.pre else text
