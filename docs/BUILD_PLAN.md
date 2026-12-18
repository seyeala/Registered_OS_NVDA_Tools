# Build plan — modular agent runtime

**Revision:** v1 (2026-12-16)
**Audience:** coding agents and their human reviewer. Each work package (WP) is sized for one agent session and one pull request.
**Relationship to the architecture plan:** [PROVISIONAL_AGENT_RUNTIME_PLAN.md](PROVISIONAL_AGENT_RUNTIME_PLAN.md) says *what* and *why*. This file says *how to build it, in what order, and how to know each piece is done*. If the two disagree, stop and ask the owner.

## 1. What is being built

A small Python package, `agent_runtime`, that runs an agent task durably:

1. A client submits a task and gets a task ID back immediately.
2. A separate worker process runs the agent. The client can disconnect.
3. If the worker is killed, restarting it resumes the task from the last completed step.
4. The client can ask for status, cancel, and read the result.

Models, tools, agents, orchestration patterns and modes are all loaded from configuration files. Adding one means adding a config entry; a new *kind* (provider type, tool kind, pattern, engine) is one module plus the line that registers it, as section 7 lists (ADR-0010).

**Day-one target:** WP0–WP9. Everything after that is an extension that plugs into the same seams.

## 2. Design rules (apply to every WP)

1. **One direction of dependency.** `contracts` imports nothing from this package. Every other module may import `contracts`. Modules at the same level do not import each other except as listed in section 4.
2. **One home per external dependency.** Only `engine/` imports `dbos`. Only `models/` imports provider classes. Only `tools/` imports MCP classes. Only `cli.py` and `mcp_server.py` import their UI libraries. This is what makes the engine, providers and transports swappable.
3. **Registries, not if-chains.** Each pluggable thing (model adapter, tool kind, pattern, engine) is a function registered under a string key. Configuration selects by key.
4. **Configuration is data.** YAML files validated by Pydantic models in `contracts`. No secrets in files; secrets are referenced with `credential_ref` (`env://NAME`).
5. **Every WP ships an offline test.** Tests must pass with no network and no API keys, using Pydantic AI's `TestModel` or `FunctionModel`. Live-provider checks are separate and manual (WP9).
6. **Contracts change only by ADR.** If a WP needs a field that `contracts` lacks, add a file in `docs/adr/` in the same PR explaining why.
7. **Reuse upstream.** Before writing a helper, check whether Pydantic AI or DBOS already provides it (usage limits, retries, timeouts, workflow listing, cancellation).

## 3. Verified upstream facts (checked 2026-12-16)

Agents must **read the linked page before coding against it** and must not rely on memory: these APIs changed during 2026.

| Topic | Fact | Source |
|---|---|---|
| Durable agents on DBOS | Install `pydantic-ai[dbos]`. Attach `DBOSDurability()` from `pydantic_ai.durable_exec.dbos` in the agent's `capabilities=[...]` at construction. Wrap `agent.run()` in a `@DBOS.workflow()` function. | https://pydantic.dev/docs/ai/capabilities/durable_execution/dbos/ |
| Deprecated API | `DBOSAgent` is deprecated. Do not use it. | same page |
| Start-up order | Create `DBOS(config=...)`, then construct all agents, then call `DBOS.launch()`. | same page |
| Stable names | Every agent needs a unique `name`; every `MCPToolset` needs a unique `id`. Changing either breaks in-flight workflows. | same page |
| What is checkpointed | Model requests and MCP calls run as DBOS steps automatically. Plain function tools do **not**; decorate a tool with `@DBOS.step()` to checkpoint it. | same page |
| Side effects | A tool with side effects should pass an idempotency key built from `DBOS.workflow_id`, `ctx.run_step` and `ctx.tool_call_id`. | same page |
| Limits | `CancellationToken` cannot be passed to a durable run. `timeout=` works. Capabilities cannot be passed to `agent.run()` inside a workflow. Keep stored payloads small (about 2 MB). | same page |
| DBOS config | `DBOS(config={'name': ..., 'system_database_url': 'sqlite:///file.sqlite'})`. Postgres is recommended for production. | same page |
| Workflow IDs | `SetWorkflowID("id")` context manager sets the ID of the next workflow started. `DBOS.start_workflow(...)` returns a handle without waiting. | https://docs.dbos.dev/python/tutorials/workflow-tutorial |
| Management | `DBOS.list_workflows`, `DBOS.cancel_workflow`, `DBOS.resume_workflow`; a `DBOSClient` class exists for external processes. Cancellation takes effect at the next step boundary, not mid-step. | https://docs.dbos.dev/python/tutorials/workflow-management |
| OpenAI-compatible models | `OpenAIChatModel(model_name, provider=OpenAIProvider(base_url=..., api_key=...))`. | https://pydantic.dev/docs/ai/models/openai/ |
| DeepSeek | `OpenAIChatModel(name, provider=DeepSeekProvider(api_key=...))`. | https://pydantic.dev/docs/ai/models/deepseek/ |
| MCP client | `MCPToolset(url_or_transport)` from `pydantic_ai.mcp`, passed in `toolsets=[...]`. Needs `pydantic-ai-slim[mcp]` 2.45 or later. Older `MCPServerStreamableHTTP` examples exist; prefer `MCPToolset`. | https://pydantic.dev/docs/ai/mcp/client/ |

