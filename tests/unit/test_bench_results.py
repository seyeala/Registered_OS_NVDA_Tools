"""The benchmark report (bench/results) matches its saved runs, and its vote mode loads."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def report() -> ModuleType:
    spec = importlib.util.spec_from_file_location("bench_report", ROOT / "bench/results/report.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_tables_come_from_the_saved_runs(report: ModuleType) -> None:
    text = (ROOT / "bench/results/README.md").read_text(encoding="utf-8")
    shown = text.split(report.START)[1].split(report.END)[0].strip()
    assert shown == report.report(), "run: uv run python bench/results/report.py --write"


def test_the_chart_comes_from_the_saved_runs(report: ModuleType) -> None:
    drawn = report.CHART.read_text(encoding="utf-8")
    assert drawn == report.chart(report.load()), "run: python bench/results/report.py --write"


def test_every_planned_run_is_saved_once(report: ModuleType) -> None:
    runs = report.load()
    keys = [(r["set"], r["mode"], r["task"], r["run"]) for r in runs]
    assert len(keys) == len(set(keys)) == 815
    per_question = {"pilot": 2, "general": 3}
    for name, mode in {(r["set"], r["mode"]) for r in runs}:
        for task in report.PATTERNS[name]:
            wanted = {str(n + 1) for n in range(per_question.get(name, 5))}
            assert {k[3] for k in keys if k[:3] == (name, mode, task)} == wanted


def test_every_coding_run_is_saved_once(report: ModuleType) -> None:
    planned, repeated = report.load_code()
    keys = {(r["mode"], r["task"], r["run"]) for r in planned}
    assert len(keys) == len(planned) == len(repeated) == 180
    late = [r for r in planned if r["state"] == "timed_out"]
    again = [r for r in repeated if r["set"] == "code-repeat"]
    assert len(late) == len(again) == 17 and not any(r["state"] == "timed_out" for r in again)
    assert [(r["mode"], r["task"]) for r in late] == [(r["mode"], r["task"]) for r in again]


def test_the_vote_mode_is_ultra_with_a_vote() -> None:
    folder = ROOT / "bench/hard/config/modes"
    ultra, vote = (
        yaml.safe_load((folder / f"{name}.v1.yaml").read_text(encoding="utf-8"))
        for name in ("ultra", "ultra-vote")
    )
    assert (vote.pop("id"), vote.pop("vote"), vote.pop("vote_min_calls")) == (
        "ultra-vote", "auto", 10,
    )
    assert ultra.pop("id") == "ultra"
    assert set(vote.pop("overridable")) - set(ultra.pop("overridable")) == {
        "vote", "vote_min_calls",
    }
    assert vote == ultra
