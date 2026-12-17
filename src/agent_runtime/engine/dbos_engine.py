"""TaskEngine on DBOS. The only module that imports ``dbos``.

Worker side: ``start()`` creates DBOS, builds every agent, launches and registers the task
queue. Client side (CLI, API): ``submit/status/cancel/result`` go through ``DBOSClient``,
which talks to the same system database, so the client needs no running DBOS instance.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from dbos import DBOS, DBOSClient, EnqueueOptions
from pydantic_ai.durable_exec.dbos import DBOSDurability

from agent_runtime import modes, patterns
from agent_runtime.contracts import (
    AgentFactory,
    ResolvedRun,
    RuntimeConfig,
    TaskResult,
    TaskState,
    TaskStatus,
)

APP_NAME = "agent_runtime"
QUEUE = "agent_runtime_tasks"
WORKFLOW_NAME = "agent_runtime.run_task"
PROGRESS_EVENT = "progress"
# Pinned so a client enqueues for the version the worker serves. Bump it when the workflow
# code changes in a way that would break recovery of tasks already in flight.
APP_VERSION = "1"

# Set by DBOSEngine.start() before DBOS.launch(); read by the workflow.
_agent_for: AgentFactory | None = None


@DBOS.workflow(name=WORKFLOW_NAME)
async def run_task(run: dict[str, Any]) -> dict[str, Any]:
    """One task. Workflow code must stay deterministic: all I/O happens inside steps."""
    resolved = ResolvedRun.model_validate(run)
    if _agent_for is None:
        raise RuntimeError("worker not started: agents are not built")
    await DBOS.set_event_async(PROGRESS_EVENT, f"running pattern {resolved.mode.pattern!r}")
    # Every agent of the task shares one usage total. It is rebuilt from recorded steps on
    # recovery, so it stays deterministic.
    output, usage = await patterns.execute(resolved, _agent_for)
    await DBOS.set_event_async(PROGRESS_EVENT, "finished")
    return {"output": output, "usage": usage}


def map_state(dbos_status: str, error: BaseException | None = None) -> TaskState:
    """The one place DBOS workflow statuses become TaskState values."""
    if dbos_status == "ERROR" and type(error).__name__ == "RunTimedOut":
        return TaskState.timed_out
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


def _ts(ms: int | None) -> datetime:
    return datetime.fromtimestamp((ms or 0) / 1000, tz=UTC)


class DBOSEngine:
    def __init__(self, config: RuntimeConfig, database_url: str) -> None:
        self.config = config
        self.database_url = database_url
        self._client: DBOSClient | None = None
        self._launched = False

    # -- worker side -------------------------------------------------------------------

    def start(self) -> None:
        """Create DBOS, build all agents, launch, and start serving the task queue."""
        global _agent_for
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
        return [DBOSDurability()]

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
        options: EnqueueOptions = {
            "queue_name": QUEUE,
            "workflow_name": WORKFLOW_NAME,
            "workflow_id": task_id,  # an existing id returns the existing task
            "app_version": APP_VERSION,
        }
        self.client.enqueue(options, run.model_dump(mode="json"))
        return task_id

    def _workflow(self, task_id: str) -> Any:
        found = self.client.list_workflows(workflow_ids=[task_id])
        if not found:
            raise KeyError(f"no task with id {task_id!r}")
        return found[0]

    def status(self, task_id: str) -> TaskStatus:
        wf = self._workflow(task_id)
        run = ResolvedRun.model_validate(wf.input["args"][0])
        progress = self.client.get_event(task_id, PROGRESS_EVENT, timeout_seconds=0)
        return TaskStatus(
            task_id=task_id,
            state=map_state(wf.status, wf.error),
            agent=run.agent.id,
            mode=modes.label(run),
            created_at=_ts(wf.created_at),
            updated_at=_ts(wf.updated_at),
            last_progress=progress,
            error=None if wf.error is None else f"{type(wf.error).__name__}: {wf.error}",
        )

    def cancel(self, task_id: str) -> None:
        self._workflow(task_id)  # raises KeyError for an unknown id
        self.client.cancel_workflow(task_id)

    def result(self, task_id: str) -> TaskResult:
        wf = self._workflow(task_id)
        state = map_state(wf.status, wf.error)
        done = state is TaskState.completed and bool(wf.output)
        return TaskResult(
            task_id=task_id,
            state=state,
            output=wf.output["output"] if done else None,
            usage=wf.output.get("usage", {}) if done else {},
        )