**Not verified — the agent must confirm in the docs before use:** exact `DBOSClient` enqueue call and queue declaration; DBOS workflow status strings; the workflow-event API for progress (`set_event` / `get_event`); whether two processes can share one SQLite system database safely. If SQLite sharing is unreliable, switch the spike to a local Postgres URL and record it in an ADR.

## 4. Package layout and seams

```text
pyproject.toml            uv-managed; Python 3.12
uv.lock
AGENTS.md                 rules for coding agents
config/
  providers.yaml
  tools.yaml
  agents.yaml
  modes/standard.v1.yaml
src/agent_runtime/
  contracts/              Pydantic models only. Imports nothing internal.
  config/                 load + validate YAML; resolve credential_ref
  models/                 provider registry  -> pydantic_ai Model
  tools/                  tool registry      -> pydantic_ai toolsets
  agents/                 build Agent from AgentDef
  patterns/               orchestration patterns (single, plan-execute-review, ...)
  modes/                  resolve mode + overrides -> ResolvedRun
  engine/                 engine registry + dbos_engine.py (+ temporal later)
  api/                    create / status / cancel / result service functions
  worker.py               long-running worker process
  cli.py                  command-line client
  mcp_server.py           MCP front end (WP10)
  demo/                   demo tools and demo MCP server
tests/
  unit/  integration/  lifecycle/
```

Allowed imports (anything not listed is forbidden; WP0 adds a test that enforces this):

| Module | May import |
|---|---|
| `contracts` | nothing internal |
| `config` | `contracts` |
| `models`, `tools` | `contracts`, `config` |
| `agents` | `contracts`, `models`, `tools` (the engine is passed in as an argument typed by the `TaskEngine` protocol; `agents` never imports `engine`) |
| `patterns` | `contracts`, `agents` |
| `modes` | `contracts`, `config` |
| `engine` | `contracts`, `patterns`, `modes` |
| `api` | `contracts`, `config`, `engine`, `modes` |
| `worker`, `cli`, `mcp_server` | `api`, `config`, `engine` |

## 5. Contracts (WP1 implements exactly these)

