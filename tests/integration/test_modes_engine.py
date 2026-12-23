"""WP11: standard and pro through the DBOS engine, in-process on a temporary SQLite file
(with ``ENGINE=temporal``: through the Temporal engine, see tests/conftest.py).

The first test uses the sample configuration (TestModel agents with the demo tools). The
others use scripted FunctionModel agents (tests/scripted_models.py) under the same agent ids,
with the sample modes, so the effect of each override can be asserted exactly.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_runtime import api, engine
from agent_runtime.contracts import (
    ConfigError,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskResult,
    TaskState,
    TaskStatus,
)
from tests import scripted_models
from tests.conftest import ENGINE_UNDER_TEST, engine_class


def start_worker(cfg: RuntimeConfig, tmp_path: Path) -> Iterator[TaskEngine]:
    eng = engine.create(cfg, f"sqlite:///{tmp_path / 'sys.sqlite'}", name=ENGINE_UNDER_TEST)
    assert isinstance(eng, engine_class())
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()  # type: ignore[attr-defined]


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[TaskEngine]:
    yield from start_worker(sample_config, tmp_path)


@pytest.fixture
def scripted(sample_config: RuntimeConfig) -> RuntimeConfig:
    return scripted_models.scripted_config(sample_config)


@pytest.fixture
def scripted_worker(
    scripted: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[TaskEngine]:
    scripted_models.CALLS.clear()
    yield from start_worker(scripted, tmp_path)
    scripted_models.CALLS.clear()


def run_task(
    eng: TaskEngine, cfg: RuntimeConfig, mode: str, timeout: float = 60, **overrides: Any
) -> tuple[TaskStatus, TaskResult]:
    request = TaskRequest(
        agent="demo.assistant", input="Explain durable execution.", mode=mode, overrides=overrides
    )
    task_id = api.create(request, config=cfg, engine=eng).task_id
    deadline = time.monotonic() + timeout
    while (status := api.status(task_id, engine=eng)).state in (
        TaskState.queued,
        TaskState.running,
    ):
        assert time.monotonic() < deadline, f"task {task_id} still {status.state}"
        time.sleep(0.1)
    assert status.state is TaskState.completed, status.error
    return status, api.result(task_id, engine=eng)


def test_same_input_under_standard_and_pro(worker: TaskEngine, sample_config: RuntimeConfig):
    standard_status, standard = run_task(worker, sample_config, "standard")
    pro_status, pro = run_task(worker, sample_config, "pro")

    assert standard_status.mode == "standard@1"
    assert pro_status.mode == "pro@1"
    assert standard.output and pro.output
    # Both report usage; pro's covers the planner, executor and reviewer runs.
    assert standard.usage["requests"] >= 1
    assert pro.usage["requests"] >= standard.usage["requests"] + 2
    assert set(pro.usage) >= {"requests", "tool_calls", "input_tokens", "output_tokens"}


def test_ultra_with_python_and_mcp_tools(worker: TaskEngine, sample_config: RuntimeConfig):
    """The test model plans one lookup and the worker calls every tool, so nothing is flagged."""
    status, result = run_task(worker, sample_config, "ultra")
    assert status.mode == "ultra@1"
    assert "word_count" in (result.output or "")
    assert result.record is not None
    assert [a.agent for a in result.record.agents] == ["demo.lookup_planner", "demo.assistant"]


def test_pro_runs_every_role_and_counts_their_usage(
    scripted_worker: TaskEngine, scripted: RuntimeConfig
) -> None:
    _, standard = run_task(scripted_worker, scripted, "standard")
    assert standard.output == "draft v1"
    assert standard.usage["requests"] == 1
    assert scripted_models.CALLS == ["writer"]

    scripted_models.CALLS.clear()
    status, pro = run_task(scripted_worker, scripted, "pro@1")
    assert status.mode == "pro@1"
    assert pro.output == "draft v2"  # one revision (roles.reviewer.rounds: 1), not yet approved
    assert scripted_models.CALLS == ["planner", "writer", "picky", "writer", "picky"]
    assert pro.usage["requests"] == 5  # planner 1 + executor 2 + reviewer 2


@pytest.mark.parametrize(
    "overrides,output,calls",
    [
        (
            {"review_rounds": 2},
            "draft v3",
            ["planner", "writer", "picky", "writer", "picky", "writer", "picky"],
        ),
        ({"roles.reviewer.agent": "test.approver"}, "draft v1", ["planner", "writer", "approver"]),
    ],
    ids=["review_rounds", "reviewer_agent"],
)
def test_allowed_override_changes_behaviour(
    scripted_worker: TaskEngine,
    scripted: RuntimeConfig,
    overrides: dict[str, Any],
    output: str,
    calls: list[str],
) -> None:
    status, result = run_task(scripted_worker, scripted, "pro", **overrides)
    assert status.mode == "pro@1"
    assert result.output == output
    assert scripted_models.CALLS == calls
    assert result.usage["requests"] == len(calls)


def test_disallowed_override_is_rejected(
    scripted_worker: TaskEngine, scripted: RuntimeConfig
) -> None:
    request = TaskRequest(
        agent="demo.assistant", input="x", mode="pro", overrides={"roles.planner.agent": "x"}
    )
    with pytest.raises(ConfigError, match=r"does not allow overriding 'roles\.planner\.agent'"):
        api.create(request, config=scripted, engine=scripted_worker)
    assert scripted_models.CALLS == []


@pytest.mark.parametrize(
    "mode,overrides,error",
    [
        ("pro", {"review_rounds": 99}, r"review_rounds 99 is more than mode 'pro@1' allows"),
        ("pro", {"review_rounds": "lots"}, r"review_rounds must be a whole number >= 0"),
        ("typo", {}, r"unknown pattern 'singel'; valid patterns: \["),
    ],
    ids=["above_max_rounds", "not_a_number", "unknown_pattern"],
)
def test_a_task_its_pattern_cannot_run_is_refused_at_submission(
    scripted_worker: TaskEngine,
    scripted: RuntimeConfig,
    mode: str,
    overrides: dict[str, Any],
    error: str,
) -> None:
    """Not queued to fail on the worker: nothing is stored, so the idempotency key stays free
    for the corrected request."""
    typo = scripted.mode("standard").model_copy(update={"id": "typo", "pattern": "singel"})
    cfg = scripted.model_copy(update={"modes": scripted.modes | {"typo@1": typo}})
    request = TaskRequest(
        agent="demo.assistant", input="x", mode=mode, overrides=overrides, idempotency_key="k1"
    )
    with pytest.raises(ConfigError, match=error):
        api.create(request, config=cfg, engine=scripted_worker)
    with pytest.raises(KeyError):
        api.status(api.task_id_for(request), engine=scripted_worker)

    fixed = request.model_copy(update={"mode": "pro", "overrides": {"review_rounds": 0}})
    task_id = api.create(fixed, config=cfg, engine=scripted_worker).task_id
    assert task_id == api.task_id_for(request)  # the same key, and a new task
    deadline = time.monotonic() + 60
    while (status := api.status(task_id, engine=scripted_worker)).state in (
        TaskState.queued,
        TaskState.running,
    ):
        assert time.monotonic() < deadline, f"task {task_id} still {status.state}"
        time.sleep(0.1)
    assert status.state is TaskState.completed, status.error
    assert scripted_models.CALLS == ["planner", "writer", "picky"]
