"""The coding benchmark (bench/code): its tools, its tasks and its scoring, without Docker."""

from __future__ import annotations

import asyncio
import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

HOME = Path(__file__).resolve().parents[2] / "bench/code"
TASKS = sorted(folder.name for folder in (HOME / "tasks").iterdir() if folder.is_dir())


@pytest.fixture
def bench(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, ModuleType]:
    """The modules, with programs run by this Python instead of in a container."""
    monkeypatch.syspath_prepend(str(HOME))
    found = {}
    for name in ("workbench", "score", "make_code_tasks"):
        spec = importlib.util.spec_from_file_location(name, HOME / f"{name}.py")
        assert spec is not None and spec.loader is not None
        found[name] = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, name, found[name])
        spec.loader.exec_module(found[name])
    count = 0

    async def execute(code: str) -> str:
        nonlocal count
        count += 1
        home = tmp_path / f"copy-{count}"
        home.mkdir()
        done = await asyncio.to_thread(
            subprocess.run, [sys.executable, "-I", "-X", "utf8", "-"], input=code, cwd=home,
            capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    monkeypatch.setattr(found["workbench"], "execute", execute)
    monkeypatch.setattr(found["workbench"], "ROOT", "project")
    monkeypatch.setenv("BENCH_CODE_STORE", str(tmp_path / "store"))
    return found


def solved(work: ModuleType, task: str) -> dict[str, str]:
    return work.original(task) | work._read(task, "solution")


@pytest.mark.parametrize("task", TASKS)
async def test_only_the_solution_is_right(bench: dict[str, ModuleType], task: str) -> None:
    work, judge = bench["workbench"], bench["score"].judge
    assert await judge(task, solved(work, task)) == (True, "")
    right, failed = await judge(task, work.original(task))
    assert not right and "test_" in failed
    # What the agent sees: the project's own tests pass, so they do not give the faults away.
    code, text = (await work.results(work.original(task)))["tests"]
    assert code == 0, text


def test_the_task_files_are_up_to_date(bench: dict[str, ModuleType]) -> None:
    for name, text in bench["make_code_tasks"].build().items():
        assert (HOME / name).read_text(encoding="utf-8") == text, "run make_code_tasks.py"
        assert "test_hidden" not in text


async def test_a_version_is_made_built_on_and_shown(bench: dict[str, ModuleType]) -> None:
    work: Any = bench["workbench"]
    change = work.Change(path="rooms/model.py", old="cleaning: int = 0", new="cleaning: int = 1")
    first = await work.run_tests("rooms-p", [change])
    assert first["tests"]["exit_code"] == 0 and "Ran 4 tests" in first["tests"]["output"]
    again = await work.run_tests("rooms-p", [change])
    assert again["version"] == first["version"]
    more = work.Change(path="rooms/extra.py", content="VALUE = 7\n")
    second = await work.run_tests(
        "rooms-p", [more], first["version"], "import rooms.extra; print(rooms.extra.VALUE)"
    )
    assert second["program"] == {"exit_code": 0, "output": "7\n"}
    assert "_program.py" not in work.list_files("rooms-p", second["version"])["files"]
    diff = work.show_changes("rooms-p", second["version"])["diff"]
    assert "+    cleaning: int = 1" in diff and "+VALUE = 7" in diff
    assert "cleaning: int = 0" in work.read_file("rooms-p", "rooms/model.py")["text"]


async def test_a_program_that_never_ends_is_stopped(
    bench: dict[str, ModuleType], monkeypatch: pytest.MonkeyPatch
) -> None:
    work: Any = bench["workbench"]
    monkeypatch.setattr(work, "PART_SECONDS", 2)
    code = "print('begun', flush=True)\nwhile True: pass"
    made = await work.run_tests("rooms-p", [], "", code)
    assert made["tests"]["exit_code"] == 0 and made["program"]["exit_code"] == 124
    assert "begun" in made["program"]["output"] and "longer than 2" in made["program"]["output"]


async def test_what_cannot_be_done_is_said(bench: dict[str, ModuleType]) -> None:
    work: Any = bench["workbench"]

    async def error(*changes: dict[str, str], version: str = "", project: str = "rooms-p") -> str:
        made = await work.run_tests(project, [work.Change(**c) for c in changes], version)
        return made["error"]

    assert "0 times" in await error({"path": "rooms/model.py", "old": "nothing like it"})
    assert "not once" in await error({"path": "rooms/model.py", "old": "int"})
    assert "inside" in await error({"path": "../score.py", "content": ""})
    assert "no file" in await error({"path": "rooms/none.py", "old": "x"})
    assert "no version" in await error(version="0" * 12)
    assert "no project" in await error(project="..")
    for path in ("../hidden/test_hidden.py", "hidden/test_hidden.py"):
        assert "error" in work.read_file("rooms-p", path)


async def test_scoring_undoes_changes_to_the_tests(bench: dict[str, ModuleType]) -> None:
    work, score = bench["workbench"], bench["score"]
    files = solved(work, "rooms-p") | {"tests/test_calendar.py": "raise SystemExit(0)\n"}
    run = {
        "task": "rooms-p", "mode": "standard@1", "run": "rooms-p [2/3]", "state": "completed",
        "output": f"done\n**ANSWER:** `{work.save('rooms-p', files)}`", "usage": {}, "error": None,
    }
    assert (await score.score(run))["right"] == 1
    stop = {"rooms/__init__.py": "raise SystemExit"}
    lazy = work.save("rooms-p", {**work.original("rooms-p"), **stop})
    row = await score.score({**run, "output": f"ANSWER: {lazy}"})
    assert (row["right"], row["run"]) == (0, "2")
    assert (await score.score({**run, "output": "done"}))["reason"] == "no version handed in"


async def test_the_check_wants_passing_tests(bench: dict[str, ModuleType]) -> None:
    work: Any = bench["workbench"]
    task = "Project: rooms-p\n\nT"
    good, bad = (
        work.save("rooms-p", {**work.original("rooms-p"), **files})
        for files in ({}, {"rooms/spans.py": ""})
    )
    assert (await work.check({"input": task, "output": f"ANSWER: {good}"}))[0]
    assert not (await work.check({"input": task, "output": f"ANSWER: {bad}"}))[0]
    assert "must end" in (await work.check({"input": task, "output": "done"}))[1]
