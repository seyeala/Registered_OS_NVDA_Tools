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
    # Receive every answer as a stream (``openai-compatible`` and ``deepseek``). Some endpoints cut
    # a connection on which nothing arrives for minutes, which ends every long answer (ADR-0016).
    stream: bool = False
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


class MoreRule(BaseModel):
    """A paged tool (ADR-0012): while ``field`` of a result (dotted for a nested one) is set, the
    list goes on. Its value is the next ``argument``; ``true`` only says that there is one."""

    model_config = ConfigDict(extra="forbid")

    field: str = Field(min_length=1)
    argument: str = Field(min_length=1)


class ToolEntry(BaseModel):
    id: str
    version: int = 1
    # nvidia-embedding / nvidia-rerank: an NVIDIA retrieval endpoint as a tool (ADR-0009).
    # aci: a file tool under a root; ``target`` names the operation (ADR-0011, WP20).
    # web: search the web or open a page; ``target`` is ``search`` or ``open`` (ADR-0013).
    # python-sandbox: run code the agent wrote; ``target`` is the Docker image (ADR-0013).
    kind: Literal[
        "python", "mcp", "nvidia-embedding", "nvidia-rerank", "aci", "web", "python-sandbox"
    ]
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
    # How a result says there is more to fetch, checked by pattern ``plan_cover_verify``. For an
    # MCP server, one rule for every tool that takes the argument, or a mapping by tool name.
    more: MoreRule | dict[str, MoreRule] | None = None
    # An MCP server: the names of the only tools of it that agents get; empty: all (ADR-0018).
    # The model sees them with ``_`` for each sign a model endpoint would refuse, such as a dot.
    only: list[str] = []
    # A ``python-sandbox`` tool: whether a program may be given whole web pages (ADR-0016).
    pages: bool = False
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
    # Skill ids: folders under ``skills/`` of the config directory (ADR-0012).
    skills: list[str] = []


class SkillDef(BaseModel):
    """A skill: a folder with a ``SKILL.md`` whose front matter describes it (ADR-0012)."""

    id: str  # the folder's name
    description: str
    path: str  # the folder


def agent_ref(agent_id: str, model_profile: str | None = None) -> str:
    """The name of an agent as one use of it runs: the agent's id, or ``id[profile]`` when the
    use names a model profile of its own (ADR-0012). ``AgentFactory`` takes it."""
    return f"{agent_id}[{model_profile}]" if model_profile else agent_id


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
    checker_model_profile: str | None = None  # the checker's endpoint, if not its agent's own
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
    model_profile: str | None = None  # the step's endpoint, if not its agent's own
    goal: str = ""  # what this step must do, added to its prompt
    # Usage limits of this step alone (keys as ModeDef.budgets); empty: the mode's budgets.
    budgets: dict[str, float] = {}
    gate: GateSettings | None = None  # verifies the step's output before the next step


