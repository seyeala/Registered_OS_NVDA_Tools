"""WP5: agent builder."""

from __future__ import annotations

from agent_runtime import agents
from agent_runtime.contracts import RuntimeConfig
from tests.conftest import FakeEngine


async def test_build_and_run_demo_agent(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    agent = agents.build(sample_config.agents["demo.assistant"], sample_config, fake_engine)
    assert agent.name == "demo.assistant"
    async with agent:
        result = await agent.run("hello")
    assert result.output


def test_build_all(sample_config: RuntimeConfig, fake_engine: FakeEngine) -> None:
    built = agents.build_all(sample_config, fake_engine)
    assert set(built) == set(sample_config.agents)
