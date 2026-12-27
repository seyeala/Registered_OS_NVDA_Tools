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
from agent_runtime.agents.arguments import ReadJsonText
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    ContextSettings,
    RuntimeConfig,
    TaskEngine,
)

__all__ = ["build", "build_all"]


def build(
    agent_def: AgentDef, config: RuntimeConfig, engine: TaskEngine, name: str | None = None
) -> Agent[None, Any]:
    """The agent for ``agent_def``. Context management (``agents.context``) is built into
    every agent and stays inactive unless the task's mode turns it on.

    An agent whose entry names ``output_schema`` returns a dict that matches the schema
    (ADR-0011 layer 4); Pydantic AI sends an invalid output back to the model to fix, and
    the run fails with the validation error once the model's output retries are spent.

    ``name`` is the agent's name if not its id (``agent_ref``, ADR-0012). An agent with
    ``skills`` is told of them and gets the ``read_skill`` tool (``tools.skills``).

    With ``$AGENT_RT_OTEL`` set, the agent's runs, model requests and tool calls are exported
    as OpenTelemetry spans (``agents.telemetry``).
    """
    model = models.build(agent_def.model_profile, config)
    skills = tools.agent_skills(agent_def, config)
    agent: Agent[None, Any] = Agent(
        model,
        # The profile's sampling settings, where the model sends them (WP25); patterns record
        # them with the task (``patterns.run_record``).
        model_settings=models.sampling_settings(agent_def.model_profile, config, model) or None,
        output_type=_output_type(agent_def, config),
        name=name or agent_def.id,  # must be unique and stable: durable engines key steps on it
        instructions=[
            agent_def.instructions,
            *([tools.skills.instructions(skills)] if skills else []),
            context.notes_instruction,
        ],
        toolsets=[
            *tools.build_toolsets(agent_def, config, engine.checkpoint),
            *([tools.skills_toolset(skills)] if skills else []),
            context.notes_toolset(),
        ],
        # Masking first: the durability capabilities then see the history that is sent.
        capabilities=[
            context.process_history(),
            ReadJsonText(),
            *engine.durability_capabilities(),
        ],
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
    """Construct every agent a task may run once, by ``agent_ref``: every configured agent, and
    those the modes run on another endpoint (``RuntimeConfig.agent_variants``)."""
    global _loaded
    built = {agent_id: build(defn, config, engine) for agent_id, defn in config.agents.items()}
    for ref, defn in config.agent_variants().items():
        if ref in built:
            continue
        own = config.agents[defn.id].model_profile == defn.model_profile
        built[ref] = built[defn.id] if own else build(defn, config, engine, name=ref)
    _loaded = (built, config)
    return built


# What ``build_all`` last built, for ``tool_catalog``: a recorded step (an activity on Temporal)
# gets plain data, so it finds the agent by name in its worker process.
_loaded: tuple[dict[str, Agent[Any, Any]], RuntimeConfig] | None = None


async def tool_catalog(ref: str) -> list[dict[str, Any]]:
    """The registered tools of the agent ``ref`` (an ``agent_ref``), as plain data: ``name``,
    ``description``, ``parameters`` (JSON Schema), ``effects`` and ``more`` (``ToolEntry.more``
    for that tool, or ``None``). Asks MCP servers for theirs, so run it in a recorded step."""
    if _loaded is None:
        raise ConfigError("no agents are built")
    built, config = _loaded
    return await tools.catalog(built[ref], config)


async def page_text(url: str) -> str | None:
    """``tools.page_text``, for a pattern. Network I/O, so run it in a recorded step."""
    return await tools.page_text(url)


async def offered_tools(ref: str, settings: ContextSettings) -> list[dict[str, Any]]:
    """Name, description and parameters of every tool the agent's model is offered under a mode's
    ``context`` settings: those of ``tool_catalog``, ``read_skill`` and ``update_notes``."""
    if _loaded is None:
        raise ConfigError("no agents are built")
    with context.use(settings):
        return await tools.definitions(_loaded[0][ref])
