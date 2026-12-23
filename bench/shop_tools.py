"""Read-only tools over a small fixed shop, for the multi-step benchmark (bench/README.md).

Each answer needs several dependent calls: ids come from earlier results, order lists are
paged, and list rows leave out the status and currency that the tasks depend on.
"""

from __future__ import annotations

import ast
import operator
import random
from decimal import Decimal
from typing import Any

PAGE_SIZE = 3
CUSTOMERS = {
    "C-104": {"name": "Dana Reyes", "country": "DE"},
    "C-117": {"name": "Dana Reyes", "country": "US"},
    "C-131": {"name": "Omar Haddad", "country": "GB"},
    "C-145": {"name": "Mei Tanaka", "country": "JP"},
}
PRODUCTS = {
    "SKU-1": {"name": "Load cell", "weight_kg": "0.45", "supplier": "Norvik", "stock": 12},
    "SKU-2": {"name": "Pressure sensor", "weight_kg": "0.30", "supplier": "Halden", "stock": 3},
    "SKU-3": {"name": "Servo drive", "weight_kg": "2.10", "supplier": "Norvik", "stock": 0},
    "SKU-4": {"name": "Cable set", "weight_kg": "0.80", "supplier": "Halden", "stock": 40},
}
RATES = {  # USD for one unit, by month
    ("EUR", "2026-03"): "1.10",
    ("EUR", "2026-04"): "1.12",
    ("EUR", "2026-05"): "1.08",
    ("GBP", "2026-03"): "1.30",
    ("GBP", "2026-04"): "1.25",
    ("GBP", "2026-05"): "1.28",
    ("USD", "2026-03"): "1",
    ("USD", "2026-04"): "1",
    ("USD", "2026-05"): "1",
}


def _order(customer: str, date: str, status: str, currency: str, *lines: tuple[str, int, str]):
    return {
        "customer_id": customer,
        "date": date,
        "status": status,
        "currency": currency,
        "lines": [{"sku": s, "quantity": q, "unit_price": p} for s, q, p in lines],
    }


ORDERS = {
    "O-501": _order("C-104", "2026-03-04", "shipped", "EUR", ("SKU-1", 2, "80.00")),
    "O-502": _order("C-104", "2026-03-19", "cancelled", "EUR", ("SKU-3", 1, "410.00")),
    "O-503": _order(
        "C-104", "2026-04-02", "shipped", "EUR", ("SKU-2", 3, "55.00"), ("SKU-4", 1, "20.00")
    ),
    "O-504": _order("C-104", "2026-04-21", "returned", "EUR", ("SKU-1", 1, "80.00")),
    "O-505": _order("C-104", "2026-05-06", "shipped", "EUR", ("SKU-3", 1, "400.00")),
    "O-506": _order("C-117", "2026-03-11", "shipped", "USD", ("SKU-4", 5, "22.00")),
    "O-507": _order("C-117", "2026-05-15", "shipped", "USD", ("SKU-2", 2, "60.00")),
    "O-508": _order("C-131", "2026-03-08", "shipped", "GBP", ("SKU-3", 1, "350.00")),
    "O-509": _order("C-131", "2026-04-10", "shipped", "USD", ("SKU-1", 4, "90.00")),
    "O-510": _order("C-131", "2026-04-28", "cancelled", "GBP", ("SKU-2", 6, "48.00")),
    "O-511": _order("C-131", "2026-05-20", "shipped", "GBP", ("SKU-4", 10, "16.00")),
    "O-512": _order(
        "C-145",
        "2026-04-15",
        "shipped",
        "USD",
        ("SKU-1", 1, "90.00"),
        ("SKU-2", 1, "60.00"),
        ("SKU-3", 2, "440.00"),
    ),
    "O-513": _order("C-145", "2026-05-02", "returned", "USD", ("SKU-4", 3, "22.00")),
}

# The long task set (tasks_long.yaml): other customers, with 7 to 11 orders each.
CUSTOMERS |= {
    "C-204": {"name": "Ingrid Solberg", "country": "DE"},
    "C-217": {"name": "Ingrid Solberg", "country": "GB"},
    "C-231": {"name": "Tomas Varga", "country": "DE"},
    "C-245": {"name": "Priya Nair", "country": "US"},
    "C-252": {"name": "Priya Nair", "country": "GB"},
}


def _long_orders() -> dict[str, dict[str, Any]]:
    rng = random.Random(20261222)
    counts = {"C-204": 10, "C-217": 8, "C-231": 11, "C-245": 7, "C-252": 9}
    rows = []
    for customer, count in counts.items():
        for _ in range(count):
            date = f"2026-{rng.randint(3, 5):02}-{rng.randint(1, 28):02}"
            status = rng.choice(["shipped"] * 5 + ["cancelled", "returned"])
            home = {"DE": "EUR", "GB": "GBP", "US": "USD"}[CUSTOMERS[customer]["country"]]
            currency = rng.choice([home, home, "USD"])
            skus = rng.sample(sorted(PRODUCTS), rng.randint(1, 2))
            lines = [(sku, rng.randint(1, 5), f"{rng.randint(2, 45) * 10}.00") for sku in skus]
            rows.append(_order(customer, date, status, currency, *lines))
    rows.sort(key=lambda o: (o["date"], o["customer_id"]))
    return {f"O-{601 + n}": row for n, row in enumerate(rows)}


ORDERS |= _long_orders()


def find_customers(name: str) -> list[dict[str, str]]:
    """Find customers whose name contains the text. Names are not unique."""
    return [
        {"customer_id": cid, **c}
        for cid, c in CUSTOMERS.items()
        if name.strip().lower() in c["name"].lower()
    ]


def list_orders(customer_id: str, page: int = 1) -> dict[str, Any]:
    """List a customer's orders, oldest first, a few per page. Rows hold the id and date only."""
    rows = [
        {"order_id": oid, "date": o["date"]}
        for oid, o in ORDERS.items()
        if o["customer_id"] == customer_id
    ]
    page = max(page, 1)
    start = (page - 1) * PAGE_SIZE
    more = start + PAGE_SIZE < len(rows)
    return {"orders": rows[start : start + PAGE_SIZE], "next_page": page + 1 if more else None}


def get_order(order_id: str) -> dict[str, Any]:
    """Get one order: status, currency and lines (sku, quantity, unit_price)."""
    order = ORDERS.get(order_id)
    return {"order_id": order_id, **order} if order else {"error": f"no order {order_id}"}


def get_product(sku: str) -> dict[str, Any]:
    """Get one product: name, weight_kg, supplier and stock."""
    product = PRODUCTS.get(sku)
    return {"sku": sku, **product} if product else {"error": f"no product {sku}"}


def usd_rate(currency: str, month: str) -> dict[str, str]:
    """US dollars for one unit of a currency in a month (YYYY-MM)."""
    rate = RATES.get((currency.upper(), month))
    return {"usd_per_unit": rate} if rate else {"error": f"no rate for {currency} {month}"}


_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}


def calculate(expression: str) -> str:
    """Evaluate + - * / and parentheses exactly, e.g. "(2 * 80.00) * 1.10"."""

    def value(node: ast.AST) -> Decimal:
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return Decimal(ast.get_source_segment(source, node) or "0")
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](value(node.left), value(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -value(node.operand)
        raise ValueError("unsupported")

    source = expression.strip()
    try:
        return str(value(ast.parse(source, mode="eval").body))
    except (ValueError, SyntaxError, ArithmeticError):
        return "error: use only numbers, + - * / and parentheses"