```python
# contracts/task.py
class TaskState(StrEnum): queued, running, waiting, completed, failed, cancelled, timed_out, reconciliation_required

class TaskRequest(BaseModel):
    agent: str                      # agent id, e.g. "demo.assistant"
    input: str
    mode: str = "standard"
    overrides: dict[str, Any] = {}
    idempotency_key: str | None = None
    max_minutes: int | None = None

class TaskStatus(BaseModel):
    task_id: str
    state: TaskState
    agent: str
    mode: str                       # resolved "id@version"
    created_at: datetime
    updated_at: datetime
    last_progress: str | None = None
    error: str | None = None

class TaskResult(BaseModel):
    task_id: str
    state: TaskState
    output: str | None = None
    usage: dict[str, int] = {}
    record: RunRecord | None = None   # mode@version, pattern, agents: model, reported, settings (WP25)

# contracts/registry.py
class ModelEntry(BaseModel):   id: str | None = None; id_env: str | None = None; capabilities: list[str] = []
class ProviderProfile(BaseModel):
    id: str; adapter: str           # "openai-compatible" | "deepseek" | ...
    base_url_env: str | None = None; credential_ref: str | None = None
    access_class: Literal["prototype", "metered", "local", "paid"]
    models: list[ModelEntry] = []
    timeout_s: float = 300; max_retries: int = 2   # per model request (WP18, ADR-0011)
    temperature: float | None = None; seed: int | None = None   # sent where supported (WP25)

class ToolEntry(BaseModel):         # the 8 core fields of the architecture plan, section 6
    id: str; version: int = 1
    kind: Literal["python", "mcp", "nvidia-embedding", "nvidia-rerank", "aci"]; transport: str | None = None
    target: str | None = None       # python: "pkg.module:function"; mcp: stdio command
    endpoint_env: str | None = None; credential_ref: str | None = None
    effects: Literal["read", "write", "execute"]
    allowed_targets: list[str] = ["linux", "windows-wsl"]
    timeout_seconds: int = 60; max_concurrency: int = 1
    retry: Literal["none", "bounded-read", "idempotent-write"] = "none"
    idempotency: Literal["natural", "keyed", "none"] = "none"
    approval: Literal["never", "policy", "always"] = "policy"
    max_retries: int | None = None  # model retries of a failed call; None: Pydantic AI's 1 (WP18)
    aci: AciSettings | None = None  # kind aci: root_env, check, max_lines, max_matches (WP20)
    status: Literal["proposed", "installed", "tested", "approved", "enabled", "disabled", "deprecated"] = "proposed"

class AgentDef(BaseModel):
    id: str; version: int = 1
    instructions: str
    model_profile: str              # "provider_id/capability", e.g. "nvidia-catalog/chat"
    tools: list[str] = []           # ToolEntry ids; only status == "enabled" are loaded
    output_schema: str | None = None  # JSON Schema file, relative to the config dir (WP21)

class ModeDef(BaseModel):
    id: str; version: int = 1
    pattern: str                    # key in the pattern registry
    roles: dict[str, dict[str, Any]] = {}
    budgets: dict[str, float] = {}
    context: ContextSettings = ContextSettings()  # mask_after: int | None; notes: bool (WP19)
    gate: GateSettings | None = None  # checks, checker, checklist, max_retries, commit, cwd_env (WP22)
    escalation: Literal["off", "ask"] = "off"  # off fails the task; ask waits for a person (WP23)
    steps: list[StepDef] = []       # pattern workflow: id, agent, goal, budgets, gate (WP24)
    overridable: list[str] = []
    status: str = "proposed"

class ResolvedRun(BaseModel):       # what the engine actually executes
    agent: AgentDef; mode: ModeDef; params: dict[str, Any]; input: str
```

```python
# contracts/engine.py  (the protocol lives in contracts so no module has to import engine/ to type against it)
class TaskEngine(Protocol):
    def start(self) -> None: ...                         # worker side: launch and block-ready
    def submit(self, run: ResolvedRun, task_id: str) -> str: ...
    def status(self, task_id: str) -> TaskStatus: ...
    def cancel(self, task_id: str) -> None: ...
    def result(self, task_id: str) -> TaskResult: ...
    def durability_capabilities(self) -> list[Any]: ...  # attached to every Agent
    def checkpoint(self, fn: Callable) -> Callable: ...  # wraps a tool so it is checkpointed

# contracts/pattern.py
Pattern = Callable[[ResolvedRun, AgentFactory], Awaitable[str]]   # registered by name
```

Rules: `task_id` equals the engine's workflow ID. If `idempotency_key` is given, `task_id` is derived from it, so resubmitting returns the same task. Engine-native statuses are mapped to `TaskState` in one function inside the engine module.

## 6. Work packages

Format: **Goal / Depends on / Build / Done when**. "Done when" is the acceptance test; a WP is not finished until it passes in CI.

