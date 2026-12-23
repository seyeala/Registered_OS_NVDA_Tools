"""Rebuild every table of bench/results/README.md from the saved runs, without a model or network:

    uv run python bench/results/report.py            # print the tables
    uv run python bench/results/report.py --write    # put them into README.md

Every saved answer is scored again with the pattern of its question in the task sets."""

from __future__ import annotations

import csv
import json
import math
import re
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from statistics import fmean

import yaml

from agent_runtime.patterns.plan_cover_verify import _ballot

HERE = Path(__file__).parent
BENCH = HERE.parent
START, END = "<!-- report.py: start -->", "<!-- report.py: end -->"
MODES = ("standard@1", "pro@1", "ultra@1")
SETS = {  # set in the CSV files -> its questions
    "multistep-before": "tasks.yaml",
    "multistep-after": "tasks.yaml",
    "long-before": "tasks_long.yaml",
    "long-after": "tasks_long.yaml",
    "pilot": "hard/tasks_pilot.yaml",
    "hard": "hard/tasks_hard.yaml",
    "vote": "hard/tasks_missed.yaml",
}

Run = dict[str, str]


def patterns(file: str) -> dict[str, str]:
    cases = yaml.safe_load((BENCH / file).read_text(encoding="utf-8"))["cases"]
    return {case["name"]: case["evaluators"][0]["Matches"] for case in cases}


PATTERNS = {name: patterns(file) for name, file in SETS.items()}


def load() -> list[Run]:
    runs: list[Run] = []
    for file in ("multistep.csv", "hard.csv", "vote.csv"):
        with (HERE / file).open(encoding="utf-8", newline="") as f:
            runs += csv.DictReader(f)
    return runs


def right(run: Run, answer: str | None = None) -> bool:
    """Whether the run (or ``answer`` to its question) is correct."""
    if answer is None:
        if run["state"] != "completed":
            return False
        answer = run["last_line"]
    return re.search(PATTERNS[run["set"]][run["task"]], answer) is not None


def tokens(run: Run) -> int:
    return int(run["input_tokens"]) + int(run["output_tokens"])


def interval(passed: int, runs: int) -> str:
    """The 95% Wilson interval of a share, in percent."""
    z, p = 1.96, passed / runs
    middle = (p + z * z / (2 * runs)) / (1 + z * z / runs)
    half = z / (1 + z * z / runs) * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs))
    return f"{100 * (middle - half):.0f} to {100 * (middle + half):.0f}%"


