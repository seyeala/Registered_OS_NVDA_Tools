# Autonomous agent runtime and registered capabilities — provisional plan

**Revision:** v0.4 (2026-12-16)  
**Status:** Draft; subject to change following evaluation, review and testing.  
**Scope:** Public architecture and implementation plan, not an implementation or deployment authorization.

## Changes in v0.4

- **Build plan added:** [BUILD_PLAN.md](BUILD_PLAN.md) turns this architecture into 18 work packages with fixed contracts, import rules and an acceptance test each, written for coding agents. Day-one spike is WP0–WP9.
- **Agent rules added:** `AGENTS.md` at the repository root.
- **Package layout for the first build simplified** to a single `agent_runtime` package with enforced module boundaries (section 13); it can be split into separate packages later without changing the seams.

## Changes in v0.3

- **Day-one spike added ahead of P1** (section 14): one working prototype on Pydantic AI + DBOS with SQLite, built in a day. The Temporal arm becomes a later check, run only if DBOS falls short.
- **Execution modes noted for later** (section 18): saved, versioned orchestration presets such as `fast`, `pro` or `slow`, chosen at task submission, with per-task overrides. Not part of the spike.

## Changes in v0.2

Audit of v0.1 against current upstream documentation. Summary of what changed and why:

- **P0 narrowed.** Only four task operations are fixed before feasibility testing; task states come from the selected engine instead of a custom state machine (sections 9, 14).
- **P1 is now a two-arm comparison on one harness:** Pydantic AI + DBOS versus Pydantic AI + Temporal, with a reference task, scoring sheet and timebox (section 14, ADR-0001).
- **NeMo Fabric moved to P5** as an optional way to register coding-agent harnesses; it is a harness-management layer, not an alternative to the default harness (sections 4, 14).
- **NeMo Helix removed from P1**; optional one-day timeboxed look only. Its container durability is restart durability, not replayable execution (sections 4, 14).
- **Harness named precisely** as two packages, `pydantic-ai` and `pydantic-ai-harness`; the planned `policy/` package shrinks to a thin wrapper over upstream limits, approvals and sandboxing (sections 4, 13).
- **One secret-reference scheme** (`credential_ref`) everywhere (sections 5, 6).
- **Registry fields split** into 8 required core fields and optional extended fields; `approval` and `retry` values defined; the example now satisfies its own rules (section 6).
- **`agent_task.heartbeat` removed** as a client operation; staleness is read through `status` (section 9).
- **NVIDIA catalog tiered** into hosted/no-GPU candidates and a GPU-dependent appendix (section 7).
- **Acceptance criteria mapped to phase gates** (section 15).
- **Repository basics:** `docs/adr/` added; licence choice recorded as an open decision (section 17).

## 1. Objective and scope

Build a portable, modular, model- and tool-agnostic autonomous agent runtime and reusable capability registry. Agents can execute long-running tasks, call tools and other agents, use local or hosted inference, and continue independently of the submitting client. Prefer maintained upstream software over recreating existing infrastructure.

This public repository serves as the initial planning and capability-catalog location. A separate reusable runtime repository/package may be established later. Windows Workspace and CH Workspace are integration targets; neither is a required dependency for standalone deployment.

## 2. Non-negotiable architectural requirements

- Endpoint independence: no hard-coded vendor, endpoint, model or credential in core agent logic.
- Tool independence: add compatible tools through registration and configuration, with thin adapters only where needed.
- Harness independence: support interchangeable agent harnesses through a common contract; establish one working default first.
- Lifecycle independence: a pluggable durable task backend with exactly one authoritative lifecycle owner per task.
- Portability: same locked core package and Linux container image on EC2/Linux and Windows via WSL2. Platform-specific adapters only where necessary.
- Independent deployment: standalone, controller-only, worker-only and distributed profiles. No mandatory Kubernetes.
- Reuse: do not implement a new scheduler, model client, general agent loop, MCP protocol, sandbox engine or monitoring dashboard if a suitable maintained implementation exists.
- Governance: explicit permissions, task ownership, budgets, approval boundaries, redaction, idempotency, verified cancellation and auditable results.
- Existing workspace compatibility: integrate additively with existing Windows and CH job, artifact, tool and deployment contracts. Never bypass or replace existing protections by default.
- Evidence-driven decisions: technology choices are provisional; maintain versioned architecture decisions, compatibility results and acceptance evidence.

