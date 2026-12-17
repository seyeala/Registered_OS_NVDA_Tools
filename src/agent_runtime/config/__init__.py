"""Load and validate the YAML configuration directory; resolve secret references."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from agent_runtime.contracts import AgentDef, ModeDef, ProviderProfile, ToolEntry

__all__ = ["ConfigError", "RuntimeConfig", "load", "resolve_secret"]


class ConfigError(Exception):
    """Configuration is invalid. The message lists every problem found."""


class RuntimeConfig(BaseModel):
    providers: dict[str, ProviderProfile]
    tools: dict[str, ToolEntry]
    agents: dict[str, AgentDef]
    modes: dict[str, ModeDef]  # keyed "id@version"

    def mode(self, mode_id: str, version: int | None = None) -> ModeDef:
        """Return a mode by id; without a version, the highest version."""
        found = [m for m in self.modes.values() if m.id == mode_id]
        if version is not None:
            found = [m for m in found if m.version == version]
        if not found:
            known = sorted(self.modes)
            raise ConfigError(f"unknown mode {mode_id!r}; known modes: {known}")
        return max(found, key=lambda m: m.version)


def _read(path: Path, key: str | None, errors: list[str]) -> list[dict[str, Any]]:
    if not path.exists():
        errors.append(f"{path}: file not found")
        return []
    try:
        data = yaml.safe_load(path.read_text()) or {}
    except yaml.YAMLError as exc:
        errors.append(f"{path}: invalid YAML: {exc}")
        return []
    items = data.get(key, []) if key else [data]
    if not isinstance(items, list):
        errors.append(f"{path}: '{key}' must be a list")
        return []
    return items


def _parse[T: BaseModel](
    cls: type[T], items: list[dict[str, Any]], path: Path, errors: list[str]
) -> list[T]:
    out: list[T] = []
    for i, raw in enumerate(items):
        try:
            out.append(cls.model_validate(raw))
        except ValidationError as exc:
            label = raw.get("id", f"entry {i}") if isinstance(raw, dict) else f"entry {i}"
            for err in exc.errors():
                loc = ".".join(str(p) for p in err["loc"])
                errors.append(f"{path}: {cls.__name__} {label!r}: {loc}: {err['msg']}")
    return out


def _index[T: BaseModel](
    items: list[T], key: Callable[[T], str], kind: str, errors: list[str]
) -> dict[str, T]:
    out: dict[str, T] = {}
    for item in items:
        k = key(item)
        if k in out:
            errors.append(f"duplicate {kind} id {k!r}")
        out[k] = item
    return out


def load(directory: str | Path) -> RuntimeConfig:
    """Read providers.yaml, tools.yaml, agents.yaml and modes/*.yaml from ``directory``.

    Raises ConfigError listing every invalid entry, duplicate id and unknown reference.
    Secrets are not resolved here, so loading works offline with no keys set.
    """
    root = Path(directory)
    errors: list[str] = []

    p_path, t_path, a_path = root / "providers.yaml", root / "tools.yaml", root / "agents.yaml"
    providers = _parse(ProviderProfile, _read(p_path, "providers", errors), p_path, errors)
    tools = _parse(ToolEntry, _read(t_path, "tools", errors), t_path, errors)
    agents = _parse(AgentDef, _read(a_path, "agents", errors), a_path, errors)
    modes: list[ModeDef] = []
    for m_path in sorted((root / "modes").glob("*.yaml")):
        modes += _parse(ModeDef, _read(m_path, None, errors), m_path, errors)

    cfg = RuntimeConfig(
        providers=_index(providers, lambda p: p.id, "provider", errors),
        tools=_index(tools, lambda t: t.id, "tool", errors),
        agents=_index(agents, lambda a: a.id, "agent", errors),
        modes=_index(modes, lambda m: f"{m.id}@{m.version}", "mode", errors),
    )

    for agent in cfg.agents.values():
        for tool_id in agent.tools:
            if tool_id not in cfg.tools:
                errors.append(f"agent {agent.id!r} names unknown tool {tool_id!r}")
        problem = _check_profile(agent.model_profile, cfg)
        if problem:
            errors.append(f"agent {agent.id!r}: {problem}")

    if errors:
        listed = "\n  - ".join(errors)
        raise ConfigError(f"invalid configuration in {root}:\n  - {listed}")
    return cfg


def _check_profile(profile_ref: str, cfg: RuntimeConfig) -> str | None:
    provider_id, sep, capability = profile_ref.partition("/")
    if not sep or not capability:
        return f"model_profile {profile_ref!r} must look like 'provider_id/capability'"
    provider = cfg.providers.get(provider_id)
    if provider is None:
        return f"model_profile {profile_ref!r} names unknown provider {provider_id!r}"
    if not any(capability in m.capabilities for m in provider.models):
        return f"provider {provider_id!r} has no model with capability {capability!r}"
    return None


def resolve_secret(ref: str) -> str:
    """Resolve a ``credential_ref``. Only ``env://NAME`` is supported."""
    scheme, sep, name = ref.partition("://")
    if not sep or scheme != "env" or not name:
        raise ConfigError(f"unsupported credential_ref {ref!r}; expected 'env://NAME'")
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"environment variable {name!r} is not set (needed by {ref!r})")
    return value
