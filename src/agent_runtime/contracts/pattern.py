"""Orchestration pattern signature."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from .registry import ResolvedRun

# Returns the pre-built agent for an agent id or ``agent_ref``. Typed `Any` because contracts
# does not depend on the harness; in practice it returns a pydantic_ai.Agent.
AgentFactory = Callable[[str], Any]

Pattern = Callable[[ResolvedRun, AgentFactory], Awaitable[str]]
