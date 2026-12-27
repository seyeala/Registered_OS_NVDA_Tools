"""Rebuild every table of bench/results/README.md from the saved runs, without a model or network:

    uv run python bench/results/report.py            # print the tables
    uv run python bench/results/report.py --write    # put them into README.md, and draw the chart

Every saved answer is scored again with the pattern of its question in the task sets."""

from __future__ import annotations

import csv
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from pathlib import Path
from statistics import fmean

import yaml

from agent_runtime.patterns.plan_cover_verify import ballot

HERE = Path(__file__).parent
BENCH = HERE.parent
START, END = "<!-- report.py: start -->", "<!-- report.py: end -->"
MODES = ("standard@1", "pro@1", "ultra@1")
TWICE = "ultra-twice@1"
CODE_MODES = ("standard@1", "verify@1", TWICE)  # of the coding tasks, bench/code
KINDS = ("records", "policy", "proof", "formula1", "goals")  # of the set "general"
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
_web = patterns("web/tasks_web.yaml")
PATTERNS["general"] = patterns("mixed/tasks_mixed.yaml") | {  # as fixed in bench/mixed/FINAL.md
    name: _web[name] for name in ("formula1-1", "formula1-2", "formula1-3", "goals-1", "goals-2")
}


def load() -> list[Run]:
    runs: list[Run] = []
    for file in ("multistep.csv", "hard.csv", "vote.csv", "general.csv", "hard-twice.csv"):
        with (HERE / file).open(encoding="utf-8", newline="") as f:
            runs += csv.DictReader(f)
    return runs


def load_code() -> tuple[list[Run], list[Run]]:
    """The coding runs, judged by hidden tests (bench/code/score.py): the planned ones, and the same
    with every run that reached the time limit replaced by its repeat."""
    with (HERE / "code.csv").open(encoding="utf-8", newline="") as f:
        runs = list(csv.DictReader(f))
    planned = [r for r in runs if r["set"] == "code"]
    spare: dict[tuple[str, str], list[Run]] = defaultdict(list)
    for run in runs:
        if run["set"] == "code-repeat":
            spare[run["mode"], run["task"]].append(run)
    repeated = [
        spare[r["mode"], r["task"]].pop(0) if r["state"] == "timed_out" else r for r in planned
    ]
    return planned, repeated


def solved(runs: list[Run], mode: str, task: str = "") -> list[bool]:
    return [r["right"] == "1" for r in runs if r["mode"] == mode and task in ("", r["task"])]


def right(run: Run, answer: str | None = None) -> bool:
    """Whether the run (or ``answer`` to its question) is correct."""
    if answer is None:
        if run["state"] != "completed":
            return False
        answer = run["last_line"]
    return re.search(PATTERNS[run["set"]][run["task"]], answer) is not None


def tokens(run: Run) -> int:
    return int(run["input_tokens"]) + int(run["output_tokens"])


def bounds(passed: int, runs: int) -> tuple[float, float]:
    """The 95% Wilson interval of a share, in percent."""
    z, p = 1.96, passed / runs
    middle = (p + z * z / (2 * runs)) / (1 + z * z / runs)
    half = z / (1 + z * z / runs) * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs))
    return 100 * (middle - half), 100 * (middle + half)


def interval(passed: int, runs: int) -> str:
    low, high = bounds(passed, runs)
    return f"{low:.0f} to {high:.0f}%"


def table(head: list[str], rows: list[list[object]]) -> str:
    lines = [head, ["---"] * len(head), *rows]
    return "\n".join("| " + " | ".join(str(cell) for cell in line) + " |" for line in lines)


