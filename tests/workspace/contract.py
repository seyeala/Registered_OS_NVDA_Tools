"""Harness for the contract suite every ``WorkspaceAdapter`` must pass (test_contract.py).

An adapter takes part by supplying ``AdapterCase`` objects: a profile to build it from and the
jobs its workspace can run. The suite always runs the in-memory fake's cases. It also runs the
cases returned by each ``pkg.module:function`` listed, comma-separated, in
``$AGENT_RT_WORKSPACE_CONTRACT_CASES``: that is how a private adapter, installed in the same
environment, runs this suite unchanged from a checkout of this repository
(docs/WORKSPACE_ADAPTERS.md).
"""

from __future__ import annotations

import importlib
import os
import time
import uuid
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from agent_runtime.contracts import (
    FINAL_JOB_STATES,
    WorkspaceAdapter,
    WorkspaceAdapterError,
    WorkspaceJobHandle,
    WorkspaceJobRequest,
    WorkspaceJobStatus,
    WorkspaceProfile,
)

CASES_ENV = "AGENT_RT_WORKSPACE_CONTRACT_CASES"
FAKE_CASES = "tests.workspace.fake_adapter:contract_cases"


@dataclass(frozen=True)
class JobSpec:
    kind: str
    input: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class AdapterCase:
    """What an adapter supplies to the contract suite.

    - ``finishing_job`` must complete on its own and store at least one artifact.
    - ``cancellable_job`` must stay unfinished until cancelled, and its kind's cancellation
      must not be ``none``. If it has stored a partial artifact by the time the suite cancels
      it, the suite also checks that the artifact survives the cancel. It must differ from
      ``finishing_job`` in kind or input.
    - ``variant_input`` is another valid input for ``finishing_job``'s kind, different from
      its input: reusing a key with it must be a conflict.
    - ``uncancellable_job`` is a job of a kind whose cancellation is ``none`` that is still
      unfinished right after submit and then completes on its own. It is required when
      ``describe`` lists such a kind.
    - ``env`` is set for each test (for example fake credentials); a real adapter reads its
      real environment instead.
    """

    id: str
    profile: WorkspaceProfile
    finishing_job: JobSpec
    cancellable_job: JobSpec
    variant_input: dict[str, Any]
    uncancellable_job: JobSpec | None = None
    env: Mapping[str, str] = field(default_factory=dict)
    wait_seconds: float = 60.0
    poll_seconds: float = 1.0


def _import(target: str) -> Callable[[], list[AdapterCase]]:
    module_name, sep, attr = target.partition(":")
    if not sep:
        raise ValueError(f"{CASES_ENV}: {target!r} must look like 'pkg.module:function'")
    return getattr(importlib.import_module(module_name), attr)


def load_cases() -> list[AdapterCase]:
    """The fake's cases, then those named by ``$AGENT_RT_WORKSPACE_CONTRACT_CASES``."""
    extra = [t.strip() for t in os.environ.get(CASES_ENV, "").split(",") if t.strip()]
    return [case for target in [FAKE_CASES, *extra] for case in _import(target)()]


def wait_until_final(
    adapter: WorkspaceAdapter, handle: WorkspaceJobHandle, case: AdapterCase
) -> WorkspaceJobStatus:
    """Poll ``status`` until the job is in a final state, or fail after ``wait_seconds``."""
    deadline = time.monotonic() + case.wait_seconds
    while True:
        status = adapter.status(handle)
        if status.state in FINAL_JOB_STATES:
            return status
        if time.monotonic() > deadline:
            pytest.fail(f"job {handle.job_id!r} still {status.state} after {case.wait_seconds}s")
        time.sleep(case.poll_seconds)


class Jobs:
    """Submits jobs for one test under its own parent task, and cancels what is left running
    afterwards, so a test against a real workspace leaves no job behind. Cleanup also asks
    ``jobs`` for the task's handles, to reach a job whose submit returned into a failed check."""

    def __init__(self, adapter: WorkspaceAdapter, parent_task_id: str) -> None:
        self.adapter = adapter
        self.parent_task_id = parent_task_id
        self.handles: list[WorkspaceJobHandle] = []

    def request(
        self, spec: JobSpec, *, key: str | None = None, parent_task_id: str | None = None
    ) -> WorkspaceJobRequest:
        return WorkspaceJobRequest(
            parent_task_id=parent_task_id or self.parent_task_id,
            idempotency_key=key or f"{self.parent_task_id}:{uuid.uuid4().hex}",
            kind=spec.kind,
            input=spec.input,
        )

    def submit(self, spec: JobSpec, **kwargs: Any) -> WorkspaceJobHandle:
        handle = self.adapter.submit(self.request(spec, **kwargs))
        self.handles.append(handle)
        return handle

    def cleanup(self) -> None:
        handles = list(self.handles)
        try:
            handles += [h for h in self.adapter.jobs(self.parent_task_id) if h not in handles]
        except WorkspaceAdapterError:
            pass  # best effort: the test's own assertions already ran
        for handle in handles:
            try:
                if self.adapter.status(handle).state not in FINAL_JOB_STATES:
                    self.adapter.cancel(handle)
            except WorkspaceAdapterError:
                pass  # best effort, as above; a kind without cancellation refuses


def jobs_for(adapter: WorkspaceAdapter) -> Iterator[Jobs]:
    """Fixture body: a ``Jobs`` under a fresh parent task id, cleaned up afterwards."""
    jobs = Jobs(adapter, f"contract-{uuid.uuid4()}")
    try:
        yield jobs
    finally:
        jobs.cleanup()
