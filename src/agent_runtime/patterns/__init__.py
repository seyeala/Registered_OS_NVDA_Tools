"""Orchestration patterns, registered by name. A mode's ``pattern`` selects one.

Every agent run inside a pattern goes through ``run_agent``, so all the agents of one task
(planner, executor, reviewer, ...) count against one shared usage total and one set of usage
limits. ``execute`` sets that up around a pattern, applies the mode's ``context`` settings to every
agent run (``agents.context``), and returns the task's usage totals.

The limits cap the whole task, not each agent run. With no limits given, a task may make at
most ``DEFAULT_REQUEST_LIMIT`` model requests across all its agents. The engine passes the limits
built from the mode's ``budgets`` (``modes.usage_limits``).

A pattern that does I/O outside an agent run (the verifier gate's checks and commit) calls
``gate_step``. The engine passes ``step``, which runs it as a recorded step (DBOS step,
Temporal activity), and the ``task_id``; without them the step runs directly. A pattern that
asks a person (the gate's escalation) calls ``escalate``, which the engine passes as a durable
wait; without it, escalation is refused.

A pattern whose parts each have their own budget (the steps of pattern ``workflow``) runs each
part inside ``separate_usage``: the part's runs count in a usage of their own, held to the
part's limits (``limits_for``, from ``execute(step_limits=)``), which is then added to the task's.

``execute(agents_used=)`` collects what every agent run ran on: the configured model, the
sampling settings sent and the model names the provider reported. ``run_record`` turns it into
the task's ``RunRecord`` (WP25).

A run with ``pair`` set (ADR-0014) saves what its agents did when the pattern ends, also when it
fails (``pairs``).

A pattern may register a ``check`` that rejects a run it cannot execute (a missing role, a
parameter out of range). Engines call ``check`` before they accept a task, so such a task is
refused at submission instead of failing on the worker.
"""

from __future__ import annotations

import dataclasses
import json
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from typing import Any

from pydantic import ValidationError
from pydantic_ai import RunUsage, UsageLimits, capture_run_messages
from pydantic_ai.exceptions import AgentRunError, OutputRetriesExceeded, UsageLimitExceeded

from agent_runtime import agents
from agent_runtime.agents import context
from agent_runtime.contracts import (
    AgentFactory,
    AgentRecord,
    ConfigError,
    Pattern,
    ResolvedRun,
    RunRecord,
    RuntimeConfig,
    TaskEngine,
    agent_ref,
)
from agent_runtime.patterns import gate, pairs

__all__ = [
    "DEFAULT_REQUEST_LIMIT",
    "Check",
    "AgentsUsed",
    "Escalate",
    "Step",
    "agent_factory",
    "budget_left",
    "check",
    "escalate",
    "execute",
    "gate_step",
    "get",
    "limits_for",
    "names",
    "note_accepted",
    "note_attempt",
    "register",
    "role_agent",
    "run_agent",
    "run_agent_output",
    "run_record",
    "separate_usage",
    "task_usage",
    "try_agent",
    "usage_totals",
]

_PATTERNS: dict[str, Pattern] = {}
# Raises ConfigError for a run the pattern cannot execute; see check().
Check = Callable[[ResolvedRun], None]
_CHECKS: dict[str, Check] = {}

# The usage and limits shared by every agent run of the task in progress (see task_usage).
_usage: ContextVar[RunUsage | None] = ContextVar("agent_runtime_task_usage", default=None)
_limits: ContextVar[UsageLimits | None] = ContextVar("agent_runtime_task_limits", default=None)
# Limits of the parts of a task that have their own (workflow steps), by part id.
_part_limits: ContextVar[Mapping[str, UsageLimits] | None] = ContextVar(
    "agent_runtime_part_limits", default=None
)

# Runs one gate step (kind, spec, payload) -> result; see gate_step. Results are JSON objects.
Step = Callable[[str, dict[str, Any], dict[str, Any]], Awaitable[dict[str, Any]]]
_step: ContextVar[Step | None] = ContextVar("agent_runtime_gate_step", default=None)
_task_id: ContextVar[str | None] = ContextVar("agent_runtime_task_id", default=None)
# What each agent of the task ran on, by agent name (``AgentRecord`` fields), in first-run order.
AgentsUsed = dict[str, dict[str, Any]]
_agents_used: ContextVar[AgentsUsed | None] = ContextVar("agent_runtime_agents_used", default=None)
# What a task whose history is saved did so far (pairs).
_history: ContextVar[pairs.History | None] = ContextVar("agent_runtime_history", default=None)
# Publishes a request ({"question", "calls"}) and waits durably for a person's reply
# ({"approvals": {call id: bool}, "answer": str | None}); see escalate.
Escalate = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]
_escalate: ContextVar[Escalate | None] = ContextVar("agent_runtime_escalate", default=None)