def table(head: list[str], rows: list[list[object]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def summary(runs: list[Run]) -> str:
    groups: dict[tuple[str, str], list[Run]] = defaultdict(list)
    for run in runs:
        groups[run["set"], run["mode"]].append(run)
    rows = []
    for (name, mode), mine in sorted(
        groups.items(), key=lambda g: (list(SETS).index(g[0][0]), MODES.index(g[0][1]))
    ):
        good = sum(right(r) for r in mine)
        done = sum(r["state"] == "completed" for r in mine)
        rows.append([
            name, f"`{mode}`", f"{good}/{len(mine)}", interval(good, len(mine)), done - good,
            len(mine) - done, f"{fmean(map(tokens, mine)):,.0f}",
            f"{fmean(int(r['requests']) for r in mine):.1f}",
            f"{fmean(int(r['tool_calls']) for r in mine):.1f}",
            f"{fmean(float(r['seconds']) for r in mine):.0f} s",
        ])
    return table(
        ["Set", "Mode", "Correct", "95% interval", "Wrong, returned as done", "Failed openly",
         "Tokens", "Requests", "Tool calls", "Time"], rows)


def by_question(runs: list[Run]) -> dict[str, dict[str, list[Run]]]:
    found: dict[str, dict[str, list[Run]]] = {t: {m: [] for m in MODES} for t in PATTERNS["hard"]}
    for run in runs:
        if run["set"] == "hard":
            found[run["task"]][run["mode"]].append(run)
    return found


def expected(task: str) -> str:
    """The right answer, read from the question's pattern."""
    text = PATTERNS["hard"][task].replace(",?", ",").replace("\\", "")
    found = re.search(r"\*(W-\d+|\d[\d,]*\.\d\d)", text) or re.search(r"\*(\d[\d,.]*)", text)
    assert found, task
    return found[1]


def questions(runs: list[Run]) -> str:
    rows = []
    for task, modes in by_question(runs).items():
        wrong = Counter(
            r["last_line"].removeprefix("ANSWER: ") if r["state"] == "completed" else "failed"
            for r in modes["ultra@1"] if not right(r)
        )
        rows.append([
            task, expected(task), *(f"{sum(map(right, modes[m]))}/{len(modes[m])}" for m in MODES),
            ", ".join(wrong) or "",
        ])
    return table(["Question", "Right answer", *(f"`{m}`" for m in MODES), "`ultra`'s misses"], rows)


def sign_flip(gaps: list[int]) -> float:
    """Two-sided p of the summed gaps when each question's sign is a coin toss (exact)."""
    sums = Counter({0: 1})
    for gap in gaps:
        after: Counter[int] = Counter()
        for total, ways in sums.items():
            after[total + gap] += ways
            after[total - gap] += ways
        sums = after
    far = sum(ways for total, ways in sums.items() if abs(total) >= abs(sum(gaps)))
    return far / sum(sums.values())


def comparison(runs: list[Run]) -> str:
    found, rows = by_question(runs), []
    for one, other in (("ultra@1", "standard@1"), ("ultra@1", "pro@1"), ("pro@1", "standard@1")):
        gaps = [sum(map(right, m[one])) - sum(map(right, m[other])) for m in found.values()]
        rows.append([
            f"`{one}` against `{other}`", f"{sum(gaps):+d} points",
            f"{sum(g > 0 for g in gaps)} / {gaps.count(0)} / {sum(g < 0 for g in gaps)}",
            f"{sign_flip(gaps):.4f}",
        ])
    return table(["Hard set", "Difference", "Questions better / equal / worse", "p"], rows)


def vote_of(runs: tuple[Run, ...]) -> bool | None:
    """What a vote of three runs gives: right, wrong, or ``None`` for not sure."""
    votes: dict[str, list[Run]] = defaultdict(list)
    for run in runs:
        # Only "ANSWER:" lines count: the first line stands for the text that was not saved.
        ballot = _ballot(f"...\n{run['last_line']}") if run["state"] == "completed" else None
        if ballot is not None:
            votes[ballot].append(run)
    return next((right(same[0]) for same in votes.values() if len(same) > 1), None)


def estimate(runs: list[Run]) -> str:
    rows = []
    for mode in MODES:
        share: Counter[bool | None] = Counter()
        found = by_question(runs)
        for modes in found.values():
            trios = list(combinations(modes[mode], 3))
            for trio in trios:
                share[vote_of(trio)] += Fraction(1, len(trios) * len(found))  # type: ignore[assignment]
        one = [r for r in runs if r["set"] == "hard" and r["mode"] == mode]
        rows.append([
            f"`{mode}`", f"{100 * sum(map(right, one)) / len(one):.0f}%",
            *(f"{float(100 * share[k]):.1f}%" for k in (True, False, None)),
        ])
    return table(["Mode", "One run right", "Vote right", "Vote wrong", "Vote not sure"], rows)


def votes(runs: list[Run]) -> str:
    rows = []
    for run in (r for r in runs if r["set"] == "vote"):
        inner = json.loads(run["inner_answers"])
        shown = [a.removeprefix("ANSWER: ") for a in inner]
        rows.append([
            run["task"], run["run"], " / ".join(shown), run["last_line"].removeprefix("ANSWER: "),
            "yes" if right(run) else "**no**", f"{tokens(run):,}", f"{float(run['seconds']):.0f} s",
        ])
    return table(["Question", "Try", "Answer of each run", "Returned", "Right", "Tokens", "Time"],
                 rows)


def vote_effect(runs: list[Run]) -> str:
    rows, total = [], [0, 0, 0, 0]
    for task in PATTERNS["vote"]:
        old = [r for r in runs if (r["set"], r["mode"], r["task"]) == ("hard", "ultra@1", task)]
        new = [r for r in runs if (r["set"], r["task"]) == ("vote", task)]
        first = [right(r, json.loads(r["inner_answers"])[0]) for r in new]
        counts = [sum(map(right, old)), sum(first), sum(map(right, new)), len(new)]
        total = [a + b for a, b in zip(total, counts, strict=True)]
        rows.append([
            task, *(f"{c}/{len(new)}" for c in counts[:3]),
            f"{fmean(map(tokens, old)):,.0f}", f"{fmean(map(tokens, new)):,.0f}",
        ])
    old = [r for r in runs if r["set"] == "hard" and r["mode"] == "ultra@1"
           and r["task"] in PATTERNS["vote"]]
    new = [r for r in runs if r["set"] == "vote"]
    rows.append(["**All three**", *(f"**{c}/{total[3]}**" for c in total[:3]),
                 f"{fmean(map(tokens, old)):,.0f}", f"{fmean(map(tokens, new)):,.0f}"])
    return table(["Question", "Without a vote, 2026-12-22", "First run alone, 2026-12-23",
                  "With the vote, 2026-12-23", "Tokens without", "Tokens with"], rows)


def report() -> str:
    runs = load()
    parts = [
        ("All sets", summary(runs)),
        ("Hard set, by question", questions(runs)),
        ("Hard set, modes compared", comparison(runs)),
        ("What a vote would have given, from the saved answers of the hard set", estimate(runs)),
        ("Live vote on the questions `ultra` had missed", vote_effect(runs)),
        ("Every live vote", votes(runs)),
    ]
    return "\n\n".join(f"### {title}\n\n{body}" for title, body in parts)


def main() -> None:
    text = report()
    if "--write" not in sys.argv[1:]:
        print(text)
        return
    readme = HERE / "README.md"
    before, rest = readme.read_text(encoding="utf-8").split(START)
    after = rest.split(END)[1]
    readme.write_text(f"{before}{START}\n\n{text}\n\n{END}{after}", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
