"""Resolve a task request's mode and overrides into the run the engine executes.

A request names a mode as ``id`` (the highest version) or ``id@version`` (pinned). Overrides
are dotted paths, and each must appear exactly in the mode's ``overridable`` list. Paths under
``roles`` or ``budgets`` change a copy of the mode, so ``ResolvedRun.mode`` is the mode that
actually runs; every other path becomes a pattern parameter in ``ResolvedRun.params``.

Every agent the effective mode's roles name must be known, and must have no tool the task's
agent lacks: a mode may narrow the tool set but never widen it.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import ValidationError

from agent_runtime.config import mode_role_errors
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    ModeDef,
    ResolvedRun,
    RuntimeConfig,
    TaskRequest,
)

__all__ = ["MODE_FIELDS", "label", "parse_mode", "resolve"]

# Top-level mode fields an override may change. Anything else is a pattern parameter.
MODE_FIELDS = ("roles", "budgets")


def label(run: ResolvedRun) -> str:
    """The resolved mode as ``id@version``."""
    return f"{run.mode.id}@{run.mode.version}"


def parse_mode(ref: str) -> tuple[str, int | None]:
    """Split ``"id"`` or ``"id@version"`` into ``(id, version or None)``."""
    mode_id, sep, version = ref.partition("@")
    if not sep:
        return mode_id, None
    if not (version.isascii() and version.isdigit()):
        raise ConfigError(f"mode {ref!r}: version must be a whole number, as in 'id@1'")
    return mode_id, int(version)


def resolve(request: TaskRequest, config: RuntimeConfig) -> ResolvedRun:
    agent = config.agents.get(request.agent)
    if agent is None:
        raise ConfigError(f"unknown agent {request.agent!r}; known: {sorted(config.agents)}")
    mode = config.mode(*parse_mode(request.mode))
    name = f"{mode.id}@{mode.version}"

    rejected = sorted(key for key in request.overrides if key not in mode.overridable)
    if rejected:
        keys = ", ".join(repr(k) for k in rejected)
        raise ConfigError(
            f"mode {name!r} does not allow overriding {keys}; allowed: {mode.overridable}"
        )

    mode_data = copy.deepcopy(mode.model_dump())  # overrides never change the loaded config
    params: dict[str, Any] = {}
    for key, value in request.overrides.items():
        if key.split(".", 1)[0] in MODE_FIELDS:
            _set_path(mode_data, key, value)
        else:
            params[key] = value
    try:
        effective = ModeDef.model_validate(mode_data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ConfigError(f"invalid override for mode {name!r}: {problems}") from None

    role_errors = mode_role_errors(effective, config.agents)
    if role_errors:
        raise ConfigError(f"{'; '.join(role_errors)}; known agents: {sorted(config.agents)}")
    _check_tools_not_widened(effective, agent, config)
    return ResolvedRun(agent=agent, mode=effective, params=params, input=request.input)


def _check_tools_not_widened(mode: ModeDef, agent: AgentDef, config: RuntimeConfig) -> None:
    """Reject a role agent with a tool the task's agent does not have."""
    name = f"{mode.id}@{mode.version}"
    for role, spec in mode.roles.items():
        if "agent" not in spec:
            continue  # the pattern's default, e.g. the task's own agent
        role_agent = config.agents[spec["agent"]]
        extra = sorted(set(role_agent.tools) - set(agent.tools))
        if extra:
            raise ConfigError(
                f"mode {name!r} role {role!r} agent {role_agent.id!r} has "
                f"tools {extra} that task agent {agent.id!r} lacks; a mode may narrow the "
                "tool set but never widen it"
            )


def _set_path(data: dict[str, Any], key: str, value: Any) -> None:
    """Set ``data[a][b][c] = value`` for ``key == "a.b.c"``, creating missing mappings."""
    *parents, leaf = key.split(".")
    node = data
    for part in parents:
        child = node.setdefault(part, {})
        if not isinstance(child, dict):
            raise ConfigError(f"override {key!r}: {part!r} is not a mapping")
        node = child
    node[leaf] = value
