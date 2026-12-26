"""Ranges of versions."""

import re
from dataclasses import dataclass

from .version import PinError, Version

_TERM = re.compile(r"(==|!=|>=|<=|>|<|~|\^)\s*(.+)")


@dataclass(frozen=True)
class Term:
    sign: str
    version: Version | None = None

    @classmethod
    def parse(cls, text):
        text = text.strip()
        if text == "*":
            return cls("*")
        found = _TERM.fullmatch(text)
        if found is None:
            raise PinError(f"not a range: {text!r}")
        return cls(found[1], Version.parse(found[2]))

    def accepts(self, version):
        mine = self.version
        match self.sign:
            case "*":
                return True
            case "==":
                return version == mine
            case "!=":
                return version != mine
            case ">=":
                return version >= mine
            case ">":
                return version > mine
            case "<=":
                return version <= mine
            case "<":
                return version < mine
            case "~":
                return version >= mine and version.padded()[:2] == mine.padded()[:2]
            case _:
                numbers = mine.padded()
                same = next((n for n, number in enumerate(numbers, 1) if number), 3)
                return version >= mine and version.padded()[:same] == numbers[:same]


@dataclass(frozen=True)
class Range:
    alternatives: tuple

    @classmethod
    def parse(cls, text):
        return cls(
            tuple(tuple(Term.parse(t) for t in part.split(",")) for part in text.split("|"))
        )

    def accepts(self, version):
        return any(
            all(term.accepts(version) for term in terms)
            and (not version.pre or _names_pre_release(terms, version))
            for terms in self.alternatives
        )


def _names_pre_release(terms, version):
    return any(
        term.version is not None and term.version.pre and term.version.padded() == version.padded()
        for term in terms
    )
