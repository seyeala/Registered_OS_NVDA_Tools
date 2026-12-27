"""WP11: patterns, the plan_execute_review flow, and usage shared by child agents."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic_ai import Agent, UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import modes, patterns
from agent_runtime.contracts import AgentFactory, ConfigError, RuntimeConfig, TaskRequest
from agent_runtime.patterns import plan_execute_review, tool_calls
from agent_runtime.patterns.plan_execute_review import parse_verdict
from tests import scripted_models
from tests.conftest import FakeEngine


@pytest.fixture
def cfg(sample_config: RuntimeConfig) -> RuntimeConfig:
    return scripted_models.scripted_config(sample_config)


@pytest.fixture
def agent_for(cfg: RuntimeConfig, fake_engine: FakeEngine) -> AgentFactory:
    return patterns.agent_factory(cfg, fake_engine)


@pytest.fixture(autouse=True)
def calls() -> Iterator[list[str]]:
    scripted_models.CALLS.clear()
    yield scripted_models.CALLS
    scripted_models.CALLS.clear()


async def run(
    cfg: RuntimeConfig,
    agent_for: AgentFactory,
    mode: str = "pro",
    overrides: dict[str, Any] | None = None,
    **kwargs: Any,
) -> tuple[str, dict[str, int]]:
    request = TaskRequest(
        agent="demo.assistant", input="Explain X.", mode=mode, overrides=overrides or {}
    )
    return await patterns.execute(modes.resolve(request, cfg), agent_for, **kwargs)


@pytest.mark.parametrize(
    "reply,expected",
    [
        ("APPROVE", (True, "")),
        ("approve - looks good", (True, "")),
        ("**APPROVE**", (True, "")),
        ("REVISE: add an example.", (False, "add an example.")),
        ("  revise\n- fix the title", (False, "fix the title")),
        ("REVISE", (False, "REVISE")),
        ("Needs work: too short.", (False, "Needs work: too short.")),
        # A reviewer with an output schema (WP21) returns a JSON object.
        ('{"verdict": "APPROVE", "findings": []}', (True, "")),
        ('{"verdict": "REVISE", "findings": ["add a test", "fix x"]}',
         (False, "- add a test\n- fix x")),
        ('{"verdict": "REVISE", "findings": "too short"}', (False, "too short")),
        ('{"verdict": "REVISE"}', (False, '{"verdict": "REVISE"}')),
        ('{"other": 1}', (False, '{"other": 1}')),
    ],
)
def test_parse_verdict(reply: str, expected: tuple[bool, str]) -> None:
    assert parse_verdict(reply) == expected


def test_both_patterns_are_registered() -> None:
    assert {"single", "plan_execute_review"} <= set(patterns.names())
    with pytest.raises(ConfigError, match="valid patterns"):
        patterns.get("nope")


async def test_single_counts_usage(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    output, usage = await run(cfg, agent_for, mode="standard")
    assert output == "draft v1"
    assert calls == ["writer"]
    assert usage["requests"] == 1
    assert set(usage) >= {"requests", "tool_calls", "input_tokens", "output_tokens"}


async def test_revise_until_rounds_run_out(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    # pro.v1: roles.reviewer.rounds is 1, so one revision, then the reviewer looks again.
    output, usage = await run(cfg, agent_for)
    assert output == "draft v2"  # not approved, rounds used up: the last draft is returned
    assert calls == ["planner", "writer", "picky", "writer", "picky"]
    assert usage["requests"] == 5  # every child agent counts against the one task total


async def test_review_rounds_param_allows_more_revisions(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    output, usage = await run(cfg, agent_for, overrides={"review_rounds": 3})
    assert output == "draft v3"  # approved at v3, before the rounds ran out
    assert calls == ["planner", "writer", "picky", "writer", "picky", "writer", "picky"]
    assert usage["requests"] == 7


async def test_zero_rounds_reviews_once(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    output, _ = await run(cfg, agent_for, overrides={"review_rounds": 0})
    assert output == "draft v1"
    assert calls == ["planner", "writer", "picky"]


async def test_reviewer_role_override(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    output, usage = await run(cfg, agent_for, overrides={"roles.reviewer.agent": "test.approver"})
    assert output == "draft v1"
    assert calls == ["planner", "writer", "approver"]
    assert usage["requests"] == 3


async def test_executor_role_replaces_task_agent(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    pro = cfg.mode("pro")
    roles = {**pro.roles, "executor": {"agent": "test.approver"}}
    cfg.modes["pro@1"] = pro.model_copy(update={"roles": roles})
    output, _ = await run(cfg, agent_for, overrides={"review_rounds": 0})
    assert output == "**APPROVE**"  # the executor role's agent wrote the draft
    assert calls == ["planner", "approver", "picky"]


async def test_missing_role_is_a_config_error(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    pro = cfg.mode("pro")
    cfg.modes["pro@1"] = pro.model_copy(update={"roles": {"reviewer": pro.roles["reviewer"]}})
    with pytest.raises(ConfigError, match=r"needs roles\.planner\.agent"):
        await run(cfg, agent_for)
    assert calls == []


@pytest.mark.parametrize("bad", [-1, "two", 1.5, True])
async def test_bad_review_rounds(cfg: RuntimeConfig, agent_for: AgentFactory, bad: Any) -> None:
    with pytest.raises(ConfigError, match="review_rounds must be a whole number"):
        await run(cfg, agent_for, overrides={"review_rounds": bad})


async def test_review_rounds_above_mode_maximum_is_rejected(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    # pro.v1: roles.reviewer.max_rounds is 3. The check runs before any agent does.
    with pytest.raises(ConfigError, match=r"review_rounds 4 is more than mode 'pro@1' allows"):
        await run(cfg, agent_for, overrides={"review_rounds": 4})
    assert calls == []


async def test_without_max_rounds_only_task_limits_bound_the_loop(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    pro = cfg.mode("pro")
    reviewer = {k: v for k, v in pro.roles["reviewer"].items() if k != "max_rounds"}
    cfg.modes["pro@1"] = pro.model_copy(update={"roles": {**pro.roles, "reviewer": reviewer}})
    output, _ = await run(cfg, agent_for, overrides={"review_rounds": 10})
    assert output == "draft v3"  # the picky reviewer approves v3, long before 10 rounds


@pytest.mark.parametrize("bad", [-1, "three", True])
async def test_bad_max_rounds(cfg: RuntimeConfig, agent_for: AgentFactory, bad: Any) -> None:
    pro = cfg.mode("pro")
    reviewer = {**pro.roles["reviewer"], "max_rounds": bad}
    cfg.modes["pro@1"] = pro.model_copy(update={"roles": {**pro.roles, "reviewer": reviewer}})
    with pytest.raises(ConfigError, match="roles.reviewer.max_rounds must be a whole number"):
        await run(cfg, agent_for)


async def test_child_agents_share_task_limits(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    # Each child makes one request, so only a shared limit can stop the fourth one. The draft that
    # is there by then is the result.
    output, usage = await run(cfg, agent_for, usage_limits=UsageLimits(request_limit=3))
    assert output == "draft v1" and usage["requests"] == 3
    assert calls == ["planner", "writer", "picky"]
    calls.clear()
    with pytest.raises(UsageLimitExceeded, match="request_limit of 1"):  # no draft yet
        await run(cfg, agent_for, usage_limits=UsageLimits(request_limit=1))
    assert calls == ["planner"]


async def test_pro_hands_in_what_it_has_when_its_budget_runs_low(
    cfg: RuntimeConfig, agent_for: AgentFactory, calls: list[str]
) -> None:
    def busy(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1].parts[-1]
        if getattr(last, "content", None) == patterns.HAND_IN:
            return ModelResponse(parts=[TextPart("what I have")])
        return ModelResponse(parts=[ToolCallPart("look", {})])

    worker: Agent[None, str] = Agent(FunctionModel(busy), name="busy")
    worker.tool_plain(lambda: "a fact", name="look")

    def team(ref: str) -> Any:
        return worker if ref == "demo.assistant" else agent_for(ref)

    output, usage = await run(cfg, team, usage_limits=UsageLimits(request_limit=12))
    assert output == "what I have" and usage["requests"] <= 12
    assert calls[:2] == ["planner", "picky"]  # there was enough left for a review


async def test_default_request_limit_caps_the_whole_task(
    agent_for: AgentFactory, calls: list[str]
) -> None:
    # With no limits given, the cap counts every child agent's requests together.
    cap = patterns.DEFAULT_REQUEST_LIMIT
    planner, writer = agent_for("demo.planner"), agent_for("demo.assistant")
    with patterns.task_usage() as usage:
        for i in range(cap):
            await patterns.run_agent(planner if i % 2 else writer, "go")
        with pytest.raises(UsageLimitExceeded, match=f"request_limit of {cap}"):
            await patterns.run_agent(planner, "one more")
    assert usage.requests == cap
    assert len(calls) == cap


async def test_execute_applies_the_default_request_limit(
    cfg: RuntimeConfig,
    agent_for: AgentFactory,
    calls: list[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(patterns, "DEFAULT_REQUEST_LIMIT", 4)
    output, usage = await run(cfg, agent_for)  # pro.v1 needs 5 requests
    assert output == "draft v2" and usage["requests"] == 4
    assert calls == ["planner", "writer", "picky", "writer"]
    monkeypatch.setattr(patterns, "DEFAULT_REQUEST_LIMIT", 1)
    with pytest.raises(UsageLimitExceeded, match="request_limit of 1"):
        await run(cfg, agent_for)


async def test_run_agent_shares_usage_only_inside_a_task(agent_for: AgentFactory) -> None:
    writer = agent_for("demo.assistant")
    assert await patterns.run_agent(writer, "hi") == "draft v1"  # no task: its own usage

    with patterns.task_usage() as usage:
        await patterns.run_agent(writer, "one")
        await patterns.run_agent(agent_for("demo.planner"), "two")
    assert usage.requests == 2
    assert patterns.usage_totals(usage)["requests"] == 2


def test_usage_totals_reports_extra_counters() -> None:
    from pydantic_ai import RunUsage

    totals = patterns.usage_totals(RunUsage(requests=2, input_tokens=5, cache_read_tokens=3))
    assert totals == {
        "requests": 2,
        "tool_calls": 0,
        "input_tokens": 5,
        "output_tokens": 0,
        "cache_read_tokens": 3,
    }


async def test_reviewer_sees_the_executors_tool_calls(cfg: RuntimeConfig) -> None:
    """The review prompt holds every draft's tool calls and results; no tools, no section."""
    reviews: list[str] = []

    def work(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) > 1:
            return ModelResponse(parts=[TextPart("draft")])
        page = 2 if "Reviewer feedback" in scripted_models.last_prompt(messages) else 1
        return ModelResponse(parts=[ToolCallPart("list_orders", {"page": page}, "same-id")])

    def review(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        reviews.append(scripted_models.last_prompt(messages))
        return ModelResponse(parts=[TextPart("REVISE: page 2" if len(reviews) == 1 else "APPROVE")])

    executor = Agent(FunctionModel(work), name="demo.assistant")

    @executor.tool_plain
    def list_orders(page: int) -> str:
        return f"orders of page {page}"

    built = {
        "demo.assistant": executor,
        "demo.planner": Agent(FunctionModel(scripted_models.planner), name="demo.planner"),
        "demo.reviewer": Agent(FunctionModel(review), name="demo.reviewer"),
    }
    assert (await run(cfg, built.__getitem__))[0] == "draft"
    first, second = '- list_orders({"page":1}) -> orders of page 1', "-> orders of page 2"
    assert first in reviews[0] and second not in reviews[0]
    assert first in reviews[1] and second in reviews[1]
    assert "Tool calls" not in plan_execute_review.review_prompt("task", "draft")


def test_evidence_is_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    messages: list[ModelMessage] = []
    for n in range(3):
        messages.append(ModelResponse(parts=[ToolCallPart("read", {"n": n}, f"c{n}")]))
        messages.append(ModelRequest(parts=[ToolReturnPart("read", "x" * 30, f"c{n}")]))
    line = '- read({"n":%d}) -> xxxxxxxxxx...[20 characters cut]'
    monkeypatch.setattr(tool_calls, "MAX_RESULT_CHARS", 10)
    calls = tool_calls.tool_calls(messages)
    assert tool_calls.evidence(calls).split("\n") == [line % n for n in range(3)]
    monkeypatch.setattr(tool_calls, "MAX_EVIDENCE_CHARS", 2 * len(line))
    kept = tool_calls.evidence(calls).split("\n")
    assert kept == ["[1 earlier calls cut]", line % 1, line % 2]