### Day-one spike

**WP0 — Scaffold.**
Depends on: nothing.
Build: `pyproject.toml` (uv, Python 3.12, deps `pydantic-ai[dbos,mcp]`, `pyyaml`, `typer`; dev deps `pytest`, `pytest-asyncio`, `ruff`), empty package tree from section 4, `.gitignore` (include `*.sqlite`, `.env`), `.env.example` with variable names only, GitHub Actions workflow running `ruff check` and `pytest`, and `tests/unit/test_import_rules.py` enforcing the table in section 4. Pin the latest stable versions in `uv.lock` and list them in `docs/adr/0002-pinned-versions.md`.
Done when: `uv sync && uv run pytest` passes on a clean clone; CI is green.

**WP1 — Contracts.**
Depends on: WP0.
Build: section 5 exactly, in `contracts/`.
Done when: unit tests round-trip every model through JSON and reject one invalid example each.

**WP2 — Config loader.**
Depends on: WP1.
Build: `config.load(dir) -> RuntimeConfig` reading `providers.yaml`, `tools.yaml`, `agents.yaml`, `modes/*.yaml`; `config.resolve_secret("env://NAME")`. Duplicate IDs and unknown references (agent names a missing tool or profile) raise a clear error at load time.
Done when: tests load the sample `config/` directory, and fail with a readable message for a duplicate ID, a missing reference and an unset env var.

**WP3 — Model registry.**
Depends on: WP2.
Build: `models.register(adapter_name)(builder)` and `models.build(profile_ref) -> Model`. Adapters: `openai-compatible` (`OpenAIChatModel` + `OpenAIProvider`), `deepseek` (`DeepSeekProvider`), `test` (returns `TestModel`, used by all offline tests).
Done when: a test builds each adapter with fake env values and no network call; an unknown adapter name raises an error listing the valid names.

**WP4 — Tool registry.**
Depends on: WP2. Can run in parallel with WP3.
Build: `tools.register_kind(kind)(loader)` and `tools.build_toolsets(agent_def, config, checkpoint)`. Kind `python` imports `pkg.module:function` and wraps it with `checkpoint` when `effects != "read"`. Kind `mcp` builds an `MCPToolset` with `id` set to the tool entry ID. Only entries with `status: enabled` are loaded. Demo tools in `demo/`: `word_count(text)` (python, read) and a stdio MCP server exposing `add(a, b)`.
Done when: a test agent on `TestModel` calls both demo tools; a tool with `status: proposed` is not exposed to the agent.

**WP5 — Agent builder.**
Depends on: WP3, WP4.
Build: `agents.build(agent_def, config, engine) -> Agent` with `name=agent_def.id`, instructions, model, toolsets and `capabilities=engine.durability_capabilities()`. `agents.build_all` constructs every agent once at start-up.
Done when: a test builds the demo agent with a fake engine (no capabilities) and runs it on `TestModel`.

**WP6 — Engine: protocol, DBOS implementation, `single` pattern, worker.**
Depends on: WP5.
Build: `engine/dbos_engine.py` implementing the `TaskEngine` protocol from `contracts`; an engine registry keyed by name (`dbos`), selected by the `ENGINE` env var; `patterns/single.py` (one `agent.run`); `modes/` resolving `standard` with no overrides; `worker.py` that loads config, creates DBOS, builds agents, launches and waits. Submission from a client process goes through a DBOS queue or `DBOSClient` (confirm the call in the docs). Progress text is written with DBOS workflow events and surfaced in `TaskStatus.last_progress`.
Done when: an integration test starts the worker in-process on a temporary SQLite file, submits a task on `TestModel`, and reads `completed` with a non-empty output.

**WP7 — API and CLI.**
Depends on: WP6.
Build: `api.create/status/cancel/result` (thin; resolve mode, call engine). CLI: `agent-rt worker`, `agent-rt create --agent ID --input TEXT [--mode M] [--key K]`, `agent-rt status ID`, `agent-rt cancel ID`, `agent-rt result ID`. Output is JSON.
Done when: a test drives the four commands through Typer's test runner against an in-process worker.

