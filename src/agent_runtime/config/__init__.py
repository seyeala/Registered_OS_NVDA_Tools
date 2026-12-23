"""Load and validate the YAML configuration directory; resolve secret references."""

from __future__ import annotations

import copy
import dataclasses
import json
import math
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, TypeAdapter, ValidationError
from pydantic_ai import RunUsage, StructuredDict, UsageLimits
from pydantic_ai.exceptions import UsageLimitExceeded, UserError

from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    GateSettings,
    ModeDef,
    ProviderProfile,
    RuntimeConfig,
    SkillDef,
    ToolEntry,
)

__all__ = [
    "BUDGET_KEYS",
    "ConfigError",
    "TaskLimits",
    "RuntimeConfig",
    "budget_errors",
    "config_dir",
    "database_url",
    "load",
    "mode_role_errors",
    "resolve_secret",
    "secret_name",
]

def new_tokens(usage: RunUsage) -> int:
    """Tokens the provider had to process afresh: input not read from its prompt cache, plus
    output. A long agent run resends its whole history on every request, and most of it is a
    cache read, so ``total_tokens`` grows with the square of the turns while this does not."""
    return usage.input_tokens - usage.cache_read_tokens + usage.output_tokens


@dataclasses.dataclass(repr=False, kw_only=True)
class TaskLimits(UsageLimits):
    """pydantic_ai's ``UsageLimits`` plus ``new_tokens_limit`` (ADR-0011), checked where
    pydantic_ai checks its token limits: before each request, after each response, and on the
    provisional usage of a stream or continuation (which calls ``_check_token_limits``).

    Under Temporal, an activity rebuilds the limits as plain ``UsageLimits``, so the check
    inside an activity is skipped; the workflow still checks every response."""

    new_tokens_limit: int | None = None
    """The maximum of ``new_tokens(usage)``: input tokens not read from cache, plus output."""

    def has_token_limits(self) -> bool:
        return self.new_tokens_limit is not None or super().has_token_limits()

    def check_before_request(self, usage: RunUsage) -> None:
        super().check_before_request(usage)
        self._check_new_tokens(usage, "The next request would exceed")

    def _check_token_limits(self, usage: RunUsage) -> None:
        # pydantic_ai's private hook, called by check_tokens and by the provisional checks of
        # streamed and continued responses; overriding it covers every path.
        super()._check_token_limits(usage)
        self._check_new_tokens(usage, "Exceeded")

    def _check_new_tokens(self, usage: RunUsage, prefix: str) -> None:
        limit = self.new_tokens_limit
        if limit is not None and (spent := new_tokens(usage)) > limit:
            raise UsageLimitExceeded(
                f"{prefix} the new_tokens_limit of {limit} (new_tokens={spent})"
            )


# A mode's ``budgets`` keys: the limit fields of ``TaskLimits``, which are pydantic_ai's
# ``UsageLimits`` fields (request_limit, tool_calls_limit, input_tokens_limit,
# output_tokens_limit, total_tokens_limit, ...) plus ``new_tokens_limit``.
BUDGET_KEYS: tuple[str, ...] = tuple(
    f.name for f in dataclasses.fields(TaskLimits) if f.name.endswith("_limit")
)
# The one budget that may be fractional (US dollars); every other budget is a count.
_FRACTIONAL_BUDGETS = ("cost_limit",)
# Patterns that run a verifier gate, so the mode's ``escalation`` setting applies.
GATED_PATTERNS = ("execute_verify", "workflow")


