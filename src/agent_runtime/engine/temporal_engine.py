"""TaskEngine on Temporal. The only module that imports ``temporalio``.

The engine registry imports this module only when ``ENGINE=temporal`` (or ``name="temporal"``)
selects it, so a DBOS deployment never loads ``temporalio``. ADR-0008 records the design.

Worker side: ``start()`` connects to ``$TEMPORAL_ADDRESS`` (namespace ``$TEMPORAL_NAMESPACE``),
builds every agent from the config, registers each agent's activities with ``AgentPlugin``,
runs a Temporal ``Worker`` on ``$TEMPORAL_TASK_QUEUE`` in the background and returns once the
server sees it poll. A worker that stops with an error later is logged, and ``check()`` (called
by ``engine.serve()``) raises it. Client side (CLI, API, MCP server):
``submit/status/cancel/result/approve`` go through one long-lived Temporal client. Both run on
one private event loop in a daemon thread, so the synchronous methods can be called from any
other thread.

A task is one execution of the workflow ``agent_runtime.run_task``; the task id is the workflow
id. The workflow takes the ResolvedRun JSON, runs the mode's pattern with the mode's usage limits
(``modes.usage_limits``), shared by every agent of the task, and returns ``{output, usage}``.
Model requests and tool calls run as activities (``TemporalDurability``); Temporal records their
results in the workflow history, and a recovered workflow replays them instead of running them
again. The workflow runs unsandboxed: it uses the agents the worker built at start (ADR-0008).

Progress, the usage spent by a task whose pattern failed, and the approval request a task waits
on are kept in the workflow's memo, which ``describe`` returns without a worker running.

Budgets: a task that goes over them fails with a ``UsageLimitExceeded`` error naming the limit.
Whenever the pattern fails, the workflow first records the usage spent so far.

Time limit: ``ResolvedRun.max_minutes`` becomes the workflow's execution timeout. Temporal's
server enforces it, also while no worker runs; it bounds the whole task, every agent and every
approval wait included, and starts when the task is submitted (DBOS: when a worker dequeues it).
A workflow that times out reports ``timed_out``. An activity running at the deadline finishes
or is cancelled at its next heartbeat; its result is discarded and no further step starts. A
worker that ran the workflow keeps the closed run in its workflow cache, idle, until it is
evicted (least recently used first) or the worker stops. Cancel is final as on DBOS: a task
whose cancellation was requested stays ``cancelled`` even if the deadline passes before a
worker acts on the request.

Approvals: every agent gets a ``HandleDeferredToolCalls`` capability whose handler runs in the
activity ``agent__{agent}__capability__approval__ask``, which Temporal records, so a recovered
task keeps waiting without asking again. The handler signals its own workflow with the pending
calls and the resume token; the workflow publishes them in its memo, and while they are there and
the workflow runs, the task is ``waiting``. ``approve()`` resolves the token with
``resolve_external_event``, which signals the workflow; the signal is in the workflow's history at
once, so from then on status no longer lists the calls and a second decision fails, even before a
worker picks the first one up. Once the wait ends, workflow code removes the request. With no
decision within the approval timeout (``$AGENT_RT_APPROVAL_TIMEOUT_SECONDS``, default one day)
the calls are denied and the model is told so. Anyone who may signal workflows in the namespace
can resolve a wait (the token is in the history), so protect access to the namespace.

As on DBOS, a decision binds the task's current wait and its tool call ids, and two clients
deciding the same wait at the same moment race: the first signal recorded wins.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import threading
import time
import uuid
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypeVar

from pydantic_ai import DeferredToolRequests, DeferredToolResults, RunContext, RunUsage
from pydantic_ai.capabilities import HandleDeferredToolCalls
from pydantic_ai.durable_exec.temporal import (
    AgentPlugin,
    PydanticAIPlugin,
    TemporalDurability,
    resolve_external_event,
)
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.external_events import ExternalEventError
from pydantic_core import to_jsonable_python
from temporalio import activity, workflow
from temporalio.api.enums.v1 import TaskQueueType
from temporalio.api.taskqueue.v1 import TaskQueue
from temporalio.api.workflowservice.v1 import DescribeNamespaceRequest, DescribeTaskQueueRequest
from temporalio.client import (
    Client,
    WorkflowExecutionDescription,
    WorkflowFailureError,
    WorkflowHandle,
)
from temporalio.common import RetryPolicy, WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    CancelledError,
    ChildWorkflowError,
    FailureError,
    TemporalError,
    WorkflowAlreadyStartedError,
)
from temporalio.service import RPCError, RPCStatusCode
from temporalio.worker import Worker
from temporalio.workflow import ActivityConfig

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

ADDRESS_ENV = "TEMPORAL_ADDRESS"
NAMESPACE_ENV = "TEMPORAL_NAMESPACE"
TASK_QUEUE_ENV = "TEMPORAL_TASK_QUEUE"
DEFAULT_ADDRESS = "localhost:7233"
DEFAULT_NAMESPACE = "default"
DEFAULT_TASK_QUEUE = "agent_runtime"

WORKFLOW_NAME = "agent_runtime.run_task"
# Memo keys. The memo is what status() reads; describe() returns it without a worker running.
AGENT_MEMO = "agent"
MODE_MEMO = "mode"
PROGRESS_MEMO = "progress"  # set by the workflow's first task: the task has started
UPDATED_MEMO = "updated"  # workflow time of the last memo change
USAGE_MEMO = "usage"  # usage spent by a task whose pattern failed
RECORD_MEMO = "record"  # the RunRecord of a task whose pattern failed (WP25)
APPROVAL_MEMO = "approval"  # {"token": ..., "calls": [...]} while a run waits for a decision
# The handler's activity signals its workflow with the request under this name.
APPROVAL_REQUESTED_SIGNAL = "agent_rt.approval_requested"
# What resolve_external_event sends; its event_key names the wait (pydantic_ai's private
# ``_external_events._SIGNAL_NAME``; a unit test keeps the two equal).
EXTERNAL_EVENT_SIGNAL = "pydantic_ai__external_event"
# Names the handler's activity (agent__{agent}__capability__approval__ask) and the wait. Changing
# it breaks recovery of tasks that are waiting.
APPROVAL_WAIT = "approval"
# approve() answers the gate's escalation wait (WP23) with this signal: {"token", "payload"}.
# Changing it breaks recovery of tasks waiting on a person.
ESCALATION_ANSWER_SIGNAL = "agent_rt.escalation_answered"
APPROVAL_TIMEOUT_ENV = "AGENT_RT_APPROVAL_TIMEOUT_SECONDS"
DEFAULT_APPROVAL_TIMEOUT_SECONDS = 24 * 60 * 60
SECONDS_PER_MINUTE = 60  # max_minutes -> workflow execution timeout

# Recovery timing (ADR-0008). A worker that dies mid-activity is noticed when the activity misses
# its heartbeat: Pydantic AI heartbeats every activity every HEARTBEAT_SECONDS / 2. A shorter
# timeout recovers sooner, at the risk of retrying an activity whose worker is only stalled.
HEARTBEAT_SECONDS = 10
# A workflow task waits this long on the sticky queue of the worker that last ran the workflow
# (dead or not) before any worker may take it. Shorter recovers sooner; a busy worker then misses
# its cache more often and replays the history.
STICKY_SECONDS = 5
# Bounds one model request or tool call, retries not counted.
ACTIVITY_MINUTES = 10
# Attempts per activity, worker crashes included, so a failing tool or provider fails the task
# instead of keeping it running (DBOS steps do not retry). Backoff starts at one second.
ACTIVITY_ATTEMPTS = 5

# start() returns once the server sees the new worker poll; it gives up after READY_SECONDS.
READY_SECONDS = 30
READY_POLL_SECONDS = 0.05

ACTIVITY_CONFIG = ActivityConfig(
    start_to_close_timeout=timedelta(minutes=ACTIVITY_MINUTES),
    heartbeat_timeout=timedelta(seconds=HEARTBEAT_SECONDS),
    retry_policy=RetryPolicy(maximum_attempts=ACTIVITY_ATTEMPTS),
)

# The verifier gate's checks and commit (patterns.gate) run as the activity "gate_step";
# changing the name breaks recovery. A check gets its own timeout plus this margin.
GATE_STEP = "gate_step"
GATE_MARGIN_SECONDS = 60
PAIR_SECONDS = 60


@activity.defn(name=GATE_STEP)
async def gate_step_activity(
    kind: str, spec: dict[str, Any], payload: dict[str, Any]
) -> dict[str, Any]:
    """Run one gate step. A failed check is a result; an error is final, as on DBOS (a
    callable that raised, or a commit, must not run again). It heartbeats, so a lost worker is
    noticed within HEARTBEAT_SECONDS and the step is retried; a commit may then run again."""
    beat = asyncio.get_running_loop().create_task(_heartbeat())
    try:
        return await gate.run_step(kind, spec, payload)
    except Exception as exc:
        raise ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True) from None
    finally:
        beat.cancel()


async def _heartbeat() -> None:
    while True:
        activity.heartbeat()
        await asyncio.sleep(HEARTBEAT_SECONDS / 2)


async def _gate_step(kind: str, spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    """Workflow code: run a gate step as an activity, recorded in the history."""
    attempts = ACTIVITY_ATTEMPTS
    if kind == "pair":  # the task's answer waits for it, and it may fail (ADR-0014)
        seconds, attempts = PAIR_SECONDS, 1
    elif kind == "check":
        seconds = spec["check"]["timeout_seconds"] + GATE_MARGIN_SECONDS
    else:
        seconds = ACTIVITY_MINUTES * SECONDS_PER_MINUTE
    try:
        return await workflow.execute_activity(
            gate_step_activity,
            args=[kind, spec, payload],
            start_to_close_timeout=timedelta(seconds=seconds),
            heartbeat_timeout=timedelta(seconds=HEARTBEAT_SECONDS),
            retry_policy=RetryPolicy(maximum_attempts=attempts),
        )
    except ActivityError as exc:
        if isinstance(exc.cause, CancelledError):  # the task's, so no error a pattern may handle
            raise asyncio.CancelledError from exc
        raise


# Set by TemporalEngine.start() before the worker runs; read by the workflow.
_agent_for: AgentFactory | None = None
_approval_timeout: float = DEFAULT_APPROVAL_TIMEOUT_SECONDS

logger = logging.getLogger(__name__)

T = TypeVar("T")


def _publish(**fields: Any) -> None:
    """Workflow code: update the memo; ``None`` removes a key. Replay-safe (a command)."""
    workflow.upsert_memo({**fields, UPDATED_MEMO: workflow.now().isoformat()})


@workflow.defn(name=WORKFLOW_NAME, sandboxed=False)
class RunTask:
    """One task. Workflow code must stay deterministic: all I/O happens inside activities."""

    def __init__(self) -> None:
        self.waits = 0  # approval waits in progress (set by _ApprovalWait)
        self.requests: set[str] = set()  # tokens already published
        self.escalation: str | None = None  # token of the escalation wait in progress
        self.answer: dict[str, Any] | None = None  # the reply to that wait, once signalled

    @workflow.run
    async def run(self, run: dict[str, Any]) -> dict[str, Any]:
        try:
            return await self._execute(run)
        except Exception as exc:
            if isinstance(exc, TemporalError) or workflow.is_failure_exception(exc):
                raise
            # Any other error, an input the worker cannot read included, would fail only the
            # workflow task, which Temporal retries until the code is fixed while the task
            # looks queued or running; fail the task instead, as DBOS does.
            raise ApplicationError(str(exc), type=type(exc).__name__, non_retryable=True) from None

    async def _execute(self, run: dict[str, Any]) -> dict[str, Any]:
        resolved = ResolvedRun.model_validate(run)
        _publish(**{PROGRESS_MEMO: f"running pattern {resolved.mode.pattern!r}"})
        # Every agent of the task shares one usage total and one set of limits. The total is
        # rebuilt from recorded activity results on replay, so it stays deterministic.
        usage = RunUsage()
        agents_used: patterns.AgentsUsed = {}  # rebuilt from recorded results on replay too
        try:
            if _agent_for is None:
                raise RuntimeError("worker not started: agents are not built")
            output, totals = await patterns.execute(
                resolved,
                _agent_for,
                usage_limits=modes.usage_limits(resolved),
                usage=usage,
                step=_gate_step,
                task_id=workflow.info().workflow_id,
                step_limits=modes.step_limits(resolved),
                escalate=self._escalate,
                agents_used=agents_used,
                error_text=lambda exc: _error_text(_root_error(exc)),
            )
        except Exception as exc:
            _publish(
                **{
                    USAGE_MEMO: patterns.usage_totals(usage),
                    RECORD_MEMO: patterns.run_record(resolved, agents_used),
                }
            )
            if isinstance(exc, UsageLimitExceeded):
                # A new error: the one the run raised carries its whole conversation.
                raise UsageLimitExceeded(
                    f"task budget exceeded ({modes.label(resolved)}): {exc.message}"
                ) from None
            raise
        _publish(**{PROGRESS_MEMO: "finished"})
        record = patterns.run_record(resolved, agents_used)
        return {"output": output, "usage": totals, "record": record}

    async def _escalate(self, request: dict[str, Any]) -> dict[str, Any]:
        """The gate's question to a person (mode ``escalation: ask``), as a durable wait.

        Workflow code, with no activity: the token comes from ``workflow.uuid4``, the request
        is published in the memo like an approval request (so the task is ``waiting`` and
        ``approve()`` decides it), and the reply is the signal ESCALATION_ANSWER_SIGNAL, which
        the history records. No reply within the approval timeout fails the task; a cancel
        interrupts the wait.
        """
        token = f"{workflow.info().workflow_id}:{workflow.uuid4().hex}"
        self.escalation, self.answer = token, None
        _publish(
            **{
                PROGRESS_MEMO: f"waiting for a person: {request['question']}",
                APPROVAL_MEMO: {"token": token, "calls": request["calls"]},
            }
        )
        try:
            await workflow.wait_condition(
                lambda: self.answer is not None,
                timeout=timedelta(seconds=_approval_timeout),
                timeout_summary="escalation",
            )
        except TimeoutError:
            raise ExternalEventError(
                f"no answer to the escalation within {_approval_timeout:g} seconds"
            ) from None
        finally:
            self.escalation = None
        answer, self.answer = self.answer, None
        _publish(**{APPROVAL_MEMO: None, PROGRESS_MEMO: "a person answered; running"})
        return answer or {}

    @workflow.signal(name=ESCALATION_ANSWER_SIGNAL)
    def escalation_answered(self, message: dict[str, Any]) -> None:
        """The reply to the escalation wait in progress; any other, or a second, is ignored."""
        payload = message.get("payload")
        if (
            self.escalation is not None
            and message.get("token") == self.escalation
            and self.answer is None
            and isinstance(payload, dict)
        ):
            self.answer = payload

    @workflow.signal(name=APPROVAL_REQUESTED_SIGNAL)
    def approval_requested(self, request: dict[str, Any]) -> None:
        """Publish a wait's request. A token already seen (a retried handler activity) or one
        arriving after its wait ended (a stalled attempt) changes nothing."""
        token = request.get("token")
        if not self.waits or not isinstance(token, str) or token in self.requests:
            return
        self.requests.add(token)
        names = ", ".join(call["tool_name"] for call in request.get("calls", []))
        # Last: once a client sees the request, the task is waiting.
        _publish(**{PROGRESS_MEMO: f"waiting for approval: {names}", APPROVAL_MEMO: request})


async def ask_for_approval(
    ctx: RunContext[Any], requests: DeferredToolRequests, token: str
) -> DeferredToolResults | None:
    """Hand the calls that wait for a decision, and the token that decides them, to the workflow.

    Runs in the activity ``agent__{agent}__capability__approval__ask``, whose result Temporal
    records, so a recovered task does not ask again. It signals its own workflow, which publishes
    the request; a retried attempt signals again, which changes nothing. Returning ``None`` makes
    the run wait for the token.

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
    info = activity.info()
    if info.workflow_id is None:
        raise RuntimeError("ask_for_approval runs only in a workflow's activity")
    handle = activity.client().get_workflow_handle(info.workflow_id, run_id=info.workflow_run_id)
    await handle.signal(APPROVAL_REQUESTED_SIGNAL, {"token": token, "calls": calls})
    return None


