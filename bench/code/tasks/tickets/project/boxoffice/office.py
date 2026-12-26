"""The office: who holds and who has which seats."""

from dataclasses import replace

from .model import Hold, Order, TicketError
from .prices import total
from .refunds import refund

HOLD_MINUTES = 15


class Office:
    def __init__(self, shows):
        self._shows = {show.name: show for show in shows}
        self._holds = {}
        self._orders = {}
        self._last_id = 0

    def available(self, show, category, now):
        found = self._show(show)
        if category not in found.seats:
            raise TicketError(f"no category {category!r}")
        held = sum(
            hold.count
            for hold in self._holds.values()
            if (hold.show, hold.category) == (show, category) and now <= hold.expires
        )
        sold = sum(
            order.count - order.returned
            for order in self._orders.values()
            if (order.show, order.category) == (show, category)
        )
        return found.seats[category] - held - sold

    def hold(self, show, category, count, now):
        self._open(self._show(show), now)
        if count < 1:
            raise TicketError("no seats")
        if count > self.available(show, category, now):
            raise TicketError("not so many seats are free")
        hold = Hold(self._next_id(), show, category, count, now + HOLD_MINUTES)
        self._holds[hold.id] = hold
        return hold

    def release(self, hold_id, now):
        self._hold(hold_id, now)
        del self._holds[hold_id]

    def buy(self, hold_id, now):
        hold = self._hold(hold_id, now)
        show = self._show(hold.show)
        self._open(show, now)
        paid = total(show, hold.category, hold.count, now)
        order = Order(self._next_id(), hold.show, hold.category, hold.count, paid)
        self._orders[order.id] = order
        del self._holds[hold_id]
        return order

    def order(self, order_id):
        if order_id not in self._orders:
            raise TicketError(f"no order {order_id}")
        return self._orders[order_id]

    def give_back(self, order_id, count, now):
        order = self.order(order_id)
        show = self._show(order.show)
        self._open(show, now)
        if not 1 <= count <= order.count - order.returned:
            raise TicketError("the order does not have so many tickets")
        money = refund(show, order, count, now)
        self._orders[order_id] = replace(order, returned=order.returned + count)
        return money

    def _show(self, name):
        if name not in self._shows:
            raise TicketError(f"no show {name!r}")
        return self._shows[name]

    def _hold(self, hold_id, now):
        hold = self._holds.get(hold_id)
        if hold is None or now > hold.expires:
            raise TicketError(f"no hold {hold_id}")
        return hold

    def _open(self, show, now):
        if now > show.starts:
            raise TicketError(f"{show.name} has started")

    def _next_id(self):
        self._last_id += 1
        return self._last_id