def _read(path: Path, key: str | None, errors: list[str]) -> list[dict[str, Any]]:
    if not path.exists():
        errors.append(f"{path}: file not found")
        return []
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except yaml.YAMLError as exc:
        errors.append(f"{path}: invalid YAML: {exc}")
        return []
    except (OSError, UnicodeDecodeError) as exc:
        errors.append(f"{path}: cannot read: {exc}")
        return []
    if key and not isinstance(data, dict):
        errors.append(f"{path}: top level must be a mapping with a '{key}' list")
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
    """Read providers.yaml, tools.yaml, agents.yaml, modes/*.yaml and skills/*/SKILL.md from
    ``directory``.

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
        skills={skill.id: skill for skill in _skills(root / "skills", errors)},
    )
    for agent in cfg.agents.values():
        if agent.output_schema is not None:
            schema = _output_schema(root, agent.output_schema, errors, agent.id)
            if schema is not None:
                cfg.output_schemas[agent.id] = schema

    for agent in cfg.agents.values():
        for tool_id in agent.tools:
            if tool_id not in cfg.tools:
                errors.append(f"agent {agent.id!r} names unknown tool {tool_id!r}")
        for skill_id in agent.skills:
            if skill_id not in cfg.skills:
                errors.append(f"agent {agent.id!r} names unknown skill {skill_id!r}")
        problem = _check_profile(agent.model_profile, cfg)
        if problem:
            errors.append(f"agent {agent.id!r}: {problem}")
    for mode in cfg.modes.values():
        errors += mode_role_errors(mode, cfg.agents)
        errors += budget_errors(mode)
        errors += gate_errors(mode, cfg)
        errors += step_errors(mode, cfg)
        errors += endpoint_errors(mode, cfg)
    for kind, entries in (("provider", cfg.providers), ("tool", cfg.tools)):
        for entry in entries.values():
            if entry.credential_ref:
                try:
                    secret_name(entry.credential_ref)
                except ConfigError as exc:
                    errors.append(f"{kind} {entry.id!r}: {exc}")

    if errors:
        listed = "\n  - ".join(errors)
        raise ConfigError(f"invalid configuration in {root}:\n  - {listed}")
    return cfg


def _skills(directory: Path, errors: list[str]) -> list[SkillDef]:
    """The skills under ``directory``: each folder's ``SKILL.md`` starts with YAML front matter
    (between ``---`` lines) that holds a ``description``. The folder's name is the id."""
    out: list[SkillDef] = []
    folders = sorted(p for p in directory.iterdir() if p.is_dir()) if directory.is_dir() else []
    for folder in folders:
        path = folder / "SKILL.md"
        try:
            text = path.read_text(encoding="utf-8")
            head = text.split("---", 2)[1] if text.startswith("---") else ""
            meta = yaml.safe_load(head)
        except (OSError, UnicodeDecodeError, IndexError, yaml.YAMLError) as exc:
            errors.append(f"skill {folder.name!r}: cannot read SKILL.md: {type(exc).__name__}")
            continue
        description = meta.get("description") if isinstance(meta, dict) else None
        if not isinstance(description, str) or not description.strip():
            errors.append(f"skill {folder.name!r}: SKILL.md front matter needs a description")
            continue
        out.append(
            SkillDef(id=folder.name, description=" ".join(description.split()), path=str(folder))
        )
    return out


def endpoint_errors(mode: ModeDef, cfg: RuntimeConfig) -> list[str]:
    """Problems with the model profiles ``mode`` names for its roles, steps and checkers, or
    lists in ``endpoints`` (ADR-0012)."""
    named: list[tuple[str, Any]] = [("endpoints", profile) for profile in mode.endpoints]
    named += [
        (f"role {role!r}", spec["model_profile"])
        for role, spec in mode.roles.items()
        if "model_profile" in spec
    ]
    for step in mode.steps:
        named.append((f"step {step.id!r}", step.model_profile))
        if step.gate is not None:
            named.append((f"step {step.id!r} gate checker", step.gate.checker_model_profile))
    if mode.gate is not None:
        named.append(("gate checker", mode.gate.checker_model_profile))
    errors: list[str] = []
    for where, profile in named:
        if profile is None:
            continue
        problem = _check_profile(profile, cfg) if isinstance(profile, str) else (
            f"model_profile must be text, got {profile!r}"
        )
        if problem:
            errors.append(f"mode '{mode.id}@{mode.version}' {where}: {problem}")
    return errors


