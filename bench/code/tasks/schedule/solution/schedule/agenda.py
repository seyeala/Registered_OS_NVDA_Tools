"""The agenda: all events and their exceptions."""

from dataclasses import replace
from itertools import islice

from .model import Event, Occurrence, ScheduleError
from .rules import DAY, dates, dates_to, has_date


def _order(found):
    return found.date, found.title, found.event_id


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
        others = {to for original, to in event.moved.items() if original != date}
        stays = new_date not in event.cancelled and new_date not in event.moved
        if new_date in others or (
            new_date != date and stays and has_date(event.rule, new_date)
        ):
            raise ScheduleError(f"{event.title} already takes place on {new_date}")
        if new_date == date:
            event.moved.pop(date, None)
        else:
            event.moved[date] = new_date

    def rename_from(self, event_id, date, title):
        event = self._find(event_id, date)
        earlier = [found for found in dates_to(event.rule, date) if found < date]
        if not earlier:
            event.title = title
            return event_id
        rule = event.rule
        new = self._events[self.add(title, replace(
            rule,
            start=date,
            day=rule.day or rule.start.day,
            count=None if rule.count is None else rule.count - len(earlier),
        ))]
        event.rule = replace(rule, until=date - DAY)
        new.cancelled = {found for found in event.cancelled if found >= date}
        new.moved = {found: to for found, to in event.moved.items() if found >= date}
        event.cancelled -= new.cancelled
        event.moved = {found: to for found, to in event.moved.items() if found < date}
        return new.id

    def upcoming(self, after, number):
        out = []
        for event in self._events.values():
            out += self._moved(event, lambda date: date > after)
            plain = (
                Occurrence(event.id, event.title, date, date)
                for date in dates(event.rule)
                if date > after and date not in event.cancelled and date not in event.moved
            )
            out += islice(plain, number)
        return sorted(out, key=_order)[:number]

    def between(self, first, last):
        out = []
        for event in self._events.values():
            out += self._moved(event, lambda date: first <= date <= last)
            for date in dates_to(event.rule, last):
                if date >= first and date not in event.cancelled and date not in event.moved:
                    out.append(Occurrence(event.id, event.title, date, date))
        return sorted(out, key=_order)

    def _moved(self, event, wanted):
        return [
            Occurrence(event.id, event.title, date, original)
            for original, date in event.moved.items()
            if wanted(date)
        ]

    def _find(self, event_id, date):
        """The event, if it has an occurrence with this original date."""
        event = self._events.get(event_id)
        if event is None:
            raise ScheduleError(f"no event {event_id}")
        if date in event.cancelled or not has_date(event.rule, date):
            raise ScheduleError(f"{event.title} has no occurrence on {date}")
        return event
