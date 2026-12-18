"""WP21: structured outputs through the engine (DBOS in-process; Temporal with ENGINE=temporal).

Agent ``test.reporter`` (script ``reporter`` in tests/scripted_models.py) names an output
schema. A valid object reaches ``api.result`` as JSON; an object that never matches the schema
fails the task with the schema error, after Pydantic AI has sent it back to the model once.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from agent_runtime import api
from agent_runtime.contracts import (
    AgentDef,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskState,
    TaskStatus,
)
from tests import scripted_models
from tests.integration.test_modes_engine import start_worker


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[tuple[TaskEngine, RuntimeConfig]]:
    cfg = scripted_models.scripted_config(sample_config)
    reporter = AgentDef(
        id="test.reporter",
        instructions="Follow the script.",
        model_profile="scripted/reporter",
        output_schema="report.json",
    )
    cfg.agents[reporter.id] = reporter
    cfg.output_schemas[reporter.id] = scripted_models.REPORT_SCHEMA  # as config.load does
    scripted_models.CALLS.clear()
    for eng in start_worker(cfg, tmp_path):
        yield eng, cfg
    scripted_models.CALLS.clear()


def _finish(eng: TaskEngine, cfg: RuntimeConfig, text: str) -> tuple[str, TaskStatus]:
    request = TaskRequest(agent="test.reporter", input=text, mode="standard")
    task_id = api.create(request, config=cfg, engine=eng).task_id
    deadline = time.monotonic() + 60
    while (status := api.status(task_id, engine=eng)).state in (
        TaskState.queued,
        TaskState.running,
    ):
        assert time.monotonic() < deadline, f"task {task_id} still {status.state}"
        time.sleep(0.1)
    return task_id, status


def test_a_valid_object_reaches_the_result_as_json(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    task_id, status = _finish(eng, cfg, "Report a valid result.")
    assert status.state is TaskState.completed, status.error
    result = api.result(task_id, engine=eng)
    assert result.output is not None
    assert json.loads(result.output) == {"verdict": "APPROVE", "findings": ["é works"]}
    assert scripted_models.CALLS == ["reporter"]


def test_an_invalid_object_fails_the_task_with_the_schema_error(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    _, status = _finish(eng, cfg, "Report.")
    assert status.state is TaskState.failed
    assert scripted_models.CALLS == ["reporter", "reporter"]  # sent back once, then failed
    assert status.error is not None
    assert "output retries" in status.error
    assert "'MAYBE' is not one of ['APPROVE', 'REVISE']" in status.error
    assert "'findings' is a required property" in status.error
