"""From a loan to its plan."""

from .model import Plan, Row
from .money import interest, payments_needed, regular_payment


def make_plan(loan):
    rates, rate = dict(loan.rates), loan.rate
    left, regular = loan.months, regular_payment(loan.amount, rate, loan.months)
    stale = False  # whether the regular payment is to be worked out before the next one
    balance, month, rows = loan.amount, 0, []
    while balance > 0:
        month += 1
        if month in rates:
            rate, stale = rates[month], True
        paused = month in loan.pauses
        if stale and not paused:
            regular, stale = regular_payment(balance, rate, left), False
        added = interest(balance, rate)
        balance += added
        paid = 0
        if paused:
            stale = True
        else:
            paid = min(regular, balance)
            balance -= paid
            left -= 1
        sooner = _sum(loan, month, lower=False, most=balance)
        balance -= sooner
        if sooner:
            left = payments_needed(balance, rate, regular, left) or left
        lower = _sum(loan, month, lower=True, most=balance)
        balance -= lower
        if lower:
            stale = True
        rows.append(Row(month, added, paid, sooner + lower, balance))
    return Plan(tuple(rows))


def _sum(loan, month, lower, most):
    amounts = [e.amount for e in loan.extras if e.month == month and e.lower == lower]
    return min(sum(amounts), most)
