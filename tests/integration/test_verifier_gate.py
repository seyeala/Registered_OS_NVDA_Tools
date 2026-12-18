"""WP22: the verifier gate through the engine (DBOS in-process; Temporal with ENGINE=temporal).

Mode ``verify`` runs pattern ``execute_verify``. The executor (script ``fixer``) writes
``result v1``, then ``result v2`` when revised; the check ``tests.gate_hooks:needs_v2`` passes
from v2 on; the commit ``tests.gate_hooks:commit`` records the task id. The checker is the
scripted ``verifier`` (approves), ``strict`` (never approves) or ``escalator``.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_runtime import api
from agent_runtime.contracts import (
    AgentDef,
    GateCheck,
    GateSettings,
    ModeDef,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskState,
    TaskStatus,
)
from tests import gate_hooks, scripted_models
from tests.conftest import ENGINE_UNDER_TEST
from tests.integration.test_modes_engine import start_worker

CHECKERS = ("verifier", "strict", "escalator")


def _mode(checker: str) -> ModeDef:
    return ModeDef(
        id=f"verify-{checker}",
        pattern="execute_verify",
        gate=GateSettings(
            checks=[GateCheck(id="v2", call="tests.gate_hooks:needs_v2")],
            checker=f"test.{checker}",
            checklist=["The result cites its source."],
            max_retries=2,
            commit="tests.gate_hooks:commit",
        ),
        status="enabled",
    )


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[tuple[TaskEngine, RuntimeConfig]]:
    cfg = scripted_models.scripted_config(sample_config)
    for script in ("fixer", *CHECKERS):
        agent_id = f"test.{script}"
        cfg.agents[agent_id] = AgentDef(
            id=agent_id, instructions="Follow the script.", model_profile=f"scripted/{script}"
        )
    for checker in CHECKERS:
        mode = _mode(checker)
        cfg.modes[f"{mode.id}@{mode.version}"] = mode
    scripted_models.CALLS.clear()
    gate_hooks.reset()
    for eng in start_worker(cfg, tmp_path):
        yield eng, cfg
    scripted_models.CALLS.clear()
    gate_hooks.reset()


def _finish(eng: TaskEngine, cfg: RuntimeConfig, checker: str) -> tuple[str, TaskStatus]:
    request = TaskRequest(agent="test.fixer", input="Write it.", mode=f"verify-{checker}")
    task_id = api.create(request, config=cfg, engine=eng).task_id
    deadline = time.monotonic() + 60
    while (status := api.status(task_id, engine=eng)).state in (
        TaskState.queued,
        TaskState.running,
    ):
        assert time.monotonic() < deadline, f"task {task_id} still {status.state}"
        time.sleep(0.1)
    return task_id, status


def test_a_failed_check_is_fixed_then_committed_once(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    task_id, status = _finish(eng, cfg, "verifier")
    assert status.state is TaskState.completed, status.error
    assert api.result(task_id, engine=eng).output == "result v2"
    assert gate_hooks.CHECKED == ["result v1", "result v2"]
    assert scripted_models.CALLS == ["fixer", "fixer", "verifier"]
    assert gate_hooks.COMMITS == [task_id]
    if ENGINE_UNDER_TEST == "dbos":  # each check and the commit is a recorded step
        steps = eng.client.list_workflow_steps(task_id)  # type: ignore[attr-defined]
        gate_steps = [s["output"] for s in steps if s["function_name"] == "gate_step"]
        assert gate_steps == [
            {"passed": False, "report": "v1 is not accepted"},
            {"passed": True, "report": "version accepted"},
            {},
        ]


def test_a_checker_that_never_approves_fails_the_task_with_its_findings(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    _, status = _finish(eng, cfg, "strict")
    assert status.state is TaskState.failed
    assert status.error is not None
    assert status.error.startswith("GateFailed: ")
    assert "did not approve after 2 retries" in status.error
    assert scripted_models.FINDING in status.error
    # v1 fails the check; v2 and v3 pass it and are rejected by the checker.
    assert scripted_models.CALLS == ["fixer", "fixer", "strict", "fixer", "strict"]
    assert gate_hooks.COMMITS == []


def test_escalate_fails_the_task_without_a_commit(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    _, status = _finish(eng, cfg, "escalator")
    assert status.state is TaskState.failed
    assert status.error is not None
    assert "escalated" in status.error
    assert scripted_models.FINDING in status.error
    assert gate_hooks.COMMITS == []
