"""The public workspace adapter interface (WP17, ADR-0007).

A workspace (for example Windows Workspace or CH Workspace) runs jobs with their own
lifecycle and stores their artifacts. An adapter lets the runtime start such a job for a task,
follow it, find it again, cancel it and list what it produced, without the runtime owning the
job. Real adapters are private and live outside this repository; see docs/WORKSPACE_ADAPTERS.md.

This is not ``pydantic_ai.workspaces``: that is the file and command environment an agent run
works in. The error base class is named ``WorkspaceAdapterError`` so it cannot be mistaken for
``pydantic_ai.workspaces.WorkspaceError``.

Rules every adapter keeps (tests/workspace checks what the interface lets it observe; the guide
lists what only the adapter's author can verify):

- **Correlated.** Every job belongs to one parent task. A handle names the workspace, the
  job and the parent task; an operation on a handle whose job does not exist, belongs to
  another parent task or to another workspace raises ``UnknownJobError``.
- **Idempotent.** ``submit`` with an idempotency key already used for the same request
  returns the same handle and starts nothing; for a different request it raises
  ``IdempotencyConflictError``.
- **Findable.** ``jobs`` lists a parent task's jobs without starting anything, so a task whose
  submitting step never recorded its handle (a crash, then a cancel) can still cancel them.
- **Mapped states.** Native job statuses become ``TaskState`` values in one function of the
  adapter; ``native_state`` keeps the workspace's own word for the audit trail.
- **Cancellation is reported, not assumed.** ``cancel`` acts on the named job only. A job is
  ``cancelled`` only once the workspace confirms it stopped; if that cannot be confirmed, the
  state is ``reconciliation_required``.
- **References, not content.** Artifacts are returned as references the workspace's own
  artifact interface resolves under its access rules.
- **One error type.** Every operation that fails raises ``WorkspaceAdapterError`` or a
  subclass, including when its credential cannot be resolved and when the adapter's client
  library fails, so a caller catches one type.
- **No secrets out.** Credentials come from ``WorkspaceProfile.credential_ref``; their values
  never appear in a returned model or an error message.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from .task import TaskState

# Bump when an operation or model changes incompatibly; an adapter reports the version it
# implements in WorkspaceInfo.interface_version.
WORKSPACE_INTERFACE_VERSION = 1

# States a job does not leave on its own: stop polling. ``reconciliation_required`` means the
# adapter cannot tell what happened and a person must check the workspace.
FINAL_JOB_STATES = frozenset(
    {
        TaskState.completed,
        TaskState.failed,
        TaskState.cancelled,
        TaskState.timed_out,
        TaskState.reconciliation_required,
    }
)


class WorkspaceAdapterError(Exception):
    """A workspace refused or could not complete an operation, or the adapter could not reach
    it (for example its credential is unavailable). The message says why, may name the
    credential reference, and never contains a credential value."""


class UnknownJobError(WorkspaceAdapterError):
    """No job matches the handle: it does not exist, or belongs to another parent task or
    another workspace. The two cases are not told apart, so a handle cannot probe for jobs."""


class IdempotencyConflictError(WorkspaceAdapterError):
    """The idempotency key was already used for a different request."""


class WorkspaceProfile(BaseModel):
    """How to construct one adapter. ``id`` is written into every handle the adapter issues,
    so it must be unique and stable: changing it orphans the handles of jobs in flight."""

    id: str
    adapter: str  # a name in the adapter registry, or "pkg.module:factory"
    endpoint_env: str | None = None  # env var holding the workspace endpoint, never the URL
    credential_ref: str | None = None  # "env://NAME"; never the secret
    timeout_seconds: int = 60
    options: dict[str, Any] = {}  # adapter-specific, non-secret settings


class WorkspaceJobKind(BaseModel):
    """A kind of job the workspace runs, in the runtime's capability vocabulary."""

    name: str
    effects: Literal["read", "write", "execute"]
    cancellation: Literal["none", "cooperative", "verified"] = "none"
    description: str = ""


class WorkspaceInfo(BaseModel):
    """What ``describe`` returns."""

    workspace: str  # the profile id
    interface_version: int
    job_kinds: list[WorkspaceJobKind]


class WorkspaceJobRequest(BaseModel):
    parent_task_id: str = Field(min_length=1)
    idempotency_key: str = Field(min_length=1)
    kind: str
    input: dict[str, Any] = {}  # JSON parameters as the job kind defines them; keep small


class WorkspaceJobHandle(BaseModel):
    """Identifies one job. Small and JSON-safe, so a durable engine can record it in a step."""

    workspace: str  # the profile id of the adapter that issued it
    job_id: str  # the workspace's own job id; opaque to the runtime
    parent_task_id: str
    kind: str
    idempotency_key: str


class WorkspaceJobStatus(BaseModel):
    handle: WorkspaceJobHandle
    state: TaskState
    native_state: str
    updated_at: datetime
    last_progress: str | None = None
    error: str | None = None


class ArtifactRef(BaseModel):
    """A reference to a stored result. ``ref`` is opaque and resolved only by the issuing
    workspace's artifact interface; it holds no content and no credential."""

    ref: str
    name: str
    media_type: str | None = None
    size_bytes: int | None = None
    digest: str | None = None  # e.g. "sha256:<hex>"


@runtime_checkable
class WorkspaceAdapter(Protocol):
    """Every operation raises ``WorkspaceAdapterError`` (or a subclass) when it fails."""

    def describe(self) -> WorkspaceInfo:
        """The workspace id, interface version and job kinds. No side effects."""
        ...

    def submit(self, request: WorkspaceJobRequest) -> WorkspaceJobHandle:
        """Start a job for ``request.parent_task_id`` and return at once, without waiting for
        it. Raises ``WorkspaceAdapterError`` for a kind ``describe`` does not list."""
        ...

    def jobs(self, parent_task_id: str) -> list[WorkspaceJobHandle]:
        """Handles of every job this workspace holds for ``parent_task_id``, in any state, and
        of no other task. Read-only: it never starts, changes or cancels a job."""
        ...

    def status(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus:
        """The job's current state."""
        ...

    def cancel(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus:
        """Ask the workspace to stop this job and no other; return its state afterwards.

        Repeating it is harmless, and a job already in a final state is left as it is. Raises
        ``WorkspaceAdapterError`` if the job is not final and its kind's cancellation is
        ``none``; the job then runs on.
        """
        ...

    def artifacts(self, handle: WorkspaceJobHandle) -> list[ArtifactRef]:
        """References to what the job has stored so far, in any state; partial results of a
        failed or cancelled job are kept."""
        ...