# Always reported, so a TaskResult has the same keys whatever the provider returns.
_CORE_USAGE = ("requests", "tool_calls", "input_tokens", "output_tokens")

# Model requests one task may make, across every agent it runs, when no limits are given.
# pydantic_ai's own default (``UsageLimits().request_limit``), stated here because the usage is
# shared: it caps the task as a whole, not each agent run.
DEFAULT_REQUEST_LIMIT = 50

# Characters of the last validation error added to a failed task's error message.
MAX_ERROR_DETAIL = 2000


def register(name: str, check: Check | None = None) -> Callable[[Pattern], Pattern]:
    """Register a pattern under ``name``, with an optional ``check`` of the runs it is given."""

    def deco(fn: Pattern) -> Pattern:
        _PATTERNS[name] = fn
        if check is not None:
            _CHECKS[name] = check
        return fn

    return deco


def names() -> list[str]:
    return sorted(_PATTERNS)


def get(name: str) -> Pattern:
    try:
        return _PATTERNS[name]
    except KeyError:
        raise ConfigError(f"unknown pattern {name!r}; valid patterns: {names()}") from None


def check(run: ResolvedRun) -> None:
    """Raise ConfigError if ``run`` cannot run: its mode names an unknown pattern, or the
    pattern's check rejects it (for example a parameter out of range)."""
    get(run.mode.pattern)
    pattern_check = _CHECKS.get(run.mode.pattern)
    if pattern_check is not None:
        pattern_check(run)


def agent_factory(config: RuntimeConfig, engine: TaskEngine) -> AgentFactory:
    """Build every agent now and return a lookup by agent id or ``agent_ref``.

    Call this before the engine launches: durable engines register agents at construction.
    """
    built = agents.build_all(config, engine)

    def factory(agent_id: str):
        try:
            return built[agent_id]
        except KeyError:
            raise ConfigError(f"unknown agent {agent_id!r}; known: {sorted(built)}") from None

    return factory


def role_agent(run: ResolvedRun, role: str, default: str | None = None) -> str:
    """The ``agent_ref`` of the agent that plays ``role``: the role's ``agent``, else
    ``default``, on the role's ``model_profile`` if it sets one (ADR-0012)."""
    spec = run.mode.roles.get(role, {})
    agent_id = spec.get("agent", default)
    if not isinstance(agent_id, str) or not agent_id:
        raise ConfigError(
            f"pattern {run.mode.pattern!r} needs roles.{role}.agent in mode {run.mode.id!r}"
        )
    return agent_ref(agent_id, spec.get("model_profile"))


@contextmanager
def task_usage(
    usage_limits: UsageLimits | None = None, usage: RunUsage | None = None
) -> Iterator[RunUsage]:
    """Share one ``RunUsage`` and one ``UsageLimits`` across every ``run_agent`` call made
    inside the block, so child agents count against one task total and one task limit.

    Without ``usage_limits`` the task may make ``DEFAULT_REQUEST_LIMIT`` requests in all.
    ``usage`` is the total to count into (a new one if not given); the caller can read it after
    the block, even when an agent run failed.
    """
    if usage_limits is None:
        usage_limits = UsageLimits(request_limit=DEFAULT_REQUEST_LIMIT)
    if usage is None:
        usage = RunUsage()
    usage_token = _usage.set(usage)
    limits_token = _limits.set(usage_limits)
    try:
        yield usage
    finally:
        _limits.reset(limits_token)
        _usage.reset(usage_token)


def limits_for(part: str) -> UsageLimits | None:
    """The limits ``execute(step_limits=)`` gave the part ``part`` (a workflow step), if any."""
    return (_part_limits.get() or {}).get(part)


@contextmanager
def separate_usage(usage_limits: UsageLimits | None = None) -> Iterator[RunUsage]:
    """Count the ``run_agent`` calls made inside the block in a usage of their own, held to
    ``usage_limits`` (else the task's limits) against that usage alone; when the block ends,
    even by an error, add it to the task's usage. So a part of a task spends its own budget."""
    outer = _usage.get()
    if usage_limits is None:
        usage_limits = _limits.get()
    with task_usage(usage_limits) as usage:
        try:
            yield usage
        finally:
            if outer is not None:
                outer.incr(usage)


