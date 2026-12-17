"""Task request, status and result models (BUILD_PLAN section 5)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel


class TaskState(StrEnum):
    queued = "queued"
    running = "running"
    waiting = "waiting"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"
    timed_out = "timed_out"
    reconciliation_required = "reconciliation_required"


class TaskRequest(BaseModel):
    agent: str
    input: str
    mode: str = "standard"
    overrides: dict[str, Any] = {}
    idempotency_key: str | None = None
    max_minutes: int | None = None


class PendingApproval(BaseModel):
    """A tool call that waits for a decision before it runs (its tool has ``approval: always``)."""

    tool_call_id: str
    tool_name: str
    args: dict[str, Any] = {}


class TaskStatus(BaseModel):
    task_id: str
    state: TaskState
    agent: str
    mode: str
    created_at: datetime
    updated_at: datetime
    last_progress: str | None = None
    error: str | None = None
    pending_approvals: list[PendingApproval] = []  # set while the state is waiting


class TaskResult(BaseModel):
    task_id: str
    state: TaskState
    output: str | None = None
    usage: dict[str, int] = {}
