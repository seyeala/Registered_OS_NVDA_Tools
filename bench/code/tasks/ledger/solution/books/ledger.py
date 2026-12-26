"""The ledger: entries, reversals and closed periods."""

from math import inf

from .model import YEARLY, Entry, LedgerError
from .totals import Totals


class Ledger:
    def __init__(self, accounts, retained):
        self.accounts = {account.name: account for account in accounts}
        if retained not in self.accounts or self.accounts[retained].kind != "equity":
            raise LedgerError("retained profits need an equity account")
        self._retained = retained
        self._entries = {}
        self._totals = Totals()
        self._last = 0
        self._closed = -inf
        self._closings = []

    def post(self, day, text, lines):
        return self._add(day, text, lines, "normal")

    def reverse(self, number, day=None):
        entry = self._entries.get(number)
        if entry is None:
            raise LedgerError(f"no entry {number}")
        if entry.kind in ("closing", "reopening"):
            raise LedgerError(f"a {entry.kind} entry cannot be reversed")
        if not self._stands(number):
            raise LedgerError(f"entry {number} is reversed already")
        if day is None:
            day = max(entry.day, self._closed + 1)
        if day < entry.day:
            raise LedgerError("a reversal cannot come before its entry")
        lines = [(name, -amount) for name, amount in entry.lines]
        return self._add(day, f"Reversal of {number}", lines, "reversal", number)

    def close(self, day):
        if day <= self._closed:
            raise LedgerError(f"day {day} is closed already")
        lines = []
        for account in self.accounts.values():
            balance = self.balance(account.name, day)
            if account.kind in YEARLY and balance:
                lines.append((account.name, -balance))
        rest = -sum(amount for _, amount in lines)
        if rest:
            lines.append((self._retained, rest))
        entry = self._add(day, f"Closing of day {day}", lines, "closing") if lines else None
        self._closings.append((self._closed, entry))
        self._closed = day
        return entry

    def reopen(self):
        """Takes back the last closing."""
        if not self._closings:
            raise LedgerError("nothing is closed")
        self._closed, entry = self._closings.pop()
        if entry is None:
            return None
        lines = [(name, -amount) for name, amount in entry.lines]
        return self._add(entry.day, f"Reopening of day {entry.day}", lines, "reopening", entry.number)

    def entries(self):
        return sorted(self._entries.values(), key=lambda entry: entry.day)

    def balance(self, name, day=None):
        if name not in self.accounts:
            raise LedgerError(f"no account {name!r}")
        return self._totals.until(name, inf if day is None else day)

    def _stands(self, number):
        # The last reversal decides: an earlier one was itself reversed before it could be made.
        found = [e.number for e in self._entries.values() if e.undoes == number]
        return not found or not self._stands(found[-1])

    def _add(self, day, text, lines, kind, undoes=None):
        lines = tuple((name, amount) for name, amount in lines)
        if day <= self._closed:
            raise LedgerError(f"day {day} is closed")
        if len(lines) < 2:
            raise LedgerError("an entry needs two lines")
        for name, amount in lines:
            if name not in self.accounts:
                raise LedgerError(f"no account {name!r}")
            if amount == 0:
                raise LedgerError("a line needs an amount")
        if sum(amount for _, amount in lines) != 0:
            raise LedgerError("the amounts do not add up to 0")
        self._last += 1
        entry = Entry(self._last, day, text, lines, kind, undoes)
        self._entries[entry.number] = entry
        self._totals.add(entry)
        return entry
