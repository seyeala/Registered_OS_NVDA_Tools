"""WP24: pattern ``workflow`` through the engine (DBOS in-process; Temporal with ENGINE=temporal).

Agents ``test.step1`` and ``test.step2`` run the script ``stepper`` with ``STEP_SCHEMA`` as their
output schema, the hand-off schema of their step; ``test.step3`` runs ``stepper`` with text
output. A clean three-step run hands off ``{"step": 1}`` and ``{"step": 2}`` and ends with
``done after 2``. ``test.misfit`` hands off an object the schema refuses.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_runtime import api
from agent_runtime.contracts import (
    AgentDef,
    ModeDef,
    RuntimeConfig,
    StepDef,
    TaskEngine,
    TaskRequest,
    TaskState,
    TaskStatus,
)
from tests import scripted_models
from tests.integration.test_modes_engine import start_worker
from tests.integration.test_verifier_gate import _settled, _until


def _flow(
    mode_id: str,
    *agents: str,
    budgets: dict[str, dict[str, float]] | None = None,
    mode_budgets: dict[str, float] | None = None,
) -> ModeDef:
    budgets = budgets or {}
    steps = [
        StepDef(id=f"s{i}", agent=agent, goal=f"Do part {i}.", budgets=budgets.get(f"s{i}", {}))
        for i, agent in enumerate(agents, 1)
    ]
    return ModeDef(
        id=mode_id, pattern="workflow", steps=steps, budgets=mode_budgets or {}, status="enabled"
    )


MODES = [
    _flow("three", "test.step1", "test.step2", "test.step3"),
    _flow("misfit", "test.misfit", "test.step2", "test.step3"),
    # The task may make one request; each step may make one of its own: three in all.
    _flow(
        "per-step",
        "test.step1",
        "test.step2",
        "test.step3",
        budgets={s: {"request_limit": 1} for s in ("s1", "s2", "s3")},
        mode_budgets={"request_limit": 1},
    ),
    _flow(
        "starved",
        "test.step1",
        "test.step2",
        "test.step3",
        budgets={"s2": {"request_limit": 0}},
    ),
]


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[tuple[TaskEngine, RuntimeConfig]]:
    cfg = scripted_models.scripted_config(sample_config)
    for agent_id, script, schema in (
        ("test.step1", "stepper", True),
        ("test.step2", "stepper", True),
        ("test.step3", "stepper", False),
        ("test.misfit", "misfit", True),
    ):
        cfg.agents[agent_id] = AgentDef(
            id=agent_id,
            instructions="Follow the script.",
            model_profile=f"scripted/{script}",
            output_schema="step.json" if schema else None,
        )
        if schema:  # as config.load does
            cfg.output_schemas[agent_id] = copy.deepcopy(scripted_models.STEP_SCHEMA)
    for mode in MODES:
        cfg.modes[f"{mode.id}@{mode.version}"] = mode
    scripted_models.CALLS.clear()
    scripted_models.PROMPTS.clear()
    for eng in start_worker(cfg, tmp_path):
        yield eng, cfg
    scripted_models.CALLS.clear()
    scripted_models.PROMPTS.clear()


def _finish(eng: TaskEngine, cfg: RuntimeConfig, mode: str) -> tuple[str, TaskStatus]:
    request = TaskRequest(agent="test.step3", input="Write it.", mode=mode)
    task_id = api.create(request, config=cfg, engine=eng).task_id
    return task_id, _until(eng, task_id, _settled)


def test_three_steps_run_end_to_end(worker: tuple[TaskEngine, RuntimeConfig]) -> None:
    eng, cfg = worker
    task_id, status = _finish(eng, cfg, "three")
    assert status.state is TaskState.completed, status.error
    result = api.result(task_id, engine=eng)
    assert result.output == "done after 2"
    assert result.usage["requests"] == 3
    assert len(scripted_models.PROMPTS) == 3
    assert '{"step": 2}' in scripted_models.PROMPTS[2]


def test_a_bad_hand_off_fails_the_task_naming_its_step(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    _, status = _finish(eng, cfg, "misfit")
    assert status.state is TaskState.failed
    assert status.error is not None
    assert "step 1 of 3 's1' (agent 'test.misfit') failed" in status.error
    assert "stepper" not in scripted_models.CALLS  # steps 2 and 3 never ran


def test_per_step_budgets_are_enforced_separately(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    task_id, status = _finish(eng, cfg, "per-step")
    assert status.state is TaskState.completed, status.error
    assert api.result(task_id, engine=eng).usage["requests"] == 3

    _, status = _finish(eng, cfg, "starved")
    assert status.state is TaskState.failed
    assert status.error is not None
    assert "step 2 of 3 's2' (agent 'test.step2')" in status.error
    assert "request_limit" in status.error
