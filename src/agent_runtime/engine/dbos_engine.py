"""TaskEngine on DBOS. The only module that imports ``dbos``.

Worker side: ``start()`` creates DBOS, builds every agent, launches and registers the task
queue. Client side (CLI, API): ``submit/status/cancel/result/approve`` go through
``DBOSClient``, which talks to the same system database, so the client needs no running DBOS
instance.

Budgets: the workflow runs the pattern with the usage limits of the mode's ``budgets``
(``modes.usage_limits``), shared by every agent of the task. A task that goes over them fails
with a ``UsageLimitExceeded`` error naming the limit. Whenever the pattern fails, the workflow
first records the usage spent so far (the ``usage`` event), which ``result()`` reports.

Time limit: ``ResolvedRun.max_minutes`` becomes the DBOS workflow timeout. It bounds the whole
task, every agent and every approval wait included, and starts when a worker dequeues the task.
When it expires DBOS cancels the workflow; ``map_state`` reports a workflow cancelled at (or
just before, see ``DEADLINE_SLACK_MS``) its deadline as ``timed_out``. Like any cancellation it
takes effect at the next step boundary: a step already running (a model request or a tool
call) finishes first.

Approvals: every agent gets a ``HandleDeferredToolCalls`` capability whose handler hands the
resume token on. When a model calls a tool with ``approval: always``, the run waits durably for
a DBOS message (see pydantic_ai's "Waiting for approvals and answers" on DBOS). The handler runs
in a recorded DBOS step, so a recovered task keeps waiting without asking again; from that step
it publishes the pending calls and the token as the ``approval`` event (DBOS allows setting an
event from a step). While the event is set and the workflow runs, the task is ``waiting`` and
its status lists the calls. ``approve()`` resolves the token with the decisions and records the
token as decided in the workflow's attributes: from then on status no longer lists the calls,
and a second decision fails, even before a worker picks the first one up. Once the wait ends,
workflow code clears the event. With no decision within the approval timeout
(``$AGENT_RT_APPROVAL_TIMEOUT_SECONDS``, default one day) the calls are denied and the model is
told so. The token stays on the engine's side: status shows only tool names, arguments and
tool call ids. Anyone with access to the system database can resolve a wait, so protect it.

A decision binds the task's current wait and its tool call ids, not the exact proposal the
approver saw: if a wait ends without ``approve()`` (timeout, cancel) and the model repeats a
call with the same id and other arguments, a decision sent on an old status applies to the new
call. Two clients deciding the same wait at the same moment race; the first message stored wins.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from dbos import DBOS, DBOSClient, EnqueueOptions
from dbos import error as dbos_error
from pydantic import ValidationError
from pydantic_ai import DeferredToolRequests, DeferredToolResults, RunContext, RunUsage
from pydantic_ai.capabilities import HandleDeferredToolCalls
from pydantic_ai.durable_exec.dbos import (
    DBOSDurability,
    fail_external_event,
    resolve_external_event,
)
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.external_events import external_event_scope, wait_for_external_event
from pydantic_core import to_jsonable_python

from agent_runtime import modes, patterns
from agent_runtime.contracts import (
    AgentFactory,
    ApprovalError,
    ConfigError,
    PendingApproval,
    ResolvedRun,
    RuntimeConfig,
    TaskResult,
    TaskState,
    TaskStatus,
)
from agent_runtime.patterns import gate
from agent_runtime.patterns.execute_verify import ESCALATION_TOOL

APP_NAME = "agent_runtime"
QUEUE = "agent_runtime_tasks"
WORKFLOW_NAME = "agent_runtime.run_task"
PROGRESS_EVENT = "progress"
USAGE_EVENT = "usage"  # usage spent by a task whose pattern failed
RECORD_EVENT = "record"  # the RunRecord of a task whose pattern failed (WP25)
APPROVAL_EVENT = "approval"  # {"token": ..., "calls": [...]} while a run waits for a decision
# Workflow attribute: the token of the wait approve() last sent a decision for.
DECIDED_ATTRIBUTE = "agent_rt_approval_decided"
# Names the wait's recorded steps ("{agent}__external_event.approval" and ".ask"). Changing it
# breaks recovery of tasks that are waiting.
APPROVAL_WAIT = "approval"
APPROVAL_TIMEOUT_ENV = "AGENT_RT_APPROVAL_TIMEOUT_SECONDS"
DEFAULT_APPROVAL_TIMEOUT_SECONDS = 24 * 60 * 60
SECONDS_PER_MINUTE = 60  # max_minutes -> DBOS workflow timeout
# A workflow cancelled this close before its deadline counts as timed out: the deadline comes
# from the worker's clock, the cancellation time from the database's (see map_state).
DEADLINE_SLACK_MS = 2000
# Pinned so a client enqueues for the version the worker serves. Bump it when the workflow
# code changes in a way that would break recovery of tasks already in flight.
APP_VERSION = "2"  # 2: tool steps named after their entry (WP18)
# Names the gate's recorded steps (WP22); changing it breaks recovery. Adding it needs no new
# APP_VERSION: tasks of the older patterns record no such step. Upgrade every worker before
# submitting execute_verify tasks, or an older worker fails them as an unknown pattern.
GATE_STEP = "gate_step"

# The verifier gate's checks and commit (patterns.gate), recorded as the step "gate_step".
# Not retried: a failed check is a result, and a commit that raised must not run again.
_gate_step = DBOS.step(name=GATE_STEP)(gate.run_step)

# Names the escalation wait's recorded steps (WP23): "agent_runtime.gate__external_event.
# escalation" and ".ask". Changing either breaks recovery of tasks waiting on a person.
ESCALATION_UNIT = "agent_runtime.gate"
ESCALATION_WAIT = "escalation"
_escalation_waiter = DBOSDurability(name=ESCALATION_UNIT).external_event_waiter()

# Set by DBOSEngine.start() before DBOS.launch(); read by the workflow.
_agent_for: AgentFactory | None = None
_approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT_SECONDS


async def _escalate(request: dict[str, Any]) -> dict[str, Any]:
    """The gate's question to a person (mode ``escalation: ask``), as a durable wait.

    Published like an approval request, so the task is ``waiting`` with the escalation call
    pending and ``approve()`` decides it. Workflow code: the wait's key, ``ask`` and the reply
    are recorded, so a recovered task neither asks again nor loses a reply sent while no
    worker ran. No reply within the approval timeout, or a cancel, fails the task.
    """
    calls = request["calls"]

    async def ask(token: str) -> None:  # runs in the recorded step "...escalation.ask"
        await DBOS.set_event_async(PROGRESS_EVENT, f"waiting for a person: {request['question']}")
        await DBOS.set_event_async(APPROVAL_EVENT, {"token": token, "calls": calls})
        return None

    with external_event_scope(_escalation_waiter):
        reply = await wait_for_external_event(
            ESCALATION_WAIT, ask=ask, timeout=timedelta(seconds=_approval_timeout)
        )
    await DBOS.set_event_async(APPROVAL_EVENT, None)
    await DBOS.set_event_async(PROGRESS_EVENT, "a person answered; running")
    return reply if isinstance(reply, dict) else {}


@DBOS.workflow(name=WORKFLOW_NAME)
async def run_task(run: dict[str, Any]) -> dict[str, Any]:
    """One task. Workflow code must stay deterministic: all I/O happens inside steps."""
    resolved = ResolvedRun.model_validate(run)
    if _agent_for is None:
        raise RuntimeError("worker not started: agents are not built")
    await DBOS.set_event_async(PROGRESS_EVENT, f"running pattern {resolved.mode.pattern!r}")
    limits = modes.usage_limits(resolved)
    # Every agent of the task shares one usage total and one set of limits. The total is
    # rebuilt from recorded steps on recovery, so it stays deterministic.
    usage = RunUsage()
    agents_used: patterns.AgentsUsed = {}  # rebuilt from recorded responses too
    try:
        output, totals = await patterns.execute(
            resolved,
            _agent_for,
            usage_limits=limits,
            usage=usage,
            step=_gate_step,
            task_id=DBOS.workflow_id,
            step_limits=modes.step_limits(resolved),
            escalate=_escalate,
            agents_used=agents_used,
        )
    except dbos_error.DBOSException:
        raise
    except Exception as exc:
        await DBOS.set_event_async(USAGE_EVENT, patterns.usage_totals(usage))
        await DBOS.set_event_async(RECORD_EVENT, patterns.run_record(resolved, agents_used))
        if isinstance(exc, UsageLimitExceeded):
            # A new error: the one the run raised carries its whole conversation, which DBOS
            # would store with the workflow.
            raise UsageLimitExceeded(
                f"task budget exceeded ({modes.label(resolved)}): {exc.message}"
            ) from None
        raise
    await DBOS.set_event_async(PROGRESS_EVENT, "finished")
    record = patterns.run_record(resolved, agents_used)
    return {"output": output, "usage": totals, "record": record}


async def ask_for_approval(
    ctx: RunContext[Any], requests: DeferredToolRequests, token: str
) -> DeferredToolResults | None:
    """Publish the calls that wait for a decision, and the token that decides them; then wait.

    Runs in the DBOS step ``{agent}__external_event.approval.ask``, which DBOS records, so a
    recovered task does not ask again. Setting the same events again is harmless if the step
    runs a second time after a crash. Returning ``None`` makes the run wait for the token.

    Only approvals are asked for: no tool kind here defers a call for an external result, and
    such calls are left to end the run as unresolved (empty results do not wait).
    """
    if not requests.approvals:
        return requests.build_results()
    calls = [
        PendingApproval(
            tool_call_id=call.tool_call_id,
            tool_name=call.tool_name,
            args=to_jsonable_python(
                requests.validated_args.get(call.tool_call_id, call.args_as_dict()),
                fallback=str,
            ),
        ).model_dump(mode="json")
        for call in requests.approvals
    ]
    names = ", ".join(call["tool_name"] for call in calls)
    await DBOS.set_event_async(PROGRESS_EVENT, f"waiting for approval: {names}")
    # Last: once a client sees the request, the task is waiting.
    await DBOS.set_event_async(APPROVAL_EVENT, {"token": token, "calls": calls})
    return None


class _ApprovalWait(HandleDeferredToolCalls):
    """``HandleDeferredToolCalls`` that withdraws the published request once the wait ends."""

    async def handle_deferred_tool_calls(
        self, ctx: RunContext[Any], *, requests: DeferredToolRequests
    ) -> DeferredToolResults | None:
        results = await super().handle_deferred_tool_calls(ctx, requests=requests)
        # Workflow code: each wait is followed by these two recorded steps, also on replay.
        await DBOS.set_event_async(APPROVAL_EVENT, None)
        await DBOS.set_event_async(PROGRESS_EVENT, "approval decided; running")
        return results


def map_state(
    dbos_status: str,
    error: BaseException | None = None,
    *,
    deadline_ms: int | None = None,
    ended_ms: int | None = None,
    awaiting_approval: bool = False,
) -> TaskState:
    """The one place DBOS workflow statuses become TaskState values.

    ``deadline_ms`` and ``ended_ms`` are the workflow's deadline and completion time: DBOS
    cancels a workflow whose timeout (``max_minutes``) expires, and a workflow cancelled at or
    after its deadline timed out. ``awaiting_approval`` is true while a running workflow has
    published tool calls that wait for a decision.

    The two times come from different clocks: DBOS sets the deadline from the dequeuing
    worker's clock and stamps a cancellation (its timeout sweep, about once a second, or a
    user's) with the system database's clock. ``DEADLINE_SLACK_MS`` absorbs a difference of up
    to that much between them; in exchange, a user cancellation that lands within it before the
    deadline also reports ``timed_out``. Clocks further apart can report a timeout as
    ``cancelled``.
    """
    if dbos_status == "ERROR" and type(error).__name__ == "RunTimedOut":
        return TaskState.timed_out
    if (
        dbos_status == "CANCELLED"
        and deadline_ms is not None
        and ended_ms is not None
        and ended_ms >= deadline_ms - DEADLINE_SLACK_MS
    ):
        return TaskState.timed_out
    if dbos_status == "PENDING" and awaiting_approval:
        return TaskState.waiting
    return {
        "ENQUEUED": TaskState.queued,
        "DELAYED": TaskState.queued,
        "PENDING": TaskState.running,
        "SUSPENDED": TaskState.waiting,
        "SUCCESS": TaskState.completed,
        "ERROR": TaskState.failed,
        "CANCELLED": TaskState.cancelled,
        "MAX_RECOVERY_ATTEMPTS_EXCEEDED": TaskState.reconciliation_required,
    }.get(dbos_status, TaskState.reconciliation_required)


_STOPPED = (
    TaskState.failed,
    TaskState.cancelled,
    TaskState.timed_out,
    TaskState.reconciliation_required,
)


def _ts(ms: int | None) -> datetime:
    return datetime.fromtimestamp((ms or 0) / 1000, tz=UTC)


def _labels(wf: Any) -> tuple[str, str]:
    """The task's agent id and resolved mode, or empty strings when its stored input is no
    ResolvedRun this version can read (the task then fails; its status still reports that)."""
    try:
        run = ResolvedRun.model_validate(wf.input["args"][0])
    except (ValidationError, LookupError, TypeError):
        return "", ""
    return run.agent.id, modes.label(run)


def _decided(wf: Any) -> str | None:
    """The token of the wait ``approve()`` last sent a decision for."""
    return (wf.attributes or {}).get(DECIDED_ATTRIBUTE)


def approval_timeout() -> float:
    """Seconds a run waits for an approval decision: ``$AGENT_RT_APPROVAL_TIMEOUT_SECONDS``,
    else one day. On timeout the pending calls are denied and the run continues."""
    raw = os.environ.get(APPROVAL_TIMEOUT_ENV)
    if not raw:
        return DEFAULT_APPROVAL_TIMEOUT_SECONDS
    try:
        seconds = float(raw)
    except ValueError:
        seconds = 0.0
    if not 0 < seconds < float("inf"):
        raise ConfigError(f"{APPROVAL_TIMEOUT_ENV} must be a number of seconds > 0, got {raw!r}")
    return seconds


class DBOSEngine:
    def __init__(self, config: RuntimeConfig, database_url: str) -> None:
        self.config = config
        self.database_url = database_url
        self.approval_timeout = approval_timeout()
        self._client: DBOSClient | None = None
        self._launched = False

    # -- worker side -------------------------------------------------------------------

    def start(self) -> None:
        """Create DBOS, build all agents, launch, and start serving the task queue."""
        global _agent_for, _approval_timeout
        _approval_timeout = self.approval_timeout
        DBOS(
            config={
                "name": APP_NAME,
                "system_database_url": self.database_url,
                "application_version": APP_VERSION,
            }
        )
        # Agents (and checkpointed tools) must exist before launch.
        _agent_for = patterns.agent_factory(self.config, self)
        DBOS.launch()
        self._launched = True
        DBOS.register_queue(QUEUE)

    def shutdown(self) -> None:
        """Release the client and, on a worker, the DBOS instance. Not part of TaskEngine."""
        if self._client is not None:
            self._client.destroy()
            self._client = None
        if self._launched:
            DBOS.destroy()
            self._launched = False

    def durability_capabilities(self) -> list[Any]:
        """Durability, and the durable wait for approval decisions. New instances per agent."""
        return [
            DBOSDurability(),
            _ApprovalWait(
                ask_for_approval,
                timeout=timedelta(seconds=self.approval_timeout),
                name=APPROVAL_WAIT,
            ),
        ]

    def checkpoint(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        """Run ``fn`` as a DBOS step, so a recovered task replays its recorded result."""
        return DBOS.step(name=f"tool:{fn.__module__}.{fn.__qualname__}")(fn)

    # -- client side -------------------------------------------------------------------

    @property
    def client(self) -> DBOSClient:
        if self._client is None:
            self._client = DBOSClient(
                system_database_url=self.database_url, application_name=APP_NAME
            )
        return self._client

    def submit(self, run: ResolvedRun, task_id: str) -> str:
        patterns.check(run)  # refuse a task its pattern cannot run, before it is queued
        options: EnqueueOptions = {
            "queue_name": QUEUE,
            "workflow_name": WORKFLOW_NAME,
            "workflow_id": task_id,  # an existing id returns the existing task
            "app_version": APP_VERSION,
        }
        if run.max_minutes is not None:
            # Bounds the whole workflow from dequeue on; DBOS cancels it when it expires.
            options["workflow_timeout"] = run.max_minutes * SECONDS_PER_MINUTE
        self.client.enqueue(options, run.model_dump(mode="json"))
        return task_id

    def _workflow(self, task_id: str) -> Any:
        found = self.client.list_workflows(workflow_ids=[task_id])
        if not found:
            raise KeyError(f"no task with id {task_id!r}")
        return found[0]

    def _request(self, task_id: str) -> dict[str, Any] | None:
        """The approval request the task last published and has not withdrawn, if any.

        The event outlives the workflow: a task cancelled or timed out while it waited keeps it.
        """
        return self.client.get_event(task_id, APPROVAL_EVENT, timeout_seconds=0) or None

    def _approval(self, wf: Any) -> dict[str, Any] | None:
        """The approval request a running workflow waits on, unless it is already decided."""
        if wf.status != "PENDING":
            return None
        request = self._request(wf.workflow_id)
        if request is None or request["token"] == _decided(wf):
            return None
        return request

    def _state(self, wf: Any, approval: dict[str, Any] | None) -> TaskState:
        return map_state(
            wf.status,
            wf.error,
            deadline_ms=wf.workflow_deadline_epoch_ms,
            ended_ms=wf.completed_at,
            awaiting_approval=approval is not None,
        )

    def status(self, task_id: str) -> TaskStatus:
        wf = self._workflow(task_id)
        agent, mode = _labels(wf)
        approval = self._approval(wf)
        progress = self.client.get_event(task_id, PROGRESS_EVENT, timeout_seconds=0)
        return TaskStatus(
            task_id=task_id,
            state=self._state(wf, approval),
            agent=agent,
            mode=mode,
            created_at=_ts(wf.created_at),
            updated_at=_ts(wf.updated_at),
            last_progress=progress,
            error=None if wf.error is None else f"{type(wf.error).__name__}: {wf.error}",
            pending_approvals=approval["calls"] if approval else [],
        )

    def cancel(self, task_id: str) -> None:
        self._workflow(task_id)  # raises KeyError for an unknown id
        self.client.cancel_workflow(task_id)
        # Then end a wait the run may be parked in: otherwise the worker holds the cancelled
        # run until the approval timeout. Read the request only now: DBOS refuses to start a
        # wait for a cancelled workflow, and a run already parked published its request
        # first. This also ends the wait of a task that timed out while it waited.
        request = self._request(task_id)
        if request is not None:
            asyncio.run(
                fail_external_event(request["token"], "the task was cancelled", client=self.client)
            )

    def result(self, task_id: str) -> TaskResult:
        wf = self._workflow(task_id)
        state = self._state(wf, self._approval(wf))
        done = state is TaskState.completed and bool(wf.output)
        record: dict[str, Any] | None = None
        if done:
            usage = wf.output.get("usage", {})
            record = wf.output.get("record")
        elif state in _STOPPED:  # what it spent before its pattern failed, when recorded
            usage = self.client.get_event(task_id, USAGE_EVENT, timeout_seconds=0) or {}
            record = self.client.get_event(task_id, RECORD_EVENT, timeout_seconds=0)
        else:
            usage = {}
        return TaskResult(
            task_id=task_id,
            state=state,
            output=wf.output["output"] if done else None,
            usage=usage,
            record=record,
        )

    def approve(
        self, task_id: str, decisions: Mapping[str, bool], answer: str | None = None
    ) -> None:
        """Approve (``True``) or deny (``False``) every pending tool call of a waiting task.

        ``answer`` is given only to a task waiting on a person (an escalation call, tool name
        ``gate.escalate``): it goes to the gate with the decision.

        A decision is final. Once it is sent the task no longer lists the calls as pending,
        and a second ``approve`` for the same wait fails, even before a worker has picked up
        the first. Only two calls at the same moment can both pass; the first one stored wins.
        """
        wf = self._workflow(task_id)  # raises KeyError for an unknown id
        approval = self._approval(wf)
        if approval is None:
            request = self._request(task_id) if wf.status == "PENDING" else None
            if request is not None and request["token"] == _decided(wf):
                raise ApprovalError(
                    f"the pending tool calls of task {task_id!r} are already decided; the "
                    "task continues once a worker picks up the decision"
                )
            state = self._state(wf, approval).value
            raise ApprovalError(
                f"task {task_id!r} is not waiting for an approval (state: {state})"
            )
        pending = [call["tool_call_id"] for call in approval["calls"]]
        unknown = sorted(set(decisions) - set(pending))
        if unknown:
            raise ApprovalError(
                f"task {task_id!r} has no pending tool call {', '.join(map(repr, unknown))}; "
                f"pending: {pending}"
            )
        undecided = [call_id for call_id in pending if call_id not in decisions]
        if undecided:
            raise ApprovalError(
                f"approve or deny every pending tool call of task {task_id!r}; "
                f"undecided: {undecided}"
            )
        escalation = all(call["tool_name"] == ESCALATION_TOOL for call in approval["calls"])
        if answer is not None and not escalation:
            raise ApprovalError(
                f"task {task_id!r} waits for tool approvals, not for an answer to an "
                "escalation; approve or deny its calls without an answer"
            )
        payload: dict[str, Any] = {
            "approvals": {call_id: bool(decisions[call_id]) for call_id in pending}
        }
        if escalation:
            payload["answer"] = answer
        asyncio.run(resolve_external_event(approval["token"], payload, client=self.client))
        # Then mark the wait decided. In this order a failed send leaves the wait open.
        self.client.update_workflow_attributes(
            task_id, {DECIDED_ATTRIBUTE: approval["token"]}, merge=True
        )
