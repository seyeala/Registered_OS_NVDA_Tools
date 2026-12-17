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

__all__ = [
    "AgentDef",
    "AgentFactory",
    "ApprovalError",
    "ConfigError",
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
]