def _output_schema(
    root: Path, name: str, errors: list[str], agent_id: str
) -> dict[str, Any] | None:
    """The JSON Schema file ``name`` under ``root``, checked as Pydantic AI will use it."""
    where = f"agent {agent_id!r}: output_schema {name!r}"
    path = (root / name).resolve()
    if not path.is_relative_to(root.resolve()):
        errors.append(f"{where} is outside the config directory")
        return None
    try:
        schema = json.loads(path.read_text(encoding="utf-8"), parse_constant=_no_constant)
    except OSError as exc:
        errors.append(f"{where} cannot be read: {exc.strerror or exc}")
        return None
    except (ValueError, RecursionError) as exc:
        errors.append(f"{where} is not valid JSON: {exc}")
        return None
    if not isinstance(schema, dict):
        errors.append(f"{where} must be a JSON object (a schema of type 'object')")
        return None
    outside = sorted(ref for ref in _refs(schema) if not ref.startswith("#"))
    if outside:
        errors.append(f"{where}: $ref must point inside the schema, not {outside[0]!r}")
        return None
    try:
        # As agents.build will use it: StructuredDict refuses a schema that is not an object or
        # not valid, and the JSON schema the model is given is built as the Agent builds it.
        TypeAdapter(StructuredDict(copy.deepcopy(schema), validate=True)).json_schema()
    except (UserError, TypeError, ValueError, KeyError, RecursionError) as exc:
        errors.append(f"{where}: {type(exc).__name__}: {exc}")
        return None
    return schema


def _no_constant(name: str) -> Any:
    raise ValueError(f"{name} is not JSON")


def _refs(node: Any) -> list[str]:
    """Every ``$ref`` value in a JSON schema."""
    if isinstance(node, dict):
        found = [node["$ref"]] if isinstance(node.get("$ref"), str) else []
        return found + [ref for value in node.values() for ref in _refs(value)]
    if isinstance(node, list):
        return [ref for value in node for ref in _refs(value)]
    return []


def mode_role_errors(mode: ModeDef, agents: Mapping[str, AgentDef]) -> list[str]:
    """Problems with the agents ``mode``'s roles name. A role need not name an agent, but an
    ``agent`` it gives must be the id of a known agent."""
    errors: list[str] = []
    label = f"{mode.id}@{mode.version}"
    for role, spec in mode.roles.items():
        if "agent" not in spec:
            continue
        where = f"mode {label!r} role {role!r}"
        agent_id = spec["agent"]
        if not isinstance(agent_id, str) or not agent_id:
            errors.append(f"{where}: agent must be an agent id, got {agent_id!r}")
        elif agent_id not in agents:
            errors.append(f"{where} names unknown agent {agent_id!r}")
    return errors


def gate_errors(mode: ModeDef, cfg: RuntimeConfig) -> list[str]:
    """Problems with ``mode``'s verifier gate: only pattern ``execute_verify`` uses one, only it
    and ``workflow`` (whose steps have gates) use ``escalation``, and a checker must be a known
    agent whose tools only read (ADR-0011 layers 5 and 7)."""
    where = f"mode '{mode.id}@{mode.version}'"
    if mode.escalation != "off" and mode.pattern not in GATED_PATTERNS:
        return [f"{where}: escalation is used only by patterns {list(GATED_PATTERNS)}"]
    gate = mode.gate
    if gate is None:
        if mode.pattern == "execute_verify":
            return [f"{where}: pattern 'execute_verify' needs a gate"]
        return []
    if mode.pattern != "execute_verify":
        hint = "; give each step its own gate" if mode.pattern == "workflow" else ""
        return [
            f"{where}: gate is used only by pattern 'execute_verify', not {mode.pattern!r}{hint}"
        ]
    return _gate_settings_errors(f"{where} gate", gate, cfg)


def _gate_settings_errors(where: str, gate: GateSettings, cfg: RuntimeConfig) -> list[str]:
    errors: list[str] = []
    ids = [check.id for check in gate.checks]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    errors += [f"{where}.checks: duplicate id {i!r}" for i in duplicates]
    if gate.checker is None:
        return errors
    checker = cfg.agents.get(gate.checker)
    if checker is None:
        return [*errors, f"{where}.checker names unknown agent {gate.checker!r}"]
    if checker.output_schema is not None:
        errors.append(
            f"{where}.checker {checker.id!r} must not name an output_schema: "
            "the gate gives the checker its verdict type"
        )
    errors += [
        f"{where}.checker {checker.id!r} may only have read tools; "
        f"{tool_id!r} has effects {cfg.tools[tool_id].effects!r}"
        for tool_id in checker.tools
        if tool_id in cfg.tools and cfg.tools[tool_id].effects != "read"
    ]
    return errors


