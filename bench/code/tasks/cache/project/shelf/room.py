"""How much fits, and who has to go."""


class CacheFull(Exception):
    """There is no room, and none can be made."""


class Limits:
    def __init__(self, max_items, max_size):
        self.max_items = max_items
        self.max_size = max_size

    def fits(self, entries, size):
        """Whether one more entry of this size fits beside the entries."""
        return (
            len(entries) + 1 <= self.max_items
            and sum(entry.size for entry in entries) + size <= self.max_size
        )


def by_use(entries):
    """The entries, the one whose last use is longest ago first."""
    return sorted(entries, key=lambda entry: entry.used)


def next_to_go(entries):
    for entry in by_use(entries):
        if not entry.pinned:
            return entry
    raise CacheFull("everything left is pinned")
