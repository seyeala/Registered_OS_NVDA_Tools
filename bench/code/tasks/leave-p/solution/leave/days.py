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
    """Whether the person works in the morning and in the afternoon."""
    if day.weekday() not in person.weekdays or day in holidays.whole:
        return False, False
    return True, day not in holidays.afternoons


def costs(person, holidays, leave):
    """What each day of the leave costs."""
    out = {}
    for day in days(leave.first, leave.last):
        morning, afternoon = worked(person, holidays, day)
        if leave.from_noon and day == leave.first:
            morning = False
        if leave.until_noon and day == leave.last:
            afternoon = False
        out[day] = morning + afternoon
    return out
