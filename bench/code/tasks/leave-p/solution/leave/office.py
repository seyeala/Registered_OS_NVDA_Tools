"""The office: grants leave and knows what is left."""

from datetime import date

from .days import costs, days
from .earning import earned, month_end
from .model import Leave, LeaveError


class Office:
    def __init__(self, people, holidays, carry=10):
        self._people = {person.name: person for person in people}
        self._holidays = holidays
        self._carry = carry
        self._leave = {}
        self._last_id = 0

    def book(self, name, first, last, from_noon=False, until_noon=False):
        person = self._person(name)
        if last < first:
            raise LeaveError("it ends before it begins")
        if not (person.employed(first) and person.employed(last)):
            raise LeaveError(f"{name} is not employed then")
        leave = Leave(self._last_id + 1, name, first, last, from_noon, until_noon)
        cost = sum(costs(person, self._holidays, leave).values())
        if cost < 1:
            raise LeaveError("it costs nothing")
        begin, end = leave.halves()
        for other in self.leave(name):
            other_begin, other_end = other.halves()
            if begin < other_end and other_begin < end:
                raise LeaveError(f"{name} has leave then")
        self._leave[leave.id] = leave
        # Only leave makes a balance fall below zero, so the days of leave are enough.
        for other in self.leave(name):
            for day in days(max(first, other.first), other.last):
                if self.balance(name, day) < 0:
                    del self._leave[leave.id]
                    raise LeaveError(f"{name} has too little left")
        self._last_id = leave.id
        return leave

    def cancel(self, leave_id):
        if self._leave.pop(leave_id, None) is None:
            raise LeaveError(f"no leave {leave_id}")

    def leave(self, name):
        """The person's leave, by its beginning."""
        self._person(name)
        mine = [leave for leave in self._leave.values() if leave.person == name]
        return sorted(mine, key=Leave.halves)

    def balance(self, name, day):
        person = self._person(name)
        if day < person.first:
            return 0
        carried = self._carried_into(person, day.year)
        if day > date(day.year, 3, 31):
            carried = min(carried, self._taken(person, day.year, date(day.year, 3, 31)))
        return carried + earned(person, day.year, day) - self._taken(person, day.year, day)

    def statement(self, name, year):
        person = self._person(name)
        if year < person.first.year:
            raise LeaveError(f"{name} was not employed in {year}")
        carried = self._carried_into(person, year)
        out = []
        had_earned = had_taken = 0
        for month in range(1, 13):
            end = month_end(year, month)
            now_earned, now_taken = earned(person, year, end), self._taken(person, year, end)
            lapsed = max(0, carried - had_taken) if month == 4 else 0
            out.append((
                month, now_earned - had_earned, now_taken - had_taken, lapsed,
                self.balance(name, end),
            ))
            had_earned, had_taken = now_earned, now_taken
        return out

    def _person(self, name):
        if name not in self._people:
            raise LeaveError(f"no person {name!r}")
        return self._people[name]

    def _carried_into(self, person, year):
        """What the person took along from the year before."""
        if year <= person.first.year:
            return 0
        return min(self.balance(person.name, date(year - 1, 12, 31)), self._carry)

    def _taken(self, person, year, day):
        """What leave from the beginning of the year to the end of the day cost."""
        return sum(
            cost
            for leave in self.leave(person.name)
            for at, cost in costs(person, self._holidays, leave).items()
            if date(year, 1, 1) <= at <= day
        )
