"""An agent hands in what it has before its budget ends (ADR-0016)."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai import Agent, UsageLimitExceeded, UsageLimits
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from agent_runtime import patterns
from agent_runtime.patterns import pairs


def _agent(asked: list[Any], stubborn: bool = False) -> Agent[None, str]:
    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1].parts[-1]
        asked.append(last.content)
        if last.content == patterns.HAND_IN and not stubborn:
            return ModelResponse(parts=[TextPart("best so far")])
        return ModelResponse(parts=[ToolCallPart("look", {"n": len(asked)})])

    agent = Agent(FunctionModel(model), name="t")

    @agent.tool_plain
    def look(n: int) -> str:
        return f"fact {n}"

    return agent


async def test_it_hands_in_before_the_requests_run_out() -> None:
    asked: list[Any] = []
    work: list[Any] = []
    with patterns.task_usage(UsageLimits(request_limit=10)) as usage:
        out = await patterns.run_agent(_agent(asked), "T", messages=work, hand_in=True)
    assert out == "best so far" and usage.requests == 8 and asked[-1] == patterns.HAND_IN
    calls = [p for m in work for p in m.parts if p.part_kind == "tool-call"]
    results = [p for m in work for p in m.parts if p.part_kind == "tool-return"]
    assert len(calls) == len(results) == 7


async def test_it_hands_in_before_the_tokens_run_out() -> None:
    asked: list[Any] = []
    with patterns.task_usage(UsageLimits(request_limit=None, total_tokens_limit=2500)) as usage:
        assert await patterns.run_agent(_agent(asked), "T", hand_in=True) == "best so far"
    assert usage.total_tokens <= 2500


async def test_the_limit_still_holds() -> None:
    with patterns.task_usage(UsageLimits(request_limit=10)) as usage:
        with pytest.raises(UsageLimitExceeded):
            await patterns.run_agent(_agent([], stubborn=True), "T", hand_in=True)
    assert usage.requests == 10


async def test_without_it_nothing_is_kept_back() -> None:
    asked: list[Any] = []
    with patterns.task_usage(UsageLimits(request_limit=10)):
        with pytest.raises(UsageLimitExceeded):
            await patterns.run_agent(_agent(asked), "T")
    assert len(asked) == 10 and patterns.HAND_IN not in asked


async def test_an_answer_that_passes_the_mark_is_kept() -> None:
    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart("42")], usage=RequestUsage(input_tokens=8000))

    with patterns.task_usage(UsageLimits(total_tokens_limit=10_000)) as usage:
        out = await patterns.run_agent(Agent(FunctionModel(model), name="t"), "T", hand_in=True)
    assert out == "42" and usage.requests == 1


async def test_a_run_that_is_handed_in_is_recorded_once() -> None:
    history = pairs.History()
    token = patterns._history.set(history)
    handed: list[bool] = []
    try:
        with patterns.task_usage(UsageLimits(request_limit=10)):
            await patterns.run_agent_output(_agent([]), "T", hand_in=True, handed=handed)
    finally:
        patterns._history.reset(token)
    (run,) = history.runs
    parts = [part for message in run["messages"] for part in message.parts]
    assert len([p for p in parts if p.part_kind == "tool-call"]) == 7 and handed == [True]
