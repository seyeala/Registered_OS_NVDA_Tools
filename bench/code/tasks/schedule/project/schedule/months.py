"""Arithmetic with months."""

from calendar import monthrange
from datetime import date


def on_day(year, month, day):
    """A day of a month, or its last one if the month is too short."""
    return date(year, month, min(day, monthrange(year, month)[1]))


def add_months(when, number):
    """The same day some months later."""
    months = when.year * 12 + when.month - 1 + number
    return on_day(months // 12, months % 12 + 1, when.day)
