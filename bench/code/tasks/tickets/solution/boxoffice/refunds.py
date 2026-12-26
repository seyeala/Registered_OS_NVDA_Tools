"""What is paid back."""

DAY = 24 * 60


def value(order, count):
    """What the next so many tickets of the order are worth."""
    before = order.total * order.returned // order.count
    return order.total * (order.returned + count) // order.count - before


def refund(show, order, count, now):
    """What the customer gets for them."""
    left = show.starts - now
    if left >= 7 * DAY:
        return value(order, count)
    if left >= DAY:
        return value(order, count) // 2
    return 0
