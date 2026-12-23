"""Write the hard task set for the data of ``$BENCH_HARD_SEED``: tasks_hard.yaml for the final
seed, and from it tasks_missed.yaml; tasks_pilot.yaml for any other. Every
answer is computed from the data, and again by a solver that only calls the tools; they must
agree."""

from __future__ import annotations

import sys
from decimal import Decimal as D
from fractions import Fraction
from pathlib import Path

import service_tools as t
import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from make_tasks import pattern  # noqa: E402

RULES = " Use the tools for every fact; do not guess. End with one line: ANSWER: <value>"
COST = (
    "The cost of a work order is its labour (hours times the rate of its grade) plus its parts "
    "(quantity times unit price, converted at the rate of the month the work order was opened), "
)
NET = COST + "minus any credits for that work order. Give US dollars, 2 decimals."
GROSS = COST + "before any credits."
# The questions ``ultra`` missed at least once on 2026-12-22, asked again with its vote on.
MISSED_BY_ULTRA = ("weight-2", "net-cost-3", "weight-5")


def counted(site: str, kind: str | None = None) -> list[tuple[str, dict]]:
    return [
        (o, v)
        for o, v in t.ORDERS.items()
        if t.ASSETS[v["asset_id"]]["site_id"] == site
        and kind in (None, t.ASSETS[v["asset_id"]]["kind"])
        and v["status"] == "closed"
        and v["superseded_by"] is None
    ]


def rate(currency: str, opened: str) -> D:
    return D(1) if currency == "USD" else D(t.RATES[currency, opened[:7]])


def gross(v: dict) -> D:
    labour = D(v["labour"]["hours"]) * D(t.LABOUR[v["labour"]["grade"]])
    for x in v["parts"]:
        part = t.PARTS[x["part_no"]]
        labour += D(part["price"]) * x["quantity"] * rate(part["currency"], v["opened"])
    return labour


def credit(order: str) -> D:
    return sum((D(c["usd"]) for c in t.CREDITS if c["work_order_id"] == order), D(0))


def money(x: D) -> str:
    assert x == round(x, 2)  # no answer depends on how a half cent is rounded
    return f"{x:.2f}"


def solve(site: str) -> list[tuple[str, dict, D]]:
    """The site's counted work orders with their credits, found through the tools alone."""
    page, assets = 1, []
    while page:
        found = t.list_assets(site, page)
        assets += found["assets"]
        page = found["next_page"]
    credits, total = [], 1
    while len(credits) < total:
        found = t.list_credits(site, len(credits))
        credits += found["credits"]
        total = found["total"]
    out = []
    for asset in assets:
        cursor, ids = None, []
        while True:
            found = t.list_work_orders(asset["asset_id"], cursor)
            ids += found["work_order_ids"]
            cursor = found["cursor"]
            if cursor is None:
                break
        for order in ids:
            v = t.get_work_order(order)
            if v["status"] == "closed" and not v["superseded_by"]:
                back = sum((D(c["usd"]) for c in credits if c["work_order_id"] == order), D(0))
                out.append((order, {**v, "kind": asset["kind"]}, back))
    return out


def by_hand(v: dict) -> tuple[Fraction, Fraction]:
    """The cost before credits and the parts' weight of a work order, from the tools alone."""
    grade, hours = v["labour"]["grade"], v["labour"]["hours"]
    cost, weight = Fraction(t.labour_rate(grade)["usd_per_hour"]) * Fraction(hours), Fraction(0)
    for used in v["parts"]:
        part, count = t.get_part(used["part_no"]), used["quantity"]
        dollars = Fraction(t.usd_rate(part["currency"], v["opened"][:7])["usd_per_unit"])
        cost += count * Fraction(part["price"]) * dollars
        weight += count * Fraction(part["weight_kg"])
    return cost, weight


def tasks() -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for n, (site, info) in enumerate(t.SITES.items(), 1):
        where = f"the site {info['name']} in region {info['region']}"
        mine, by_tools = counted(site), solve(site)
        assert [o for o, _ in mine] == [o for o, _, _ in by_tools]

        net = sum((gross(v) - credit(o) for o, v in mine), D(0))
        again = {o: by_hand(v) for o, v, _ in by_tools}
        assert Fraction(net) == sum(again[o][0] - Fraction(back) for o, _, back in by_tools)
        out[f"net-cost-{n}"] = (
            f"What is the total net cost of the closed work orders at {where}? {NET}",
            money(net),
        )

        weight = sum(
            (D(t.PARTS[x["part_no"]]["weight_kg"]) * x["quantity"] for _, v in mine
             for x in v["parts"]),
            D(0),
        )
        assert Fraction(weight) == sum(kilos for _, kilos in again.values())
        out[f"weight-{n}"] = (
            f"What is the total weight in kg of the parts used in the closed work orders at "
            f"{where}? Give 2 decimals.",
            money(weight),
        )

        ranked = sorted(((gross(v), o) for o, v in mine), reverse=True)
        if len(ranked) > 1 and ranked[0][0] - ranked[1][0] > 1:
            assert ranked[0][1] == max(again, key=lambda o: again[o][0])
            out[f"dearest-{n}"] = (
                f"Which closed work order at {where} has the highest cost? {GROSS} "
                "Give the work order id.",
                ranked[0][1],
            )
    for name in ("Harbour House", "Mill Lane"):
        ids = [s for s, v in t.SITES.items() if v["name"] == name]
        hours = sum((D(v["labour"]["hours"]) for s in ids for _, v in counted(s)), D(0))
        assert hours == sum((D(v["labour"]["hours"]) for s in ids for _, v, _ in solve(s)), D(0))
        out[f"hours-{name.split()[0].lower()}"] = (
            f"Two sites are named {name}. How many labour hours do their closed work orders have "
            "in total, both sites together? Give 2 decimals.",
            money(hours),
        )
    return out


def write(name: str, cases: list[dict], file: str) -> None:
    body = yaml.safe_dump({"name": name, "cases": cases}, sort_keys=False, width=96)
    Path(__file__).with_name(file).write_text(
        "# Generated by bench/hard/make_hard_tasks.py; edit that file instead.\n" + body,
        encoding="utf-8",
        newline="\n",
    )


def main() -> None:
    final = t.SEED == t.FINAL_SEED
    made = tasks()
    cases = [
        {
            "name": case,
            "inputs": {"agent": "bench.auditor", "input": text + RULES},
            "evaluators": [{"Matches": pattern(answer)}],
        }
        for case, (text, answer) in made.items()
    ]
    if final:
        write("service-hard@1", cases, "tasks_hard.yaml")
        missed = [case for case in cases if case["name"] in MISSED_BY_ULTRA]
        write("service-missed@1", missed, "tasks_missed.yaml")
    else:
        write("service-pilot@1", cases, "tasks_pilot.yaml")
    for case, (_, answer) in made.items():
        print(f"{case}: {answer}")
    print(len(made), "tasks; work orders per site:",
          [sum(t.ASSETS[v["asset_id"]]["site_id"] == s for v in t.ORDERS.values())
           for s in t.SITES])


if __name__ == "__main__":
    main()
