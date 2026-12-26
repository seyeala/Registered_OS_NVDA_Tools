We have used shelf for a while, and it does not always do what README.md says. README.md is right; please
bring the code in line with it. What we noticed:

- When many calls come within one second, entries that were read a moment ago are evicted before others
  that nobody has read.
- `put` sometimes raises `CacheFull`, as it should, but afterwards entries are missing.
- After a page was stored again with other tags, `drop_tag` still behaves as if it had the old ones, or
  raises a `KeyError`.
- A page for which we store `None` ("there is nothing to show") is made anew on every request.

We also need two new things.

1. Limits for single tags: `Cache(max_items, max_size, tag_limits=None)`, where `tag_limits` is a dict from
   tag to the highest number of entries that may have this tag at the same time. Tags that are not in it
   are not limited. `put` then makes room in two steps. First, for each limited tag of the new entry, in
   alphabetical order of the tags (tags are strings), entries with this tag are evicted until the new one
   can have it. Then, if there still is no room in the cache as a whole, entries are evicted as before.
   In both steps the one whose last use is longest ago goes first and pinned entries are never evicted;
   everything README.md says about making room, `CacheFull` and counting holds for both steps together.
   A cache keeps to the limits it was made with, whatever happens to the dict later.

2. `resize(max_items, max_size, now)` changes the limits of the cache as a whole. Entries are evicted as for
   `put`, until the rest is within the new limits, and count as evicted. If that cannot be done because of
   pinned entries, it raises `CacheFull` and nothing has changed, the limits included.
