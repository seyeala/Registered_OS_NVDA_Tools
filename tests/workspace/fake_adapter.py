"""An in-memory ``WorkspaceAdapter`` for tests. It contacts nothing and stores nothing on disk.

It is the reference for a private adapter's shape, not for any real workspace: the native
status words below are invented for this fake. Time passes only when the job is polled: each
``status`` call moves a job one step.

Job kinds:

- ``fake.echo`` (read; cancellation ``none``): Pending -> Active -> Done, storing one artifact
  that holds ``input["text"]``. With ``input["fail"]`` true it ends in Error instead.
- ``fake.wait`` (execute; cancellation ``verified``): Pending -> Active, storing a partial
  ``progress.txt`` artifact, and stays Active until cancelled, then Stopped.

Every operation except ``describe`` resolves the profile's credential first, and raises
``WorkspaceAdapterError`` naming the reference when it is unavailable.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import UTC, datetime

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import (
    FINAL_JOB_STATES,
    WORKSPACE_INTERFACE_VERSION,
    ArtifactRef,
    ConfigError,
    IdempotencyConflictError,
    TaskState,
    UnknownJobError,
    WorkspaceAdapterError,
    WorkspaceInfo,
    WorkspaceJobHandle,
    WorkspaceJobKind,
    WorkspaceJobRequest,
    WorkspaceJobStatus,
    WorkspaceProfile,
)
from tests.workspace.contract import AdapterCase, JobSpec

# Set by the contract suite for the fake's tests; the value is not a secret anywhere.
TOKEN_ENV = "AGENT_RT_FAKE_WORKSPACE_TOKEN"

KINDS = {
    kind.name: kind
    for kind in [
        WorkspaceJobKind(
            name="fake.echo", effects="read", description="Store input.text as an artifact."
        ),
        WorkspaceJobKind(
            name="fake.wait",
            effects="execute",
            cancellation="verified",
            description="Run until cancelled.",
        ),
    ]
}

# The fake's native status words -> TaskState. A real adapter keeps its own table like this.
NATIVE_STATES = {
    "Pending": TaskState.queued,
    "Active": TaskState.running,
    "AwaitingApproval": TaskState.waiting,
    "Done": TaskState.completed,
    "Error": TaskState.failed,
    "Stopped": TaskState.cancelled,
    "Expired": TaskState.timed_out,
}


def map_state(native: str) -> TaskState:
    """The one place native statuses become TaskState. Unknown words need a person to look."""
    return NATIVE_STATES.get(native, TaskState.reconciliation_required)


@dataclass
class _Job:
    request: WorkspaceJobRequest
    handle: WorkspaceJobHandle
    native: str = "Pending"
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    artifacts: list[ArtifactRef] = field(default_factory=list)
    error: str | None = None


class FakeWorkspaceAdapter:
    """Constructed by ``tools.workspaces.create`` from a profile; holds jobs in memory."""

    def __init__(self, profile: WorkspaceProfile) -> None:
        self.profile = profile
        self.started = 0  # jobs actually started; an idempotent resubmit starts none
        self._jobs: dict[str, _Job] = {}
        self._by_key: dict[str, str] = {}

    def _authenticate(self) -> None:
        # Resolved per call, never stored or echoed; a real adapter sends it to its workspace.
        ref = self.profile.credential_ref
        if ref:
            try:
                resolve_secret(ref)
            except ConfigError as exc:  # names the variable, never a value
                raise WorkspaceAdapterError(
                    f"workspace {self.profile.id!r}: credential unavailable: {exc}"
                ) from exc

    def describe(self) -> WorkspaceInfo:
        return WorkspaceInfo(
            workspace=self.profile.id,
            interface_version=WORKSPACE_INTERFACE_VERSION,
            job_kinds=list(KINDS.values()),
        )

    def submit(self, request: WorkspaceJobRequest) -> WorkspaceJobHandle:
        self._authenticate()
        if request.kind not in KINDS:
            raise WorkspaceAdapterError(
                f"unknown job kind {request.kind!r}; known: {sorted(KINDS)}"
            )
        existing = self._by_key.get(request.idempotency_key)
        if existing is not None:
            job = self._jobs[existing]
            if job.request != request:
                raise IdempotencyConflictError(
                    f"idempotency key {request.idempotency_key!r} was used for another request"
                )
            return job.handle
        self.started += 1
        handle = WorkspaceJobHandle(
            workspace=self.profile.id,
            job_id=f"job-{self.started}",
            parent_task_id=request.parent_task_id,
            kind=request.kind,
            idempotency_key=request.idempotency_key,
        )
        self._jobs[handle.job_id] = _Job(request=request, handle=handle)
        self._by_key[request.idempotency_key] = handle.job_id
        return handle

    def jobs(self, parent_task_id: str) -> list[WorkspaceJobHandle]:
        self._authenticate()
        return [j.handle for j in self._jobs.values() if j.handle.parent_task_id == parent_task_id]

    def status(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus:
        job = self._job(handle)
        self._advance(job)
        return self._status(job)

    def cancel(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus:
        job = self._job(handle)
        if map_state(job.native) not in FINAL_JOB_STATES:
            if KINDS[job.request.kind].cancellation == "none":
                raise WorkspaceAdapterError(f"job kind {job.request.kind!r} cannot be cancelled")
            self._set(job, "Stopped")  # the fake confirms termination at once
        return self._status(job)

    def artifacts(self, handle: WorkspaceJobHandle) -> list[ArtifactRef]:
        return list(self._job(handle).artifacts)

    # -- internals ---------------------------------------------------------------------

    def _job(self, handle: WorkspaceJobHandle) -> _Job:
        self._authenticate()
        job = self._jobs.get(handle.job_id)
        # The whole handle must match, so another task's or workspace's handle finds nothing.
        if job is None or job.handle != handle:
            raise UnknownJobError(
                f"no job {handle.job_id!r} for task {handle.parent_task_id!r} "
                f"in workspace {handle.workspace!r}"
            )
        return job

    def _set(self, job: _Job, native: str) -> None:
        job.native = native
        job.updated_at = datetime.now(UTC)

    def _advance(self, job: _Job) -> None:
        if job.native == "Pending":
            self._set(job, "Active")
            if job.request.kind == "fake.wait":
                job.artifacts.append(_artifact(job, "progress.txt", b"started"))
        elif job.native == "Active" and job.request.kind == "fake.echo":
            if job.request.input.get("fail"):
                job.error = "echo failed as asked"
                self._set(job, "Error")
                return
            text = str(job.request.input.get("text", "")).encode()
            job.artifacts.append(_artifact(job, "echo.txt", text))
            self._set(job, "Done")

    def _status(self, job: _Job) -> WorkspaceJobStatus:
        return WorkspaceJobStatus(
            handle=job.handle,
            state=map_state(job.native),
            native_state=job.native,
            updated_at=job.updated_at,
            last_progress=f"fake job {job.native.lower()}",
            error=job.error,
        )


def _artifact(job: _Job, name: str, content: bytes) -> ArtifactRef:
    return ArtifactRef(
        ref=f"{job.handle.job_id}/{name}",
        name=name,
        media_type="text/plain",
        size_bytes=len(content),
        digest=f"sha256:{hashlib.sha256(content).hexdigest()}",
    )


def profile(**changes: object) -> WorkspaceProfile:
    """The fake's profile, plugged in by import path exactly as a private adapter would be."""
    data: dict[str, object] = {
        "id": "test.fake-workspace",
        "adapter": "tests.workspace.fake_adapter:FakeWorkspaceAdapter",
        "credential_ref": f"env://{TOKEN_ENV}",
    }
    return WorkspaceProfile.model_validate(data | changes)


def contract_cases() -> list[AdapterCase]:
    """The fake's entry in the contract suite; a private adapter writes one like it."""
    return [
        AdapterCase(
            id="fake",
            profile=profile(),
            finishing_job=JobSpec(kind="fake.echo", input={"text": "hello"}),
            cancellable_job=JobSpec(kind="fake.wait"),
            variant_input={"text": "goodbye"},
            uncancellable_job=JobSpec(kind="fake.echo", input={"text": "cannot stop me"}),
            env={TOKEN_ENV: "fake-token-for-tests"},
            wait_seconds=5.0,
            poll_seconds=0.0,
        )
    ]
