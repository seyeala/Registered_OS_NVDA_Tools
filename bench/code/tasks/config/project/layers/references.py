"""Looking up references in settings."""

import re

from .errors import ConfigError

REFERENCE = re.compile(r"(?<!\$)\$\{([^}]*)\}")


class References:
    def __init__(self, settings):
        self._settings = settings
        self._active = []

    def at(self, path):
        """The value of the setting at a path, worked out."""
        if path in self._active:
            raise ConfigError(f"{path} needs itself")
        self._active.append(path)
        try:
            return self.value(self._find(path))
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
        found = self._settings
        for key in path.split("."):
            if not isinstance(found, dict) or key not in found:
                raise ConfigError(f"no setting {path}")
            found = found[key]
        return found

    def _text(self, text):
        whole = REFERENCE.fullmatch(text)
        if whole:
            return self.at(whole[1])
        while REFERENCE.search(text):
            text = REFERENCE.sub(lambda match: self._inside(match[1]), text)
        return text.replace("$${", "${")

    def _inside(self, path):
        value = self.at(path)
        if isinstance(value, (list, dict)):
            raise ConfigError(f"{path} is no text")
        return str(value)
