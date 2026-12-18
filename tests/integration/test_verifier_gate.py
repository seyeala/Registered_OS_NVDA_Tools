"""WP22-23: the verifier gate and its escalation through the engine (DBOS in-process; Temporal
with ENGINE=temporal).

Mode ``verify`` runs pattern ``execute_verify``. The executor (script ``fixer``) writes
``result v1``, then ``result v2`` when revised; the check ``tests.gate_hooks:needs_v2`` passes
from v2 on; the commit ``tests.gate_hooks:commit`` records the task id. The checker is the
scripted ``verifier`` (approves), ``strict`` (never approves) or ``escalator``.

WP23: modes ``off-deferrer`` and ``ask-deferrer`` differ only in ``escalation``; their checker
``deferrer`` escalates ``result v1`` and approves later versions; they run no checks.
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
from tests.conftest import ENGINE_UNDER_TEST, engine_class
from tests.integration.test_modes_engine import start_worker

CHECKERS = ("verifier", "strict", "escalator", "deferrer")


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
    sample_config: RuntimeConfig,
    tmp_path: Path,
    temporal_scope: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[tuple[TaskEngine, RuntimeConfig]]:
    cfg = scripted_models.scripted_config(sample_config)
    # test.notary calls demo.save_note, which waits for an approval (WP23: no answer taken).
    monkeypatch.setenv("AGENT_RT_DEMO_NOTES", str(tmp_path / "notes.txt"))
    cfg.tools["demo.save_note"] = sample_config.tools["demo.save_note"]
    cfg.agents["test.notary"] = AgentDef(
        id="test.notary",
        instructions="Save the note.",
        model_profile="scripted/notary",
        tools=["demo.save_note"],
    )
    for script in ("fixer", *CHECKERS):
        agent_id = f"test.{script}"
        cfg.agents[agent_id] = AgentDef(
            id=agent_id, instructions="Follow the script.", model_profile=f"scripted/{script}"
        )
    for checker in CHECKERS:
        mode = _mode(checker)
        cfg.modes[f"{mode.id}@{mode.version}"] = mode
    for escalation in ("off", "ask"):
        mode = ModeDef(
            id=f"{escalation}-deferrer",
            pattern="execute_verify",
            gate=GateSettings(checker="test.deferrer", commit="tests.gate_hooks:commit"),
            escalation=escalation,
            status="enabled",
        )
        cfg.modes[f"{mode.id}@{mode.version}"] = mode
    scripted_models.CALLS.clear()
    gate_hooks.reset()
    for eng in start_worker(cfg, tmp_path):
        yield eng, cfg
    scripted_models.CALLS.clear()
    gate_hooks.reset()


def _submit(eng: TaskEngine, cfg: RuntimeConfig, mode: str) -> str:
    request = TaskRequest(agent="test.fixer", input="Write it.", mode=mode)
    return api.create(request, config=cfg, engine=eng).task_id


def _until(eng: TaskEngine, task_id: str, done: Callable[[TaskStatus], bool]) -> TaskStatus:
    deadline = time.monotonic() + 60
    while not done(status := api.status(task_id, engine=eng)):
        assert time.monotonic() < deadline, f"task {task_id} still {status.state}"
        time.sleep(0.1)
    return status


def _settled(status: TaskStatus) -> bool:
    return status.state not in (TaskState.queued, TaskState.running)


def _finish(eng: TaskEngine, cfg: RuntimeConfig, checker: str) -> tuple[str, TaskStatus]:
    task_id = _submit(eng, cfg, f"verify-{checker}")
    return task_id, _until(eng, task_id, _settled)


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


# -- escalation (WP23) --------------------------------------------------------------------


def test_the_same_escalation_fails_under_off_and_waits_under_ask(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    off = _until(eng, _submit(eng, cfg, "off-deferrer"), _settled)
    assert off.state is TaskState.failed
    assert off.error is not None and "escalated" in off.error

    task_id = _submit(eng, cfg, "ask-deferrer")
    status = _until(eng, task_id, _settled)
    assert status.state is TaskState.waiting
    (call,) = status.pending_approvals
    assert (call.tool_call_id, call.tool_name) == ("escalation-1", "gate.escalate")
    assert call.args["output"] == "result v1"
    assert scripted_models.FINDING in call.args["findings"]
    assert status.last_progress is not None and "waiting for a person" in status.last_progress
    assert gate_hooks.COMMITS == []

    api.approve(task_id, deny=["escalation-1"], answer="Not needed.", engine=eng)
    status = _until(eng, task_id, _settled)
    assert status.state is TaskState.failed
    assert status.error is not None and "declined the escalation: Not needed." in status.error
    assert gate_hooks.COMMITS == []


def test_an_answer_given_while_no_worker_runs_resumes_the_task_once(
    worker: tuple[TaskEngine, RuntimeConfig], tmp_path: Path
) -> None:
    eng, cfg = worker
    task_id = _submit(eng, cfg, "ask-deferrer")
    assert _until(eng, task_id, _settled).state is TaskState.waiting
    assert scripted_models.CALLS == ["fixer", "deferrer"]
    eng.shutdown()  # type: ignore[attr-defined]  # nothing picks up the answer for now

    client = engine.create(cfg, f"sqlite:///{tmp_path / 'sys.sqlite'}", name=ENGINE_UNDER_TEST)
    assert isinstance(client, engine_class())
    try:
        status = api.approve(
            task_id, approve=["escalation-1"], answer="Cite the handbook.", engine=client
        )
        assert status.pending_approvals == []
        with pytest.raises(ApprovalError, match="already decided"):
            api.approve(task_id, approve=["escalation-1"], answer="again", engine=client)
    finally:
        client.shutdown()  # type: ignore[attr-defined]

    # A new worker recovers the task: it acts on the answer once, without asking again.
    for new in start_worker(cfg, tmp_path):
        status = _until(new, task_id, _settled)
        assert status.state is TaskState.completed, status.error
        assert api.result(task_id, engine=new).output == "result v2"
        if ENGINE_UNDER_TEST == "dbos":
            steps = new.client.list_workflow_steps(task_id)  # type: ignore[attr-defined]
            asks = [s for s in steps if s["function_name"].endswith("escalation.ask")]
            assert len(asks) == 1
    # Recovery replays the recorded model calls; only the revision and the second check ran.
    assert scripted_models.CALLS == ["fixer", "deferrer", "fixer", "deferrer"]
    assert gate_hooks.COMMITS == [task_id]


def test_an_escalation_wait_can_be_cancelled_and_refuses_a_blank_answer(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    task_id = _submit(eng, cfg, "ask-deferrer")
    assert _until(eng, task_id, _settled).state is TaskState.waiting
    with pytest.raises(ApprovalError, match="must not be blank"):
        api.approve(task_id, approve=["escalation-1"], answer="  ", engine=eng)
    api.cancel(task_id, engine=eng)
    status = _until(eng, task_id, _settled)
    assert status.state is TaskState.cancelled
    assert status.pending_approvals == []
    assert gate_hooks.COMMITS == []


def test_an_answer_is_refused_for_a_tool_approval(
    worker: tuple[TaskEngine, RuntimeConfig],
) -> None:
    eng, cfg = worker
    request = TaskRequest(agent="test.notary", input="Save the note.")
    task_id = api.create(request, config=cfg, engine=eng).task_id
    status = _until(eng, task_id, _settled)
    assert status.state is TaskState.waiting
    (call,) = status.pending_approvals
    with pytest.raises(ApprovalError, match="not for an answer to an escalation"):
        api.approve(task_id, deny=[call.tool_call_id], answer="no", engine=eng)
    api.approve(task_id, deny=[call.tool_call_id], engine=eng)
    assert _until(eng, task_id, _settled).state is TaskState.completed
