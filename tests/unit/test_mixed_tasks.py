"""The mixed questions (bench/mixed) are what their generator writes, and are judged fairly."""

from __future__ import annotations

import importlib.util
import re
from pathlib import Path

import pytest
import yaml

FOLDER = Path(__file__).resolve().parents[2] / "bench/mixed"
spec = importlib.util.spec_from_file_location("make_mixed_tasks", FOLDER / "make_mixed_tasks.py")
assert spec is not None and spec.loader is not None
tasks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tasks)


@pytest.mark.parametrize("kind", sorted(tasks.KINDS))
def test_the_files_hold_what_the_generator_writes(kind: str) -> None:
    for file, seeds, mark in (
        ("tasks_mixed.yaml", tasks.FINAL, ""), ("tasks_practice.yaml", tasks.PRACTICE, "p"),
    ):
        cases = yaml.safe_load((FOLDER / file).read_text(encoding="utf-8"))["cases"]
        saved = {case["name"]: case for case in cases}
        for n, seed in enumerate(seeds, 1):
            text, answer = tasks.KINDS[kind].make(seed)
            case = saved[f"{kind}-{mark}{n}"]
            assert case["inputs"]["input"] == text + tasks.RULES
            assert re.search(case["evaluators"][0]["Matches"], f"So it is.\n\nANSWER: {answer}")


@pytest.mark.parametrize(
    ("said", "right"),
    [("3, 7, 12", True), ("**3, 7, 12**", True), ("(3), (7), (12)", True), ("3,7,12.", True),
     ("3, 7", False), ("3, 7, 12, 15", False), ("1, 3, 7, 12", False), ("3, 7, 120", False)],
)
def test_a_list_must_match_whole(said: str, right: bool) -> None:
    assert bool(re.search(tasks.expected("3, 7, 12"), f"ANSWER: {said}")) == right
