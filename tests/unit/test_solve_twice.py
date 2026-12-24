"""ADR-0017: pattern ``solve_twice``, on scripted models."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart
from pydantic_ai.models.function import AgentInfo

from agent_runtime import modes, patterns
from agent_runtime.contracts import ModeDef, ModelEntry, RuntimeConfig, TaskRequest, ToolEntry
from tests import scripted_models
from tests.conftest import FakeEngine


def look() -> str:
    """Look."""
    return "seen"


async def solve(
    sample: RuntimeConfig, monkeypatch: pytest.MonkeyPatch, answers: list[str], **tool: Any
) -> tuple[str, list[str]]:
    asked: list[str] = []

    def worker(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        asked.append(scripted_models.last_prompt(messages))
        return ModelResponse(parts=[TextPart(answers[len(asked) - 1])])

    monkeypatch.setitem(scripted_models.SCRIPTS, "twice_worker", worker)
    cfg = scripted_models.scripted_config(sample)
    cfg.providers["scripted"].models.append(
        ModelEntry(id="twice_worker", capabilities=["twice_worker"])
    )
    entry = {"kind": "python", "target": f"{__name__}:look", "effects": "read", **tool}
    cfg.tools = {
        "look": ToolEntry(id="look", approval="never", status="enabled", **entry)
    }
    agent = cfg.agents["demo.assistant"]
    agent.model_profile, agent.tools = "scripted/twice_worker", ["look"]
    cfg.modes["twice@1"] = ModeDef(id="twice", version=1, pattern="solve_twice", status="proposed")
    request = TaskRequest(agent="demo.assistant", input="Task T", mode="twice")
    resolved = modes.resolve(request, cfg)
    patterns.check(resolved)
    out = await patterns.execute(resolved, patterns.agent_factory(cfg, FakeEngine()))
    return out[0], asked


async def test_the_same_answer_twice_is_the_result(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    given = ["part a: 40\nANSWER: 1,042", "a is 40\n**ANSWER:** 1042"]
    out, asked = await solve(sample_config, monkeypatch, given)
    assert out == given[0] and len(asked) == 2
    assert asked[0] == asked[1] and "list every part" in asked[0]


@pytest.mark.parametrize(
    "given", [["a: 40\nANSWER: 42", "a: 41\nANSWER: 43"], ["long text " * 20, "long text " * 20]]
)
async def test_a_difference_is_settled_by_a_third_run(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch, given: list[str]
) -> None:
    out, asked = await solve(sample_config, monkeypatch, [*given, "ANSWER: 44"])
    assert out == "ANSWER: 44" and len(asked) == 3
    assert "Task T" in asked[2] and given[0] in asked[2] and given[1] in asked[2]
    assert "list every part" not in asked[2]


async def test_work_that_leaves_something_behind_is_done_once(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    out, asked = await solve(sample_config, monkeypatch, ["ANSWER: 1"], effects="write")
    assert out == "ANSWER: 1" and asked == ["Task T"]


def test_the_mode_of_the_sample_config(sample_config: RuntimeConfig) -> None:
    request = TaskRequest(agent="demo.assistant", input="T", mode="ultra-twice")
    resolved = modes.resolve(request, sample_config)
    patterns.check(resolved)
    assert (modes.label(resolved), resolved.mode.pattern) == ("ultra-twice@1", "solve_twice")
    single = sample_config.modes["standard@1"].budgets
    assert resolved.mode.budgets == {name: 3 * limit for name, limit in single.items()}
