"""Which days are worked, and what leave on them costs."""

from datetime import timedelta


class Holidays:
    def __init__(self, whole=(), afternoons=()):
        self.whole = frozenset(whole)
        self.afternoons = frozenset(afternoons)


def days(first, last):
    while first <= last:
        yield first
        first += timedelta(days=1)


def worked(person, holidays, day):
    """How many halves of the day the person works."""
    if day.weekday() not in person.weekdays or day in holidays.whole:
        return 0
    return 1 if day in holidays.afternoons else 2


def costs(person, holidays, leave):
    """What each day of the leave costs."""
    out = {}
    for day in days(leave.first, leave.last):
        out[day] = worked(person, holidays, day)
    if leave.from_noon:
        out[leave.first] -= 1
    if leave.until_noon:
        out[leave.last] -= 1
    return out