async def run_agent(
    agent: Any,
    prompt: str,
    *,
    usage_limits: UsageLimits | None = None,
    messages: list[Any] | None = None,
    role: str = "executor",
    hand_in: bool = False,
) -> str:
    """Run ``agent`` once on ``prompt`` and return its output as text: a structured output
    (an agent with ``output_schema``) as JSON.

    Inside ``task_usage`` the run adds to the task's shared usage and is held to the task's
    limits (``usage_limits`` replaces them for this run). Outside it, the run has its own usage
    and pydantic_ai's default limits. ``messages`` is extended with the run's messages, so a
    pattern can see the tool calls behind the output. ``role`` says what the agent is in the
    pattern, for a saved history (``pairs``).
    Patterns must run agents one after another, never concurrently: durable engines replay a
    workflow's steps in the order they started.
    """
    output = await run_agent_output(
        agent, prompt, usage_limits=usage_limits, messages=messages, role=role, hand_in=hand_in
    )
    return output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)


def budget_left(requests: int, share: float) -> bool:
    """Whether the task may still make ``requests`` model requests and has at least ``share`` of
    its token limit left."""
    usage, limits = _usage.get(), _limits.get()
    if usage is None or limits is None:
        return True
    if limits.request_limit is not None and limits.request_limit - usage.requests < requests:
        return False
    tokens = limits.total_tokens_limit
    return tokens is None or tokens - usage.total_tokens >= share * tokens


async def try_agent(agent: Any, prompt: str, *, role: str, output_type: Any = str) -> Any:
    """``run_agent_output`` for a step the task can do without: ``None`` when the model or its
    endpoint failed. Anything else, a cancelled task above all, is raised."""
    try:
        return await run_agent_output(agent, prompt, role=role, output_type=output_type)
    except AgentRunError:
        return None
    except Exception as exc:
        # Temporal wraps a model request's error; a cancellation comes as one too.
        if type(exc).__name__ != "ActivityError" or "Cancelled" in type(exc.__cause__).__name__:
            raise
        return None


async def run_agent_output(
    agent: Any,
    prompt: str,
    *,
    usage_limits: UsageLimits | None = None,
    output_type: Any = None,
    messages: list[Any] | None = None,
    role: str = "executor",
    hand_in: bool = False,
    handed: list[bool] | None = None,
) -> Any:
    """``run_agent``, but return the output as it is; ``output_type`` replaces the agent's
    output type for this run (the gate's typed verdict). With ``hand_in`` the run stops looking
    when it has used most of what is left of the task's limits, and gives the best result it can
    from what it found, instead of failing with nothing; ``handed`` then gets an entry."""
    limits = usage_limits if usage_limits is not None else _limits.get()
    first = _with_reserve(limits, _usage.get()) if hand_in else None
    if first is None:
        return await _run_once(agent, prompt, limits, output_type, messages, role)
    history: list[Any] = []
    try:
        return await _run_once(agent, prompt, first, output_type, messages, role, cut=history)
    except _ReserveReached:
        pass
    if handed is not None:
        handed.append(True)
    if messages is not None:
        messages.extend(history)
    return await _run_once(agent, HAND_IN, limits, output_type, messages, role, history)


HAND_IN = (
    "You have used most of the budget for this task. Do not call any more tools. Give the best "
    "result you can now from what you have found, in the form you were asked for."
)
HAND_IN_SHARE = 0.25  # of the tokens left, kept for handing in
HAND_IN_REQUESTS = 3  # and requests


class _ReserveReached(UsageLimitExceeded):
    pass


class _Reserve:
    """Added to the class of the task's limits: a mark before them at which no further request is
    begun. A response that passes the mark counts: it is paid for, and it may be the answer."""

    tokens: int | None = None
    requests: int | None = None

    def check_before_request(self, usage: RunUsage) -> None:
        super().check_before_request(usage)  # type: ignore[misc]
        if (self.tokens is not None and usage.total_tokens >= self.tokens) or (
            self.requests is not None and usage.requests >= self.requests
        ):
            raise _ReserveReached("the budget kept for handing in is reached")


def _with_reserve(limits: UsageLimits | None, usage: RunUsage | None) -> UsageLimits | None:
    """``limits`` with the mark, or ``None`` when there is nothing to keep."""
    if limits is None or usage is None:
        return None
    kept: Any = type("Reserve", (_Reserve, type(limits)), {})(
        **{f.name: getattr(limits, f.name) for f in dataclasses.fields(limits)}
    )
    if limits.total_tokens_limit is not None and limits.total_tokens_limit > usage.total_tokens:
        left = limits.total_tokens_limit - usage.total_tokens
        kept.tokens = usage.total_tokens + int(left * (1 - HAND_IN_SHARE))
    if limits.request_limit is not None:
        if limits.request_limit - usage.requests > HAND_IN_REQUESTS:
            kept.requests = limits.request_limit - HAND_IN_REQUESTS
    return kept if (kept.tokens, kept.requests) != (None, None) else None


