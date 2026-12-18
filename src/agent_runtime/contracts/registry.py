"""Registry entries loaded from configuration (BUILD_PLAN section 5)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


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
    # Seconds one model request attempt may take before the client gives up on it, and how
    # many times the client retries a failed request (ADR-0011). Without them the OpenAI client
    # waits up to 600 seconds per attempt. On a streamed response the timeout bounds the wait
    # for each chunk, not the whole response.
    timeout_s: float = Field(default=300, gt=0)
    max_retries: int = Field(default=2, ge=0)
    # Sampling settings sent with every request, where the model class supports them (WP25):
    # ``None`` leaves the provider's default. A fixed seed with temperature 0 makes a run as
    # repeatable as the provider allows, which is not a guarantee of identical output.
    temperature: float | None = Field(default=None, ge=0)
    seed: int | None = None


class AciSettings(BaseModel):
    """Settings of an ``aci`` tool: file tools confined to one root (ADR-0011 layer 3)."""

    model_config = ConfigDict(extra="forbid")

    # Env var holding the root directory; every path the tool takes is relative to it.
    root_env: str
    # Command (argv) run in the root after each edit, ``{path}`` replaced by the edited file;
    # its result is returned with the edit. Empty: no check.
    check: list[str] = []
    max_lines: int = Field(default=200, ge=1)  # lines one read returns
    max_matches: int = Field(default=100, ge=1)  # matches one search returns


class ToolEntry(BaseModel):
    id: str
    version: int = 1
    # nvidia-embedding / nvidia-rerank: an NVIDIA retrieval endpoint as a tool (ADR-0009).
    # aci: a file tool under a root; ``target`` names the operation (ADR-0011, WP20).
    kind: Literal["python", "mcp", "nvidia-embedding", "nvidia-rerank", "aci"]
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
    # How many times the model may retry a call to this tool that failed validation or raised
    # ``ModelRetry`` before the run ends (ADR-0011). ``None`` keeps the agent's default (1).
    max_retries: int | None = Field(default=None, ge=0)
    aci: AciSettings | None = None  # settings of an ``aci`` tool
    status: Literal[
        "proposed", "installed", "tested", "approved", "enabled", "disabled", "deprecated"
    ] = "proposed"


class AgentDef(BaseModel):
    id: str
    version: int = 1
    instructions: str
    model_profile: str
    tools: list[str] = []
    # A JSON Schema file (relative to the config directory) the agent's output must match:
    # the agent returns a JSON object, validated before the run ends (ADR-0011 layer 4).
    output_schema: str | None = None


class ContextSettings(BaseModel):
    """How a mode manages each agent run's context (ADR-0011 layer 6)."""

    model_config = ConfigDict(extra="forbid")

    # Replace tool results older than the last ``mask_after`` model turns with a one-line
    # placeholder (tool, arguments, size). ``None``: keep every result.
    mask_after: int | None = Field(default=None, ge=1)
    # Give agents an ``update_notes`` tool; the current notes are added to each request.
    notes: bool = False


# "pkg.module:function": a callable the gate imports by name.
CALLABLE_PATTERN = r"^[A-Za-z_][\w]*(\.[A-Za-z_][\w]*)*:[A-Za-z_][\w]*$"


class GateCheck(BaseModel):
    """One deterministic check of a verifier gate (ADR-0011 layer 5): a command or a callable."""

    model_config = ConfigDict(extra="forbid")

    id: str
    # Command (argv, no shell) run in the gate's directory with the executor's output on stdin;
    # exit status 0 passes and the end of its output is the report.
    command: list[str] = []
    # Or a "pkg.module:function" called with {task_id, input, output}; it returns a bool, a
    # (passed, report) pair or a {"passed", "report"} mapping, and may be async.
    call: str | None = Field(default=None, pattern=CALLABLE_PATTERN)
    timeout_seconds: int = Field(default=300, ge=1)

    @model_validator(mode="after")
    def _one_kind(self) -> GateCheck:
        if bool(self.command) == (self.call is not None):
            raise ValueError("a gate check needs exactly one of 'command' and 'call'")
        return self


class GateSettings(BaseModel):
    """The verifier gate of pattern ``execute_verify`` (ADR-0011 layer 5)."""

    model_config = ConfigDict(extra="forbid")

    checks: list[GateCheck] = []
    # Agent id of the checker run after the checks pass; it may have read tools only.
    checker: str | None = None
    checklist: list[str] = []  # what the checker must confirm
    # Times the executor may revise its output after a failed check or a REVISE verdict.
    max_retries: int = Field(default=2, ge=0)
    # "pkg.module:function" run once, after APPROVE, with {task_id, input, output}. It runs as
    # a recorded step but may run again if the worker stops during it: make it idempotent,
    # keyed by task_id.
    commit: str | None = Field(default=None, pattern=CALLABLE_PATTERN)
    # Env var naming the directory check commands run in; unset: the worker's directory.
    cwd_env: str | None = None


class StepDef(BaseModel):
    """One step of pattern ``workflow`` (ADR-0011 layers 1-2): one agent, one goal, its own
    budgets and an optional gate. The step starts from a fresh context: the task input and the
    previous step's hand-off. Its agent's ``output_schema`` is the step's hand-off schema
    (required for every step but the last), so the hand-off is validated before the next step
    reads it."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[A-Za-z0-9_.-]+$")
    agent: str  # agent id
    goal: str = ""  # what this step must do, added to its prompt
    # Usage limits of this step alone (keys as ModeDef.budgets); empty: the mode's budgets.
    budgets: dict[str, float] = {}
    gate: GateSettings | None = None  # verifies the step's output before the next step


class ModeDef(BaseModel):
    id: str
    version: int = 1
    pattern: str
    roles: dict[str, dict[str, Any]] = {}
    budgets: dict[str, float] = {}
    context: ContextSettings = ContextSettings()
    gate: GateSettings | None = None  # used by pattern ``execute_verify``
    steps: list[StepDef] = []  # used by pattern ``workflow``, run in order
    # What a gate (the mode's, or a step's) does when its checker escalates or its retries run
    # out (ADR-0011 layer 7):
    # ``off`` fails the task; ``ask`` waits for a person to answer (``api.approve``).
    escalation: Literal["off", "ask"] = "off"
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
    # The loaded ``output_schema`` of each agent that names one, keyed by agent id.
    output_schemas: dict[str, dict[str, Any]] = {}

    def mode(self, mode_id: str, version: int | None = None) -> ModeDef:
        """Return a mode by id; without a version, the highest version."""
        found = [m for m in self.modes.values() if m.id == mode_id]
        if version is not None:
            found = [m for m in found if m.version == version]
        if not found:
            known = sorted(self.modes)
            raise ConfigError(f"unknown mode {mode_id!r}; known modes: {known}")
        return max(found, key=lambda m: m.version)
