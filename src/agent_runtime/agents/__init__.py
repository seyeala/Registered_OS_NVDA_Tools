"""Build pydantic_ai Agents from AgentDefs.

The engine is passed in, typed by the ``TaskEngine`` protocol; this module never imports
``engine``. Build every agent once, before the engine launches.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic_ai import Agent, StructuredDict

from agent_runtime import models, tools
from agent_runtime.agents import context, telemetry
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, TaskEngine

__all__ = ["build", "build_all"]


def build(agent_def: AgentDef, config: RuntimeConfig, engine: TaskEngine) -> Agent[None, Any]:
    """The agent for ``agent_def``. Context management (``agents.context``) is built into
    every agent and stays inactive unless the task's mode turns it on.

    An agent whose entry names ``output_schema`` returns a dict that matches the schema
    (ADR-0011 layer 4); Pydantic AI sends an invalid output back to the model to fix, and
    the run fails with the validation error once the model's output retries are spent.

    With ``$AGENT_RT_OTEL`` set, the agent's runs, model requests and tool calls are exported
    as OpenTelemetry spans (``agents.telemetry``).
    """
    model = models.build(agent_def.model_profile, config)
    agent: Agent[None, Any] = Agent(
        model,
        # The profile's sampling settings, where the model sends them (WP25); patterns record
        # them with the task (``patterns.run_record``).
        model_settings=models.sampling_settings(agent_def.model_profile, config, model) or None,
        output_type=_output_type(agent_def, config),
        name=agent_def.id,  # must be unique and stable: durable engines key steps on it
        instructions=[agent_def.instructions, context.notes_instruction],
        toolsets=[
            *tools.build_toolsets(agent_def, config, engine.checkpoint),
            context.notes_toolset(),
        ],
        # Masking first: the durability capabilities then see the history that is sent.
        capabilities=[context.process_history(), *engine.durability_capabilities()],
    )
    agent.instrument = telemetry.instrumentation()  # None: not instrumented
    return agent


def _output_type(agent_def: AgentDef, config: RuntimeConfig) -> Any:
    if agent_def.output_schema is None:
        return str
    schema = config.output_schemas.get(agent_def.id)
    if schema is None:
        raise ConfigError(
            f"agent {agent_def.id!r}: output_schema {agent_def.output_schema!r} was not "
            "loaded; load the configuration with config.load"
        )
    # Validated: an output that does not match is sent back to the model to fix.
    return StructuredDict(copy.deepcopy(schema), validate=True)


def build_all(config: RuntimeConfig, engine: TaskEngine) -> dict[str, Agent[Any, Any]]:
    """Construct every configured agent once."""
    return {agent_id: build(defn, config, engine) for agent_id, defn in config.agents.items()}
