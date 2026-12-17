"""The ``single`` pattern: one run of the requested agent."""

from __future__ import annotations

from agent_runtime.contracts import AgentFactory, ResolvedRun
from agent_runtime.patterns import register


@register("single")
async def single(run: ResolvedRun, agent_for: AgentFactory) -> str:
    agent = agent_for(run.agent.id)
    result = await agent.run(run.input)
    return result.output
