"""Looking up references in settings."""

import re
from contextlib import contextmanager

from .errors import ConfigError

REFERENCE = re.compile(r"\$\{([^}]*)\}")
PIECE = re.compile(r"\$\$\{|" + REFERENCE.pattern)


class References:
    def __init__(self, settings):
        self._settings = settings
        self._active = []

    def at(self, path):
        """The value of the setting at a path, worked out."""
        with self._once("value", path):
            return self.value(self._find(path))

    @contextmanager
    def _once(self, what, path):
        if (what, path) in self._active:
            raise ConfigError(f"{path} needs itself")
        self._active.append((what, path))
        try:
            yield
        finally:
            self._active.pop()

    def value(self, raw):
        """A value with its references replaced."""
        if isinstance(raw, dict):
            return {key: self.value(one) for key, one in raw.items()}
        if isinstance(raw, list):
            return [self.value(one) for one in raw]
        if isinstance(raw, str):
            return self._text(raw)
        return raw

    def _find(self, path):
        """What is written at a path, which may lead through references."""
        with self._once("find", path):
            found = self._settings
            for key in path.split("."):
                found = self._through(found)
                if not isinstance(found, dict) or key not in found:
                    raise ConfigError(f"no setting {path}")
                found = found[key]
            return found

    def _through(self, found):
        """What a text that is just a reference leads to in the end; anything else as it is."""
        whole = REFERENCE.fullmatch(found) if isinstance(found, str) else None
        if not whole:
            return found
        with self._once("through", whole[1]):
            return self._through(self._find(whole[1]))

    def _text(self, text):
        whole = REFERENCE.fullmatch(text)
        if whole:
            return self.at(whole[1])
        return PIECE.sub(
            lambda match: "${" if match[0] == "$${" else self._inside(match[1]), text
        )

    def _inside(self, path):
        value = self.at(path)
        if isinstance(value, (list, dict)):
            raise ConfigError(f"{path} is no text")
        return str(value).lower() if isinstance(value, bool) else str(value)
