"""Orchestration patterns, registered by name. A mode's ``pattern`` selects one."""

from __future__ import annotations

from collections.abc import Callable

from agent_runtime import agents
from agent_runtime.contracts import (
    AgentFactory,
    ConfigError,
    Pattern,
    RuntimeConfig,
    TaskEngine,
)

__all__ = ["agent_factory", "get", "names", "register"]

_PATTERNS: dict[str, Pattern] = {}


def register(name: str) -> Callable[[Pattern], Pattern]:
    def deco(fn: Pattern) -> Pattern:
        _PATTERNS[name] = fn
        return fn

    return deco


def names() -> list[str]:
    return sorted(_PATTERNS)


def get(name: str) -> Pattern:
    try:
        return _PATTERNS[name]
    except KeyError:
        raise ConfigError(f"unknown pattern {name!r}; valid patterns: {names()}") from None


def agent_factory(config: RuntimeConfig, engine: TaskEngine) -> AgentFactory:
    """Build every agent now and return a lookup by agent id.

    Call this before the engine launches: durable engines register agents at construction.
    """
    built = agents.build_all(config, engine)

    def factory(agent_id: str):
        try:
            return built[agent_id]
        except KeyError:
            raise ConfigError(f"unknown agent {agent_id!r}; known: {sorted(built)}") from None

    return factory


from agent_runtime.patterns import single  # noqa: E402,F401  (registers "single")