## 3. Logical architecture

```mermaid
flowchart TD
  C[Client: MCP / CLI / UI] --> A[Authenticated task API]
  A --> D[Durable task engine]
  D --> W[Target-specific worker]
  W --> H[Agent harness adapter]
  H --> M[Model and endpoint registry]
  H --> T[Authorized tool registry]
  T --> X[MCP / REST / Python / CLI / workspace adapters]
  T --> S[Specialized agents as tools]
  S --> M
  S --> X
  W --> R[Artifact and checkpoint interfaces]
  A --> O[Status and telemetry]
  W --> O
```

Separate control plane from execution plane. The task engine owns task lifecycle; the harness manages reasoning state; the artifact backend owns stored results. Workspace-native jobs retain their own lifecycle, with their handles correlated to parent tasks. A model does not determine whether its worker is alive or enforce its own budget.

## 4. Provisional technology shortlist

| Layer | Leading candidate | Alternatives and constraints |
|---|---|---|
| Durable task engine | DBOS and Temporal, compared in P1 | DBOS needs only a database (no separate server); Temporal offers richer upstream control/UI at a larger footprint. Hatchet, Restate as fallbacks; adapters to existing governed jobs |
| General agent harness | Pydantic AI (`pydantic-ai`) plus Pydantic AI Harness (`pydantic-ai-harness`) | LangGraph + Deep Agents, OpenAI Agents SDK, Microsoft Agent Framework, Google ADK |
| Multi-harness integration (optional, P5) | NVIDIA NeMo Fabric | Harness-management layer above the harness; use to register coding-agent harnesses as specialists. Direct adapters where upstream support is insufficient |
| Integrated platform (optional) | NVIDIA NeMo Helix | Not part of P1. Optional one-day timeboxed look; not another mandatory scheduler |
| Model access | Maintained provider clients | Optional LiteLLM gateway for centralized routing/accounting |
| Tool transport | Official MCP SDK | OpenAPI/REST, typed Python, approved CLI, agent-as-tool |
| Task API/contracts | FastAPI, Pydantic, JSON Schema | MCP interface over shared task contract |
| Durable storage | PostgreSQL | Existing workspace artifact adapters; development-only local storage |
| Telemetry | OpenTelemetry and upstream task UI | NeMo Relay, Langfuse, Prometheus/Grafana as justified |
| Execution isolation | OS/container permissions | NVIDIA OpenShell, NemoClaw as optional integrations |
| Packaging | uv, locked dependencies, Docker Compose | Platform service wrappers where needed |
| Coding specialists | Existing OpenCode, OpenHands or other supported harnesses | Optional registered agents, not core dependencies |

Pydantic AI's durable-execution layer supports several engines, including DBOS and Temporal, so the engine can be swapped without changing agent code; this is what makes the P1 two-arm comparison cheap. Upstream usage limits, spend limits, tool approval and sandboxing are to be reused rather than rebuilt. Fabric is a harness-management layer whose maintained adapters target coding-agent harnesses; verify at P5 whether an adapter exists for the default harness before relying on it, and note that its configuration schema is still alpha. Helix's Docker/Kubernetes agent deployments provide container restart durability, which is not the replayable durable execution this plan requires. Preserve existing LangGraph integrations without making LangGraph a competing lifecycle authority. Do not install redundant observability systems. Evaluate licensing, maturity, current maintenance, actual APIs and supported platforms before pinning dependencies; avoid deprecated NeMo Agent Toolkit for new work.

## 5. Model and endpoint registration

Support independent provider profiles for chat/reasoning, embeddings, reranking, multimodal inference and other supported modalities. Profile selection is external to the agent definition; agents declare required capabilities and optionally preferred profiles.

