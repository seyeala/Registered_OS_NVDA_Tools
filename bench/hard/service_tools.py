"""Read-only tools over a made-up equipment service company, for the hard benchmark
(bench/README.md). The data is random but fixed by ``$BENCH_HARD_SEED`` (default: the final set).

What makes it hard is ordinary: ids come from earlier results, three lists are paged in three
different ways, replaced work orders must not be counted, and credits sit in a list of their own.
Every rule a task needs is in the task or in a tool's description.
"""

from __future__ import annotations

import ast
import operator
import os
import random
from decimal import Decimal
from typing import Any

FINAL_SEED = 41207
SEED = int(os.environ.get("BENCH_HARD_SEED") or FINAL_SEED)
ASSETS_PER_PAGE = 3
ORDERS_PER_PAGE = 2
CREDITS_PER_CALL = 3

KINDS = ("pump", "chiller", "lift")
MONTHS = ("2026-06", "2026-07", "2026-08")
LABOUR = {"junior": "42.00", "senior": "66.00", "lead": "88.00"}
RATES = {
    ("EUR", "2026-06"): "1.09",
    ("EUR", "2026-07"): "1.14",
    ("EUR", "2026-08"): "1.11",
    ("GBP", "2026-06"): "1.27",
    ("GBP", "2026-07"): "1.31",
    ("GBP", "2026-08"): "1.24",
}
PARTS = {
    "P-10": {"name": "Seal kit", "price": "18.00", "currency": "EUR", "weight_kg": "0.35"},
    "P-11": {"name": "Bearing", "price": "46.00", "currency": "USD", "weight_kg": "1.20"},
    "P-12": {"name": "Impeller", "price": "130.00", "currency": "GBP", "weight_kg": "3.75"},
    "P-13": {"name": "Relay", "price": "27.00", "currency": "EUR", "weight_kg": "0.15"},
    "P-14": {"name": "Drive belt", "price": "33.00", "currency": "GBP", "weight_kg": "0.90"},
    "P-15": {"name": "Compressor oil", "price": "21.00", "currency": "USD", "weight_kg": "4.10"},
}
# Two sites share a name; the region tells them apart.
SITE_NAMES = (
    ("Harbour House", "North"),
    ("Harbour House", "South"),
    ("Mill Lane", "North"),
    ("Mill Lane", "West"),
    ("Orchard Court", "South"),
    ("Quarry Park", "West"),
)


def _data() -> tuple[dict, dict, dict, list]:
    rng = random.Random(SEED)
    sites = {
        f"S-{31 + 7 * n}": {"name": name, "region": region}
        for n, (name, region) in enumerate(SITE_NAMES)
    }
    asset_ids = rng.sample(range(200, 999), 60)
    order_ids = rng.sample(range(2000, 9999), 400)
    assets: dict[str, dict[str, Any]] = {}
    orders: dict[str, dict[str, Any]] = {}
    credits: list[dict[str, str]] = []
    for site in sites:
        for _ in range(rng.randint(4, 5)):
            asset = f"A-{asset_ids.pop()}"
            assets[asset] = {"site_id": site, "kind": rng.choice(KINDS)}
            previous: list[str] = []
            for day in sorted(rng.sample(range(1, 85), rng.randint(1, 4))):
                order = f"W-{order_ids.pop()}"
                month, date = divmod(day - 1, 28)
                orders[order] = {
                    "asset_id": asset,
                    "opened": f"{MONTHS[month]}-{date + 1:02}",
                    "status": rng.choice(["closed"] * 4 + ["open", "cancelled"]),
                    "superseded_by": None,
                    "labour": {
                        "grade": rng.choice(sorted(LABOUR)),
                        "hours": f"{rng.randint(2, 18) / 2:.1f}",
                    },
                    "parts": [
                        {"part_no": part, "quantity": rng.randint(1, 4)}
                        for part in rng.sample(sorted(PARTS), rng.randint(1, 2))
                    ],
                }
                if previous and rng.random() < 0.25:
                    orders[previous[-1]]["superseded_by"] = order
                previous.append(order)
        mine = [o for o, v in orders.items() if assets[v["asset_id"]]["site_id"] == site]
        for order in rng.sample(mine, min(len(mine), rng.randint(4, 6))):
            credits.append(
                {"site_id": site, "work_order_id": order, "usd": f"{rng.randint(2, 30) * 5}.00"}
            )
    return sites, assets, orders, credits


SITES, ASSETS, ORDERS, CREDITS = _data()


def find_sites(name: str) -> list[dict[str, str]]:
    """Find sites whose name contains the text. Names are not unique; the region differs."""
    wanted = name.strip().lower()
    return [{"site_id": s, **v} for s, v in SITES.items() if wanted in v["name"].lower()]


def list_assets(site_id: str, page: int = 1) -> dict[str, Any]:
    """List the assets (machines) of a site with their kind, a few per page."""
    rows = [
        {"asset_id": a, "kind": v["kind"]} for a, v in ASSETS.items() if v["site_id"] == site_id
    ]
    start = (max(page, 1) - 1) * ASSETS_PER_PAGE
    more = start + ASSETS_PER_PAGE < len(rows)
    return {
        "assets": rows[start : start + ASSETS_PER_PAGE],
        "next_page": max(page, 1) + 1 if more else None,
    }


def list_work_orders(asset_id: str, cursor: str | None = None) -> dict[str, Any]:
    """List the ids of an asset's work orders, oldest first, a few at a time. Pass the returned
    cursor to get the following ones."""
    ids = [o for o, v in ORDERS.items() if v["asset_id"] == asset_id]
    start = 0
    if cursor:
        if cursor.removeprefix("after:") not in ids:
            return {"error": f"unknown cursor {cursor}"}
        start = ids.index(cursor.removeprefix("after:")) + 1
    rows = ids[start : start + ORDERS_PER_PAGE]
    more = start + ORDERS_PER_PAGE < len(ids)
    return {"work_order_ids": rows, "cursor": f"after:{rows[-1]}" if more else None}


def get_work_order(work_order_id: str) -> dict[str, Any]:
    """Get a work order: opening date, status, labour (grade, hours) and parts used. If
    superseded_by is set, that later work order replaced this one, which then must not be
    counted, whatever its status."""
    order = ORDERS.get(work_order_id)
    if order is None:
        return {"error": f"no work order {work_order_id}"}
    return {"work_order_id": work_order_id, **order}


def list_credits(site_id: str, offset: int = 0) -> dict[str, Any]:
    """List the credits (money given back, in US dollars) for a site's work orders, 3 per call
    from the offset on. total is how many the site has."""
    rows = [
        {"work_order_id": c["work_order_id"], "usd": c["usd"]}
        for c in CREDITS
        if c["site_id"] == site_id
    ]
    start = max(offset, 0)
    return {"credits": rows[start : start + CREDITS_PER_CALL], "total": len(rows)}


def get_part(part_no: str) -> dict[str, Any]:
    """Get a part: name, unit price with its currency, and weight_kg."""
    part = PARTS.get(part_no)
    return {"part_no": part_no, **part} if part else {"error": f"no part {part_no}"}


def labour_rate(grade: str) -> dict[str, str]:
    """US dollars per hour for a labour grade."""
    rate = LABOUR.get(grade.strip().lower())
    return {"usd_per_hour": rate} if rate else {"error": f"no grade {grade}"}


def usd_rate(currency: str, month: str) -> dict[str, str]:
    """US dollars for one unit of a currency in a month (YYYY-MM)."""
    rate = "1" if currency.upper() == "USD" else RATES.get((currency.upper(), month))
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
