"""The cache itself."""

from .entry import Entry
from .room import Limits, by_use, next_to_go
from .tags import TagIndex


class Cache:
    def __init__(self, max_items, max_size):
        self._limits = Limits(max_items, max_size)
        self._entries = {}
        self._tags = TagIndex()
        self._counts = {"hits": 0, "misses": 0, "evicted": 0, "expired": 0}

    def put(self, key, value, now, size=1, ttl=None, tags=(), pinned=False):
        if size < 0:
            raise ValueError("size is negative")
        if ttl is not None and ttl <= 0:
            raise ValueError("ttl is not above 0")
        self._expire(now)
        self._entries.pop(key, None)
        while not self._limits.fits(self._entries.values(), size):
            self._remove(next_to_go(self._entries.values()))
            self._counts["evicted"] += 1
        expires = None if ttl is None else now + ttl
        self._entries[key] = Entry(key, value, size, expires, frozenset(tags), pinned, now)
        self._tags.add(key, tags)

    def get(self, key, now, default=None):
        value = self.peek(key, now)
        if value is None:
            self._counts["misses"] += 1
            return default
        self._entries[key].used = now
        self._counts["hits"] += 1
        return value

    def peek(self, key, now, default=None):
        self._expire(now)
        entry = self._entries.get(key)
        return default if entry is None else entry.value

    def keys(self, now):
        self._expire(now)
        return [entry.key for entry in by_use(self._entries.values())]

    def drop(self, key, now):
        self._expire(now)
        entry = self._entries.get(key)
        if entry is None:
            return False
        self._remove(entry)
        return True

    def drop_tag(self, tag, now):
        self._expire(now)
        keys = self._tags.keys(tag)
        for key in keys:
            self._remove(self._entries[key])
        return len(keys)

    def stats(self, now):
        self._expire(now)
        return dict(self._counts)

    def _expire(self, now):
        for entry in list(self._entries.values()):
            if entry.expired(now):
                self._remove(entry)
                self._counts["expired"] += 1

    def _remove(self, entry):
        del self._entries[entry.key]
        self._tags.remove(entry.key, entry.tags)
