"""The packages there are."""

from .ranges import Range
from .version import PinError, Version


class Index:
    def __init__(self):
        self._needs = {}
        self._withdrawn = set()
        self._sorted = {}

    def add(self, name, version, needs=None):
        version = Version.parse(version)
        known = self._needs.setdefault(name, {})
        if version in known:
            raise PinError(f"{name} {version} is there already")
        known[version] = {other: Range.parse(text) for other, text in (needs or {}).items()}
        self._sorted.pop(name, None)

    def has(self, name, version):
        """Whether there is such a version, withdrawn or not."""
        return version in self._needs.get(name, {})

    def withdraw(self, name, version):
        version = Version.parse(version)
        if version not in self._needs.get(name, {}):
            raise PinError(f"no {name} {version}")
        self._withdrawn.add((name, version))
        self._sorted.pop(name, None)

    def versions(self, name):
        if name not in self._sorted:
            there = [v for v in self._needs.get(name, {}) if (name, v) not in self._withdrawn]
            self._sorted[name] = sorted(there, reverse=True)
        return list(self._sorted[name])

    def needs(self, name, version):
        try:
            return dict(self._needs[name][version])
        except KeyError:
            raise PinError(f"no {name} {version}") from None
