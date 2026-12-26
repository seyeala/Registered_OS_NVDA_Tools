"""The office: who holds and who has which seats."""

from dataclasses import replace

from .model import Hold, Order, TicketError
from .prices import total
from .refunds import refund, value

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
            if (hold.show, hold.category) == (show, category) and now < hold.expires
        )
        sold = sum(
            order.count - order.returned
            for order in self._orders.values()
            if (order.show, order.category) == (show, category)
        )
        return found.seats[category] - held - sold

    def hold(self, show, category, count, now, customer=None):
        found = self._show(show)
        self._open(found, now)
        if count < 1:
            raise TicketError("no seats")
        if count > self.available(show, category, now):
            raise TicketError("not so many seats are free")
        if found.limit is not None:
            if customer is None:
                raise TicketError("this show is only sold to customers with a name")
            if self._has(show, customer, now) + count > found.limit:
                raise TicketError(f"{customer} may have {found.limit} seats")
        price = total(found, category, count, now)
        hold = Hold(
            self._next_id(), show, category, count, now + HOLD_MINUTES, price, customer
        )
        self._holds[hold.id] = hold
        return hold

    def release(self, hold_id, now):
        self._hold(hold_id, now)
        del self._holds[hold_id]

    def buy(self, hold_id, now):
        hold = self._hold(hold_id, now)
        self._open(self._show(hold.show), now)
        order = Order(
            self._next_id(), hold.show, hold.category, hold.count, hold.price,
            customer=hold.customer,
        )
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

    def exchange(self, order_id, hold_id, now):
        order = self.order(order_id)
        self._open(self._show(order.show), now)
        left = order.count - order.returned
        if left < 1:
            raise TicketError("the order has no tickets left")
        if self._hold(hold_id, now).customer != order.customer:
            raise TicketError("the hold is of another customer")
        new = self.buy(hold_id, now)
        self._orders[order_id] = replace(order, returned=order.count)
        return new, max(0, new.total - value(order, left))

    def _has(self, show, customer, now):
        """How many seats of the show the customer holds or has bought."""
        held = sum(
            hold.count
            for hold in self._holds.values()
            if (hold.show, hold.customer) == (show, customer) and now < hold.expires
        )
        return held + sum(
            order.count - order.returned
            for order in self._orders.values()
            if (order.show, order.customer) == (show, customer)
        )

    def _show(self, name):
        if name not in self._shows:
            raise TicketError(f"no show {name!r}")
        return self._shows[name]

    def _hold(self, hold_id, now):
        hold = self._holds.get(hold_id)
        if hold is None or now >= hold.expires:
            raise TicketError(f"no hold {hold_id}")
        return hold

    def _open(self, show, now):
        if now >= show.starts:
            raise TicketError(f"{show.name} has started")

    def _next_id(self):
        self._last_id += 1
        return self._last_id
