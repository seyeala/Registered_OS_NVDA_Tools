"""WP13: budgets, max_minutes and approvals through the DBOS engine, worker in-process.

Agents are scripted FunctionModels (tests/scripted_models.py):

- ``test.notary`` calls ``demo.save_note`` (``approval: always``) once, then reports what the
  tool returned, so the output shows whether the call ran or was denied.
- ``test.looper`` calls a checkpointed counting tool every turn and never answers, so only a
  budget or a time limit stops it.

With ``$AGENT_RT_TEST_DATABASE_URL`` set, the same tests run on a fresh Postgres database.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from agent_runtime import api, engine
from agent_runtime.contracts import (
    AgentDef,
    ApprovalError,
    ModeDef,
    PendingApproval,
    RuntimeConfig,
    TaskRequest,
    TaskState,
    TaskStatus,
    ToolEntry,
)
from agent_runtime.engine import dbos_engine
from agent_runtime.engine.dbos_engine import DBOSEngine, map_state
from tests import scripted_models
from tests.scripted_models import NOTE

PENDING_NOTE = PendingApproval(tool_call_id="note-1", tool_name="save_note", args={"text": NOTE})


@pytest.fixture
def notes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "notes.txt"
    monkeypatch.setenv("AGENT_RT_DEMO_NOTES", str(path))
    return path


@pytest.fixture
def counter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "counter.txt"
    monkeypatch.setenv("COUNTER_FILE", str(path))
    monkeypatch.setenv("COUNTER_SLEEP", "0")
    return path


@pytest.fixture
def cfg(sample_config: RuntimeConfig) -> RuntimeConfig:
    """Scripted agents, the sample's demo.save_note, a counting tool and a ``tight`` mode."""
    base = scripted_models.scripted_config(sample_config)
    count = ToolEntry(
        id="test.count",
        kind="python",
        target="tests.lifecycle.counter_tool:append_count",
        effects="write",
        idempotency="keyed",
        approval="never",
        status="enabled",
    )
    agents = [
        AgentDef(
            id="test.notary",
            instructions="Save the note.",
            model_profile="scripted/notary",
            tools=["demo.save_note"],
        ),
        AgentDef(
            id="test.looper",
            instructions="Count.",
            model_profile="scripted/looper",
            tools=["test.count"],
        ),
    ]
    tight = ModeDef(
        id="tight",
        pattern="single",
        budgets={"request_limit": 3},
        overridable=["budgets.request_limit", "budgets.tool_calls_limit"],
    )
    return RuntimeConfig(
        providers=base.providers,
        tools={"demo.save_note": sample_config.tools["demo.save_note"], "test.count": count},
        agents=base.agents | {a.id: a for a in agents},
        modes=base.modes | {"tight@1": tight},
    )


def start_worker(cfg: RuntimeConfig, url: str) -> Iterator[DBOSEngine]:
    eng = engine.create(cfg, url, name="dbos")
    assert isinstance(eng, DBOSEngine)
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()


@pytest.fixture
def worker(cfg: RuntimeConfig, system_database_url: str) -> Iterator[DBOSEngine]:
    scripted_models.CALLS.clear()
    yield from start_worker(cfg, system_database_url)
    scripted_models.CALLS.clear()


def wait_for(
    eng: DBOSEngine, task_id: str, check: Callable[[TaskStatus], bool], timeout: float = 60
) -> TaskStatus:
    deadline = time.monotonic() + timeout
    while not check(status := eng.status(task_id)):
        assert time.monotonic() < deadline, f"task {task_id}: still {status}"
        time.sleep(0.1)
    return status


def settled(status: TaskStatus) -> bool:
    return status.state not in (TaskState.queued, TaskState.running, TaskState.waiting)


def submit(eng: DBOSEngine, cfg: RuntimeConfig, agent: str, mode: str = "standard", **kw) -> str:
    request = TaskRequest(agent=agent, input="go", mode=mode, **kw)
    return api.create(request, config=cfg, engine=eng).task_id


def lines(path: Path) -> list[str]:
    return path.read_text().splitlines() if path.exists() else []


# -- budgets -------------------------------------------------------------------------------


def test_budget_stops_task_with_error_naming_the_limit(
    worker: DBOSEngine, cfg: RuntimeConfig, counter: Path
) -> None:
    task_id = submit(worker, cfg, "test.looper", mode="tight")
    status = wait_for(worker, task_id, settled)

    assert status.state is TaskState.failed
    assert status.error is not None
    assert status.error.startswith("UsageLimitExceeded: task budget exceeded (tight@1)")
    assert "request_limit of 3" in status.error
    result = api.result(task_id, engine=worker)
    assert result.output is None
    # What the task spent before the budget stopped it.
    assert result.usage["requests"] == 3
    assert result.usage["tool_calls"] == 3
    assert len(lines(counter)) == 3


