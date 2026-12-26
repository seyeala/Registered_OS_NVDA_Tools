"""Loans and their plans."""

from dataclasses import dataclass


class LoanError(Exception):
    """A loan that makes no sense."""


@dataclass(frozen=True)
class Extra:
    month: int
    amount: int
    lower: bool = False


class Loan:
    def __init__(self, amount, rate, months, extras=(), pauses=(), rates=()):
        self.amount = amount
        self.rate = rate
        self.months = months
        self.extras = list(extras)
        self.pauses = list(pauses)
        self.rates = list(rates)
        if amount < 1 or months < 1 or rate < 0:
            raise LoanError("amount and months must be at least 1, the rate at least 0")
        if any(extra.month < 1 or extra.amount < 1 for extra in self.extras):
            raise LoanError("month and amount of an extra payment must be at least 1")
        if any(month < 1 for month in self.pauses):
            raise LoanError("a paused month must be at least 1")
        if any(month < 1 or new < 0 for month, new in self.rates):
            raise LoanError("a new rate needs a month of at least 1 and a rate of at least 0")


@dataclass(frozen=True)
class Row:
    month: int
    interest: int
    payment: int
    extra: int
    balance: int


@dataclass(frozen=True)
class Plan:
    rows: tuple

    @property
    def total_interest(self):
        return sum(row.interest for row in self.rows)

    @property
    def total_paid(self):
        return sum(row.payment + row.extra for row in self.rows)
