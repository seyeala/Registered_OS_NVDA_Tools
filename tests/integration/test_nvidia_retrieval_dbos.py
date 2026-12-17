"""WP16: the NVIDIA retrieval tools inside a durable task (DBOS engine, worker in-process).

The endpoints are the in-process fake of tests/fake_nim.py. A call is network I/O, so the
loader checkpoints it: each call is a DBOS step named after its entry, recorded with its
result, or with the ``ToolFailed`` the model was given, and a task run again from a later
step does not call the endpoint again.

With ``$AGENT_RT_TEST_DATABASE_URL`` set, the same tests run on a fresh Postgres database.
"""

from __future__ import annotations

import time
from collections.abc import Iterator

import pytest
from dbos import DBOS
from pydantic_ai import ToolFailed
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import api, engine, models
from agent_runtime.contracts import (
    AgentDef,
    ModelEntry,
    ProviderProfile,
    RuntimeConfig,
    TaskRequest,
    TaskState,
    TaskStatus,
)
from agent_runtime.engine.dbos_engine import DBOSEngine
from tests.fake_nim import ANSWER, PASSAGES, QUESTION, RERANK_PATH, FakeNim, Reply

STEP = "tool:agent_runtime.tools.nvidia_retrieval.{kind}[{id}]"


def researcher(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
    """Searches, then reranks, then reports each tool's outcome and first result."""
    returns = [p for m in messages for p in m.parts if isinstance(p, ToolReturnPart)]
    args = {"query": QUESTION, "passages": PASSAGES}
    if not returns:
        return ModelResponse(parts=[ToolCallPart("nvidia_semantic_search", args, "search-1")])
    if len(returns) == 1:
        return ModelResponse(parts=[ToolCallPart("nvidia_rerank", args, "rerank-1")])
    report = [
        f"{r.tool_name} {r.outcome}: "
        + (str(r.content[0]["index"]) if r.outcome == "success" else str(r.content))
        for r in returns
    ]
    return ModelResponse(parts=[TextPart(" | ".join(report))])


@models.register("wp16-script")
def _script(provider: ProviderProfile, entry: ModelEntry) -> FunctionModel:
    return FunctionModel(researcher)


@pytest.fixture
def cfg(sample_config: RuntimeConfig) -> RuntimeConfig:
    """The sample's NVIDIA entries, enabled, used by a scripted agent."""
    provider = ProviderProfile(
        id="wp16",
        adapter="wp16-script",
        access_class="local",
        models=[ModelEntry(id="researcher", capabilities=["chat"])],
    )
    tool_ids = ["nvidia.semantic_search", "nvidia.rerank"]
    agent = AgentDef(
        id="test.researcher", instructions="Research.", model_profile="wp16/chat", tools=tool_ids
    )
    return RuntimeConfig(
        providers={provider.id: provider},
        tools={
            t: sample_config.tools[t].model_copy(update={"status": "enabled"}) for t in tool_ids
        },
        agents={agent.id: agent},
        modes={"standard@1": sample_config.modes["standard@1"]},
    )


@pytest.fixture
def worker(cfg: RuntimeConfig, nim: FakeNim, system_database_url: str) -> Iterator[DBOSEngine]:
    eng = engine.create(cfg, system_database_url, name="dbos")
    assert isinstance(eng, DBOSEngine)
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()


def run(eng: DBOSEngine, cfg: RuntimeConfig) -> tuple[str, TaskStatus]:
    task_id = api.create(TaskRequest(agent="test.researcher", input="go"), config=cfg,
                         engine=eng).task_id
    deadline = time.monotonic() + 60
    while (status := eng.status(task_id)).state in (TaskState.queued, TaskState.running):
        assert time.monotonic() < deadline, f"task {task_id}: still {status}"
        time.sleep(0.1)
    return task_id, status


def tool_steps(task_id: str) -> dict[str, dict]:
    return {
        s["function_name"]: dict(s)
        for s in DBOS.list_workflow_steps(task_id)
        if s["function_name"].startswith("tool:")
    }


def test_tool_calls_are_recorded_steps(
    worker: DBOSEngine, cfg: RuntimeConfig, nim: FakeNim
) -> None:
    task_id, status = run(worker, cfg)

    assert status.state is TaskState.completed
    output = api.result(task_id, engine=worker).output
    assert output == (
        f"nvidia_semantic_search success: {ANSWER} | nvidia_rerank success: {ANSWER}"
    )
    steps = tool_steps(task_id)
    search = STEP.format(kind="nvidia-embedding", id="nvidia.semantic_search")
    rerank = STEP.format(kind="nvidia-rerank", id="nvidia.rerank")
    assert set(steps) == {search, rerank}
    assert steps[rerank]["output"][0]["index"] == ANSWER
    assert len(nim.requests) == 3  # two embedding requests, one rerank request


def test_tool_failure_in_a_step_reaches_the_model(
    worker: DBOSEngine, cfg: RuntimeConfig, nim: FakeNim
) -> None:
    nim.replies.extend([
        Reply(body={"data": [{"index": 0, "embedding": [1.0, 0.0]}]}),  # the query
        Reply(503, {"detail": "Function is not ready"}),  # the passages
        Reply(401, {"title": "Unauthorized", "detail": "Authentication failed"}),  # rerank
    ])
    task_id, status = run(worker, cfg)

    assert status.state is TaskState.completed
    assert api.result(task_id, engine=worker).output == (
        "nvidia_semantic_search failed: nvidia_semantic_search: the endpoint answered "
        "HTTP 503 Service Unavailable: Function is not ready | "
        "nvidia_rerank failed: nvidia_rerank: the endpoint answered HTTP 401 Unauthorized: "
        "Authentication failed"
    )
    rerank = tool_steps(task_id)[STEP.format(kind="nvidia-rerank", id="nvidia.rerank")]
    assert isinstance(rerank["error"], ToolFailed)


def test_recovered_task_does_not_call_the_endpoints_again(
    worker: DBOSEngine, cfg: RuntimeConfig, nim: FakeNim
) -> None:
    """Run again from a later step, as recovery does, a task replays the recorded tool
    results instead of sending the requests again."""
    task_id, status = run(worker, cfg)
    assert status.state is TaskState.completed
    output = api.result(task_id, engine=worker).output
    sent = len(nim.requests)
    steps = {s["function_name"]: s["function_id"] for s in DBOS.list_workflow_steps(task_id)}
    rerank_step = steps[STEP.format(kind="nvidia-rerank", id="nvidia.rerank")]

    # From the step after the rerank call: both tool calls come from the record.
    assert DBOS.fork_workflow(task_id, rerank_step + 1).get_result()["output"] == output
    assert len(nim.requests) == sent
    # From the rerank call itself: it runs again (the control for the check above).
    assert DBOS.fork_workflow(task_id, rerank_step).get_result()["output"] == output
    assert [r.path for r in nim.requests[sent:]] == [RERANK_PATH]
