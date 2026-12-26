"""How much fits, and who has to go."""


class CacheFull(Exception):
    """There is no room, and none can be made."""


class Limits:
    def __init__(self, max_items, max_size):
        self.max_items = max_items
        self.max_size = max_size

    def hold(self, entries):
        """Whether the entries are within the limits."""
        return (
            len(entries) <= self.max_items
            and sum(entry.size for entry in entries) <= self.max_size
        )


def by_use(entries):
    """The entries, the one whose last use is longest ago first."""
    return sorted(entries, key=lambda entry: entry.used)


def victims(entries, fine):
    """Those of the entries that have to go until the rest is fine. Changes nothing."""
    left = by_use(entries)
    out = []
    while not fine(left):
        at = next((at for at, entry in enumerate(left) if not entry.pinned), None)
        if at is None:
            raise CacheFull("everything left is pinned")
        out.append(left.pop(at))
    return out
