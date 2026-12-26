"""Profiles and the settings they give."""

from dataclasses import dataclass

from .errors import ConfigError
from .merge import apply
from .references import References


@dataclass(frozen=True)
class Profile:
    values: dict
    extends: tuple


class Config:
    def __init__(self):
        self._profiles = {}
        self._merged = {}

    def define(self, name, values, extends=()):
        self._profiles[name] = Profile(values, tuple(extends))
        self._merged.pop(name, None)

    def all(self, name):
        settings = self._settings(name)
        return References(settings).value(settings)

    def get(self, name, path):
        return References(self._settings(name)).at(path)

    def _settings(self, name, below=()):
        """The settings of a profile, references not yet looked up."""
        if name in below:
            raise ConfigError(f"{name} extends itself")
        if name not in self._profiles:
            raise ConfigError(f"no profile {name}")
        if name not in self._merged:
            profile = self._profiles[name]
            settings = {}
            for other in profile.extends:
                settings = apply(settings, self._settings(other, (*below, name)))
            self._merged[name] = apply(settings, profile.values)
        return self._merged[name]
