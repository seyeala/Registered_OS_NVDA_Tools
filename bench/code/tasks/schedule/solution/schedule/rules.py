"""From a rule to its dates."""

from datetime import timedelta

from .months import add_months, on_day

DAY = timedelta(days=1)


def _daily(rule):
    date = rule.start
    while True:
        yield date
        date += rule.every * DAY


def _weekly(rule):
    weekdays = rule.weekdays or (rule.start.weekday(),)
    week = rule.start - rule.start.weekday() * DAY
    while True:
        for offset in range(7):
            date = week + offset * DAY
            if date.weekday() in weekdays and date >= rule.start:
                yield date
        week += 7 * rule.every * DAY


def _monthly(rule):
    day = rule.day or rule.start.day
    month = rule.start.replace(day=1)
    while True:
        date = on_day(month.year, month.month, day)
        if date >= rule.start:
            yield date
        month = add_months(month, rule.every)


KINDS = {"daily": _daily, "weekly": _weekly, "monthly": _monthly}


def dates(rule):
    """All dates of a rule, in order; there may be no end to them."""
    for number, date in enumerate(KINDS[rule.kind](rule)):
        if rule.count is not None and number >= rule.count:
            return
        if rule.until is not None and date > rule.until:
            return
        yield date


def dates_to(rule, last):
    """The dates of a rule up to and including one."""
    for date in dates(rule):
        if date > last:
            return
        yield date


def has_date(rule, date):
    return any(found == date for found in dates_to(rule, date))