**WP8 — Kill-and-resume proof.**
Depends on: WP7.
Build: `tests/lifecycle/test_kill_resume.py` and the same flow as `scripts/demo_kill_resume.sh`. Use a `FunctionModel` agent that calls a checkpointed tool three times; the tool appends a line to a counter file and sleeps. Start the worker as a subprocess, submit, kill it with SIGKILL after the first tool call, start a new worker, wait for `completed`.
Done when: the task completes after restart **and** the counter file has exactly three lines (no step ran twice). A second test cancels a running task and sees `cancelled`.

**WP9 — Live provider smoke test (manual, owner's keys).**
Depends on: WP7.
Build: `scripts/smoke_live.py` that runs the demo agent once per configured provider and prints whether multi-turn tool calling worked. Document the run in `docs/SMOKE_TEST.md`. Model IDs and base URLs come from env vars; look up current IDs on the provider's catalog, never hard-code them.
Done when: the owner runs it against NVIDIA Build and DeepSeek and records pass/fail per provider (results kept private).

### Extensions (after the spike; any order unless a dependency is listed)

**WP10 — MCP front end.** Depends on: WP7. Expose the four `api` functions as MCP tools `agent_task.create/status/cancel/result` with FastMCP. Done when: an MCP client test submits and reads a task.

**WP11 — Patterns and modes.** Depends on: WP6. Add `patterns/plan_execute_review.py`; add `config/modes/pro.v1.yaml`; implement `modes.resolve(mode_id, overrides)` which rejects any override path not in the mode's `overridable` list. Child agents share the parent task's usage limits. Done when: the same input runs under `standard` and `pro`, the status shows the resolved mode version, an allowed override changes behaviour, and a disallowed override is rejected.

**WP12 — Mode evaluation.** Depends on: WP11. `scripts/eval_modes.py` runs a small task set under each mode and writes quality, cost, time and failure rate to a table. A mode may be set to `enabled` only with a recorded run. Done when: the table is produced for `standard` and `pro`.

**WP13 — Budgets and approvals.** Depends on: WP6. Map `budgets` to Pydantic AI usage limits and `max_minutes` to the run timeout; add the `waiting` state for tools with `approval: always`, plus `agent_task.approve`. Done when: a task that exceeds its budget stops with a clear error, and an approval-gated tool does not run until approved.

**WP14 — Postgres and Docker Compose profiles.** Depends on: WP8. Done when: the WP8 test passes against Postgres in Compose on Linux and under WSL2.

**WP15 — Temporal engine (P1 confirmation).** Depends on: WP8. Add `engine/temporal_engine.py` behind the same protocol; no other module changes. Done when: WP8's tests pass with `ENGINE=temporal`, and ADR-0001 is updated with the comparison.

**WP16 — NVIDIA tier 1 capabilities.** Depends on: WP4. Register embedding and rerank endpoints as tools. Done when: each has a registry entry, an offline contract test and a recorded live check.

**WP17 — Workspace adapters.** Depends on: WP10. Private integration work; only the public adapter interface lives here.

### Layered agent flow (ADR-0011)

Field fixes first, then the layers. Each WP that adds a config field adds it to `contracts/registry.py` under ADR-0011.

**WP18 — Runtime fixes from the first live multi-role run.** Depends on: WP13. (a) Model profiles take `timeout_s` and `max_retries`, passed to the provider's HTTP client, with stated defaults (300 s per attempt, 2 retries) instead of the client library's 600 s. (b) A checkpointed tool's step is named after its tool entry (`tool:<module>.<kind>[<entry id>]`), and each entry is wrapped once per engine, so two agents sharing a tool register one step; the DBOS application version goes to `2`. (c) Tool calls, read tools included, are written to a JSON Lines trace when `$AGENT_RT_TOOL_TRACE` names a file (tool, agent, run id, arguments, result size, seconds, error); read tools stay outside checkpoints, and a checkpointed call is traced inside its step, so replay does not trace it again. (d) Budgets accept `new_tokens_limit` (input − cache reads + output), checked before every request and after every model response next to the Pydantic AI limits. (e) A tool entry may set `max_retries` (Pydantic AI's tool retries; default 1). Done when: a `FunctionModel` test that sleeps past `timeout_s` fails within it and retries `max_retries` times; a config with two agents sharing a Python tool starts without duplicate-registration warnings and still passes WP8's kill-and-resume test; a run's trace lists its read-tool calls; a task whose cache-heavy usage passes `total_tokens_limit`'s old value but not `new_tokens_limit` stops on the latter.

