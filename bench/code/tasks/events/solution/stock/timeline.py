"""The events of one place in their order."""

from bisect import bisect_right, insort

from .events import apply


class Timeline:
    def __init__(self, every):
        self._every = every
        self._events = []
        # The levels after every, 2 * every, ... events, as far as they have been needed.
        self._snapshots = []

    def put(self, event_id, event):
        """Let the event with this id be this one, or let there be none."""
        for place, old in enumerate(self._events):
            if old.id == event_id:
                del self._events[place]
                self._forget(place)
                break
        if event is not None:
            insort(self._events, event, key=_order)
            self._forget(self._events.index(event))

    def events(self):
        return list(self._events)

    def level(self, at=None):
        end = len(self._events)
        if at is not None:
            end = bisect_right(self._events, at, key=lambda event: event.at)
        saved = min(end // self._every, len(self._snapshots))
        level = dict(self._snapshots[saved - 1]) if saved else {}
        for count in range(saved * self._every, end):
            apply(level, self._events[count])
            if (count + 1) % self._every == 0:
                self._snapshots.append(dict(level))
        return level

    def falls_below_zero(self):
        level = {}
        for event in self._events:
            apply(level, event)
            if level.get(event.item, 0) < 0:
                return True
        return False

    def _forget(self, place):
        """Drop the snapshots that cover the event at this place."""
        del self._snapshots[place // self._every :]


def _order(event):
    return event.at, event.id
