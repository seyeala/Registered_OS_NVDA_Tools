"""The store: takes entries and answers questions."""

from dataclasses import replace

from .events import Event, StockError, check
from .timeline import Timeline


class Store:
    def __init__(self, every=50):
        self._every = every
        self._places = {}
        self._events = {}
        # What each entry made of its event: (event id, the event or None if it is cancelled).
        self._entries = []

    @property
    def last(self):
        return len(self._entries)

    def record(self, place, kind, item, amount, at):
        check(kind, amount)
        event = Event(self.last + 1, place, kind, item, amount, at)
        self._enter(place, event.id, event)
        return event

    def correct(self, event_id, amount):
        old = self._find(event_id)
        check(old.kind, amount)
        event = replace(old, amount=amount)
        self._enter(old.place, event_id, event)
        return event

    def cancel(self, event_id):
        self._enter(self._find(event_id).place, event_id, None)

    def level(self, place, at=None, known=None):
        self._check_known(known)
        if place not in self._places:
            return {}
        if known is None or known == self.last:
            return self._places[place].level(at)
        return self._as_known(place, known).level(at)

    def restated(self, place, known):
        if known is None:
            raise StockError("known must be given")
        self._check_known(known)
        if place not in self._places:
            return []
        old, new = self._as_known(place, known), self._places[place]
        out = []
        for at in sorted({event.at for _, event in self._entries if event and event.place == place}):
            then, now = old.level(at), new.level(at)
            for item in sorted(then.keys() | now.keys()):
                if then.get(item, 0) != now.get(item, 0):
                    out.append((at, item, then.get(item, 0), now.get(item, 0)))
        return out

    def events(self, place):
        if place not in self._places:
            return []
        return self._places[place].events()

    def _find(self, event_id):
        if self._events.get(event_id) is None:
            raise StockError(f"no event {event_id}")
        return self._events[event_id]

    def _enter(self, place, event_id, event):
        timeline = self._places.get(place) or Timeline(self._every)
        timeline.put(event_id, event)
        if timeline.falls_below_zero():
            timeline.put(event_id, self._events.get(event_id))
            raise StockError(f"there would be less than nothing in {place}")
        self._places[place] = timeline
        self._events[event_id] = event
        self._entries.append((event_id, event))

    def _as_known(self, place, known):
        timeline = Timeline(self._every)
        for event_id, event in dict(self._entries[:known]).items():
            if event is not None and event.place == place:
                timeline.put(event_id, event)
        return timeline

    def _check_known(self, known):
        if known is not None and not 0 <= known <= self.last:
            raise StockError(f"there is no entry {known}")