class _ApprovalWait(HandleDeferredToolCalls):
    """``HandleDeferredToolCalls`` that withdraws the published request once the wait ends."""

    async def handle_deferred_tool_calls(
        self, ctx: RunContext[Any], *, requests: DeferredToolRequests
    ) -> DeferredToolResults | None:
        task = workflow.instance() if workflow.in_workflow() else None
        if not isinstance(task, RunTask):
            return await super().handle_deferred_tool_calls(ctx, requests=requests)
        task.waits += 1
        try:
            results = await super().handle_deferred_tool_calls(ctx, requests=requests)
        finally:
            task.waits -= 1
        # Workflow code: each wait is followed by this command, also on replay.
        _publish(**{APPROVAL_MEMO: None, PROGRESS_MEMO: "approval decided; running"})
        return results


def map_state(
    status: str,
    error_type: str | None = None,
    *,
    started: bool = True,
    cancel_requested: bool = False,
    awaiting_approval: bool = False,
) -> TaskState:
    """The one place Temporal workflow statuses become TaskState values.

    ``status`` is a ``WorkflowExecutionStatus`` name and ``error_type`` the type of a failed
    workflow's error. ``started`` is false until a worker has run the workflow's first task (a
    running workflow is then still ``queued``). ``awaiting_approval`` is true while a running
    workflow has published tool calls that wait for a decision that has not been sent.

    ``cancel_requested`` is true once a cancellation was requested (Temporal keeps the flag
    after the workflow closes). As on DBOS, a cancellation is final: the task is cancelled from
    the request on, while the workflow still runs until a worker acts on the request and after
    it closes, however it closes: also by the server's execution timeout or an operator's
    termination before any worker acted on the request.
    """
    if cancel_requested:
        return TaskState.cancelled
    if status == "RUNNING":
        if not started:
            return TaskState.queued
        return TaskState.waiting if awaiting_approval else TaskState.running
    if status == "FAILED" and error_type == "RunTimedOut":
        return TaskState.timed_out
    return {
        "COMPLETED": TaskState.completed,
        "FAILED": TaskState.failed,
        "CANCELED": TaskState.cancelled,
        "TIMED_OUT": TaskState.timed_out,
        # TERMINATED (by an operator), CONTINUED_AS_NEW (never used here), PAUSED (by an
        # operator) and anything newer need a person to look at the task.
    }.get(status, TaskState.reconciliation_required)


