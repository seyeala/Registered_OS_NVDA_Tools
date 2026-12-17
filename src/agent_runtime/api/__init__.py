"""Task operations shared by every front end: create, status, cancel, result."""

from __future__ import annotations

import uuid

from agent_runtime import modes
from agent_runtime.contracts import RuntimeConfig, TaskEngine, TaskRequest, TaskResult, TaskStatus

__all__ = ["cancel", "create", "result", "status", "task_id_for"]

_KEY_NAMESPACE = uuid.UUID("5d2f3c2e-6f0a-4b8e-9a51-2a6d1f0c7b41")


def task_id_for(request: TaskRequest) -> str:
    """Same idempotency key -> same task id, so resubmitting returns the same task."""
    if request.idempotency_key:
        return str(uuid.uuid5(_KEY_NAMESPACE, request.idempotency_key))
    return str(uuid.uuid4())


def create(request: TaskRequest, *, config: RuntimeConfig, engine: TaskEngine) -> TaskStatus:
    run = modes.resolve(request, config)
    task_id = engine.submit(run, task_id_for(request))
    return engine.status(task_id)


def status(task_id: str, *, engine: TaskEngine) -> TaskStatus:
    return engine.status(task_id)


def cancel(task_id: str, *, engine: TaskEngine) -> TaskStatus:
    engine.cancel(task_id)
    return engine.status(task_id)


def result(task_id: str, *, engine: TaskEngine) -> TaskResult:
    return engine.result(task_id)