def step_errors(mode: ModeDef, cfg: RuntimeConfig) -> list[str]:
    """Problems with ``mode``'s steps (pattern ``workflow``, ADR-0011 layers 1-2): it needs at
    least one, only it uses them, ids are unique, each agent is known, every step but the last
    has a hand-off schema (its agent's ``output_schema``), and each step's gate is valid."""
    where = f"mode '{mode.id}@{mode.version}'"
    if mode.pattern != "workflow":
        if mode.steps:
            return [f"{where}: steps are used only by pattern 'workflow', not {mode.pattern!r}"]
        return []
    if not mode.steps:
        return [f"{where}: pattern 'workflow' needs at least one step"]
    errors: list[str] = []
    ids = [step.id for step in mode.steps]
    errors += [
        f"{where} steps: duplicate id {i!r}" for i in sorted({i for i in ids if ids.count(i) > 1})
    ]
    last = len(mode.steps) - 1
    for index, step in enumerate(mode.steps):
        at = f"{where} step {step.id!r}"
        agent = cfg.agents.get(step.agent)
        if agent is None:
            errors.append(f"{at} names unknown agent {step.agent!r}")
        elif index < last and agent.output_schema is None:
            errors.append(
                f"{at}: agent {agent.id!r} needs an output_schema, the step's hand-off schema "
                "(every step but the last hands a validated object to the next)"
            )
        if step.gate is not None:
            errors += _gate_settings_errors(f"{at} gate", step.gate, cfg)
    return errors


def budget_errors(mode: ModeDef) -> list[str]:
    """Problems with ``mode``'s budgets: each key must be one of ``BUDGET_KEYS`` and each value
    a finite number >= 0, a whole number except for ``cost_limit``. An ``overridable`` path
    ``budgets.<key>`` must name one of ``BUDGET_KEYS`` too."""
    label = f"{mode.id}@{mode.version}"
    errors = _budget_errors(mode.budgets, f"mode {label!r} budgets")
    for step in mode.steps:
        errors += _budget_errors(step.budgets, f"mode {label!r} step {step.id!r} budgets")
    for path in mode.overridable:
        head, _, key = path.partition(".")
        if head == "budgets" and key and key not in BUDGET_KEYS:
            errors.append(
                f"mode {label!r} overridable {path!r} names unknown budget {key!r}; "
                f"valid budgets: {list(BUDGET_KEYS)}"
            )
    return errors


def _budget_errors(budgets: Mapping[str, float], prefix: str) -> list[str]:
    errors: list[str] = []
    for key, value in budgets.items():
        where = f"{prefix}.{key}"
        if key not in BUDGET_KEYS:
            errors.append(f"{where}: unknown budget; valid budgets: {list(BUDGET_KEYS)}")
        elif not math.isfinite(value) or value < 0:
            errors.append(f"{where}: must be a number >= 0, got {value!r}")
        elif key not in _FRACTIONAL_BUDGETS and value != int(value):
            errors.append(f"{where}: must be a whole number, got {value!r}")
    return errors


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


def secret_name(ref: str) -> str:
    """The environment variable a ``credential_ref`` names. Only ``env://NAME`` is supported.
    The error does not show ``ref``: a key pasted there by mistake must not reach a log."""
    scheme, sep, name = ref.partition("://")
    if not sep or scheme != "env" or not name:
        raise ConfigError("unsupported credential_ref; expected 'env://NAME'")
    return name


def resolve_secret(ref: str) -> str:
    """Resolve a ``credential_ref``. Only ``env://NAME`` is supported."""
    name = secret_name(ref)
    value = os.environ.get(name)
    if not value:
        raise ConfigError(f"environment variable {name!r} is not set (needed by {ref!r})")
    return value


DEFAULT_DATABASE_URL = "sqlite:///agent_runtime.sqlite"


def config_dir() -> Path:
    """The configuration directory: ``$AGENT_RT_CONFIG``, else ``./config``."""
    return Path(os.environ.get("AGENT_RT_CONFIG") or "config")


def database_url() -> str:
    """The engine's system database: ``$DBOS_SYSTEM_DATABASE_URL``, else a local SQLite file."""
    return os.environ.get("DBOS_SYSTEM_DATABASE_URL") or DEFAULT_DATABASE_URL