class ModeDef(BaseModel):
    id: str
    version: int = 1
    pattern: str
    # Per role: ``agent`` (an agent id), ``model_profile`` (the role's endpoint, if not its
    # agent's own) and the pattern's settings. Role ``executor`` defaults to the task's agent.
    roles: dict[str, dict[str, Any]] = {}
    # Model profiles a task may choose for a role whose ``roles.<role>.model_profile`` is
    # overridable (ADR-0012). The worker builds agents for them when it starts.
    endpoints: list[str] = []
    budgets: dict[str, float] = {}
    context: ContextSettings = ContextSettings()
    gate: GateSettings | None = None  # used by pattern ``execute_verify``
    steps: list[StepDef] = []  # used by pattern ``workflow``, run in order
    # What a gate (the mode's, or a step's) does when its checker escalates or its retries run
    # out (ADR-0011 layer 7):
    # ``off`` fails the task; ``ask`` waits for a person to answer (``api.approve``).
    escalation: Literal["off", "ask"] = "off"
    # Pattern ``plan_cover_verify`` (ADR-0012): when its reviewer runs, and how often the executor
    # may go back to finish or correct the work.
    review: Literal["flagged", "always", "never"] = "flagged"
    max_fills: int = Field(default=2, ge=0)
    # The same pattern: do the task again from the start and return the answer two runs agree on
    # (three runs at most). ``auto`` does so when the first run made ``vote_min_calls`` tool calls.
    vote: Literal["never", "auto", "always"] = "never"
    vote_min_calls: int = Field(default=10, ge=0)
    # The same pattern: when the planner says the task needs a table of at least ``data_min_rows``
    # rows out of the tool results, have a second agent copy it too and compare (ADR-0015).
    data_check: Literal["never", "auto"] = "never"
    data_min_rows: int = Field(default=20, ge=1)
    # Also do each task as one run of the same agent, and save what both did as training data
    # (ADR-0014). Only where nothing with an effect would be done twice.
    pair: bool = False
    overridable: list[str] = []
    status: str = "proposed"

    def agent_uses(self, task_agent: str) -> list[tuple[str, str | None]]:
        """The ``(agent id, model profile or None)`` pairs a task of ``task_agent`` runs.
        An override may have put any value in them; ``modes.resolve`` checks it."""
        executor = {"agent": task_agent, **self.roles.get("executor", {})}
        specs = [executor, *(spec for role, spec in self.roles.items() if role != "executor")]
        uses = [(spec["agent"], spec.get("model_profile")) for spec in specs if "agent" in spec]
        uses += [(step.agent, step.model_profile) for step in self.steps]
        for gate in [self.gate, *(step.gate for step in self.steps)]:
            if gate is not None and gate.checker is not None:
                uses.append((gate.checker, gate.checker_model_profile))
        return uses


class PairSide(BaseModel):
    """Which side of a recorded pair a run is (ADR-0014)."""

    id: str  # the pair's: the task id of its ``mode`` side
    side: Literal["mode", "single"]  # the mode as asked for, or the one run it is compared with


class ResolvedRun(BaseModel):
    agent: AgentDef
    mode: ModeDef
    params: dict[str, Any]
    input: str
    max_minutes: int | None = None  # the whole task's time limit, from TaskRequest.max_minutes
    pair: PairSide | None = None  # set when the run's history is saved


class ConfigError(Exception):
    """Configuration is invalid or incomplete. The message says what to fix."""


class RuntimeConfig(BaseModel):
    providers: dict[str, ProviderProfile]
    tools: dict[str, ToolEntry]
    agents: dict[str, AgentDef]
    modes: dict[str, ModeDef]  # keyed "id@version"
    # The loaded ``output_schema`` of each agent that names one, keyed by agent id.
    output_schemas: dict[str, dict[str, Any]] = {}
    skills: dict[str, SkillDef] = {}

    def agent_variants(self) -> dict[str, AgentDef]:
        """Every agent a task may run, by ``agent_ref``: each configured agent, and each agent
        with a model profile that a mode sets for it or lets a task choose (ADR-0012)."""
        uses: list[tuple[str, str | None]] = []
        for mode in self.modes.values():
            for agent_id in self.agents:
                uses += mode.agent_uses(agent_id)
            for path in mode.overridable:
                head, _, rest = path.partition(".")
                role, _, key = rest.rpartition(".")
                if head != "roles" or key not in ("agent", "model_profile"):
                    continue
                spec = mode.roles.get(role, {})
                fixed = "agent" in spec and f"roles.{role}.agent" not in mode.overridable
                profiles = {spec.get("model_profile")}
                if f"roles.{role}.model_profile" in mode.overridable:
                    profiles |= set(mode.endpoints)
                for agent_id in [spec["agent"]] if fixed else self.agents:
                    uses += [(agent_id, profile) for profile in sorted(filter(None, profiles))]
        variants = dict(self.agents)
        for agent_id, profile in uses:
            if profile:
                agent = self.agents[agent_id].model_copy(update={"model_profile": profile})
                variants.setdefault(agent_ref(agent_id, profile), agent)
        return variants

    def mode(self, mode_id: str, version: int | None = None) -> ModeDef:
        """Return a mode by id; without a version, the highest version."""
        found = [m for m in self.modes.values() if m.id == mode_id]
        if version is not None:
            found = [m for m in found if m.version == version]
        if not found:
            known = sorted(self.modes)
            raise ConfigError(f"unknown mode {mode_id!r}; known modes: {known}")
        return max(found, key=lambda m: m.version)