_STOPPED = (
    TaskState.failed,
    TaskState.cancelled,
    TaskState.timed_out,
    TaskState.reconciliation_required,
)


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


def _root_error(err: BaseException) -> BaseException:
    """The error that failed a workflow, unwrapped from activity and child workflow errors."""
    while isinstance(err, ActivityError | ChildWorkflowError) and err.__cause__ is not None:
        err = err.__cause__
    return err


def _error_type(err: BaseException) -> str:
    if isinstance(err, ApplicationError) and err.type:
        return err.type
    return type(err).__name__


def _error_text(err: BaseException) -> str:
    message = err.message if isinstance(err, FailureError) else str(err)
    return f"{_error_type(err)}: {message}"


@dataclass
class _Snapshot:
    """What status(), result() and approve() need to know about one workflow."""

    status: str
    memo: dict[str, Any]
    created_at: datetime
    updated_at: datetime
    cancel_requested: bool
    request: dict[str, Any] | None  # the published request of a running workflow
    decided: bool  # a decision for that request was sent
    error: BaseException | None  # what failed a failed workflow

    @property
    def approval(self) -> dict[str, Any] | None:
        """The request a running workflow waits on, unless it is already decided."""
        return None if self.decided else self.request

    @property
    def state(self) -> TaskState:
        return map_state(
            self.status,
            None if self.error is None else _error_type(self.error),
            started=PROGRESS_MEMO in self.memo,
            cancel_requested=self.cancel_requested,
            awaiting_approval=self.approval is not None,
        )


