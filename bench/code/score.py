"""Score run logs of the coding benchmark with the hidden tests, in containers like the tools':

    PYTHONPATH=bench/code BENCH_CODE_STORE=DIR uv run python bench/code/score.py LOG... --csv OUT

A run is right if the version it handed in passes every hidden test and every test of the project.
The project's tests count as they were: changes the agent made to them are undone first.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import re
from collections import defaultdict
from pathlib import Path

import workbench

FIELDS = ("set,mode,task,run,state,right,reason,version,requests,tool_calls,input_tokens,"
          "output_tokens,seconds,error").split(",")


async def judge(task: str, files: dict[str, str]) -> tuple[bool, str]:
    """Whether these files are right, and the names of the tests that failed."""
    tests = {p: t for p, t in workbench.original(task).items() if p.startswith("tests/")}
    tests |= {f"tests/{p}": t for p, t in workbench._read(task, "hidden").items()}
    code = {p: t for p, t in files.items() if not p.startswith("tests/")}
    try:
        status, text = (await workbench.results(code | tests))["tests"]
    except workbench.Refused as exc:
        return False, str(exc)[:200]
    wanted = sum(len(re.findall(r"^    def test_", t, re.MULTILINE)) for t in tests.values())
    ran = re.search(r"^Ran (\d+) tests?", text, re.MULTILINE)
    if status == 0 and ran and int(ran[1]) == wanted and "skipped" not in text:
        return True, ""
    failed = re.findall(r"^(?:FAIL|ERROR): (\w+)", text, re.MULTILINE)
    return False, " ".join(dict.fromkeys(failed)) or "the tests did not run to their end"


async def score(run: dict) -> dict:
    version = workbench.handed_in(str(run["output"] or ""))
    usage = run["usage"] or {}
    right, reason = False, run["state"]
    if run["state"] == "completed":
        reason = "no version handed in"
        if version:
            try:
                right, reason = await judge(run["task"], workbench.load(run["task"], version))
            except workbench.Refused as exc:
                reason = str(exc)
    return {
        "set": "code", "mode": run["mode"], "task": run["task"],
        "run": run["run"].split("[")[1].split("/")[0] if "[" in run["run"] else "1",
        "state": run["state"], "right": int(right), "reason": reason, "version": version or "",
        "requests": usage.get("requests", 0), "tool_calls": usage.get("tool_calls", 0),
        "input_tokens": usage.get("input_tokens", 0),
        "output_tokens": usage.get("output_tokens", 0),
        "seconds": round(run.get("seconds") or 0, 1), "error": str(run["error"] or "")[:200],
    }


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("logs", nargs="+", type=Path)
    parser.add_argument("--csv", type=Path)
    args = parser.parse_args()
    runs = [json.loads(line) for log in args.logs
            for line in log.read_text(encoding="utf-8").splitlines()]
    limit = asyncio.Semaphore(4)

    async def one(run: dict) -> dict:
        async with limit:
            return await score(run)

    rows = await asyncio.gather(*map(one, runs))
    totals: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        totals[row["mode"]].append(row["right"])
        print(f"{row['mode']} {row['task']} {row['run']}: "
              f"{'right' if row['right'] else 'wrong: ' + row['reason'][:150]}")
    for mode, right in totals.items():
        print(f"{mode}: {sum(right)}/{len(right)}")
    if args.csv:
        with args.csv.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, FIELDS, lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


if __name__ == "__main__":
    asyncio.run(main())
