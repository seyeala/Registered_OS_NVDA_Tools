"""The store: takes entries and answers questions."""

from dataclasses import replace

from .events import Event, StockError, check
from .timeline import Timeline


class Store:
    def __init__(self, every=50):
        self._every = every
        self._places = {}
        self._events = {}
        self.last = 0

    def record(self, place, kind, item, amount, at):
        self.last += 1
        check(kind, amount)
        event = Event(self.last, place, kind, item, amount, at)
        timeline = self._places.setdefault(place, Timeline(self._every))
        timeline.add(event)
        if timeline.level().get(item, 0) < 0:
            timeline.remove(event.id)
            raise StockError(f"there is not so much {item} in {place}")
        self._events[event.id] = event
        return event

    def correct(self, event_id, amount):
        old = self._find(event_id)
        event = replace(old, amount=amount)
        timeline = self._places[old.place]
        timeline.replace(event)
        if timeline.level().get(old.item, 0) < 0:
            timeline.replace(old)
            raise StockError(f"there is not so much {old.item} in {old.place}")
        self._events[event_id] = event
        self.last += 1
        return event

    def cancel(self, event_id):
        event = self._find(event_id)
        self._places[event.place].remove(event_id)
        del self._events[event_id]
        self.last += 1

    def level(self, place, at=None):
        if place not in self._places:
            return {}
        return self._places[place].level(at)

    def events(self, place):
        if place not in self._places:
            return []
        return self._places[place].events()

    def _find(self, event_id):
        if event_id not in self._events:
            raise StockError(f"no event {event_id}")
        return self._events[event_id]
