"""WP1: every contract model round-trips through JSON and rejects one invalid example."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from pydantic import BaseModel, ValidationError

from agent_runtime.contracts import (
    AciSettings,
    AgentDef,
    AgentRecord,
    ArtifactRef,
    ContextSettings,
    GateCheck,
    GateSettings,
    ModeDef,
    ModelEntry,
    MoreRule,
    PairSide,
    PendingApproval,
    ProviderProfile,
    ResolvedRun,
    RunRecord,
    RuntimeConfig,
    SkillDef,
    StepDef,
    TaskRequest,
    TaskResult,
    TaskState,
    TaskStatus,
    ToolEntry,
    WorkspaceInfo,
    WorkspaceJobHandle,
    WorkspaceJobKind,
    WorkspaceJobRequest,
    WorkspaceJobStatus,
    WorkspaceProfile,
)

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
AGENT = AgentDef(id="demo.assistant", instructions="Be brief.", model_profile="test/chat")
MODE = ModeDef(id="standard", pattern="single")
JOB_KIND = WorkspaceJobKind(name="report", effects="read", cancellation="verified")
HANDLE = WorkspaceJobHandle(
    workspace="ws.example", job_id="j1", parent_task_id="t1", kind="report", idempotency_key="k"
)

VALID: list[BaseModel] = [
    TaskRequest(agent="demo.assistant", input="hi", overrides={"a": 1}, idempotency_key="k"),
    TaskStatus(
        task_id="t1",
        state=TaskState.running,
        agent="demo.assistant",
        mode="standard@1",
        created_at=NOW,
        updated_at=NOW,
        last_progress="step 1",
    ),
    TaskStatus(
        task_id="t2",
        state=TaskState.waiting,
        agent="demo.scribe",
        mode="standard@1",
        created_at=NOW,
        updated_at=NOW,
        pending_approvals=[
            PendingApproval(tool_call_id="c1", tool_name="save_note", args={"text": "hi"})
        ],
    ),
    PendingApproval(tool_call_id="c1", tool_name="save_note"),
    TaskResult(task_id="t1", state=TaskState.completed, output="done", usage={"requests": 2}),
    AgentRecord(
        agent="demo.assistant",
        model="openai:chat-model",
        reported=["chat-model-2026-01"],
        settings={"temperature": 0.0, "seed": 7},
    ),
    RunRecord(mode="standard@1", pattern="single", agents=[]),
    ModelEntry(id_env="NVIDIA_CHAT_MODEL", capabilities=["chat"]),
    ContextSettings(mask_after=3, notes=True),
    AciSettings(root_env="WORKSPACE_ROOT", check=["make", "lint"], max_lines=50),
    GateCheck(id="tests", command=["pytest", "-q"], timeout_seconds=120),
    GateSettings(
        checks=[GateCheck(id="schema", call="pkg.checks:schema_ok")],
        checker="demo.checker",
        checklist=["cites sources"],
        max_retries=1,
        commit="pkg.commits:publish",
        cwd_env="WORKSPACE_ROOT",
    ),
    ModeDef(id="verify", pattern="execute_verify", gate=GateSettings(), escalation="ask"),
    MoreRule(field="page.next", argument="cursor"),
    PairSide(id="t1", side="single"),
    SkillDef(id="report-style", description="How to write a report.", path="skills/report-style"),
    StepDef(id="draft.1", agent="demo.writer", goal="Draft it.", budgets={"request_limit": 4},
            gate=GateSettings(checker="demo.checker")),
    ModeDef(id="flow", pattern="workflow", steps=[StepDef(id="a", agent="demo.writer")]),
    ProviderProfile(
        id="nvidia-catalog",
        adapter="openai-compatible",
        base_url_env="NVIDIA_BASE_URL",
        credential_ref="env://NVIDIA_API_KEY",
        access_class="prototype",
        models=[ModelEntry(id_env="NVIDIA_CHAT_MODEL", capabilities=["chat"])],
        temperature=0.0,
        seed=7,
    ),
    ToolEntry(id="demo.word_count", kind="python", target="m:f", effects="read", status="enabled"),
    ToolEntry(
        id="nvidia.rerank",
        kind="nvidia-rerank",
        endpoint_env="NVIDIA_RERANK_URL",
        model_env="NVIDIA_RERANK_MODEL",
        credential_ref="env://NVIDIA_API_KEY",
        effects="read",
    ),
    AGENT,
    MODE,
    ResolvedRun(agent=AGENT, mode=MODE, params={"x": 1}, input="hi"),
    ResolvedRun(agent=AGENT, mode=MODE, params={}, input="hi", max_minutes=5),
    RuntimeConfig(
        providers={}, tools={}, agents={"demo.assistant": AGENT}, modes={"standard@1": MODE}
    ),
    WorkspaceProfile(
        id="ws.example", adapter="pkg.module:factory", credential_ref="env://WS_TOKEN"
    ),
    JOB_KIND,
    WorkspaceInfo(workspace="ws.example", interface_version=1, job_kinds=[JOB_KIND]),
    WorkspaceJobRequest(
        parent_task_id="t1", idempotency_key="k", kind="report", input={"n": 1}
    ),
    HANDLE,
    WorkspaceJobStatus(
        handle=HANDLE, state=TaskState.waiting, native_state="AwaitingApproval", updated_at=NOW
    ),
    ArtifactRef(ref="j1/out.txt", name="out.txt", size_bytes=3, digest="sha256:abc"),
]

INVALID: list[tuple[type[BaseModel], dict]] = [
    (TaskRequest, {"input": "missing agent"}),
    (TaskStatus, {"task_id": "t", "state": "sleeping", "agent": "a", "mode": "m",
                  "created_at": NOW, "updated_at": NOW}),
    (TaskResult, {"task_id": "t", "state": "completed", "usage": {"requests": "many"}}),
    (PendingApproval, {"tool_call_id": "c1", "args": {}}),
    (ModelEntry, {"capabilities": "chat"}),
    (ContextSettings, {"mask_after": 0}),
    (ContextSettings, {"mask_afer": 3}),  # a misspelt setting is refused, not ignored
    (AciSettings, {"root_env": "R", "max_lines": 0}),
    (AciSettings, {"root": "/srv"}),  # root_env is required; a literal root is not a setting
    (GateCheck, {"id": "c"}),  # a check needs a command or a call
    (GateCheck, {"id": "c", "command": ["true"], "call": "pkg.m:f"}),  # not both
    (GateCheck, {"id": "c", "call": "pkg.m"}),  # a call is "pkg.module:function"
    (GateSettings, {"max_retries": -1}),
    (GateSettings, {"commit": "not a callable"}),
    (GateSettings, {"escalation": "ask"}),  # a mode setting (WP23), not a gate setting
    (ModeDef, {"id": "m", "pattern": "execute_verify", "escalation": "yes"}),
    (ProviderProfile, {"id": "p", "adapter": "x", "access_class": "local", "temperature": -1}),
    (RunRecord, {"pattern": "single"}),  # names its mode
    (AgentRecord, {"agent": "a", "reported": "one"}),  # names its model; reported is a list
    (PairSide, {"id": "t1", "side": "both"}),
    (MoreRule, {"field": "next_page"}),  # both names are needed
    (SkillDef, {"id": "s", "path": "skills/s"}),  # a skill needs a description
    (StepDef, {"id": "a b", "agent": "x"}),  # ids are [A-Za-z0-9_.-]
    (StepDef, {"id": "a", "agent": "x", "schema": "s"}),  # the agent's output_schema is the schema
    (ProviderProfile, {"id": "p", "adapter": "x", "access_class": "free"}),
    (ToolEntry, {"id": "t", "kind": "rest", "effects": "read"}),
    (AgentDef, {"id": "a", "model_profile": "p/chat"}),
    (ModeDef, {"id": "m", "pattern": "single", "budgets": {"tokens": "lots"}}),
    (ResolvedRun, {"agent": {"id": "a"}, "mode": MODE.model_dump(), "params": {}, "input": "x"}),
    (RuntimeConfig, {"providers": {}, "tools": {}, "agents": {}}),
    (WorkspaceProfile, {"id": "ws"}),
    (WorkspaceJobKind, {"name": "report", "effects": "read", "cancellation": "maybe"}),
    (WorkspaceInfo, {"workspace": "ws", "job_kinds": []}),
    (WorkspaceJobRequest, {"parent_task_id": "t1", "idempotency_key": "", "kind": "report"}),
    (WorkspaceJobHandle, {"workspace": "ws", "job_id": "j1", "kind": "report"}),
    (WorkspaceJobStatus, {"handle": HANDLE.model_dump(), "state": "paused",
                          "native_state": "Paused", "updated_at": NOW}),
    (ArtifactRef, {"ref": "j1/out.txt", "size_bytes": "big"}),
]


@pytest.mark.parametrize("model", VALID, ids=lambda m: type(m).__name__)
def test_round_trip(model: BaseModel) -> None:
    again = type(model).model_validate_json(model.model_dump_json())
    assert again == model


@pytest.mark.parametrize("cls,data", INVALID, ids=lambda x: getattr(x, "__name__", ""))
def test_rejects_invalid(cls: type[BaseModel], data: dict) -> None:
    with pytest.raises(ValidationError):
        cls.model_validate(data)


def test_every_model_is_covered() -> None:
    import agent_runtime.contracts as c

    models = {
        name for name in c.__all__
        if isinstance(getattr(c, name), type) and issubclass(getattr(c, name), BaseModel)
    }
    assert {type(m).__name__ for m in VALID} == models
    assert {cls.__name__ for cls, _ in INVALID} == models


def test_task_states_match_build_plan() -> None:
    assert [s.value for s in TaskState] == [
        "queued", "running", "waiting", "completed", "failed",
        "cancelled", "timed_out", "reconciliation_required",
    ]
