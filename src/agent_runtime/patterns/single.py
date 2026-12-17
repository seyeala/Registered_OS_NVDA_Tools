"""The ``single`` pattern: one run of the requested agent."""

from __future__ import annotations

from agent_runtime.contracts import AgentFactory, ResolvedRun
from agent_runtime.patterns import register, run_agent


@register("single")
async def single(run: ResolvedRun, agent_for: AgentFactory) -> str:
    return await run_agent(agent_for(run.agent.id), run.input)
