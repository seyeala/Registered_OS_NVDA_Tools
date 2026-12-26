"""What a person has earned."""

from calendar import monthrange
from datetime import date


def month_end(year, month):
    return date(year, month, monthrange(year, month)[1])


def earned(person, year, day):
    """What the person has earned in the year at the end of the day."""
    months = 0
    for month in range(1, 13):
        end = month_end(year, month)
        if end <= day and person.employed(date(year, month, 1)) and person.employed(end):
            months += 1
    return person.yearly * months // 12
