"""The ``single`` pattern: one run of the requested agent, or of ``roles.executor`` if set."""

from __future__ import annotations

from agent_runtime.contracts import AgentFactory, ResolvedRun
from agent_runtime.patterns import register, role_agent, run_agent


@register("single")
async def single(run: ResolvedRun, agent_for: AgentFactory) -> str:
    executor = agent_for(role_agent(run, "executor", default=run.agent.id))
    return await run_agent(executor, run.input, hand_in=True)
