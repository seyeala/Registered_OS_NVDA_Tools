"""The agenda: all events and their exceptions."""

from .model import Event, Occurrence, ScheduleError
from .rules import dates_to, has_date


class Agenda:
    def __init__(self):
        self._events = {}

    def add(self, title, rule):
        event = Event(len(self._events) + 1, title, rule)
        self._events[event.id] = event
        return event.id

    def cancel(self, event_id, date):
        event = self._find(event_id, date)
        event.cancelled.add(date)
        event.moved.pop(date, None)

    def move(self, event_id, date, new_date):
        event = self._find(event_id, date)
        if new_date == date:
            event.moved.pop(date, None)
            return
        if has_date(event.rule, new_date):
            raise ScheduleError(f"{event.title} already takes place on {new_date}")
        event.moved[date] = new_date

    def between(self, first, last):
        out = []
        for event in self._events.values():
            for original in dates_to(event.rule, last):
                if original in event.cancelled:
                    continue
                date = event.moved.get(original, original)
                if first <= date <= last:
                    out.append(Occurrence(event.id, event.title, date, original))
        return sorted(out, key=lambda found: (found.date, found.title, found.event_id))

    def _find(self, event_id, date):
        """The event, if it has an occurrence with this original date."""
        event = self._events.get(event_id)
        if event is None:
            raise ScheduleError(f"no event {event_id}")
        if date in event.cancelled or not has_date(event.rule, date):
            raise ScheduleError(f"{event.title} has no occurrence on {date}")
        return event
