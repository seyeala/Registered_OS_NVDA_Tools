"""From a loan to its plan."""

from .model import Plan, Row
from .money import interest, regular_payment


def make_plan(loan):
    waiting = loan.extras
    regular = regular_payment(loan.amount, loan.rate, loan.months)
    balance, month, rows = loan.amount, 0, []
    while balance > 0:
        month += 1
        added = interest(balance, loan.rate)
        balance += added
        paid = 0 if month in loan.pauses else min(regular, balance)
        balance -= paid
        extra = 0
        while waiting and waiting[0].month == month:
            taken = min(waiting.pop(0).amount, balance)
            extra += taken
            balance -= taken
        rows.append(Row(month, added, paid, extra, balance))
    return Plan(tuple(rows))
