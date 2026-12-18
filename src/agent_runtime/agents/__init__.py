"""Build pydantic_ai Agents from AgentDefs.

The engine is passed in, typed by the ``TaskEngine`` protocol; this module never imports
``engine``. Build every agent once, before the engine launches.
"""

from __future__ import annotations

from typing import Any

from pydantic_ai import Agent

from agent_runtime import models, tools
from agent_runtime.agents import context
from agent_runtime.contracts import AgentDef, RuntimeConfig, TaskEngine

__all__ = ["build", "build_all"]


def build(agent_def: AgentDef, config: RuntimeConfig, engine: TaskEngine) -> Agent[None, str]:
    """The agent for ``agent_def``. Context management (``agents.context``) is built into
    every agent and stays inactive unless the task's mode turns it on."""
    return Agent(
        models.build(agent_def.model_profile, config),
        name=agent_def.id,  # must be unique and stable: durable engines key steps on it
        instructions=[agent_def.instructions, context.notes_instruction],
        toolsets=[
            *tools.build_toolsets(agent_def, config, engine.checkpoint),
            context.notes_toolset(),
        ],
        # Masking first: the durability capabilities then see the history that is sent.
        capabilities=[context.process_history(), *engine.durability_capabilities()],
    )


def build_all(config: RuntimeConfig, engine: TaskEngine) -> dict[str, Agent[Any, str]]:
    """Construct every configured agent once."""
    return {agent_id: build(defn, config, engine) for agent_id, defn in config.agents.items()}
