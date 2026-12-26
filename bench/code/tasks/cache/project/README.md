# shelf

A cache in memory for things that are costly to make, such as rendered pages and small pictures.

`Cache(max_items, max_size)` never holds more than `max_items` entries, nor entries whose sizes add up
to more than `max_size`. It does not look at a clock: every call is told the time as `now`, a number of
seconds that never gets smaller from one call to the next. Several calls may have the same `now`.
Caches have nothing to do with each other.

**Entries.** `put(key, value, now, size=1, ttl=None, tags=(), pinned=False)` stores a value, which may be
anything, also `None`. With a `ttl` the entry can be found for that many seconds: put at 100 with a
`ttl` of 10 it is there at 109 and has expired at 110, pinned or not. An expired entry is in no
way there any more: it is not found, takes no room and is not counted as removed by anything else. A
negative `size` or a `ttl` that is not above 0 raises `ValueError`.

If the key is there already, the new entry takes the place of the old one altogether: value, size,
expiry, tags and pin. The old entry takes no room then, and does not count as evicted.

**Making room.** If there is no room for a new entry, entries are evicted, the one whose last use is
longest ago first, until there is. An entry is used when it is put and whenever `get` finds it; of two
uses the later call is the later one, whatever `now` was. Pinned entries are never evicted. If evicting
everything that may be evicted would not make enough room, `put` raises `CacheFull`, and nothing has
changed: every entry is still there (an old one with the same key too), in the same order of use, and
nothing was evicted.

**Looking.**

- `get(key, now, default=None)` returns the value, or `default` if the key is not there.
- `peek(key, now, default=None)` does the same, but is no use of the entry and is not counted.
- `keys(now)` lists the keys, the one whose last use is longest ago first.

**Removing.**

- `drop(key, now)` removes an entry and returns whether it was there.
- `drop_tag(tag, now)` removes every entry that has this tag, pinned or not, and returns how many.

**Counting.** `stats(now)` returns a dict with `hits` and `misses` (of `get`), `evicted` (entries that
had to make room) and `expired` (entries whose time was up before they were replaced or removed), all
since the cache was made.
