"""Registry entries loaded from configuration (BUILD_PLAN section 5)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel


class ModelEntry(BaseModel):
    id: str | None = None
    id_env: str | None = None
    capabilities: list[str] = []


class ProviderProfile(BaseModel):
    id: str
    adapter: str
    base_url_env: str | None = None
    credential_ref: str | None = None
    access_class: Literal["prototype", "metered", "local", "paid"]
    models: list[ModelEntry] = []


class ToolEntry(BaseModel):
    id: str
    version: int = 1
    # nvidia-embedding / nvidia-rerank: an NVIDIA retrieval endpoint as a tool (ADR-0009).
    kind: Literal["python", "mcp", "nvidia-embedding", "nvidia-rerank"]
    transport: str | None = None
    target: str | None = None
    endpoint_env: str | None = None
    # Env var holding the model id an endpoint tool sends in its requests (ADR-0009).
    model_env: str | None = None
    credential_ref: str | None = None
    effects: Literal["read", "write", "execute"]
    allowed_targets: list[str] = ["linux", "windows-wsl"]
    timeout_seconds: int = 60
    max_concurrency: int = 1
    retry: Literal["none", "bounded-read", "idempotent-write"] = "none"
    idempotency: Literal["natural", "keyed", "none"] = "none"
    approval: Literal["never", "policy", "always"] = "policy"
    status: Literal[
        "proposed", "installed", "tested", "approved", "enabled", "disabled", "deprecated"
    ] = "proposed"


class AgentDef(BaseModel):
    id: str
    version: int = 1
    instructions: str
    model_profile: str
    tools: list[str] = []


class ModeDef(BaseModel):
    id: str
    version: int = 1
    pattern: str
    roles: dict[str, dict[str, Any]] = {}
    budgets: dict[str, float] = {}
    overridable: list[str] = []
    status: str = "proposed"


class ResolvedRun(BaseModel):
    agent: AgentDef
    mode: ModeDef
    params: dict[str, Any]
    input: str
    max_minutes: int | None = None  # the whole task's time limit, from TaskRequest.max_minutes


class ConfigError(Exception):
    """Configuration is invalid or incomplete. The message says what to fix."""


class RuntimeConfig(BaseModel):
    providers: dict[str, ProviderProfile]
    tools: dict[str, ToolEntry]
    agents: dict[str, AgentDef]
    modes: dict[str, ModeDef]  # keyed "id@version"

    def mode(self, mode_id: str, version: int | None = None) -> ModeDef:
        """Return a mode by id; without a version, the highest version."""
        found = [m for m in self.modes.values() if m.id == mode_id]
        if version is not None:
            found = [m for m in found if m.version == version]
        if not found:
            known = sorted(self.modes)
            raise ConfigError(f"unknown mode {mode_id!r}; known modes: {known}")
        return max(found, key=lambda m: m.version)
