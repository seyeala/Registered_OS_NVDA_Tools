"""WP4: tool registry loads python and MCP tools; non-enabled tools are hidden."""

from __future__ import annotations

from pydantic_ai import Agent
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.test import TestModel

from agent_runtime import tools
from agent_runtime.contracts import RuntimeConfig, ToolEntry
from tests.conftest import FakeEngine


def _tool_returns(result) -> dict[str, object]:
    return {
        part.tool_name: part.content
        for msg in result.all_messages()
        for part in msg.parts
        if isinstance(part, ToolReturnPart)
    }


async def test_agent_calls_both_demo_tools(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    defn = sample_config.agents["demo.assistant"]
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    model = TestModel()
    agent = Agent(model, name="t.tools", toolsets=toolsets)
    async with agent:
        result = await agent.run("count and add")
    names = {t.name for t in model.last_model_request_parameters.function_tools}
    assert names == {"word_count", "add"}
    returns = _tool_returns(result)
    assert set(returns) == {"word_count", "add"}
    assert isinstance(returns["add"], int)


def test_proposed_tool_is_not_exposed(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    assert sample_config.tools["demo.shout"].status == "proposed"
    defn = sample_config.agents["demo.assistant"]
    ids = [ts.id for ts in tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)]
    assert ids == ["demo.word_count", "demo.add"]


def test_write_tool_is_checkpointed(sample_config: RuntimeConfig, fake_engine: FakeEngine) -> None:
    sample_config.tools["demo.shout"] = ToolEntry(
        id="demo.shout", kind="python", target="agent_runtime.demo.tools:shout",
        effects="write", status="enabled",
    )
    defn = sample_config.agents["demo.assistant"]
    tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    assert fake_engine.checkpointed == ["shout"]