class TemporalEngine:
    def __init__(self, config: RuntimeConfig, database_url: str = "") -> None:
        # database_url is the DBOS system database; Temporal keeps its state on its server.
        self.config = config
        self.address = os.environ.get(ADDRESS_ENV) or DEFAULT_ADDRESS
        self.namespace = os.environ.get(NAMESPACE_ENV) or DEFAULT_NAMESPACE
        self.task_queue = os.environ.get(TASK_QUEUE_ENV) or DEFAULT_TASK_QUEUE
        self.approval_timeout = approval_timeout()
        self._client: Client | None = None
        self._worker: Worker | None = None
        self._worker_run: asyncio.Task[None] | None = None
        self._worker_error: BaseException | None = None  # what stopped the worker, if anything
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # -- event loop --------------------------------------------------------------------

    def _run(self, coro: Coroutine[Any, Any, T]) -> T:
        """Run ``coro`` on the engine's event loop and wait for its result."""
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                self._thread = threading.Thread(
                    target=self._loop.run_forever, name="agent-rt-temporal", daemon=True
                )
                self._thread.start()
            loop = self._loop
        if threading.current_thread() is self._thread:
            coro.close()
            raise RuntimeError(
                "TemporalEngine methods are synchronous; do not call them on its loop"
            )
        return asyncio.run_coroutine_threadsafe(coro, loop).result()

    async def _connect(self) -> Client:
        """The engine's one client, connected on first use. The plugin sets Pydantic AI's data
        converter and the error types that fail a workflow; workers inherit it."""
        if self._client is None:
            client = await Client.connect(
                self.address, namespace=self.namespace, plugins=[PydanticAIPlugin()]
            )
            if self._client is None:  # another call may have connected meanwhile
                self._client = client
        return self._client

    # -- worker side -------------------------------------------------------------------

    def start(self) -> None:
        """Connect, build all agents, and serve the task queue until ``shutdown()``. Returns
        once the server sees the worker poll; raises if it cannot start."""
        global _agent_for, _approval_timeout
        _approval_timeout = self.approval_timeout
        # Agents are built here, from the config, not at import; the unsandboxed workflow
        # uses these same objects.
        _agent_for = patterns.agent_factory(self.config, self)
        agents = [_agent_for(ref) for ref in self.config.agent_variants()]
        built = {agent.name: agent for agent in agents}.values()  # refs may share an agent
        self._run(self._start_worker([AgentPlugin(agent) for agent in built]))

    async def _start_worker(self, plugins: list[AgentPlugin]) -> None:
        client = await self._connect()
        # Fails now, with a clear error, if the server or the namespace is not there.
        await client.workflow_service.describe_namespace(
            DescribeNamespaceRequest(namespace=self.namespace)
        )
        # An identity of its own, so the server's list of pollers tells this worker apart from
        # earlier ones of the same process (listed for a while after they stop).
        identity = f"{client.identity}/{uuid.uuid4().hex[:12]}"
        self._worker = Worker(
            client,
            task_queue=self.task_queue,
            workflows=[RunTask],
            activities=[gate_step_activity],
            plugins=plugins,
            identity=identity,
            sticky_queue_schedule_to_start_timeout=timedelta(seconds=STICKY_SECONDS),
        )
        self._worker_error = None
        self._worker_run = asyncio.get_running_loop().create_task(self._worker.run())
        self._worker_run.add_done_callback(self._worker_done)
        try:
            await self._until_polling(client, identity, self._worker_run)
        except BaseException:
            await self._stop_worker()
            raise

    async def _until_polling(self, client: Client, identity: str, run: asyncio.Task[None]) -> None:
        """Return once the server sees the worker poll the task queue for workflow tasks: it
        has passed its own checks and serves the queue. Raise what stopped it if it stops
        first. Worker.run() offers no signal of its own for this."""
        request = DescribeTaskQueueRequest(
            namespace=self.namespace,
            task_queue=TaskQueue(name=self.task_queue),
            task_queue_type=TaskQueueType.TASK_QUEUE_TYPE_WORKFLOW,
        )
        deadline = time.monotonic() + READY_SECONDS
        while True:
            reply = await client.workflow_service.describe_task_queue(request)
            if any(poller.identity == identity for poller in reply.pollers):
                return
            await asyncio.wait({run}, timeout=READY_POLL_SECONDS)
            if run.done():
                run.result()  # raises what stopped it
                raise RuntimeError("the Temporal worker stopped while it started")
            if time.monotonic() > deadline:
                raise TimeoutError(
                    f"the Temporal worker did not poll task queue {self.task_queue!r} "
                    f"within {READY_SECONDS} s"
                )

    def _worker_done(self, run: asyncio.Future[None]) -> None:
        """Report a worker that stopped with an error: log it, and ``check()`` raises it."""
        error = None if run.cancelled() else run.exception()
        if error is not None:
            self._worker_error = error
            logger.error("Temporal worker stopped: %s", error, exc_info=error)

    def check(self) -> None:
        """Raise if the worker stopped with an error. ``engine.serve()`` calls this, so a
        worker that dies ends the serving process. Not part of TaskEngine."""
        if self._worker_error is not None:
            raise RuntimeError("the Temporal worker stopped") from self._worker_error

    def shutdown(self) -> None:
        """Stop the worker, release the client and stop the loop. Not part of TaskEngine."""
        with self._lock:
            loop, thread = self._loop, self._thread
        if loop is None or thread is None:
            return
        try:
            if self._worker is not None:
                self._run(self._stop_worker())
        finally:
            loop.call_soon_threadsafe(loop.stop)
            thread.join()
            loop.close()
            with self._lock:
                self._loop = self._thread = None
            self._client = None

    async def _stop_worker(self) -> None:
        worker, run = self._worker, self._worker_run
        self._worker = self._worker_run = None
        if worker is not None:
            await worker.shutdown()
        if run is not None:
            # An error that stopped it is logged by _worker_done; shutting down is what was
            # asked.
            with contextlib.suppress(Exception):
                await run

    def durability_capabilities(self) -> list[Any]:
        """Durability, and the durable wait for approval decisions. New instances per agent."""
        return [
            TemporalDurability(activity_config=ACTIVITY_CONFIG),
            _ApprovalWait(
                ask_for_approval,
                id=APPROVAL_WAIT,
                timeout=timedelta(seconds=self.approval_timeout),
                name=APPROVAL_WAIT,
            ),
        ]

    def checkpoint(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        """Return ``fn`` unchanged: ``TemporalDurability`` already runs every tool call as an
        activity whose result the history records, so a recovered task replays it. An activity
        interrupted by a crash runs again with the same ``RunContext`` (``run_id``, ``run_step``,
        ``tool_call_id``), so a tool keyed on them stays idempotent."""
        return fn

    # -- client side -------------------------------------------------------------------

    def submit(self, run: ResolvedRun, task_id: str) -> str:
        patterns.check(run)  # refuse a task its pattern cannot run, before it is started
        return self._run(self._submit(run, task_id))

    async def _submit(self, run: ResolvedRun, task_id: str) -> str:
        client = await self._connect()
        timeout = None
        if run.max_minutes is not None:
            # Bounds the whole workflow from submission on; the server ends it when it expires.
            timeout = timedelta(seconds=run.max_minutes * SECONDS_PER_MINUTE)
        try:
            await client.start_workflow(
                WORKFLOW_NAME,
                run.model_dump(mode="json"),
                id=task_id,
                task_queue=self.task_queue,
                execution_timeout=timeout,
                # An existing id returns the existing task, running or closed.
                id_conflict_policy=WorkflowIDConflictPolicy.USE_EXISTING,
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE,
                memo={AGENT_MEMO: run.agent.id, MODE_MEMO: modes.label(run)},
            )
        except WorkflowAlreadyStartedError:
            pass
        return task_id

    async def _describe(self, task_id: str) -> tuple[WorkflowHandle[Any, Any], Any]:
        client = await self._connect()
        handle = client.get_workflow_handle(task_id)
        try:
            desc: WorkflowExecutionDescription = await handle.describe()
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                raise KeyError(f"no task with id {task_id!r}") from None
            raise
        return handle, desc

    async def _snapshot(self, task_id: str) -> _Snapshot:
        handle, desc = await self._describe(task_id)
        status = desc.status.name if desc.status is not None else "UNSPECIFIED"
        memo = dict(await desc.memo())
        cancel_requested = bool(desc.raw_description.workflow_extended_info.cancel_requested)
        request = memo.get(APPROVAL_MEMO) if status == "RUNNING" and not cancel_requested else None
        decided = request is not None and await self._decided(handle, request["token"])
        error = None
        if status == "FAILED" and not cancel_requested:  # a cancelled task reports no error
            try:
                await handle.result(follow_runs=False)
            except WorkflowFailureError as exc:
                error = _root_error(exc.cause)
        updated = desc.close_time
        if updated is None and UPDATED_MEMO in memo:
            updated = datetime.fromisoformat(memo[UPDATED_MEMO])
        return _Snapshot(
            status=status,
            memo=memo,
            created_at=desc.start_time,
            updated_at=updated or desc.start_time,
            cancel_requested=cancel_requested,
            request=request,
            decided=decided,
            error=error,
        )

    async def _decided(self, handle: WorkflowHandle[Any, Any], token: str) -> bool:
        """Whether the history holds a resolution of the wait ``token`` names: a decision is
        recorded there as soon as it is sent, before a worker acts on it."""
        event_key = token.rpartition(":")[2]
        assert self._client is not None
        async for event in handle.fetch_history_events():
            if not event.HasField("workflow_execution_signaled_event_attributes"):
                continue
            signal = event.workflow_execution_signaled_event_attributes
            if signal.signal_name == EXTERNAL_EVENT_SIGNAL:
                key, value = "event_key", event_key
            elif signal.signal_name == ESCALATION_ANSWER_SIGNAL:
                key, value = "token", token
            else:
                continue
            values = await self._client.data_converter.decode(signal.input.payloads)
            if values and isinstance(values[0], dict) and values[0].get(key) == value:
                return True
        return False

    def status(self, task_id: str) -> TaskStatus:
        snap = self._run(self._snapshot(task_id))
        approval = snap.approval
        return TaskStatus(
            task_id=task_id,
            state=snap.state,
            agent=snap.memo.get(AGENT_MEMO, ""),
            mode=snap.memo.get(MODE_MEMO, ""),
            created_at=snap.created_at,
            updated_at=snap.updated_at,
            last_progress=snap.memo.get(PROGRESS_MEMO),
            error=None if snap.error is None else _error_text(snap.error),
            pending_approvals=approval["calls"] if approval else [],
        )

    def cancel(self, task_id: str) -> None:
        self._run(self._cancel(task_id))

    async def _cancel(self, task_id: str) -> None:
        handle, desc = await self._describe(task_id)  # raises KeyError for an unknown id
        if desc.status is None or desc.status.name != "RUNNING":
            return
        try:
            # Also ends a wait the run is parked in: the cancellation interrupts it.
            await handle.cancel()
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:  # it closed meanwhile
                raise

    def result(self, task_id: str) -> TaskResult:
        return self._run(self._result(task_id))

    async def _result(self, task_id: str) -> TaskResult:
        snap = await self._snapshot(task_id)
        state = snap.state
        output: str | None = None
        usage: dict[str, int] = {}
        record: dict[str, Any] | None = None
        if state is TaskState.completed:
            assert self._client is not None
            done = await self._client.get_workflow_handle(task_id).result(follow_runs=False)
            output, usage, record = done.get("output"), done.get("usage", {}), done.get("record")
        elif state in _STOPPED:  # what it spent before its pattern failed, when recorded
            usage = snap.memo.get(USAGE_MEMO) or {}
            record = snap.memo.get(RECORD_MEMO)
        return TaskResult(
            task_id=task_id, state=state, output=output, usage=usage, record=record
        )

    def approve(
        self, task_id: str, decisions: Mapping[str, bool], answer: str | None = None
    ) -> None:
        """Approve (``True``) or deny (``False``) every pending tool call of a waiting task.

        ``answer`` is given only to a task waiting on a person (an escalation call, tool name
        ``gate.escalate``): it goes to the gate with the decision.

        A decision is final. Once it is sent the task no longer lists the calls as pending,
        and a second ``approve`` for the same wait fails, even before a worker has picked up
        the first. Only two calls at the same moment can both pass; the first one recorded wins.
        """
        self._run(self._approve(task_id, decisions, answer))

    async def _approve(
        self, task_id: str, decisions: Mapping[str, bool], answer: str | None
    ) -> None:
        snap = await self._snapshot(task_id)  # raises KeyError for an unknown id
        approval = snap.approval
        if approval is None:
            if snap.request is not None and snap.decided:
                raise ApprovalError(
                    f"the pending tool calls of task {task_id!r} are already decided; the "
                    "task continues once a worker picks up the decision"
                )
            raise ApprovalError(
                f"task {task_id!r} is not waiting for an approval (state: {snap.state.value})"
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
        assert self._client is not None
        try:
            if escalation:
                payload["answer"] = answer
                await self._client.get_workflow_handle(task_id).signal(
                    ESCALATION_ANSWER_SIGNAL, {"token": approval["token"], "payload": payload}
                )
            else:
                await resolve_external_event(self._client, approval["token"], payload)
        except RPCError as exc:
            if exc.status != RPCStatusCode.NOT_FOUND:
                raise
            state = (await self._snapshot(task_id)).state.value  # it closed meanwhile
            raise ApprovalError(
                f"task {task_id!r} is not waiting for an approval (state: {state})"
            ) from None