async def _run_once(
    agent: Any,
    prompt: str,
    limits: UsageLimits | None,
    output_type: Any,
    messages: list[Any] | None,
    role: str,
    history: list[Any] | None = None,
    cut: list[Any] | None = None,
) -> Any:
    """One run of ``agent``. ``cut`` gets the messages of a run that stopped at its reserve: the
    run that goes on from them holds them, so it is recorded alone."""
    kwargs: dict[str, Any] = {} if output_type is None else {"output_type": output_type}
    if history is not None:
        kwargs["message_history"] = history
    used = _note_agent(agent)
    recorded = _history.get()
    with capture_run_messages() as captured:
        try:
            result = await agent.run(
                prompt, usage=_usage.get(), usage_limits=limits, **kwargs
            )
        except _ReserveReached:
            recorded = None
            if cut is not None:
                # The results of the last calls are in the request that was not sent.
                cut.extend(captured)
            raise
        except OutputRetriesExceeded as exc:
            detailed = _with_last_error(exc)
            if detailed is None:
                raise
            raise detailed from exc
        finally:
            # A failed run still names the models that answered it (WP25).
            if used is not None:
                _note_reported(used, captured)
            if recorded is not None:
                recorded.add(role, str(agent.name), captured)
    if messages is not None:
        messages.extend(result.new_messages())
    return result.output


def _note_reported(used: dict[str, Any], messages: list[Any]) -> None:
    """Add the model names the provider reported in ``messages`` to ``used``, in order."""
    for message in messages:
        name = getattr(message, "model_name", None) if message.kind == "response" else None
        if name and name not in used["reported"]:
            used["reported"].append(name)


def _note_agent(agent: Any) -> dict[str, Any] | None:
    """Add ``agent`` to the task's record (``run_record``), once; return its entry."""
    agents_used = _agents_used.get()
    if agents_used is None:
        return None
    name = str(agent.name)
    if name not in agents_used:
        model = agent.model
        agents_used[name] = {
            "agent": name,
            "model": str(getattr(model, "model_id", model)),
            "reported": [],
            "settings": dict(agent.model_settings or {}),
        }
    return agents_used[name]


def run_record(run: ResolvedRun, agents_used: AgentsUsed) -> dict[str, Any]:
    """The task's ``RunRecord``, as JSON: its mode and what each agent ran on.

    ``agents_used`` is what ``execute(agents_used=)`` filled. Built from the agents' recorded
    responses, so a recovered task gets the same record.
    """
    record = RunRecord(
        mode=f"{run.mode.id}@{run.mode.version}",
        pattern=run.mode.pattern,
        agents=[AgentRecord.model_validate(entry) for entry in agents_used.values()],
    )
    return record.model_dump(mode="json")