| Candidate provider | Purpose |
|---|---|
| NVIDIA Build | Hosted prototype/free inference candidates |
| DeepSeek | Metered hosted reasoning and coding |
| Local vLLM / SGLang | Local OpenAI-compatible inference |
| NVIDIA NIM / TensorRT-LLM | Optional local optimized inference |
| OpenRouter / Groq | Optional free or metered alternatives |
| OpenAI / Anthropic | Optional paid providers |
| Other compatible endpoints | Register without core changes |

NVIDIA candidates include Nemotron Super, Lightning, Decision and multimodal families, plus Nemotron Embed and Rerank. Discover exact current model IDs, API paths, capabilities and quotas from the official [NVIDIA API catalog](https://build.nvidia.com/). The public NVIDIA OpenAI-compatible inference base URL is commonly documented as https://integrate.api.nvidia.com/v1; not every capability necessarily uses the same path or protocol. Verify each separately.

Free prototype access is not unlimited production service. Record availability, rate limits, terms and capability checks. Never assume paid fallback is authorized. Do not publish actual account quotas, keys, private URLs or model request data.

Example public configuration (illustrative schema; not executable yet):

```yaml
providers:
  - id: nvidia-catalog
    adapter: openai-compatible
    base_url_env: NVIDIA_BASE_URL
    credential_ref: env://NVIDIA_API_KEY
    access_class: prototype
    models:
      - id_env: NVIDIA_CHAT_MODEL
        capabilities: [chat, tool_calling]
      - id_env: NVIDIA_EMBED_MODEL
        capabilities: [embeddings]
        adapter: provider-specific
  - id: deepseek
    adapter: openai-compatible
    base_url_env: DEEPSEEK_BASE_URL
    credential_ref: env://DEEPSEEK_API_KEY
    access_class: metered
  - id: local-inference
    adapter: openai-compatible
    base_url_env: LOCAL_MODEL_BASE_URL
    credential_ref: env://LOCAL_MODEL_API_KEY
    access_class: local
```

Secrets are always referenced through `credential_ref`, in provider profiles and capability entries alike. Supported schemes: `env://NAME` (environment variable) and `secret://name` (secret store). The value never appears in configuration.

Provider adapters must declare supported modalities, streaming, tool schemas, structured output, context limits, reasoning-state requirements, authentication, timeout and cost accounting. Test actual multi-turn tool calling (including provider-specific reasoning fields), not just text completion. Fallback must preserve capability, policy, privacy and budget constraints; do not substitute a model mid-call or silently change an incompatible conversation format. Reserve budgets before calls and reconcile usage afterwards; unknown usage must not be assumed zero.

## 6. Tool and capability registration

MCP is the preferred external interface. Also support typed Python functions, REST/OpenAPI APIs, allowlisted CLI tools, skills and specialized agents. Skills are instructions/resources, not executable permissions. The registry must distinguish a hosted endpoint, a locally installed SDK/application, an MCP server, a skill and an agent service.

Every registered capability declares these **required core fields**:

1. `id` and `version` — stable namespaced ID and version.
2. `kind` and `transport` — mcp, python, rest, cli, skill or agent, and how it is reached.
3. `endpoint_env` or launch reference, plus `credential_ref` (never the secret).
4. `input_schema_ref` and `output_schema_ref`.
5. `effects` — `read`, `write` or `execute`.
6. `allowed_targets` — worker targets permitted to run it.
7. `timeout_seconds`, `max_concurrency`, `retry` and `idempotency`.
8. `approval` and `status`.

**Optional extended fields**, required only before a capability moves to `approved`: description, source/upstream project, licence and maintenance status; required model capabilities, operating system, CPU/RAM/GPU, dependencies and data locality; cost estimate/accounting; cancellation support, external execution handle and termination verification; data classification, output redaction, result/artifact reference and health probe.

Defined values:

| Field | Values |
|---|---|
| `retry` | `none`; `bounded-read` (up to 3 attempts with backoff, read effects only); `idempotent-write` (retry only with an idempotency key the target honours) |
| `idempotency` | `natural` (repeat is harmless), `keyed` (caller supplies key), `none` (never auto-retry) |
| `approval` | `never` (no approval needed), `policy` (decided by the task's approval policy), `always` (human approval for every call) |
| `cancellation` | `none`, `cooperative`, `verified` |
| `status` | proposed, installed, tested, approved, enabled, disabled, deprecated |

Registration is not activation.

Example illustrative registry entry (all core fields present):

```yaml
id: research.semantic-search
version: 1
kind: mcp
transport: streamable-http
endpoint_env: SEARCH_MCP_URL
credential_ref: secret://search
input_schema_ref: schemas/search-input.json
output_schema_ref: schemas/search-output.json
effects: read
allowed_targets: [linux, windows-wsl]
timeout_seconds: 60
max_concurrency: 2
retry: bounded-read
idempotency: natural
approval: policy
status: proposed
# optional extended fields
cancellation: cooperative
license: TBD
health_probe: TBD
```

Use upstream MCP discovery and schema validation; do not let discovery grant execution rights. Pin reviewed schemas and versions where appropriate. Prevent namespace collisions, unexpected tool changes and privilege escalation. Load only tools authorized for the agent/task; do not indiscriminately inject every tool into model context.

## 7. NVIDIA capability catalog

These are evaluation candidates, not a claim that all are remotely hosted APIs, installed tools or approved dependencies. Prefer official skills/plugins and existing MCP implementations where available.

**Tier 1 — hosted or CPU-only; candidates for P5 first.**

| Technology | Capability / registration approach |
|---|---|
| NVIDIA Build / Nemotron | Hosted inference provider profiles; model-backed specialist tools |
| Nemotron Embed / Rerank | Semantic search and retrieval ranking endpoints |
| NeMo Retriever / nv-ingest | Document ingestion, extraction and retrieval adapters (hosted endpoints where available) |
| Nemotron multimodal models | Image/document analysis tools |
| Riva / Parakeet | Speech recognition (hosted endpoints where available) |
| NVIDIA Agent Skills and Plugins | Reusable product instructions and available upstream MCP integrations |
| NeMo Guardrails | Optional validation/policy integration |
| NeMo Relay | Optional runtime instrumentation and control |
| NeMo Gym / Compass | Agent evaluation and trace analysis candidates |

**Tier 2 — optional platform and isolation components; evaluate after the core runtime works.**

| Technology | Capability / registration approach |
|---|---|
| NeMo Fabric | Register coding-agent harnesses as specialists; alpha configuration schema |
| NeMo Helix | Alternative agent deployment platform; not a durable execution engine |
| OpenShell / NemoClaw | Optional isolation/integrated runtime; Windows support is WSL2 with Docker Desktop, with documented limitations |

**Appendix — GPU-dependent; out of scope until a GPU worker target exists.**

| Technology | Capability / registration approach |
|---|---|
| CUDA / CuPy | Approved numerical-computation tools |
| RAPIDS | GPU data analysis tools |
| Nsight / Compute Sanitizer | GPU profiling and debugging tools |
| PhysicsNeMo | Specialized physics simulation/research tools |
| Isaac Sim / Isaac Lab | Robotics simulation tools |
| MONAI | Medical imaging research capabilities |
| NVIDIA FLARE | Federated learning workflows |
| NIM / TensorRT-LLM | Optional local inference deployment/optimization |

A registered NVIDIA capability may internally invoke its own LLM, other MCP servers, internet search or specialized APIs. Expose a bounded external contract rather than its internal implementation. Assess installation, licensing, hardware requirements, security, and actual free/paid access separately. Maintain the catalog as current capabilities evolve.

## 8. Non-NVIDIA capabilities

Candidate integrations include Remote Commander-compatible execution, GitHub MCP, internet search (Brave/Tavily/Exa or alternatives), Playwright MCP, document conversion (MarkItDown/Docling), scientific computing (NumPy/SciPy/MATLAB where licensed), code analysis (Tree-sitter/language servers), PostgreSQL/DuckDB, Qdrant/pgvector, authorized AWS tools, and existing Windows Workspace and CH Workspace adapters.

Tools should be independent modules. Specialized coding, scientific, research and audit agents can be registered as tools with bounded task delegation. Child tasks inherit or narrow permissions and consume allocated portions of the parent's budget. Limit recursion, fan-out and concurrent calls. Correlate child lifecycle and propagate cancellation. No unbounded autonomous delegation.

## 9. Task and agent contracts

Agent definitions are versioned and immutable once referenced by a task. Specify harness, model capability/profile, approved tools, target constraints, instructions/skills, resource limits, approval policies, and output schema. Do not put credentials in definitions.

Task submission accepts an agent version, input or authorized artifact reference, target preference, idempotency key, resource/time/token/cost budget and approval policy. Return an opaque task ID promptly; execution must not depend on the MCP/HTTP client's connection.

Operations are introduced in two steps so that the contract is not frozen ahead of the engine decision.

**Core operations, fixed in P0:**

| Operation | Purpose |
|---|---|
| agent_task.create | Submit a durable task; returns an opaque task ID. Later accepts an optional `mode` and `overrides` (section 18) |
| agent_task.status | State, last progress, staleness and usage summary |
| agent_task.cancel | Request cooperative cancellation |
| agent_task.result | Read authorized results and artifact references |

**Extended operations, defined in P3 after the engine is selected:**

| Operation | Purpose |
|---|---|
| agent.list / agent.describe | Discover agent versions and capabilities |
| agent_task.list / events | List tasks; read sanitized history |
| agent_task.pause / resume | Pause/resume at a supported safe boundary |
| agent_task.approve | Submit authorized, proposal-bound approval |
| agent_task.retry / schedule | Linked retry and future execution |
| agent_task.usage | Tokens, cost, time and resource usage |
| worker.list / worker.status | Worker capability and readiness |
| tool.list / tool.describe | Discover approved capabilities and versions |

Heartbeats are internal: workers report to the task engine through its SDK. Clients do not send heartbeats; they read activity and staleness through `agent_task.status`.

These are proposed names, not implemented APIs. Use existing upstream control/UI functions instead of duplicating orchestration logic. Existing workspace namespaces retain their meanings and access rules.

Task states: adopt the selected engine's native workflow states and map them to a small public set — queued, running, waiting (approval or pause), completed, failed, cancelled, timed-out. Add only the states the engine cannot express; `reconciliation-required` is the one expected addition. Do not build a parallel state machine. A pause is not a promise to freeze arbitrary in-flight operations. A retry after ambiguous external effects requires reconciliation.

## 10. Heartbeats, recovery and cancellation

Distinguish machine reachability, worker liveness and task activity/progress. Reuse workspace health projections where available; use orchestration SDK heartbeats and activity timeouts. Report waiting and offline states truthfully. A live worker does not prove a task is progressing.

Initial test defaults (not production measurements): activity heartbeat every 10 seconds, timeout 60 seconds, machine health stale after 90 seconds, cooperative cancellation grace period 30 seconds, one concurrent agent per worker. Tune from measurements; set per-task runtime and cost limits.

On cancellation: stop new dispatch, signal task/child activities, cancel task-owned remote operations using tracked handles, verify termination or enter reconciliation-required, preserve partial results and record final state. Never kill unrelated processes. Cancelling an MCP call, workflow or local container alone does not guarantee remote process termination.

Use durable checkpoints, fenced ownership, bounded retries and idempotency keys. Avoid repeating side effects after process failure: reconcile writes, Git pushes, publications and external calls with authoritative receipts. Do not promise exactly-once delivery across arbitrary third-party APIs. Tasks with unavailable or nonportable workspace state must wait or fail safely rather than silently migrate.

## 11. Deployment profiles and integration

- Standalone Windows: Linux containers inside WSL2; control plane, database and worker can coexist for development. Native Windows service/access adapters are optional.
- Standalone EC2: Linux containers, hosted inference, no GPU required for the agent runtime.
- Distributed: separately deploy controller and workers; authenticated worker polling/connection, capability-specific queues, isolated service identities. Keep the control plane independent of unrelated workspace services.
- Windows Workspace: reuse its governed model, agent, workflow and artifact interfaces where accepted; retain LangGraph compatibility. Do not treat source code or historical test results as evidence of current live service readiness.
- CH Workspace: integrate through approved bounded interfaces and its reviewed deployment process; retain existing read-only/data-access protections. No arbitrary expansion of permissions.
- Remote Commander: separate registered execution adapter; do not duplicate its transport or assume its authorization is shared with a new client.

Proposed packaging: one locked Python distribution, container image, configuration schema, Compose profiles and platform-specific service installation scripts. Kubernetes optional. Run an independent controller and worker where operationally useful. Do not assume a tiny EC2 instance can run the entire stack.

Indicative resource test targets only: hosted-inference worker 1–2 vCPU/1–2 GiB RAM; standalone DBOS deployment adds only its database to the worker footprint; standalone small Temporal/PostgreSQL deployment 2–4 vCPU/4–8 GiB RAM. Measuring this difference is a P1 output. Benchmark memory, CPU, disk and startup on both platforms before choosing production sizing.

## 12. Security and public repository rules

No credentials, tokens, private endpoint URLs, account/instance/device IDs, hostnames, IP addresses, internal file paths, private repository contents, user data, operational inventories, screenshots or unredacted logs in this public repository. Workspace names may be referenced at a conceptual level. Use placeholders and secret references only. Store actual deployment configuration and private acceptance evidence separately with restricted access.

Authenticate each external connection independently. Enforce scoped authorization on tasks, tools, artifacts and targets. Apply OS/container permissions at the real execution host; sandboxing a controller does not protect a separate remote computer. Treat external content and tool output as untrusted. Sensitive data must not enter unauthorized model calls or telemetry; define retention and encryption. Protect cancellation/approval ownership; approvals must bind exact operation and proposal. No automatic production changes or paid fallback without policy authorization.

Review public diffs and run secret scanning before publishing. A public design document does not authorize deploying or enabling any service.

## 13. Proposed package layout

The first build uses the simpler single-package layout in [BUILD_PLAN.md](BUILD_PLAN.md), section 4. The layout below is the longer-term target once the modules are stable enough to version separately; the module names map one-to-one.

```text
agent-runtime-core/
  packages/
    contracts/
    task_api/
    agent_runtime/
    agent_registry/
    execution_backends/
    model_adapters/
    tool_adapters/
    artifact_adapters/
    policy/            # thin wrapper over upstream limits, approvals, sandboxing
  agents/
  deploy/
    standalone/
    windows/
    linux/
    controller/
    worker/
  tests/
    unit/
    integration/
    lifecycle/
    portability/
  docs/
  pyproject.toml
  uv.lock
```

Architecture decisions are recorded in `docs/adr/`, one file per decision.

This repository can retain the public capability catalog, provider manifests, example configurations and architecture decisions while reusable runtime code may move to a dedicated repository. Final package boundaries are subject to feasibility testing.

## 14. Implementation sequence and evaluation gates

1. **P0 — Thin contract and inventory:** fix only the four core task operations and the core registry fields; identify existing workspace services and boundaries privately; review current upstream releases/licences; define the P1 reference task and scoring sheet; settle the public/private documentation split.
2. **Spike — Day-one working prototype (one day; WP0–WP9 in [BUILD_PLAN.md](BUILD_PLAN.md)):** build one arm only, Pydantic AI + DBOS on a SQLite file; no Temporal server, PostgreSQL or Docker. Contents: one agent; two tools (one typed Python function, one MCP tool); two providers switched by configuration (NVIDIA Build and DeepSeek through the OpenAI-compatible interface, keys from environment variables); a small CLI with the four core operations; and one demonstration: submit a task, kill the worker mid-run, restart, and see the task resume and finish. Deferred: the Temporal arm, the full registry schema, permissions, budgets, approvals, distributed workers, workspace integrations, Docker packaging and formal Windows/Linux parity tests. The spike shows the approach works; it is not a production-readiness claim, and it selects DBOS provisionally without having tested the alternative.
3. **P1 — Engine confirmation (timebox: two weeks; run only if the spike exposes a DBOS gap or before any production use):** run the same reference task with (A) Pydantic AI + DBOS and (B) Pydantic AI + Temporal, same harness, same agent code. Reference task: a multi-turn agent with at least two tool calls on a free NVIDIA Build model and on DeepSeek; submit, disconnect the client, kill the worker mid-run, restart, then cancel a second run. Score each arm on: recovery correctness, cancellation correctness, duplicate side effects (must be zero), idle RAM/CPU, install steps on Linux and Windows/WSL2, lines of custom glue code, and quality of upstream status/UI. Decision rule: choose the arm that passes all correctness checks; if both pass, choose the smaller footprint unless a required extended operation is only available in the other. Record the result as an ADR.
4. **P2 — Portable minimum runtime:** lock selected dependencies, ship one agent and provider registry, MCP tool registration, local CLI/API, Docker Compose profiles, and automated Windows/WSL and Linux compatibility checks.
5. **P3 — Durable lifecycle:** implement only integration gaps for task creation/list/status, heartbeats, cancellation, safe pause/resume, retries, scheduling, approvals, budgets and artifact retrieval. Prove crash recovery and external-effect reconciliation.
6. **P4 — Distributed workers:** integrate authorized Windows and CH adapters, target selection, target-specific permissions, machine/worker liveness and disconnection handling.
7. **P5 — Capability expansion:** register NVIDIA tier 1 and non-NVIDIA tools, specialized agents, embeddings/reranking, local inference, and optional observability/sandbox components. Evaluate NeMo Fabric here for registering coding-agent harnesses; it must prove recovery across the harness boundary. Optional one-day look at NeMo Helix. Validate each independently.
8. **P6 — Reviewed integration and deployment:** additive MCP task catalog, release packaging, rollback plan, private deployment configuration, end-to-end acceptance. No production activation until explicit review and approval.

## 15. Mandatory acceptance criteria

Each criterion is a gate for the phase shown; a phase is not complete until its gates pass with recorded evidence.

| Gate | Criterion | Pass condition |
|---|---|---|
| P1 | Submit task, disconnect client, reconnect from a separate authorized client | Progress and result readable after reconnect |
| P1 | Kill/restart worker mid-run | Task resumes and completes, or reports a truthful unrecoverable state |
| P1 | Retry after failure | Zero duplicate external writes in the reference task |
| P2 | Same locked core on Linux EC2 and Windows/WSL2 | Fresh install, restart and uninstall reproduce from documented steps on both |
| P2 | Switch hosted/local endpoints | No agent code change; multi-turn tool calling verified per endpoint |
| P2 | Register an MCP tool, a non-MCP tool and a specialized agent | No change to core runtime logic |
| P3 | Cancel queued, running and child tasks | Task-owned remote processes verified stopped, or state is reconciliation-required |
| P3 | Pause/resume and approvals | Resume only at supported boundaries; approval cannot be bypassed |
| P3 | Permissions, budgets, concurrency, timeouts | Unauthorized targets, tools, artifacts and cross-task cancellation are denied; budget overrun stops the task |
| P3 | Artifacts and audit history | Preserved across retry, cancel and worker restart |
| P4 | Unavailable targets and stale heartbeats | Detected and reported within the configured staleness window |
| P4 | Existing workspace functionality | Approved integration tests pass unchanged |
| P6 | Public repository hygiene | Secret scan of source, docs and history is clean; private evidence stored elsewhere |
| P6 | Resource usage and limitations | Measured and documented; no production-readiness claim from source tests alone |

## 16. Upstream references for evaluation

- [NVIDIA Build](https://build.nvidia.com/)
- [NVIDIA Agent Skills](https://github.com/NVIDIA/skills)
- [NVIDIA NeMo Fabric](https://github.com/NVIDIA/NeMo-Fabric)
- [NVIDIA NeMo Relay](https://github.com/NVIDIA/NeMo-Relay)
- [NVIDIA NeMo Helix documentation](https://docs.nvidia.com/nemo-helix/latest/documentation/home)
- [NVIDIA OpenShell](https://www.nvidia.com/en-us/ai/openshell/)
- [NVIDIA NemoClaw](https://github.com/NVIDIA/NemoClaw)
- [Temporal documentation](https://docs.temporal.io/)
- [Pydantic AI](https://ai.pydantic.dev/)
- [Pydantic AI durable execution](https://pydantic.dev/docs/ai/durable-execution/)
- [Pydantic AI Harness](https://github.com/pydantic/pydantic-ai-harness)
- [DBOS documentation](https://docs.dbos.dev/)
- [LangGraph](https://github.com/langchain-ai/langgraph)
- [Deep Agents](https://github.com/langchain-ai/deepagents)
- [MCP specification](https://modelcontextprotocol.io/)
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [LiteLLM](https://github.com/BerriAI/litellm)
- [Docker Compose](https://docs.docker.com/compose/)
- [OpenTelemetry](https://opentelemetry.io/)

All links are public upstream reference candidates. Product capabilities, availability and integration support must be reconfirmed during P0/P1. No benchmark, deployment, live endpoint acceptance or security certification is claimed by this draft.

## 17. Open decisions

- **Licence for this public repository.** No LICENSE file exists yet; until one is added, default copyright applies and others cannot reuse the content. Owner decision.
- **Engine selection.** Decided by P1; see `docs/adr/0001-p1-two-arm-engine-comparison.md`.
- **Whether a separate runtime repository is created**, and when (section 1).

## 18. Execution modes (noted; implement after the spike)

**Idea.** The same task and the same tools can be run by different, pre-set agent orchestrations. The submitter picks one by name at submission, for example `fast`, `standard`, `pro` or `slow`. Modes are saved, versioned, testable, and new ones can be added without changing core code.

**How it works.**

- **A mode is a saved configuration file**, one per mode and version (for example `modes/pro.v1.yaml`), registered like a capability and moving through the same statuses (proposed, tested, enabled).
- **Each mode points to an orchestration pattern plus parameters.** Patterns are a small library of workflow functions, for example: `single` (one agent loop); `plan-execute-review` (planner, executor, reviewer); `parallel-judge` (several candidates run in parallel, a judge picks or merges); `iterative-refine` (repeat until a check passes or the budget ends).
- **Parameters a mode sets:** model profile per role, reasoning effort, step/token/time/cost budgets, number of candidates or review passes, verification steps, and where approvals are required.
- **Tools and permissions do not change with the mode.** A mode may narrow the tool set but never widen it.
- **Submission:** `agent_task.create` takes `mode: pro` (default `standard`). The task records the exact mode ID and version, so a run is reproducible after the mode is later edited.
- **Micro-management:** `overrides` on the same call adjust individual parameters for one task, for example a different model for the reviewer role, a lower step budget, skipping the review pass, or pausing for approval between stages. Overrides are validated against the mode's schema and cannot exceed policy limits or the task budget.
- **Testing a mode:** run the reference task set under each mode and record quality score, cost, time and failure rate. A mode becomes `enabled` only with recorded results. This also makes modes comparable with each other.

Illustrative schema (not executable yet):

```yaml
id: mode.pro
version: 1
pattern: plan-execute-review
roles:
  planner:  {model_profile: reasoning-large, effort: high}
  executor: {model_profile: coding-default}
  reviewer: {model_profile: reasoning-large, passes: 2}
budgets: {max_steps: 80, max_minutes: 60, max_cost_usd: 2.00}
approvals: {before_write_effects: policy}
overridable: [roles.*.model_profile, roles.reviewer.passes, budgets.*, approvals.*]
status: proposed
```

**Constraints.** The task engine stays the only lifecycle owner; a pattern is workflow code inside it, not a second scheduler. Child agents inside a pattern draw from the parent task's budget. Start with two modes (`standard` on the `single` pattern, `pro` on `plan-execute-review`) and add more only with test results.
