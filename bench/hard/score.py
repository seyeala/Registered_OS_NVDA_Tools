"""Summarise run logs of scripts/eval_modes.py (--log), one row per mode:
``python bench/hard/score.py LOG...``. Unlike the eval table it separates wrong answers returned
as completed from tasks that failed openly, and counts the tokens of failed runs too."""

from __future__ import annotations

import json
import math
import sys
from collections import defaultdict
from pathlib import Path
from statistics import fmean


def interval(passed: int, runs: int) -> tuple[float, float]:
    """The 95% Wilson interval of a share, in percent."""
    z, p = 1.96, passed / runs
    middle = (p + z * z / (2 * runs)) / (1 + z * z / runs)
    half = z / (1 + z * z / runs) * math.sqrt(p * (1 - p) / runs + z * z / (4 * runs * runs))
    return 100 * (middle - half), 100 * (middle + half)


def main(paths: list[str]) -> None:
    by_mode: dict[str, list[dict]] = defaultdict(list)
    for path in paths:
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            run = json.loads(line)
            by_mode[run["mode"]].append(run)
    print("| Mode | Correct | 95% interval | Wrong, returned as done | Failed openly | Tokens |")
    print("|---|---|---|---|---|---|")
    for mode, runs in by_mode.items():
        done = [r for r in runs if r["state"] == "completed"]
        right = sum(not r["failed_checks"] for r in done)
        low, high = interval(right, len(runs))
        used = [
            r["usage"].get("input_tokens", 0) + r["usage"].get("output_tokens", 0)
            for r in runs
            if r["usage"]
        ]
        print(
            f"| {mode} | {right}/{len(runs)} | {low:.0f} to {high:.0f}% | {len(done) - right} "
            f"| {len(runs) - len(done)} | {fmean(used) if used else 0:,.0f} ({len(used)} runs) |"
        )
    tasks = sorted({r["task"] for runs in by_mode.values() for r in runs})
    for task in tasks:
        cells = []
        for mode, runs in by_mode.items():
            mine = [r for r in runs if r["task"] == task]
            good = sum(r["state"] == "completed" and not r["failed_checks"] for r in mine)
            cells.append(f"{mode} {good}/{len(mine)}")
        print(f"{task}: {', '.join(cells)}")


if __name__ == "__main__":
    main(sys.argv[1:])
