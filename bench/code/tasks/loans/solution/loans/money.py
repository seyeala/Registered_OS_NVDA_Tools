"""Interest and regular payments."""

YEAR = 12 * 10_000  # a rate of 1 for a month is one part in this many


def interest(balance, rate):
    """The interest for one month."""
    return (2 * balance * rate + YEAR) // (2 * YEAR)


def payments_needed(balance, rate, payment, most):
    """The number of regular payments that bring the balance to 0; None if more than most."""
    number = 0
    while balance > 0:
        if number == most:
            return None
        balance += interest(balance, rate)
        balance -= min(payment, balance)
        number += 1
    return number


def regular_payment(balance, rate, left):
    """The smallest payment that brings the balance to 0 in the payments left."""
    low, high = 1, balance + interest(balance, rate)
    while low < high:
        middle = (low + high) // 2
        if payments_needed(balance, rate, middle, left) is None:
            low = middle + 1
        else:
            high = middle
    return low
