"""The cache itself."""

from .entry import Entry
from .room import Limits, by_use, victims
from .tags import TagIndex


class Cache:
    def __init__(self, max_items, max_size, tag_limits=None):
        self._limits = Limits(max_items, max_size)
        self._tag_limits = dict(tag_limits or {})
        self._entries = {}
        self._uses = 0
        self._tags = TagIndex()
        self._counts = {"hits": 0, "misses": 0, "evicted": 0, "expired": 0}

    def put(self, key, value, now, size=1, ttl=None, tags=(), pinned=False):
        if size < 0:
            raise ValueError("size is negative")
        if ttl is not None and ttl <= 0:
            raise ValueError("ttl is not above 0")
        self._expire(now)
        expires = None if ttl is None else now + ttl
        new = Entry(key, value, size, expires, frozenset(tags), pinned, self._uses + 1)
        gone = self._to_evict(new)
        old = self._entries.get(key)
        if old is not None:
            self._remove(old)
        self._evict(gone)
        self._uses += 1
        self._entries[key] = new
        self._tags.add(key, new.tags)

    def resize(self, max_items, max_size, now):
        self._expire(now)
        limits = Limits(max_items, max_size)
        self._evict(victims(self._entries.values(), limits.hold))
        self._limits = limits

    def get(self, key, now, default=None):
        self._expire(now)
        entry = self._entries.get(key)
        if entry is None:
            self._counts["misses"] += 1
            return default
        self._uses += 1
        entry.used = self._uses
        self._counts["hits"] += 1
        return entry.value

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

    def _to_evict(self, new):
        """The entries that have to make room for the new one."""
        left = [entry for entry in self._entries.values() if entry.key != new.key]
        out = []
        for tag in sorted(new.tags & self._tag_limits.keys()):
            limit = self._tag_limits[tag]
            tagged = [entry for entry in left if tag in entry.tags]
            gone = victims(tagged, lambda rest, limit=limit: len(rest) + 1 <= limit)
            left = [entry for entry in left if all(entry is not other for other in gone)]
            out += gone
        return out + victims(left, lambda rest: self._limits.hold([*rest, new]))

    def _evict(self, entries):
        for entry in entries:
            self._remove(entry)
            self._counts["evicted"] += 1

    def _expire(self, now):
        for entry in list(self._entries.values()):
            if entry.expired(now):
                self._remove(entry)
                self._counts["expired"] += 1

    def _remove(self, entry):
        del self._entries[entry.key]
        self._tags.remove(entry.key, entry.tags)
