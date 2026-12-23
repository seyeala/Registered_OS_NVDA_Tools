"""Task operations shared by every front end: create, status, cancel, result, approve."""

from __future__ import annotations

import sys
import uuid
from collections.abc import Iterable

from agent_runtime import modes
from agent_runtime.contracts import (
    ApprovalError,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskResult,
    TaskStatus,
)

__all__ = ["approve", "cancel", "create", "result", "status", "task_id_for"]

SINGLE_SUFFIX = "-single"  # task id of the single run a task is paired with (ADR-0014)
_KEY_NAMESPACE = uuid.UUID("5d2f3c2e-6f0a-4b8e-9a51-2a6d1f0c7b41")


def task_id_for(request: TaskRequest) -> str:
    """Same idempotency key -> same task id, so resubmitting returns the same task."""
    if request.idempotency_key:
        return str(uuid.uuid5(_KEY_NAMESPACE, request.idempotency_key))
    return str(uuid.uuid4())


def create(request: TaskRequest, *, config: RuntimeConfig, engine: TaskEngine) -> TaskStatus:
    """Submit the task. A mode with ``pair: true`` gets a second task beside it, one run of the
    same agent, for training data (ADR-0014); nobody waits for it, and if it cannot be
    submitted the task itself goes on. A key that names an existing task adds nothing."""
    run = modes.resolve(request, config)
    task_id = task_id_for(request)
    sides = modes.pair(run, config, task_id)
    if sides and request.idempotency_key and _exists(task_id, engine):
        sides = None
    task_id = engine.submit(sides[0] if sides else run, task_id)
    if sides:
        try:
            engine.submit(sides[1], task_id + SINGLE_SUFFIX)
        except Exception as exc:  # noqa: BLE001 - the caller's task is already submitted
            print(f"agent_runtime: no single run for the pair: {exc!r}", file=sys.stderr)
    return engine.status(task_id)


def _exists(task_id: str, engine: TaskEngine) -> bool:
    try:
        engine.status(task_id)
    except KeyError:
        return False
    return True


def status(task_id: str, *, engine: TaskEngine) -> TaskStatus:
    return engine.status(task_id)


def cancel(task_id: str, *, engine: TaskEngine) -> TaskStatus:
    engine.cancel(task_id)
    try:  # the single run submitted beside it, if there is one
        engine.cancel(task_id + SINGLE_SUFFIX)
    except KeyError:
        pass
    except Exception as exc:  # noqa: BLE001 - the caller's task is already cancelled
        print(f"agent_runtime: the pair's single run may go on: {exc!r}", file=sys.stderr)
    return engine.status(task_id)


def result(task_id: str, *, engine: TaskEngine) -> TaskResult:
    return engine.result(task_id)


def approve(
    task_id: str,
    *,
    approve: Iterable[str] = (),
    deny: Iterable[str] = (),
    answer: str | None = None,
    engine: TaskEngine,
) -> TaskStatus:
    """Approve and deny the pending tool calls of a waiting task, by tool call id.

    Every pending call (``TaskStatus.pending_approvals``) must be approved or denied. A decision
    is final: the calls leave ``pending_approvals`` at once and deciding them again fails.
    Returns the status right after the decision is sent; the task picks it up and moves on
    shortly, so ``last_progress`` can lag behind for a moment.

    A task whose verifier gate escalated (mode setting ``escalation: ask``) waits on one call,
    ``escalation-<n>`` with tool name ``gate.escalate``; its ``args`` hold the question. Deny it
    to fail the task; approve it without ``answer`` to accept the output as it is; approve it
    with ``answer`` to have the executor revise the output with that answer.
    """
    if answer is not None and not answer.strip():
        raise ApprovalError("an answer must not be blank; leave it out to accept the output")
    approved, denied = list(approve), list(deny)
    both = sorted(set(approved) & set(denied))
    if both:
        raise ApprovalError(f"tool calls {both} are both approved and denied")
    decisions = {call_id: True for call_id in approved} | {call_id: False for call_id in denied}
    engine.approve(task_id, decisions, answer)
    return engine.status(task_id)
