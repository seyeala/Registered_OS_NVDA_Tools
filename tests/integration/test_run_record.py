"""WP25: a task's run record through the engine (DBOS in-process; Temporal with ENGINE=temporal).

The "live" model is Pydantic AI's OpenAI chat model class, the one real providers use, talking
to a fake OpenAI-compatible server through an in-memory HTTP transport: no network. The server
answers with a model name that differs from the configured one, as providers often do (a dated
snapshot of an alias), and records each request body.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider

from agent_runtime import api, models
from agent_runtime.contracts import (
    AgentDef,
    AgentRecord,
    ModeDef,
    ModelEntry,
    ProviderProfile,
    RunRecord,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskResult,
    TaskState,
)
from tests.integration.test_modes_engine import start_worker

CONFIGURED = "chat-model"
REPORTED = "vendor/chat-model-2026-07-01"
BODIES: list[dict[str, Any]] = []


def _server(request: httpx2.Request) -> httpx2.Response:
    body = json.loads(request.content)
    BODIES.append(body)
    return httpx2.Response(
        200,
        json={
            "id": f"chatcmpl-{len(BODIES)}",
            "object": "chat.completion",
            "created": 1767225600,
            "model": REPORTED,
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "the answer"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        },
    )


@models.register("wp25-openai")
def _fake_openai(provider: ProviderProfile, entry: ModelEntry) -> OpenAIChatModel:
    client = httpx2.AsyncClient(transport=httpx2.MockTransport(_server))
    openai = OpenAIProvider(
        base_url="http://fake-openai.invalid/v1", api_key="k", http_client=client
    )
    return OpenAIChatModel(
        models.model_name(entry), provider=openai, settings=models.request_settings(provider)
    )


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[tuple[TaskEngine, RuntimeConfig]]:
    cfg = sample_config.model_copy(deep=True)
    cfg.providers["live"] = ProviderProfile(
        id="live",
        adapter="wp25-openai",
        access_class="metered",
        models=[ModelEntry(id=CONFIGURED, capabilities=["chat"])],
        temperature=0.2,
        seed=11,
    )
    cfg.agents["test.live"] = AgentDef(
        id="test.live", instructions="Answer.", model_profile="live/chat"
    )
    # Its one request is over the limit, so the task fails after its agent started.
    starved = ModeDef(
        id="starved", pattern="single", budgets={"request_limit": 0}, status="enabled"
    )
    cfg.modes["starved@1"] = starved
    BODIES.clear()
    for eng in start_worker(cfg, tmp_path):
        yield eng, cfg
    BODIES.clear()


def _finish(eng: TaskEngine, cfg: RuntimeConfig, mode: str) -> TaskResult:
    request = TaskRequest(agent="test.live", input="What is it?", mode=mode)
    task_id = api.create(request, config=cfg, engine=eng).task_id
    deadline = time.monotonic() + 60
    while api.status(task_id, engine=eng).state in (TaskState.queued, TaskState.running):
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return api.result(task_id, engine=eng)


def test_a_live_runs_record_names_the_reported_model_and_settings(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    result = _finish(eng, cfg, "standard")
    assert result.state is TaskState.completed
    assert result.output == "the answer"
    assert result.record == RunRecord(
        mode="standard@1",
        pattern="single",
        agents=[
            AgentRecord(
                agent="test.live",
                model=f"openai:{CONFIGURED}",
                reported=[REPORTED],
                settings={"temperature": 0.2, "seed": 11},
            )
        ],
    )
    # The settings the record names are the ones the request carried.
    (body,) = BODIES
    assert (body["model"], body["temperature"], body["seed"]) == (CONFIGURED, 0.2, 11)


def test_a_failed_task_has_a_record_too(worker: tuple[TaskEngine, RuntimeConfig]) -> None:
    eng, cfg = worker
    result = _finish(eng, cfg, "starved")
    assert result.state is TaskState.failed
    assert result.record is not None
    assert result.record.mode == "starved@1"
    (agent,) = result.record.agents
    assert (agent.agent, agent.reported, agent.settings["seed"]) == ("test.live", [], 11)
    assert BODIES == []  # the limit stopped it before any request
