"""ADR-0014: a task of mode ultra and its single run, through the engine under test."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from agent_runtime import agents, api
from agent_runtime.contracts import RuntimeConfig, TaskEngine, TaskRequest, TaskState
from tests.integration.test_modes_engine import run_task, worker  # noqa: F401 - fixture


def test_ultra_saves_both_runs(
    worker: TaskEngine, sample_config: RuntimeConfig, pairs_dir: Path  # noqa: F811
) -> None:
    status, result = run_task(worker, sample_config, "ultra")
    single_id = f"{status.task_id}{api.SINGLE_SUFFIX}"
    deadline = time.monotonic() + 60
    while (single := api.status(single_id, engine=worker)).state is not TaskState.completed:
        assert time.monotonic() < deadline, f"{single.state}: {single.error}"
        time.sleep(0.1)
    assert (status.mode, single.mode) == ("ultra@1", "ultra-single@1")
    saved = {
        side: json.loads((pairs_dir / f"{status.task_id}.{side}.json").read_text("utf-8"))
        for side in ("mode", "single")
    }
    assert saved["mode"]["output"] == result.output
    assert saved["mode"]["record"] == (result.record and result.record.model_dump(mode="json"))
    assert saved["mode"]["usage"] == result.usage
    assert [run["agent"] for run in saved["single"]["runs"]] == ["demo.assistant"]
    assert {t["name"] for t in saved["single"]["tools"]} == {"word_count", "add"}
    assert "tool-return" in json.dumps(saved["single"]["runs"])


def test_a_task_can_opt_out(
    worker: TaskEngine, sample_config: RuntimeConfig, pairs_dir: Path  # noqa: F811
) -> None:
    run_task(worker, sample_config, "ultra", pair=False)
    assert not pairs_dir.exists()


def test_a_failed_run_is_saved_with_its_own_error(
    worker: TaskEngine, sample_config: RuntimeConfig, pairs_dir: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Not with the error the engine wraps it in."""

    async def down(ref: str) -> Any:
        raise ValueError("the tool server is down")

    monkeypatch.setattr(agents, "tool_catalog", down)
    request = TaskRequest(agent="demo.assistant", input="go", mode="ultra")
    task_id = api.create(request, config=sample_config, engine=worker).task_id
    deadline = time.monotonic() + 60
    while (status := api.status(task_id, engine=worker)).state is not TaskState.failed:
        assert time.monotonic() < deadline, status.state
        time.sleep(0.1)
    saved = json.loads((pairs_dir / f"{task_id}.mode.json").read_text("utf-8"))
    assert (saved["state"], saved["error"]) == ("failed", "ValueError: the tool server is down")


def test_a_cancelled_task_saves_nothing(
    worker: TaskEngine, sample_config: RuntimeConfig, pairs_dir: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Also when the cancel arrives during a recorded step."""
    started = threading.Event()
    catalog = agents.tool_catalog

    async def slow(ref: str) -> Any:
        started.set()
        await asyncio.sleep(3)
        return await catalog(ref)

    monkeypatch.setattr(agents, "tool_catalog", slow)
    request = TaskRequest(agent="demo.assistant", input="go", mode="ultra")
    task_id = api.create(request, config=sample_config, engine=worker).task_id
    assert started.wait(30)
    api.cancel(task_id, engine=worker)
    deadline = time.monotonic() + 60
    while (status := api.status(task_id, engine=worker)).state is not TaskState.cancelled:
        assert time.monotonic() < deadline, status.state
        time.sleep(0.1)
    time.sleep(5)  # the step in progress ends, and nothing follows it
    assert not (pairs_dir / f"{task_id}.mode.json").exists()
