"""The engine protocol. It lives in contracts so no module imports engine/ to type against it."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Protocol

from .registry import ResolvedRun
from .task import TaskResult, TaskStatus


class ApprovalError(Exception):
    """An approval decision the task cannot take: it is not waiting for one, the decision
    names tool calls that are not pending or leaves pending calls undecided, or it carries an
    answer for a wait that is not an escalation."""


class TaskEngine(Protocol):
    def start(self) -> None: ...
    def submit(self, run: ResolvedRun, task_id: str) -> str: ...
    def status(self, task_id: str) -> TaskStatus: ...
    def cancel(self, task_id: str) -> None: ...
    def result(self, task_id: str) -> TaskResult: ...
    # Decide every pending tool call of a waiting task: tool_call_id -> approved. ``answer``
    # is a person's reply to an escalation (ADR-0011 layer 7), refused for other waits.
    def approve(
        self, task_id: str, decisions: Mapping[str, bool], answer: str | None = None
    ) -> None: ...
    def durability_capabilities(self) -> list[Any]: ...
    def checkpoint(self, fn: Callable) -> Callable: ...
