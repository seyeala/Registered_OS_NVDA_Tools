"""Pydantic models and protocols shared by every module. Imports nothing internal."""

from .engine import ApprovalError, TaskEngine
from .pattern import AgentFactory, Pattern
from .registry import (
    AgentDef,
    ConfigError,
    ModeDef,
    ModelEntry,
    ProviderProfile,
    ResolvedRun,
    RuntimeConfig,
    ToolEntry,
)
from .task import PendingApproval, TaskRequest, TaskResult, TaskState, TaskStatus
from .workspace import (
    FINAL_JOB_STATES,
    WORKSPACE_INTERFACE_VERSION,
    ArtifactRef,
    IdempotencyConflictError,
    UnknownJobError,
    WorkspaceAdapter,
    WorkspaceAdapterError,
    WorkspaceInfo,
    WorkspaceJobHandle,
    WorkspaceJobKind,
    WorkspaceJobRequest,
    WorkspaceJobStatus,
    WorkspaceProfile,
)

__all__ = [
    "FINAL_JOB_STATES",
    "WORKSPACE_INTERFACE_VERSION",
    "AgentDef",
    "AgentFactory",
    "ApprovalError",
    "ArtifactRef",
    "ConfigError",
    "IdempotencyConflictError",
    "ModeDef",
    "ModelEntry",
    "Pattern",
    "PendingApproval",
    "ProviderProfile",
    "ResolvedRun",
    "RuntimeConfig",
    "TaskEngine",
    "TaskRequest",
    "TaskResult",
    "TaskState",
    "TaskStatus",
    "ToolEntry",
    "UnknownJobError",
    "WorkspaceAdapter",
    "WorkspaceAdapterError",
    "WorkspaceInfo",
    "WorkspaceJobHandle",
    "WorkspaceJobKind",
    "WorkspaceJobRequest",
    "WorkspaceJobStatus",
    "WorkspaceProfile",
]
