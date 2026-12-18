"""WP24: pattern ``workflow`` (ADR-0011 layers 1-2), run directly with scripted agents.

Steps ``one`` and ``two`` use ``stepper`` with ``STEP_SCHEMA`` as their hand-off schema; step
``three`` uses ``stepper`` with text output. A clean run hands off ``{"step": 1}``, then
``{"step": 2}``, and ends with ``done after 2``.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Iterator
from typing import Any

import pytest
from pydantic_ai import Agent, RunUsage, StructuredDict, UsageLimits
from pydantic_ai.exceptions import RunTimedOut, UsageLimitExceeded
from pydantic_ai.models.function import FunctionModel

from agent_runtime import config, modes, patterns
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    GateCheck,
    GateSettings,
    ModeDef,
    ProviderProfile,
    ResolvedRun,
    RuntimeConfig,
    StepDef,
    TaskRequest,
    ToolEntry,
)
from agent_runtime.patterns.workflow import StepFailed
from tests import gate_hooks, scripted_models

TASK = AgentDef(id="t.task", instructions="x", model_profile="p/chat")


@pytest.fixture(autouse=True)
def _clean() -> Iterator[None]:
    scripted_models.CALLS.clear()
    scripted_models.PROMPTS.clear()
    gate_hooks.reset()
    yield
    scripted_models.CALLS.clear()
    scripted_models.PROMPTS.clear()
    gate_hooks.reset()


def _structured(name: str, script: Any = scripted_models.stepper) -> Agent:
    output = StructuredDict(copy.deepcopy(scripted_models.STEP_SCHEMA), validate=True)
    return Agent(FunctionModel(script), name=name, output_type=output)


def _agents() -> Any:
    built = {
        "a.one": _structured("a_one"),
        "a.two": _structured("a_two"),
        "a.three": Agent(FunctionModel(scripted_models.stepper), name="a_three"),
        "a.misfit": _structured("a_misfit", scripted_models.misfit),
        "t.check": Agent(FunctionModel(scripted_models.verifier), name="t_check"),
    }
    return built.__getitem__


def _steps(**changes: dict[str, Any]) -> list[StepDef]:
    base = {
        "one": {"agent": "a.one", "goal": "Outline it."},
        "two": {"agent": "a.two"},
        "three": {"agent": "a.three", "goal": "Write it."},
    }
    return [StepDef(id=step, **{**spec, **changes.get(step, {})}) for step, spec in base.items()]


def _run(steps: list[StepDef], budgets: dict[str, float] | None = None, **mode: Any) -> ResolvedRun:
    mode_def = ModeDef(id="flow", pattern="workflow", steps=steps, budgets=budgets or {}, **mode)
    return ResolvedRun(agent=TASK, mode=mode_def, params={}, input="Write the report.")


def _execute(run: ResolvedRun, **kwargs: Any) -> tuple[str, dict[str, int]]:
    return asyncio.run(patterns.execute(run, _agents(), **kwargs))


def test_three_steps_run_in_order_each_from_a_fresh_context() -> None:
    output, usage = _execute(_run(_steps()))
    assert output == "done after 2"
    assert usage["requests"] == 3
    first, second, third = scripted_models.PROMPTS
    # Every prompt holds the task and its own step, and only the previous step's hand-off.
    for prompt in (first, second, third):
        assert prompt.startswith("Task:\nWrite the report.")
    assert "You are step 1 of 3: 'one'." in first and "Outline it." in first
    assert "Hand-off" not in first
    assert "Hand-off from step 'one' (validated):\n{\"step\": 1}" in second
    assert "Outline it." not in second  # no history of step 1 passes on
    assert "Hand-off from step 'two' (validated):\n{\"step\": 2}" in third
    assert '{"step": 1}' not in third


def test_an_invalid_hand_off_stops_the_workflow_at_its_step() -> None:
    with pytest.raises(StepFailed) as failed:
        _execute(_run(_steps(two={"agent": "a.misfit"})))
    message = str(failed.value)
    assert message.startswith("step 2 of 3 'two' (agent 'a.misfit') failed: ")
    assert "step" in message and "required" in message.lower()
    assert "a_three" not in message
    assert len(scripted_models.PROMPTS) == 1  # step three never ran


def test_each_step_is_held_to_its_own_budget() -> None:
    # One request per step, and a limit of one request per step: three in all.
    steps = _steps(**{s: {"budgets": {"request_limit": 1}} for s in ("one", "two", "three")})
    run = _run(steps)
    output, usage = _execute(run, step_limits=modes.step_limits(run))
    assert output == "done after 2"
    assert usage["requests"] == 3


def test_a_step_without_budgets_spends_the_task_limit_on_its_own() -> None:
    # The task limit (one request) holds each step alone, not the task's three requests.
    output, usage = _execute(_run(_steps()), usage_limits=UsageLimits(request_limit=1))
    assert (output, usage["requests"]) == ("done after 2", 3)


def test_a_step_over_its_budget_fails_naming_the_step_and_counts_its_usage() -> None:
    steps = _steps(two={"budgets": {"request_limit": 0}})
    run = _run(steps)
    usage = RunUsage()
    with pytest.raises(UsageLimitExceeded, match=r"^step 2 of 3 'two' \(agent 'a.two'\): "):
        _execute(run, step_limits=modes.step_limits(run), usage=usage)
    assert usage.requests == 1  # step one's request is in the task's usage


def test_a_step_gate_verifies_the_hand_off_with_the_step_in_the_payload() -> None:
    gate = GateSettings(
        checks=[GateCheck(id="never", call="tests.gate_hooks:always_fails")],
        checker="t.check",
        commit="tests.gate_hooks:commit",
        max_retries=0,
    )
    with pytest.raises(StepFailed, match=r"step 1 of 3 'one' .* failed: GateFailed: "):
        _execute(_run(_steps(one={"gate": gate})), task_id="t-1")
    assert gate_hooks.COMMITS == []

    ok = GateSettings(checker="t.check", commit="tests.gate_hooks:commit")
    output, _ = _execute(_run(_steps(two={"gate": ok})), task_id="t-1")
    assert output == "done after 2"
    assert gate_hooks.COMMITS == ["t-1"]
    assert gate_hooks.PAYLOADS[-1]["step"] == "two"
    assert gate_hooks.PAYLOADS[-1]["output"] == '{"step": 2}'


def test_a_step_gate_escalates_with_a_step_call_id() -> None:
    requests: list[dict[str, Any]] = []

    async def person(request: dict[str, Any]) -> dict[str, Any]:
        requests.append(request)
        call_id = request["calls"][0]["tool_call_id"]
        return {"approvals": {call_id: True}, "answer": None}

    built = _agents()

    def agent_for(agent_id: str) -> Any:
        if agent_id == "t.check":
            return Agent(FunctionModel(scripted_models.escalator), name="t_esc")
        return built(agent_id)

    gate = GateSettings(checker="t.check")
    run = _run(_steps(two={"gate": gate}), escalation="ask")
    output, _ = asyncio.run(patterns.execute(run, agent_for, escalate=person))
    assert output == "done after 2"
    assert requests[0]["calls"][0]["tool_call_id"] == "escalation-two-1"


def test_check_refuses_a_step_gate_whose_callable_does_not_import() -> None:
    gate = GateSettings(commit="tests.gate_hooks:missing")
    with pytest.raises(ConfigError, match="missing"):
        patterns.check(_run(_steps(three={"gate": gate})))


# -- config and modes ----------------------------------------------------------------------


def _config(mode: ModeDef) -> RuntimeConfig:
    agents = {
        "a.one": AgentDef(id="a.one", instructions="x", model_profile="p/chat", output_schema="s"),
        "a.text": AgentDef(id="a.text", instructions="x", model_profile="p/chat"),
        "a.tools": AgentDef(id="a.tools", instructions="x", model_profile="p/chat", tools=["w"]),
    }
    tools = {"w": ToolEntry(id="w", kind="python", target="m:f", effects="write")}
    provider = ProviderProfile(id="p", adapter="x", access_class="local")
    return RuntimeConfig(
        providers={"p": provider}, tools=tools, agents=agents, modes={"flow@1": mode}
    )


def _flow(*steps: StepDef, **mode: Any) -> ModeDef:
    return ModeDef(id="flow", pattern="workflow", steps=list(steps), **mode)


def test_load_accepts_a_workflow_whose_steps_hand_off_typed_objects() -> None:
    mode = _flow(StepDef(id="a", agent="a.one"), StepDef(id="b", agent="a.text"))
    cfg = _config(mode)
    assert config.step_errors(mode, cfg) == []
    assert config.gate_errors(_flow(escalation="ask"), cfg) == []  # a step's gate may ask


@pytest.mark.parametrize(
    ("mode", "message"),
    [
        (_flow(), "needs at least one step"),
        (
            _flow(StepDef(id="a", agent="a.text"), StepDef(id="b", agent="a.text")),
            "step 'a': agent 'a.text' needs an output_schema",
        ),
        (
            _flow(StepDef(id="a", agent="a.one"), StepDef(id="a", agent="a.text")),
            "duplicate id 'a'",
        ),
        (_flow(StepDef(id="a", agent="ghost")), "step 'a' names unknown agent 'ghost'"),
        (
            _flow(StepDef(id="a", agent="a.text", gate=GateSettings(checker="a.tools"))),
            "step 'a' gate.checker 'a.tools' may only have read tools",
        ),
        (
            ModeDef(id="flow", pattern="single", steps=[StepDef(id="a", agent="a.text")]),
            "steps are used only by pattern 'workflow'",
        ),
    ],
)
def test_load_refuses_bad_steps(mode: ModeDef, message: str) -> None:
    (error,) = config.step_errors(mode, _config(mode))
    assert message in error


def test_load_refuses_a_mode_gate_on_a_workflow_and_bad_step_budgets() -> None:
    mode = _flow(StepDef(id="a", agent="a.text"), gate=GateSettings())
    (error,) = config.gate_errors(mode, _config(mode))
    assert "give each step its own gate" in error
    mode = _flow(StepDef(id="a", agent="a.text", budgets={"requests": 1}))
    (error,) = config.budget_errors(mode)
    assert "step 'a' budgets.requests: unknown budget" in error


def test_resolve_refuses_a_step_agent_with_more_tools_than_the_task_agent() -> None:
    mode = _flow(StepDef(id="a", agent="a.tools"), status="enabled")
    with pytest.raises(ConfigError, match="step 'a' agent 'a.tools' has tools \\['w'\\]"):
        modes.resolve(TaskRequest(agent="a.text", input="x", mode="flow"), _config(mode))


def test_step_limits_holds_only_steps_with_budgets() -> None:
    steps = [
        StepDef(id="a", agent="a.one", budgets={"request_limit": 2}),
        StepDef(id="b", agent="x"),
    ]
    limits = modes.step_limits(_run(steps))
    assert list(limits) == ["a"]
    assert limits["a"].request_limit == 2


def _raising(error: BaseException) -> Any:
    def script(messages: Any, info: Any) -> Any:
        raise error

    return script


def _engine_error(module: str, name: str) -> Exception:
    return type(name, (Exception,), {"__module__": module})("engine says no")


@pytest.mark.parametrize(
    "error",
    [
        _engine_error("temporalio.exceptions", "ActivityError"),
        _engine_error("dbos._error", "DBOSMaxStepRetriesExceeded"),
        ValueError("disk full"),
    ],
)
def test_a_failed_activity_or_step_is_reported_with_its_step(error: Exception) -> None:
    built = _agents()

    def agent_for(agent_id: str) -> Any:
        if agent_id == "a.two":
            return Agent(FunctionModel(_raising(error)), name="a_two")
        return built(agent_id)

    with pytest.raises(StepFailed, match=r"^step 2 of 3 'two' .*: (engine says no|disk full)$"):
        asyncio.run(patterns.execute(_run(_steps()), agent_for))


@pytest.mark.parametrize(
    "error",
    [
        _engine_error("dbos._error", "DBOSWorkflowCancelledError"),
        _engine_error("temporalio.exceptions", "CancelledError"),
        RunTimedOut("too slow"),
    ],
)
def test_engine_control_errors_and_timeouts_pass_through(error: Exception) -> None:
    built = _agents()

    def agent_for(agent_id: str) -> Any:
        if agent_id == "a.two":
            return Agent(FunctionModel(_raising(error)), name="a_two")
        return built(agent_id)

    with pytest.raises(type(error)):
        asyncio.run(patterns.execute(_run(_steps()), agent_for))
