"""Write bench/tasks.yaml and bench/tasks_long.yaml, with answers from the shop's data."""

from __future__ import annotations

import re
from collections.abc import Callable
from decimal import Decimal as D
from pathlib import Path

import yaml
from shop_tools import ORDERS, PRODUCTS, RATES

RULES = " Use the tools for every fact; do not guess. End with one line: ANSWER: <value>"
SPEND = "Convert each order at the rate of the month it was placed. Give US dollars, 2 decimals."


def orders(cid: str, *statuses: str):
    wanted = statuses or ("shipped",)
    return [
        (oid, o) for oid, o in ORDERS.items() if o["customer_id"] == cid and o["status"] in wanted
    ]


def value(o, supplier: str | None = None) -> D:
    return sum(
        (
            D(x["unit_price"]) * x["quantity"]
            for x in o["lines"]
            if supplier in (None, PRODUCTS[x["sku"]]["supplier"])
        ),
        D(0),
    )


def usd(o) -> D:
    return value(o) * D(RATES[o["currency"], o["date"][:7]])


def spend(cid: str, *statuses: str) -> D:
    return sum((usd(o) for _, o in orders(cid, *statuses)), D(0))


def weight(cid: str) -> D:
    return sum(
        (
            D(PRODUCTS[x["sku"]]["weight_kg"]) * x["quantity"]
            for _, o in orders(cid)
            for x in o["lines"]
        ),
        D(0),
    )


def short_skus(cid: str) -> str:
    need: dict[str, int] = {}
    for _, o in orders(cid):
        for x in o["lines"]:
            need[x["sku"]] = need.get(x["sku"], 0) + x["quantity"]
    return ",".join(sorted(s for s, q in need.items() if q > PRODUCTS[s]["stock"]))


def money(x: D) -> str:
    return f"{x:.2f}"


TASKS: dict[str, tuple[str, Callable[[], str]]] = {
    "spend-de": (
        "What is the total value of the shipped orders of Dana Reyes in Germany (DE)? " + SPEND,
        lambda: money(spend("C-104")),
    ),
    "spend-gb": (
        "What is the total value of the shipped orders of Omar Haddad? " + SPEND,
        lambda: money(spend("C-131")),
    ),
    "lost-de": (
        "What is the total value of the cancelled and returned orders of Dana Reyes in Germany "
        "(DE)? " + SPEND,
        lambda: money(spend("C-104", "cancelled", "returned")),
    ),
    "largest-order": (
        "Which shipped order of Omar Haddad has the highest value in US dollars, at the rate of "
        "the month it was placed? Give the order id.",
        lambda: max(orders("C-131"), key=lambda p: usd(p[1]))[0],
    ),
    "weight-jp": (
        "What is the total shipping weight in kg of the shipped orders of Mei Tanaka? "
        "Give 2 decimals.",
        lambda: money(weight("C-145")),
    ),
    "supplier-share": (
        "In the shipped orders of Mei Tanaka, what is the value in US dollars of the lines whose "
        "product comes from supplier Norvik? Give 2 decimals.",
        lambda: money(sum((value(o, "Norvik") for _, o in orders("C-145")), D(0))),
    ),
    "stock-short": (
        "Suppose every shipped order of Omar Haddad is repeated once. Add up the quantity needed "
        "per SKU over all of them. Which SKUs need more than the current stock? Give the SKUs in "
        "ascending order, separated by commas without spaces.",
        lambda: short_skus("C-131"),
    ),
    "compare-danas": (
        "Two customers are named Dana Reyes. By how many US dollars does the total value of "
        "shipped orders of the one in Germany exceed that of the one in the US? " + SPEND,
        lambda: money(spend("C-104") - spend("C-117")),
    ),
}


LONG_TASKS: dict[str, tuple[str, Callable[[], str]]] = {
    "long-spend-de": (
        "What is the total value of the shipped orders of Ingrid Solberg in Germany (DE)? " + SPEND,
        lambda: money(spend("C-204")),
    ),
    "long-spend-varga": (
        "What is the total value of the shipped orders of Tomas Varga? " + SPEND,
        lambda: money(spend("C-231")),
    ),
    "long-lost-varga": (
        "What is the total value of the cancelled and returned orders of Tomas Varga? " + SPEND,
        lambda: money(spend("C-231", "cancelled", "returned")),
    ),
    "long-largest": (
        "Which shipped order of Priya Nair in Great Britain (GB) has the highest value in US "
        "dollars, at the rate of the month it was placed? Give the order id.",
        lambda: max(orders("C-252"), key=lambda p: usd(p[1]))[0],
    ),
    "long-weight": (
        "What is the total shipping weight in kg of the shipped orders of Priya Nair in the US? "
        "Give 2 decimals.",
        lambda: money(weight("C-245")),
    ),
    "long-units": (
        "How many units of SKU-4 are there in total in the shipped orders of Ingrid Solberg in "
        "Great Britain (GB)? Give a whole number.",
        lambda: str(
            sum(
                x["quantity"]
                for _, o in orders("C-217")
                for x in o["lines"]
                if x["sku"] == "SKU-4"
            )
        ),
    ),
    "long-compare-solbergs": (
        "Two customers are named Ingrid Solberg. What is the total value of the shipped orders of "
        "both together? " + SPEND,
        lambda: money(spend("C-204") + spend("C-217")),
    ),
    "long-compare-nairs": (
        "Two customers are named Priya Nair. What is the total value of the shipped orders of "
        "both together? " + SPEND,
        lambda: money(spend("C-245") + spend("C-252")),
    ),
}


def pattern(answer: str) -> str:
    """The last ANSWER line, tolerating markdown, a dollar sign, thousands commas and units."""
    body = re.escape(answer)
    if re.fullmatch(r"\d+\.\d\d", answer):
        whole, cents = answer.split(".")
        groups = f"{int(whole):,}".replace(",", ",?")
        body = groups + (rf"\.{cents}" if cents != "00" else r"(?:\.00?)?")
    return rf"ANSWER:[\s*`$]*(?:USD?)?[\s*`$]*{body}(?![\d,]|\.\d)[^\n]*\s*\Z"


def write(tasks: dict[str, tuple[str, Callable[[], str]]], name: str, file: str) -> None:
    cases = [
        {
            "name": case,
            "inputs": {"agent": "bench.analyst", "input": text + RULES},
            "evaluators": [{"Matches": pattern(answer())}],
        }
        for case, (text, answer) in tasks.items()
    ]
    text = yaml.safe_dump({"name": name, "cases": cases}, sort_keys=False, width=96)
    out = Path(__file__).with_name(file)
    out.write_text(
        "# Generated by bench/make_tasks.py; edit that file instead.\n" + text,
        encoding="utf-8",
        newline="\n",
    )
    for case, (_, answer) in tasks.items():
        print(f"{case}: {answer()}")


def main() -> None:
    write(TASKS, "multistep@1", "tasks.yaml")
    write(LONG_TASKS, "multistep-long@1", "tasks_long.yaml")


if __name__ == "__main__":
    main()
