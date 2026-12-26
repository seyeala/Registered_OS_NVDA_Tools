"""Profiles and the settings they give."""

from copy import deepcopy
from dataclasses import dataclass

from .errors import ConfigError
from .merge import apply
from .references import References


class _Missing:
    def __repr__(self):
        return "MISSING"


MISSING = _Missing()


@dataclass(frozen=True)
class Profile:
    values: dict
    extends: tuple


class Config:
    def __init__(self):
        self._profiles = {}

    def define(self, name, values, extends=()):
        self._profiles[name] = Profile(deepcopy(values), tuple(extends))

    def all(self, name):
        settings = self._settings(name)
        return References(settings).value(settings)

    def get(self, name, path):
        return References(self._settings(name)).at(path)

    def diff(self, before, after):
        out = []

        def compare(old, new, path):
            if isinstance(old, dict) and isinstance(new, dict):
                for key in {**old, **new}:
                    compare(old.get(key, MISSING), new.get(key, MISSING), (*path, key))
            elif old != new:
                out.append((".".join(path), old, new))

        compare(self.all(before), self.all(after), ())
        return sorted(out, key=lambda entry: entry[0])

    def _settings(self, name):
        """The settings of a profile, references not yet looked up."""
        settings = {}
        for one in self._order(name, (), []):
            settings = apply(settings, self._profiles[one].values)
        return settings

    def _order(self, name, below, done):
        """The profiles to apply, each once and after those it extends."""
        if name in below:
            raise ConfigError(f"{name} extends itself")
        if name not in self._profiles:
            raise ConfigError(f"no profile {name}")
        if name not in done:
            for other in self._profiles[name].extends:
                self._order(other, (*below, name), done)
            done.append(name)
        return done
