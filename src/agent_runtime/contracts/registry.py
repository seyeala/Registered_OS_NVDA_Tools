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
    kind: Literal["python", "mcp"]
    transport: str | None = None
    target: str | None = None
    endpoint_env: str | None = None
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
