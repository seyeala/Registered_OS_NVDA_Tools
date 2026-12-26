"""Which keys have which tag."""


class TagIndex:
    def __init__(self):
        self._keys = {}

    def add(self, key, tags):
        for tag in tags:
            self._keys.setdefault(tag, set()).add(key)

    def remove(self, key, tags):
        for tag in tags:
            keys = self._keys.get(tag, set())
            keys.discard(key)
            if not keys:
                self._keys.pop(tag, None)

    def keys(self, tag):
        return set(self._keys.get(tag, ()))
