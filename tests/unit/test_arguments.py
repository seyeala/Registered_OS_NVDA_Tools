"""Arguments a model sent as JSON text where an object or a list belongs."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

import pytest
from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import agents
from agent_runtime.agents.arguments import ReadJsonText
from agent_runtime.contracts import RuntimeConfig
from tests.conftest import FakeEngine


class Ball(BaseModel):
    name: str
    size: float = 1


class Scene(BaseModel):
    things: list[Ball]


GOOD = '{"things": [{"name": "red"}, {"name": "blue", "size": 2}]}'


async def _call(args: dict[str, Any], whole: bool = False) -> tuple[list[Any], list[str]]:
    """What the tool got, and what the model was told after its call."""
    got: list[Any] = []
    told: list[str] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            sent: Any = json.dumps(args) if whole else args
            return ModelResponse(parts=[ToolCallPart("draw", sent)])
        told.append(str(messages[-1].parts[0].content))
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(FunctionModel(model), capabilities=[ReadJsonText()])

    @agent.tool_plain(retries=3)
    def draw(
        scene: Scene | None = None, tags: list[str] | None = None, note: str = "", free: Any = None
    ) -> str:
        got.append((scene, tags, note, free))
        return "drawn"

    await agent.run("T")
    return got, told


@pytest.mark.parametrize("whole", [False, True])
@pytest.mark.parametrize("rest", ["", "}", "]", "}\n", " ]}"])
async def test_text_is_read_and_brackets_left_over_are_dropped(rest: str, whole: bool) -> None:
    got, told = await _call({"scene": GOOD + rest, "tags": '["a", "b"]'}, whole)
    ((scene, tags, _, _),) = got
    assert [t.name for t in scene.things] == ["red", "blue"] and tags == ["a", "b"]
    assert told == ["drawn"]


async def test_the_answer_says_where_the_text_breaks() -> None:
    long = '{"things": [' + '{"name": "x"}, ' * 900 + '{"name": >"y"}]}'
    got, (told,) = await _call({"scene": long})
    assert got == [] and "scene came as text that is not valid JSON" in told
    assert f"at character {long.index('>')} of {len(long)}" in told and '>"y"' in told
    assert "length is not the problem" in told and len(told) < 500
    # Two values are not one with a bracket too many: nobody can say which is meant.
    got, (told,) = await _call({"scene": GOOD + GOOD})
    assert got == [] and "more text after the end" in told


async def test_what_may_be_text_stays_as_it_is() -> None:
    got, _ = await _call({"note": '{"a": 1}', "free": "[1]"})
    assert got == [(None, None, '{"a": 1}', "[1]")]


async def test_a_value_the_schema_refuses_is_still_refused() -> None:
    got, (told,) = await _call({"scene": '{"things": [{"size": 2}]}}'})
    assert got == [] and "name" in told and "Field required" in told


@pytest.mark.parametrize("word", ["None", "none", "null"])
async def test_the_word_none_leaves_an_argument_out(word: str) -> None:
    seen: list[Any] = []

    def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) > 1:
            return ModelResponse(parts=[TextPart(str(messages[-1].parts[0].content))])
        sent = dict.fromkeys(("must", "name", "size", "kind", "note"), word)
        return ModelResponse(parts=[ToolCallPart("show", sent)])

    agent = Agent(FunctionModel(model), capabilities=[ReadJsonText()])

    @agent.tool_plain
    def show(
        must: str | None,
        name: Annotated[str, Field(pattern="^[a-z]{5,}$")] | None = None,
        size: int | None = None,
        kind: Literal["None", "none", "null", "some"] | None = None,
        note: str = "",
    ) -> str:
        seen.append((must, name, size, kind, note))
        return "shown"

    assert (await agent.run("T")).output == "shown"
    # It stays a word where a value has to be given, is a choice, or can only be text.
    assert seen == [(word, None, None, word, word)]


def test_every_agent_has_it(sample_config: RuntimeConfig, fake_engine: FakeEngine) -> None:
    for agent in agents.build_all(sample_config, fake_engine).values():
        found: list[Any] = []
        agent.root_capability.apply(found.append)
        assert any(isinstance(c, ReadJsonText) for c in found)
