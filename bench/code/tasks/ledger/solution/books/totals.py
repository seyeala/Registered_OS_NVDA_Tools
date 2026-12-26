"""Balances, kept so that reports need not add up all entries every time."""


class Totals:
    def __init__(self):
        self._entries = []
        self._kept = {}

    def add(self, entry):
        self._entries.append(entry)
        names = {name for name, _ in entry.lines}
        for name, day in list(self._kept):
            if name in names and day >= entry.day:
                del self._kept[name, day]

    def until(self, name, day):
        """The sum of an account's amounts up to the end of a day."""
        if (name, day) not in self._kept:
            self._kept[name, day] = sum(
                amount
                for entry in self._entries
                if entry.day <= day
                for account, amount in entry.lines
                if account == name
            )
        return self._kept[name, day]