async def gate_step(kind: str, spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Run one gate step (``gate.run_step``) through the engine's recorded step, so a
    recovered task replays its result; ``payload`` gains the task's ``task_id``."""
    payload = {**payload, "task_id": _task_id.get()}
    step = _step.get()
    if step is None:
        return await gate.run_step(kind, spec, payload)
    return await step(kind, spec, payload)


def _with_last_error(exc: OutputRetriesExceeded) -> OutputRetriesExceeded | None:
    """``exc`` with the last validation error in its message (a failed task's ``error`` shows
    only the message): for an output schema, what the model's last output got wrong."""
    cause = exc.__cause__
    if not isinstance(cause, ValidationError):
        return None
    detail = "; ".join(str(error["msg"]) for error in cause.errors())
    if len(detail) > MAX_ERROR_DETAIL:  # the messages quote the model's output
        cut = len(detail) - MAX_ERROR_DETAIL
        detail = f"{detail[:MAX_ERROR_DETAIL]}...[{cut} more characters]"
    return OutputRetriesExceeded(
        f"{exc.message}; last error: {detail}", exc.tool_name, exc.max_retries, exc.last_cause
    )


def _error_text(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {exc}"


async def escalate(request: dict[str, Any]) -> dict[str, Any]:
    """Ask a person, through the engine, and wait for the reply. ``request`` holds the
    ``question`` and the ``calls`` (``PendingApproval`` dicts) the task's status lists while it
    waits; the reply is ``{"approvals": {call id: approved}, "answer": text or None}``."""
    wait = _escalate.get()
    if wait is None:
        raise ConfigError("escalation 'ask' needs an engine that can wait for a person")
    return await wait(request)


async def _save_pair(
    run: ResolvedRun, agents_used: AgentsUsed, usage: RunUsage, outcome: dict[str, Any]
) -> None:
    """Save what the run's agents did, as its side of a recorded pair (ADR-0014). Whatever goes
    wrong, the task keeps its own result."""
    history = _history.get()
    if run.pair is None or history is None:
        return
    with suppress(Exception):
        data = {
            "input": run.input,
            "agent": run.agent.id,
            "executor": role_agent(run, "executor", default=run.agent.id),
            "mode": run.mode.model_dump(mode="json"),
            "params": run.params,
            **outcome,
            "usage": usage_totals(usage),
            "record": run_record(run, agents_used),
        }
        packed = pairs.pack(data, history)
        await gate_step("pair", run.pair.model_dump(mode="json"), {"packed": packed})


def note_attempt(number: int) -> None:
    """The agent runs that follow belong to this attempt at the task, for a saved history."""
    history = _history.get()
    if history is not None:
        history.attempt = number


def note_accepted(attempt: int, *, voted: bool) -> None:
    """Which attempt's answer the task returns, and whether a vote chose it."""
    history = _history.get()
    if history is not None:
        history.accepted, history.voted = attempt, voted


def usage_totals(usage: RunUsage) -> dict[str, int]:
    """``RunUsage`` as ``TaskResult.usage``: the core counters, plus any other non-zero count."""
    out = {name: getattr(usage, name) for name in _CORE_USAGE}
    for field in dataclasses.fields(usage):
        value = getattr(usage, field.name)
        if field.name not in out and type(value) is int and value:
            out[field.name] = value
    return out


async def execute(
    run: ResolvedRun,
    agent_for: AgentFactory,
    *,
    usage_limits: UsageLimits | None = None,
    usage: RunUsage | None = None,
    step: Step | None = None,
    task_id: str | None = None,
    escalate: Escalate | None = None,
    step_limits: Mapping[str, UsageLimits] | None = None,
    agents_used: AgentsUsed | None = None,
    error_text: Callable[[BaseException], str] = _error_text,
) -> tuple[str, dict[str, int]]:
    """Run the mode's pattern with one shared usage; return its output and usage totals.

    ``usage_limits`` applies to the whole task, across every child agent; without it, the
    task may make ``DEFAULT_REQUEST_LIMIT`` requests in all. Pass ``usage`` to read what the
    task spent when the pattern raises, for example on hitting a limit. ``step`` runs the
    pattern's gate steps as recorded steps, and ``task_id`` is passed to them (``gate_step``).
    ``escalate`` is the engine's durable wait for a person (``escalate``). ``step_limits``
    holds the limits of the workflow steps that set budgets, by step id (``modes.step_limits``);
    each such step is held to its own limits instead of the task's. ``agents_used`` is filled
    with what each agent ran on, read even when the pattern raises (``run_record``).
    ``error_text`` words an error for a saved history, where the engine wraps errors.
    """
    pattern = get(run.mode.pattern)
    if run.pair is not None and agents_used is None:
        agents_used = {}
    step_token = _step.set(step)
    task_token = _task_id.set(task_id)
    escalate_token = _escalate.set(escalate)
    limits_token = _part_limits.set(step_limits)
    used_token = _agents_used.set(agents_used)
    history_token = _history.set(pairs.History() if run.pair is not None else None)
    try:
        with task_usage(usage_limits, usage) as usage, context.use(run.mode.context):
            try:
                output = await pattern(run, agent_for)
            except Exception as exc:
                error = error_text(exc)[:MAX_ERROR_DETAIL]
                failed = {"state": "failed", "output": None, "error": error}
                await _save_pair(run, agents_used or {}, usage, failed)
                raise
            done = {"state": "completed", "output": output, "error": None}
            await _save_pair(run, agents_used or {}, usage, done)
    finally:
        _history.reset(history_token)
        _agents_used.reset(used_token)
        _part_limits.reset(limits_token)
        _escalate.reset(escalate_token)
        _task_id.reset(task_token)
        _step.reset(step_token)
    return output, usage_totals(usage)


# Register the built-in patterns.
from agent_runtime.patterns import (  # noqa: E402,F401
    execute_verify,
    plan_cover_verify,
    plan_execute_review,
    single,
    solve_twice,
    workflow,
)