def test_budget_override_applies_to_the_task(
    worker: DBOSEngine, cfg: RuntimeConfig, counter: Path
) -> None:
    overrides = {"budgets.tool_calls_limit": 2, "budgets.request_limit": 10}
    task_id = submit(worker, cfg, "test.looper", mode="tight", overrides=overrides)
    status = wait_for(worker, task_id, settled)

    assert status.state is TaskState.failed
    assert "tool_calls_limit of 2" in (status.error or "")
    assert api.result(task_id, engine=worker).usage["tool_calls"] == 2
    assert len(lines(counter)) == 2


def test_sample_budgets_leave_room_for_normal_tasks(
    worker: DBOSEngine, cfg: RuntimeConfig
) -> None:
    for mode in ("standard", "pro"):
        task_id = submit(worker, cfg, "demo.assistant", mode=mode)
        assert wait_for(worker, task_id, settled).state is TaskState.completed


# -- max_minutes ---------------------------------------------------------------------------


def test_max_minutes_times_the_task_out(
    worker: DBOSEngine,
    cfg: RuntimeConfig,
    counter: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # One "minute" is two seconds here; each tool call takes half a second.
    monkeypatch.setattr(dbos_engine, "SECONDS_PER_MINUTE", 2)
    monkeypatch.setenv("COUNTER_SLEEP", "0.5")
    task_id = submit(worker, cfg, "test.looper", max_minutes=1)

    status = wait_for(worker, task_id, settled, timeout=30)
    assert status.state is TaskState.timed_out
    result = api.result(task_id, engine=worker)
    assert result.state is TaskState.timed_out
    assert result.output is None

    # It stopped: at most the step running at the deadline finishes after it.
    calls = len(lines(counter))
    assert 1 <= calls < 20  # the looper would go on to the standard budget's 20 requests
    time.sleep(2)
    assert len(lines(counter)) <= calls + 1
    assert worker.status(task_id).state is TaskState.timed_out


def test_cancel_before_the_deadline_is_not_a_timeout(
    worker: DBOSEngine, cfg: RuntimeConfig, counter: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COUNTER_SLEEP", "0.5")
    task_id = submit(worker, cfg, "test.looper", max_minutes=60)
    wait_for(worker, task_id, lambda s: s.state is TaskState.running)
    assert api.cancel(task_id, engine=worker).state is TaskState.cancelled


def test_max_minutes_must_be_positive(worker: DBOSEngine, cfg: RuntimeConfig) -> None:
    from agent_runtime.contracts import ConfigError

    with pytest.raises(ConfigError, match="max_minutes must be a whole number >= 1"):
        submit(worker, cfg, "test.looper", max_minutes=0)


# -- approvals -----------------------------------------------------------------------------


def waiting(status: TaskStatus) -> bool:
    return status.state is TaskState.waiting


def test_gated_tool_runs_only_after_approval(
    worker: DBOSEngine, cfg: RuntimeConfig, notes: Path
) -> None:
    task_id = submit(worker, cfg, "test.notary")
    status = wait_for(worker, task_id, waiting)
    assert status.pending_approvals == [PENDING_NOTE]
    assert status.last_progress == "waiting for approval: save_note"
    assert api.result(task_id, engine=worker).output is None

    # Nothing happens while it waits: the tool's side effect has not happened.
    time.sleep(1)
    assert worker.status(task_id).state is TaskState.waiting
    assert not notes.exists()
    assert scripted_models.CALLS == ["notary"]

    # Decisions must name exactly the pending calls.
    unknown = r"has no pending tool call 'nope'; pending: \['note-1'\]"
    with pytest.raises(ApprovalError, match=unknown):
        api.approve(task_id, approve=["nope"], engine=worker)
    with pytest.raises(ApprovalError, match=r"undecided: \['note-1'\]"):
        api.approve(task_id, engine=worker)
    with pytest.raises(ApprovalError, match="both approved and denied"):
        api.approve(task_id, approve=["note-1"], deny=["note-1"], engine=worker)
    assert not notes.exists()

    api.approve(task_id, approve=["note-1"], engine=worker)
    status = wait_for(worker, task_id, settled)
    assert status.state is TaskState.completed
    assert status.pending_approvals == []
    assert api.result(task_id, engine=worker).output == f"save_note said: saved note: {NOTE}"
    assert [line.split("\t")[0] for line in lines(notes)] == [NOTE]

    with pytest.raises(ApprovalError, match="is not waiting for an approval"):
        api.approve(task_id, approve=["note-1"], engine=worker)


def test_denied_tool_never_runs(worker: DBOSEngine, cfg: RuntimeConfig, notes: Path) -> None:
    task_id = submit(worker, cfg, "test.notary")
    wait_for(worker, task_id, waiting)

    api.approve(task_id, deny=["note-1"], engine=worker)
    status = wait_for(worker, task_id, settled)
    assert status.state is TaskState.completed
    # The model was told the call was denied, and the tool never ran.
    assert api.result(task_id, engine=worker).output == "save_note said: The tool call was denied."
    assert not notes.exists()


@pytest.fixture
def quick_approval_worker(
    cfg: RuntimeConfig, system_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[DBOSEngine]:
    monkeypatch.setenv(dbos_engine.APPROVAL_TIMEOUT_ENV, "1")
    yield from start_worker(cfg, system_database_url)


def test_no_decision_in_time_denies_the_call(
    quick_approval_worker: DBOSEngine, cfg: RuntimeConfig, notes: Path
) -> None:
    task_id = submit(quick_approval_worker, cfg, "test.notary")
    status = wait_for(quick_approval_worker, task_id, settled, timeout=30)
    assert status.state is TaskState.completed
    output = api.result(task_id, engine=quick_approval_worker).output or ""
    assert output.startswith("save_note said: No decision on this tool call arrived")
    assert not notes.exists()


def test_cancel_a_waiting_task_ends_its_wait(
    worker: DBOSEngine, cfg: RuntimeConfig, notes: Path, caplog: pytest.LogCaptureFixture
) -> None:
    task_id = submit(worker, cfg, "test.notary")
    wait_for(worker, task_id, waiting)

    assert api.cancel(task_id, engine=worker).state is TaskState.cancelled
    # cancel() also ends the wait, so the worker drops the run now, not at the approval
    # timeout: DBOS logs that the run no longer owns its (cancelled) workflow.
    def dropped() -> bool:
        return any(
            task_id in r.getMessage() and "no longer owned" in r.getMessage()
            for r in caplog.records
        )

    deadline = time.monotonic() + 30
    while not dropped():
        assert time.monotonic() < deadline, "the worker still waits for the cancelled task"
        time.sleep(0.1)
    assert worker.status(task_id).state is TaskState.cancelled
    with pytest.raises(ApprovalError, match=r"not waiting for an approval \(state: cancelled\)"):
        api.approve(task_id, approve=["note-1"], engine=worker)
    assert not notes.exists()


def test_approve_unknown_task(worker: DBOSEngine) -> None:
    with pytest.raises(KeyError, match="no task with id 'nope'"):
        api.approve("nope", approve=["x"], engine=worker)


@pytest.fixture
def gated_mcp_worker(
    sample_config: RuntimeConfig, system_database_url: str
) -> Iterator[DBOSEngine]:
    """The sample config with the demo MCP tool ``demo.add`` set to ``approval: always``."""
    add = sample_config.tools["demo.add"].model_copy(update={"approval": "always"})
    sample_config.tools["demo.add"] = add
    yield from start_worker(sample_config, system_database_url)


def test_gated_mcp_tool_waits_for_approval(
    gated_mcp_worker: DBOSEngine, sample_config: RuntimeConfig
) -> None:
    # TestModel calls every tool once: word_count runs, add waits.
    task_id = submit(gated_mcp_worker, sample_config, "demo.assistant")
    status = wait_for(gated_mcp_worker, task_id, waiting)
    [pending] = status.pending_approvals
    assert pending.tool_name == "add"
    assert set(pending.args) == {"a", "b"}

    api.approve(task_id, approve=[pending.tool_call_id], engine=gated_mcp_worker)
    assert wait_for(gated_mcp_worker, task_id, settled).state is TaskState.completed
    usage = api.result(task_id, engine=gated_mcp_worker).usage
    assert usage["tool_calls"] == 2  # word_count, then add once approved


# -- state mapping -------------------------------------------------------------------------


def test_state_mapping_for_deadlines_and_approvals() -> None:
    assert map_state("CANCELLED", deadline_ms=1000, ended_ms=1001) is TaskState.timed_out
    assert map_state("CANCELLED", deadline_ms=1000, ended_ms=999) is TaskState.cancelled
    assert map_state("CANCELLED") is TaskState.cancelled
    assert map_state("PENDING", awaiting_approval=True) is TaskState.waiting
    assert map_state("PENDING") is TaskState.running
    assert map_state("SUCCESS", awaiting_approval=True) is TaskState.completed
