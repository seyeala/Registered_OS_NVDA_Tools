"""Resolve a task request's mode and overrides into the run the engine executes.

A request names a mode as ``id`` (the highest version) or ``id@version`` (pinned). Overrides
are dotted paths, and each must appear exactly in the mode's ``overridable`` list. Paths under
``roles``, ``budgets`` or ``context`` change a copy of the mode, so ``ResolvedRun.mode`` is the
mode that actually runs; every other path becomes a pattern parameter in ``ResolvedRun.params``.

Every agent the effective mode's roles name must be known, and must have no tool the task's
agent lacks: a mode may narrow the tool set but never widen it.

Endpoints (ADR-0012): a role's ``model_profile`` must be one the mode sets or lists in
``endpoints``, because the worker builds every agent before it takes a task.

Steps (pattern ``workflow``): each step's agent obeys the same rule as a role's; each step's
``budgets`` are checked like the mode's, and ``step_limits`` turns them into per-step limits.

Budgets: the effective mode's ``budgets`` must pass ``config.budget_errors`` (keys are
pydantic_ai ``UsageLimits`` field names, plus ``new_tokens_limit``), so a ``budgets.<key>``
override is checked like the loaded configuration. ``usage_limits`` turns them into the task's
``TaskLimits``.

Pairs (ADR-0014): ``pair`` turns a run of a mode with ``pair: true`` into the two runs whose
histories are saved: itself, and one run of the same executor under the same budgets.

``max_minutes`` from the request bounds the whole task; it must be a whole number >= 1.
"""

from __future__ import annotations

import copy
from decimal import Decimal
from typing import Any

from pydantic import ValidationError

from agent_runtime.config import TaskLimits, budget_errors, mode_role_errors
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    ModeDef,
    PairSide,
    ResolvedRun,
    RuntimeConfig,
    TaskRequest,
    ToolEntry,
    agent_ref,
)

__all__ = ["MODE_FIELDS", "label", "pair", "parse_mode", "resolve", "step_limits", "usage_limits"]

# Top-level mode fields an override may change. Anything else is a pattern parameter.
MODE_FIELDS = ("roles", "budgets", "context")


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
    problems = budget_errors(effective)
    if problems:
        raise ConfigError(f"invalid budgets for mode {name!r}: {'; '.join(problems)}")
    _check_endpoints(effective, agent, config)
    _check_tools_not_widened(effective, agent, config)
    max_minutes = request.max_minutes
    if max_minutes is not None and (isinstance(max_minutes, bool) or max_minutes < 1):
        raise ConfigError(f"max_minutes must be a whole number >= 1, got {max_minutes!r}")
    return ResolvedRun(
        agent=agent, mode=effective, params=params, input=request.input, max_minutes=max_minutes
    )


def pair(
    run: ResolvedRun, config: RuntimeConfig, task_id: str
) -> tuple[ResolvedRun, ResolvedRun] | None:
    """The run and the single run it is compared with, both marked to save their history; ``None``
    when the mode does not record pairs or the executor has a tool that must not run twice."""
    wanted = run.params.get("pair", run.mode.pair)
    if not isinstance(wanted, bool):
        raise ConfigError(f"pair must be true or false, got {wanted!r}")
    executor = run.mode.roles.get("executor", {})
    tools = config.agents[executor.get("agent", run.agent.id)].tools
    if not wanted or run.mode.pattern == "single" or not all(
        _repeatable(config.tools[tool]) for tool in tools
    ):
        return None
    single = ModeDef(
        id=f"{run.mode.id}-single",
        version=run.mode.version,
        pattern="single",
        roles={"executor": executor} if executor else {},
        budgets=run.mode.budgets,
        context=run.mode.context,
        status=run.mode.status,
    )
    return (
        run.model_copy(update={"pair": PairSide(id=task_id, side="mode")}),
        run.model_copy(
            update={"mode": single, "params": {}, "pair": PairSide(id=task_id, side="single")}
        ),
    )


def _repeatable(tool: ToolEntry) -> bool:
    """Whether a second run may use the tool too: it only reads, or runs code where the code can
    change nothing, and asks nobody. A tool that is not enabled is not loaded at all."""
    if tool.status != "enabled":
        return True
    return tool.approval != "always" and (tool.effects == "read" or tool.kind == "python-sandbox")


def usage_limits(run: ResolvedRun) -> TaskLimits | None:
    """The task's usage limits, from its mode's ``budgets``; ``None`` when the mode sets none.

    The limits cap the whole task, across every agent the pattern runs. Limits the budgets leave
    out keep pydantic_ai's ``UsageLimits`` defaults: at most 50 requests, the rest unlimited. With
    ``None``, the pattern's own default request limit applies (also 50).
    """
    if not run.mode.budgets:
        return None
    problems = budget_errors(run.mode)
    if problems:
        raise ConfigError("; ".join(problems))
    return _limits(run.mode.budgets)


def step_limits(run: ResolvedRun) -> dict[str, TaskLimits]:
    """The usage limits of each workflow step that sets ``budgets``, by step id (pattern
    ``workflow``). Each holds that step alone; a step without budgets runs under the task's
    limits (``usage_limits``), counted for that step alone too."""
    problems = budget_errors(run.mode)
    if problems:
        raise ConfigError("; ".join(problems))
    return {step.id: _limits(step.budgets) for step in run.mode.steps if step.budgets}


def _limits(budgets: dict[str, float]) -> TaskLimits:
    return TaskLimits(
        **{
            key: Decimal(str(value)) if key == "cost_limit" else int(value)
            for key, value in budgets.items()
        }
    )


def _check_endpoints(mode: ModeDef, agent: AgentDef, config: RuntimeConfig) -> None:
    """Reject a role on a model profile no worker built its agent for."""
    variants = config.agent_variants()
    for agent_id, profile in mode.agent_uses(agent.id):
        if profile is not None and (
            not isinstance(profile, str)
            or not profile
            or agent_ref(agent_id, profile) not in variants
        ):
            raise ConfigError(
                f"mode '{mode.id}@{mode.version}' may not run agent {agent_id!r} on model "
                f"profile {profile!r}; endpoints it lists: {mode.endpoints}"
            )


def _check_tools_not_widened(mode: ModeDef, agent: AgentDef, config: RuntimeConfig) -> None:
    """Reject a role or step agent with a tool the task's agent does not have."""
    name = f"{mode.id}@{mode.version}"
    used = [(f"role {r!r}", spec["agent"]) for r, spec in mode.roles.items() if "agent" in spec]
    used += [(f"step {step.id!r}", step.agent) for step in mode.steps]
    for where, agent_id in used:
        role_agent = config.agents[agent_id]
        extra = sorted(set(role_agent.tools) - set(agent.tools))
        if extra:
            raise ConfigError(
                f"mode {name!r} {where} agent {role_agent.id!r} has "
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
