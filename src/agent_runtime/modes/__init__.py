"""Resolve a task request's mode and overrides into the run the engine executes."""

from __future__ import annotations

from agent_runtime.contracts import ConfigError, ResolvedRun, RuntimeConfig, TaskRequest

__all__ = ["label", "resolve"]


def label(run: ResolvedRun) -> str:
    """The resolved mode as ``id@version``."""
    return f"{run.mode.id}@{run.mode.version}"


def resolve(request: TaskRequest, config: RuntimeConfig) -> ResolvedRun:
    agent = config.agents.get(request.agent)
    if agent is None:
        raise ConfigError(f"unknown agent {request.agent!r}; known: {sorted(config.agents)}")
    mode = config.mode(request.mode)
    rejected = sorted(set(request.overrides) - set(mode.overridable))
    if rejected:
        raise ConfigError(
            f"mode {mode.id!r} does not allow overriding {rejected}; "
            f"allowed: {mode.overridable}"
        )
    return ResolvedRun(agent=agent, mode=mode, params=dict(request.overrides), input=request.input)
