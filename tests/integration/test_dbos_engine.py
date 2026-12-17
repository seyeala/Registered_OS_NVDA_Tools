"""WP6: worker in-process on a temporary SQLite file runs a task to completion.

With ``$AGENT_RT_TEST_DATABASE_URL`` set, the same tests run on a fresh Postgres database;
with ``ENGINE=temporal`` they run on the Temporal engine (see tests/conftest.py).
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest

from agent_runtime import api, engine, modes
from agent_runtime.contracts import RuntimeConfig, TaskEngine, TaskRequest, TaskState
from agent_runtime.engine.dbos_engine import map_state
from tests.conftest import ENGINE_UNDER_TEST, engine_class


@pytest.fixture
def worker(sample_config: RuntimeConfig, system_database_url: str) -> Iterator[TaskEngine]:
    eng = engine.create(sample_config, system_database_url, name=ENGINE_UNDER_TEST)
    assert isinstance(eng, engine_class())
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()  # type: ignore[attr-defined]


def wait_for(eng: TaskEngine, task_id: str, timeout: float = 60) -> TaskState:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        state = eng.status(task_id).state
        if state not in (TaskState.queued, TaskState.running):
            return state
        time.sleep(0.2)
    raise AssertionError(f"task {task_id} still {state} after {timeout}s")


def test_submit_and_complete(worker: TaskEngine, sample_config: RuntimeConfig) -> None:
    request = TaskRequest(agent="demo.assistant", input="count these words")
    created = api.create(request, config=sample_config, engine=worker)
    assert created.state in (TaskState.queued, TaskState.running)
    assert created.mode == "standard@1"

    assert wait_for(worker, created.task_id) == TaskState.completed
    result = api.result(created.task_id, engine=worker)
    assert result.state == TaskState.completed
    assert result.output
    status = api.status(created.task_id, engine=worker)
    assert status.last_progress == "finished"
    assert status.agent == "demo.assistant"


def test_idempotency_key_returns_same_task(
    worker: TaskEngine, sample_config: RuntimeConfig
) -> None:
    request = TaskRequest(agent="demo.assistant", input="hi", idempotency_key="same")
    first = api.create(request, config=sample_config, engine=worker)
    second = api.create(request, config=sample_config, engine=worker)
    assert first.task_id == second.task_id


def test_unknown_task(worker: TaskEngine) -> None:
    with pytest.raises(KeyError):
        worker.status("no-such-task")


def submit_unreadable(eng: TaskEngine, task_id: str) -> None:
    """Submit a task whose input the worker cannot read, as a client on another contract
    version could. ``submit()`` takes only a valid ResolvedRun, so this goes around it."""
    unreadable = {"input": "x"}
    if ENGINE_UNDER_TEST == "temporal":
        from agent_runtime.engine import temporal_engine

        async def start() -> None:
            client = await eng._connect()  # type: ignore[attr-defined]
            await client.start_workflow(
                temporal_engine.WORKFLOW_NAME,
                unreadable,
                id=task_id,
                task_queue=eng.task_queue,  # type: ignore[attr-defined]
            )

        eng._run(start())  # type: ignore[attr-defined]
    else:
        from agent_runtime.engine import dbos_engine

        options = {
            "queue_name": dbos_engine.QUEUE,
            "workflow_name": dbos_engine.WORKFLOW_NAME,
            "workflow_id": task_id,
            "app_version": dbos_engine.APP_VERSION,
        }
        eng.client.enqueue(options, unreadable)  # type: ignore[attr-defined]


def test_a_task_the_worker_cannot_read_fails(worker: TaskEngine) -> None:
    """It fails at once instead of staying queued (on Temporal, a workflow task that fails is
    otherwise retried for ever)."""
    submit_unreadable(worker, "unreadable")
    deadline = time.monotonic() + 30
    while (result := worker.result("unreadable")).state in (TaskState.queued, TaskState.running):
        assert time.monotonic() < deadline, f"task still {result.state} after 30s"
        time.sleep(0.2)
    assert result.state is TaskState.failed
    assert result.output is None
    # status() reports it too, with no agent or mode, since it cannot read them.
    status = worker.status("unreadable")
    assert (status.state, status.agent, status.mode) == (TaskState.failed, "", "")
    assert status.error


def test_status_mapping() -> None:
    """DBOS's mapping; tests/unit/test_temporal_engine.py covers Temporal's."""

    class RunTimedOut(Exception): ...

    assert map_state("ENQUEUED") is TaskState.queued
    assert map_state("PENDING") is TaskState.running
    assert map_state("SUCCESS") is TaskState.completed
    assert map_state("ERROR", ValueError()) is TaskState.failed
    assert map_state("ERROR", RunTimedOut()) is TaskState.timed_out
    assert map_state("CANCELLED") is TaskState.cancelled
    assert map_state("MAX_RECOVERY_ATTEMPTS_EXCEEDED") is TaskState.reconciliation_required


def test_override_not_allowed(sample_config: RuntimeConfig) -> None:
    from agent_runtime.contracts import ConfigError

    with pytest.raises(ConfigError, match="does not allow overriding"):
        modes.resolve(
            TaskRequest(agent="demo.assistant", input="x", overrides={"x": 1}), sample_config
        )