def summary(runs: list[Run]) -> str:
    groups: dict[tuple[str, str], list[Run]] = defaultdict(list)
    for run in runs:
        groups[run["set"], run["mode"]].append(run)
    rows = []
    for (name, mode), mine in sorted(
        groups.items(),
        key=lambda g: (list(PATTERNS).index(g[0][0]), (*MODES, TWICE).index(g[0][1])),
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
    found: dict[str, dict[str, list[Run]]] = {
        t: {m: [] for m in (*MODES, TWICE)} for t in PATTERNS["hard"]}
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
        missed = [", ".join(Counter(
            r["last_line"].removeprefix("ANSWER: ") if r["state"] == "completed" else "failed"
            for r in modes[mode] if not right(r)
        )) for mode in ("ultra@1", TWICE)]
        rows.append([
            task, expected(task),
            *(f"{sum(map(right, modes[m]))}/{len(modes[m])}" for m in (*MODES, TWICE)),
            *missed,
        ])
    return table(["Question", "Right answer", *(f"`{m}`" for m in (*MODES, TWICE)),
                  "`ultra`'s misses", "`ultra-twice`'s misses"], rows)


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
    for one, other in (
        ("ultra@1", "standard@1"), ("ultra@1", "pro@1"), ("pro@1", "standard@1"),
        (TWICE, "standard@1"), (TWICE, "pro@1"), (TWICE, "ultra@1"),
    ):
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
        key = ballot(f"...\n{run['last_line']}") if run["state"] == "completed" else None
        if key is not None:
            votes[key].append(run)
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


def settling(runs: list[Run]) -> str:
    """What the second and third run of `ultra-twice` did on the hard set."""
    mine = [r for r in runs if (r["set"], r["mode"], r["state"]) == ("hard", TWICE, "completed")]
    rows = []
    for name, wanted in (("The two agreed", 2), ("They differed, a third run settled it", 3)):
        some = [(r, json.loads(r["inner_answers"])) for r in mine]
        some = [(r, inner) for r, inner in some if len(inner) == wanted]
        rows.append([name, len(some), sum(right(r, inner[0]) for r, inner in some),
                     sum(right(r) for r, _ in some)])
    rows.append(["**All that finished**", *(sum(row[i] for row in rows) for i in (1, 2, 3))])
    return table(["`ultra-twice` on the hard set", "Runs", "First answer right",
                  "Returned answer right"], rows)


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


def general(runs: list[Run], mode: str, task: str = "") -> list[Run]:
    return [r for r in runs if (r["set"], r["mode"]) == ("general", mode)
            and r["task"].startswith(task)]


def by_kind(runs: list[Run]) -> str:
    rows = []
    for kind in (*KINDS, ""):
        one, two = (general(runs, mode, kind) for mode in ("standard@1", TWICE))
        rows.append([
            kind or "**all**", *(f"{sum(map(right, x))}/{len(x)}" for x in (one, two)),
            *(f"{fmean(map(tokens, x)):,.0f}" for x in (one, two)),
            *(f"{fmean(float(r['seconds']) for r in x) / 60:.0f} min" for x in (one, two)),
        ])
    return table(["Kind", "`standard`", "`ultra-twice`", "Tokens `standard`",
                  "Tokens `ultra-twice`", "Time `standard`", "Time `ultra-twice`"], rows)


def by_task(gaps: list[int]) -> tuple[float, float]:
    """The 95% interval, in points, of the mean gap of three runs each, drawn again by task."""
    draw = random.Random(1)
    means = sorted(fmean(draw.choices(gaps, k=len(gaps))) / 3 for _ in range(20_000))
    low, high = (100 * means[round(q * (len(means) - 1))] for q in (0.025, 0.975))
    return low, high


def general_gap(runs: list[Run]) -> str:
    """The comparison fixed in bench/mixed/FINAL.md, and what a vote of `standard` would give."""
    trios = {t: [[r for r in general(runs, m) if r["task"] == t] for m in ("standard@1", TWICE)]
             for t in PATTERNS["general"]}
    gaps = [sum(map(right, two)) - sum(map(right, one)) for one, two in trios.values()]
    low, high = by_task(gaps)
    voted = Counter(vote_of(tuple(one)) for one, _ in trios.values())
    return table(["What", "Value"], [
        ["Difference", f"{100 * fmean(gaps) / 3:+.0f} points"],
        ["95% interval, drawn by question", f"{low:+.0f} to {high:+.0f} points"],
        ["Questions better / equal / worse",
         f"{sum(g > 0 for g in gaps)} / {gaps.count(0)} / {sum(g < 0 for g in gaps)}"],
        ["p (sign flip by question)", f"{sign_flip(gaps):.4f}"],
        ["A vote of the three `standard` runs: right / wrong / not sure",
         f"{voted[True]} / {voted[False]} / {voted[None]} of {len(trios)}"],
    ])


def general_questions(runs: list[Run]) -> str:
    rows = []
    for task in PATTERNS["general"]:
        cells = []
        for mode in ("standard@1", TWICE):
            mine = general(runs, mode, task)
            missed = ", ".join(r["last_line"].removeprefix("ANSWER: ").replace(", ", " ")
                               for r in mine if not right(r))
            cells += [f"{sum(map(right, mine))}/{len(mine)}", missed]
        rows.append([task, *cells])
    return table(["Question", "`standard`", "Its misses", "`ultra-twice`", "Its misses"], rows)


def coding() -> str:
    planned, repeated = load_code()
    rows = []
    for mode in CODE_MODES:
        good, again = (solved(runs, mode) for runs in (planned, repeated))
        done = [r for r in planned if r["mode"] == mode and r["state"] == "completed"]
        late = sum(r["mode"] == mode and r["state"] == "timed_out" for r in planned)
        rows.append([
            f"`{mode}`", f"{sum(good)}/{len(good)}", interval(sum(good), len(good)), late,
            f"{sum(again)}/{len(again)}", f"{fmean(map(tokens, done)):,.0f}",
            f"{fmean(int(r['requests']) for r in done):.1f}",
        ])
    return table(["Mode", "Solved", "95% interval", "Reached the time limit",
                  "Solved, with those repeated", "Tokens of a finished run", "Requests"], rows)


def coding_gaps() -> str:
    """The three comparisons fixed in bench/code/FINAL.md."""
    rows = []
    for one, other in ((TWICE, "standard@1"), ("verify@1", "standard@1"), (TWICE, "verify@1")):
        cells: list[object] = [f"`{one}` against `{other}`"]
        for runs in load_code():
            tasks = dict.fromkeys(r["task"] for r in runs)
            gaps = [sum(solved(runs, one, t)) - sum(solved(runs, other, t)) for t in tasks]
            low, high = by_task(gaps)
            cells += [f"{100 * fmean(gaps) / 3:+.1f} points", f"{low:+.1f} to {high:+.1f}"]
        rows.append(cells)
    return table(["Coding tasks", "Difference", "95% interval, drawn by task",
                  "With repeats", "95% interval"], rows)


def coding_tasks() -> str:
    planned, repeated = load_code()
    rows: list[list[object]] = []
    for task in sorted({r["task"] for r in planned}):
        rows.append([task, *(
            f"{sum(solved(runs, mode, task))}/3" for runs in (planned, repeated)
            for mode in CODE_MODES
        )])
    return table(["Task", *(f"`{m}`" for m in CODE_MODES),
                  *(f"`{m}`, with repeats" for m in CODE_MODES)], rows)


def report() -> str:
    runs = load()
    parts = [
        ("All sets", summary(runs)),
        ("Hard set, by question", questions(runs)),
        ("Hard set, modes compared", comparison(runs)),
        ("Hard set, what solving twice added", settling(runs)),
        ("What a vote would have given, from the saved answers of the hard set", estimate(runs)),
        ("Live vote on the questions `ultra` had missed", vote_effect(runs)),
        ("Every live vote", votes(runs)),
        ("General set, by kind of question", by_kind(runs)),
        ("General set, modes compared", general_gap(runs)),
        ("General set, by question", general_questions(runs)),
        ("Coding tasks", coding()),
        ("Coding tasks, modes compared", coding_gaps()),
        ("Coding tasks, by task", coding_tasks()),
    ]
    return "\n\n".join(f"### {title}\n\n{body}" for title, body in parts)


COLORS = {"standard@1": "#257de0", "pro@1": "#8c8c8c", "ultra@1": "#00b894", TWICE: "#f47230",
          "verify@1": "#c2408c"}
NAMES = {"standard@1": "Single", "pro@1": "Pro", "ultra@1": "Ultra", TWICE: "Ultra-twice",
         "verify@1": "Single + check"}
KIND_NAMES = {"records": "Records", "policy": "Rules", "proof": "Logic",
              "formula1": "Web: Formula 1", "goals": "Web: football goals"}


def chart(runs: list[Run]) -> str:
    """docs/figures/benchmark-scores.svg: the share of right answers by test set and kind."""
    out: list[str] = []

    def text(x: float, y: float, words: str, size: int = 14, ink: str = "#191919",
             anchor: str = "start", weight: int = 400) -> None:
        out.append(f'<text x="{x:g}" y="{y:g}" font-size="{size}" fill="{ink}" '
                   f'text-anchor="{anchor}" font-weight="{weight}">{words}</text>')

    def grid(left: float, top: float, bottom: float) -> None:
        for share in (0, 25, 50, 75, 100):
            x = left + 3 * share
            ink = "#8c8c8c" if share == 0 else "#e4e4e4"
            out.append(f'<path d="M{x:g} {top:g}V{bottom:g}" stroke="{ink}" stroke-width="1"/>')
            text(x, bottom + 18, f"{share}%", 12, "#666666", "middle")

    def bar(left: float, y: float, tall: float, mode: str, mine: list[bool],
            whisker: bool) -> None:
        good, end = sum(mine), left + 300 * sum(mine) / len(mine)
        out.append(f'<path d="M{left:g} {y:g}H{end - 4:.1f}q4 0 4 4v{tall - 8:g}q0 4 -4 4'
                   f'H{left:g}z" fill="{COLORS[mode]}"/>')
        if whisker:
            low, high = (left + 3 * edge for edge in bounds(good, len(mine)))
            middle = y + tall / 2
            out.append(f'<path d="M{low:.1f} {middle:g}H{high:.1f}M{low:.1f} {middle - 4:g}v8'
                       f'M{high:.1f} {middle - 4:g}v8" stroke="#191919" stroke-width="1.5"/>')
        text(left + 312, y + tall / 2 + 5, f"{100 * good / len(mine):.0f}%", 14, weight=600)
        text(left + 358, y + tall / 2 + 5, f"{good}/{len(mine)}", 12, "#666666")

    text(24, 36, "Share of right answers", 20, weight=700)
    text(24, 58, "One model for every mode. Compare modes only within a panel. "
         "Black lines: 95% intervals.", 13, "#666666")
    text(24, 96, "Hard set: long lookups", 16, weight=700)
    grid(130, 112, 352)
    for row, mode in enumerate(m for m in (*MODES, TWICE)):
        mine = [r for r in runs if (r["set"], r["mode"]) == ("hard", mode)]
        y = 130 + 56 * row
        text(118, y + 16, NAMES[mode], anchor="end")
        if mine:
            bar(130, y, 22, mode, [right(r) for r in mine], True)
        else:
            text(142, y + 16, "test still running", 13, "#666666")
    text(560, 96, "General set: five kinds of task", 16, weight=700)
    for x, mode in ((830, "standard@1"), (905, TWICE)):
        out.append(f'<rect x="{x}" y="84" width="12" height="12" rx="3" fill="{COLORS[mode]}"/>')
        text(x + 18, 95, NAMES[mode], 13)
    grid(710, 112, 440)
    for row, kind in enumerate(("", *KINDS)):
        y = 122 + 53 * row
        text(698, y + 24, KIND_NAMES.get(kind, "All five kinds"), anchor="end",
             weight=400 if kind else 700)
        for step, mode in enumerate(("standard@1", TWICE)):
            mine = general(runs, mode, kind)
            bar(710, y + 20 * step, 18, mode, [right(r) for r in mine], not kind)
    text(24, 418, "Coding: fix and extend small projects", 16, weight=700)
    grid(130, 434, 618)
    for row, mode in enumerate(CODE_MODES):
        y = 452 + 56 * row
        text(118, y + 16, NAMES[mode], anchor="end")
        bar(130, y, 22, mode, solved(load_code()[0], mode), True)
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1110 654" width="1110" '
            'height="654" font-family="Inter, Segoe UI, Helvetica, Arial, sans-serif" '
            'role="img" aria-label="Share of right answers by mode and test set">\n'
            '<rect width="1110" height="654" fill="#ffffff"/>\n' + "\n".join(out) + "\n</svg>\n")


CHART = BENCH.parent / "docs/figures/benchmark-scores.svg"


def main() -> None:
    text = report()
    if "--write" not in sys.argv[1:]:
        print(text)
        return
    readme = HERE / "README.md"
    before, rest = readme.read_text(encoding="utf-8").split(START)
    after = rest.split(END)[1]
    CHART.write_text(chart(load()), encoding="utf-8", newline="\n")
    readme.write_text(f"{before}{START}\n\n{text}\n\n{END}{after}", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
