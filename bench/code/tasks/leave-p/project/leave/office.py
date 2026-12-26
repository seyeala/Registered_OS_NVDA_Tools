"""The office: grants leave and knows what is left."""

from datetime import date

from .days import costs
from .earning import earned
from .model import Leave, LeaveError


class Office:
    def __init__(self, people, holidays, carry=10):
        self._people = {person.name: person for person in people}
        self._holidays = holidays
        self._carry = carry
        self._leave = {}
        self._last_id = 0
        self._carried = {}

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
        if self.balance(name, last) < cost:
            raise LeaveError(f"{name} has too little left")
        self._last_id = leave.id
        self._leave[leave.id] = leave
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
        if day >= date(day.year, 3, 31):
            carried = min(carried, self._taken(person, day.year, date(day.year, 3, 31)))
        return carried + earned(person, day.year, day) - self._taken(person, day.year, day)

    def _person(self, name):
        if name not in self._people:
            raise LeaveError(f"no person {name!r}")
        return self._people[name]

    def _carried_into(self, person, year):
        """What the person took along from the year before."""
        if year <= person.first.year:
            return 0
        key = (person.name, year)
        if key not in self._carried:
            left = self.balance(person.name, date(year - 1, 12, 31))
            self._carried[key] = min(left, self._carry)
        return self._carried[key]

    def _taken(self, person, year, day):
        """What leave from the beginning of the year to the end of the day cost."""
        return sum(
            cost
            for leave in self.leave(person.name)
            for at, cost in costs(person, self._holidays, leave).items()
            if date(year, 1, 1) <= at <= day
        )
