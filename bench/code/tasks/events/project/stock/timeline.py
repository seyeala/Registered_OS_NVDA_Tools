"""The events of one place in their order."""

from bisect import bisect_right, insort

from .events import apply


class Timeline:
    def __init__(self, every):
        self._every = every
        self._events = []
        self._snapshots = []

    def add(self, event):
        insort(self._events, event, key=_order)
        if len(self._events) % self._every == 0:
            self._snapshots.append((len(self._events), self.level()))

    def replace(self, event):
        self._events = [event if old.id == event.id else old for old in self._events]

    def remove(self, event_id):
        self._events = [event for event in self._events if event.id != event_id]

    def events(self):
        return list(self._events)

    def level(self, at=None):
        end = len(self._events)
        if at is not None:
            end = bisect_right(self._events, at, key=lambda event: event.at)
        start, level = self._start(end)
        if start < end:
            level = dict(level)
        for event in self._events[start:end]:
            apply(level, event)
        return level

    def _start(self, end):
        """The last snapshot that is not after so many events, or nothing."""
        for count, level in reversed(self._snapshots):
            if count <= end:
                return count, level
        return 0, {}


def _order(event):
    return event.at, event.id