**WP19 — Context management (layer 6).** Depends on: WP18. A mode `context` setting `mask_after: k` replaces tool results older than the last k model turns with a one-line placeholder (tool, arguments, size) before each request; the model's own turns are kept. Optional `notes: true` gives the agent an `update_notes` tool whose current text is added to each request's instructions. The notes live in the run's history (the latest call's arguments), not in a file, so workflow code does no I/O and recovery replays them; a later step that needs them gets them through its hand-off (WP24). Both are built into every agent (`agents/context.py`) and read the task's settings from a context variable, as the shared usage does; `context.*` paths may be listed in `overridable`. Done when: a 40-turn `FunctionModel` run with 10 KB tool results keeps every request under a fixed size with masking on, and grows without it; recovery after SIGKILL replays the same masked history.

**WP20 — Agent-computer interface tools (layer 3).** Depends on: WP4. Tool kind `aci` in `tools/aci.py`; an entry's `target` names the operation: `read(path, start, count)` with numbered lines, `search(path, pattern, regex, context)`, `edit_range(path, start, end, text)` and `edit_json(path, pointer, value)` (RFC 6901 pointer; `-` appends to an array, a missing last key is added). The entry's `aci` settings (`AciSettings`: `root_env`, `check`, `max_lines`, `max_matches`) give the root, read from the named env var when the tool is called, and the check command (argv, `{path}` replaced). Each edit is checkpointed (effects `write`) and idempotent (a journal in `<root>/.aci-journal` keyed by run id and tool call id, with the file's digest before and after), changes only the bytes it names, and is followed by the check, whose exit code and output tail are returned with the edit. Paths that resolve outside the root (`..`, absolute, symlinks) or into the journal are refused. Done when: tests edit one field of a 60 KB JSON file without rewriting it, reject a path outside the root, and return a failing check's output with the edit.

**WP21 — Structured outputs (layer 4).** Depends on: WP5. An agent entry may name `output_schema` (a JSON Schema file, relative to the config directory); `config.load` reads and checks it into `RuntimeConfig.output_schemas`, the agent is built with output type `StructuredDict(schema, validate=True)` (Pydantic AI's `jsonschema` extra), and the result is validated before it is returned: an invalid object is sent back to the model, and when the output retries are spent the run fails with the last schema error in its message. Patterns receive a structured output as JSON text, so `TaskResult.output` stays a string. Done when: a `FunctionModel` agent returning an invalid object is retried by Pydantic AI and then fails with the schema error; a valid object reaches `api.result` as JSON.

**WP22 — Verifier gate (layer 5).** Depends on: WP21, WP20. Pattern `execute_verify`: run the executor; run the mode's `gate.checks` (commands or `pkg.module:function` callables, each returning pass/fail and a report); if they pass and `gate.checker` names an agent, run it with its own read tools and `gate.checklist`, typed verdict `APPROVE | REVISE | ESCALATE` with findings; on `REVISE`, re-run the executor with the findings, at most `gate.max_retries` times; on `APPROVE`, run `gate.commit` (a checkpointed callable) and finish. The executor's own tools must not perform the commit. Done when: a scripted executor that first fails a check, then passes, commits once; a checker that never approves ends the task after `max_retries` with its findings in the result; the commit never runs without `APPROVE`. As built: the mode's `gate` is a `GateSettings` (`checks` of `GateCheck`, each a `command` argv run in the directory `cwd_env` names with the executor's output on stdin, or a `call`; `checker`; `checklist`; `max_retries`, default 2; `commit`; `cwd_env`). The engine runs checks and the commit as the recorded step `gate_step` (`patterns.execute(step=, task_id=)`), so the payload carries the task id. With escalation off, `ESCALATE` or spent retries fail the task with `GateFailed`, whose message (the task's `error`) holds the findings and check reports.

**WP23 — Escalation (layer 7).** Depends on: WP22, WP13. Mode setting `escalation: off | ask`, **default `off`**. `off`: `ESCALATE` or exhausted retries end the task `failed`, with the reason and gate report in the result. `ask`: the task enters `waiting` with the question; `api.approve` carries the answer and decision, and the gate resumes with it. Done when: the same scripted escalation fails the task under the default and waits under `ask`; an answer given after a worker restart resumes the task once. As built: `ModeDef.escalation: Literal["off", "ask"] = "off"`; `config.load` refuses `ask` on any pattern but `execute_verify` (and `workflow`, WP24). Under `ask` the gate calls the engine's hook (`patterns.execute(escalate=)`), which publishes one pending call, id `escalation-<n>`, tool name `gate.escalate`, args `{question, findings, output}`; the task is `waiting` and `api.approve(task_id, approve|deny, answer=)` decides it (`--answer` on the CLI, `answer` on the MCP tool). Denied: the task fails with `GateFailed` and the answer. Approved without an answer: the output is accepted and committed (also over failed checks: the person overrides them). Approved with an answer: the executor revises with it and the gate starts over, its retries counted from zero. An answer for a plain tool-approval wait is refused with `ApprovalError`. DBOS waits with `wait_for_external_event` through `DBOSDurability(name="agent_runtime.gate").external_event_waiter()` (recorded steps `agent_runtime.gate__external_event.escalation` and `.ask`); Temporal waits in workflow code (`workflow.uuid4` token, memo, `wait_condition`) for the signal `agent_rt.escalation_answered`, since pydantic-ai's Temporal waiter is bound per agent and its ask activity is private. No reply within the approval timeout, or a cancel, fails the task.

**WP24 — Step workflow (layers 1–2).** Depends on: WP22. Pattern `workflow`: the mode lists `steps`, each with an agent, its own budgets, an optional gate and a hand-off schema; each step starts from a fresh context holding the task input and the previous step's validated hand-off; a step's failure stops the workflow and reports which step. Done when: a three-step scripted workflow runs end to end; killing the worker in step 2 resumes at step 2 without re-running step 1; per-step budgets are enforced separately. As built: `ModeDef.steps: list[StepDef]` (`id`, `agent`, `goal`, `budgets`, `gate`); a step's hand-off schema is its agent's `output_schema` (WP21), which `config.load` requires on every step but the last, and the last step's output is the task's. `config.load` also refuses steps on other patterns, a workflow without steps, duplicate step ids, unknown agents, a mode-level `gate` on `workflow` (each step has its own) and bad step budgets; resolving refuses a step agent with tools the task agent lacks. Each step's prompt holds the task input, its position and goal, and the previous step's hand-off, nothing else. A step runs with its own usage, added to the task's when it ends: held to its own budgets (`modes.step_limits`, passed as `patterns.execute(step_limits=)`) or, without budgets, to the task's limits for that step alone. The mode's budgets therefore bound each step, not the sum of the steps; a mode that needs a total cap gives each step a share. A step's gate is the WP22 gate (`execute_verify.verify`), its payloads carrying `step` and its escalations named `escalation-<step>-<n>`; escalation `ask` is set on the mode. A failure raises `StepFailed` ("step i of n 'id' (agent 'x') failed: ...") and a spent step budget `UsageLimitExceeded` naming the step; engine control exceptions (cancellation) and `RunCancelled`/`RunTimedOut` pass through unchanged, while a failed step or activity (`DBOSMaxStepRetriesExceeded`, Temporal `ActivityError`) is reported as the step's failure. Not checked: a step gate's checker may have read tools the task agent lacks, as a mode gate's checker may (WP22).

**WP25 — Reproducibility and replay.** Depends on: WP12, WP24. Model profiles accept `temperature` and `seed` (passed only where the provider supports them); the run record names the reported model id, mode version and these settings; optional OpenTelemetry export of the trace. `scripts/eval_modes.py` gains a replay task set built from recorded tasks (inputs and deterministic checks only). Done when: two offline runs of the replay set give identical records; a live run's record names the model id and settings. As built: `ProviderProfile.temperature` and `seed` become the agent's `model_settings` through `models.sampling_settings`, which leaves out (with a warning) a setting the model does not send (its class's unsupported settings, its profile's, and on the OpenAI classes the sampling settings of a model that reasons by default), so the record names only what was sent. `TaskResult.record` is a `RunRecord`: the mode as `id@version`, the pattern, and per agent run an `AgentRecord` with the configured model id, the model names the provider reported in its responses (a failed run included), and the settings sent; `patterns.execute(agents_used=)` collects it, and the engines return it with the output, or publish it on failure (DBOS event `record`, Temporal memo `record`). It holds no times, so equal runs give equal records. OpenTelemetry export (`agents/telemetry.py`) is off unless `$AGENT_RT_OTEL` is set; it uses its own tracer provider and the OTLP HTTP exporter, configured by the standard `OTEL_EXPORTER_OTLP_*` variables, and leaves prompts and outputs out unless `$AGENT_RT_OTEL_CONTENT` is set (no new dependency: the SDK and exporter come with `pydantic-ai-slim[logfire]`). `scripts/eval_modes.py --log` writes one JSON line per run (inputs, state, failed checks, output, usage, record, no times); `--replay-from LOG --replay-out FILE` builds a replay task set from it: one case per recorded task (from its first completed run, else its first run), with the task set's own evaluators and, for a completed run, the recorded output checked by `EqualsExpected`. The identical records of the done-when test are these logs; the Markdown records still carry dates. Temporal paths are untested here (no server).

### Order and parallelism

```text
WP0 -> WP1 -> WP2 -> (WP3 | WP4) -> WP5 -> WP6 -> WP7 -> (WP8 | WP9)
after WP6: WP11 -> WP12, WP13      after WP7: WP10 -> WP17
after WP8: WP14, WP15              after WP4: WP16
after WP13: WP18 -> WP19          after WP4: WP20    after WP5: WP21
after WP20+WP21: WP22 -> (WP23 | WP24) -> WP25
```

WP3 and WP4 can be given to two agents at once. WP6 is the hardest package; give it to the strongest available agent and review it by hand.

## 7. How to extend without touching core

Registration is explicit: a module in `patterns/`, `engine/` or `tools/` takes part only once its package's `__init__.py` imports or lists it (ADR-0010).

| To add | Do this | Files touched |
|---|---|---|
| A model or endpoint | Add a profile to `providers.yaml` | config only |
| A new provider type | Add one adapter function to `models/__init__.py` | 1 file + test |
| A Python or MCP tool | Add an entry to `tools.yaml`, set `status: enabled` after testing | config only |
| A new tool kind (REST, CLI) | Add a loader to `tools/` (in its own module, imported from `tools/__init__.py`), and the kind to `ToolEntry.kind` in `contracts/registry.py` with an ADR | 1–2 files + contract line + ADR + test |
| An agent | Add an entry to `agents.yaml` | config only |
| A mode | Add `config/modes/<id>.v<N>.yaml` | config only |
| An orchestration pattern | Add one file in `patterns/` and import it at the end of `patterns/__init__.py` | 1 file + 1 import line + test |
| A durable engine | Add `engine/<name>_engine.py` implementing `TaskEngine`, and its factory to `_ENGINES` in `engine/__init__.py` | 1 file + 1 registry line + test |
| A front end | Call `api/` from a new entry point; add the module to the import table (section 4 and `tests/unit/test_import_rules.py`) | 1 file + import-table entry |

## 8. Known risks

- **SQLite shared by client and worker** may lock under load. Fallback: local Postgres (WP14 brought forward).
- **Free-tier models may be unreliable at tool calling.** WP9 measures this; it does not block WP0–WP8, which are offline.
- **Cancellation is cooperative.** A long tool call finishes before cancel takes effect; tools need their own timeouts.
- **Upstream API drift.** Versions are pinned in WP0; upgrades are their own PR with the full test suite.
- **Recovery repeats an unfinished step.** Any tool that writes must be checkpointed and idempotent (section 3).
