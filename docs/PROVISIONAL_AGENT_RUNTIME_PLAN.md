# Autonomous agent runtime and registered capabilities — provisional plan

**Revision:** v0.1 (2026-12-16)  
**Status:** Draft; subject to change following evaluation, review and testing.  
**Scope:** Public architecture and implementation plan, not an implementation or deployment authorization.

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
| Durable task engine | Temporal + Python SDK | DBOS, Hatchet, Restate; adapters to existing governed jobs |
| General agent harness | Pydantic AI / Harness | LangGraph + Deep Agents, OpenAI Agents SDK, Microsoft Agent Framework, Google ADK |
| Multi-harness integration | NVIDIA NeMo Fabric | Direct adapters where upstream support is insufficient |
| Integrated alternative | NVIDIA NeMo Helix | Benchmark separately; not another mandatory scheduler |
| Model access | Maintained provider clients | Optional LiteLLM gateway for centralized routing/accounting |
| Tool transport | Official MCP SDK | OpenAPI/REST, typed Python, approved CLI, agent-as-tool |
| Task API/contracts | FastAPI, Pydantic, JSON Schema | MCP interface over shared task contract |
| Durable storage | PostgreSQL | Existing workspace artifact adapters; development-only local storage |
| Telemetry | OpenTelemetry and upstream task UI | NeMo Relay, Langfuse, Prometheus/Grafana as justified |
| Execution isolation | OS/container permissions | NVIDIA OpenShell, NemoClaw as optional integrations |
| Packaging | uv, locked dependencies, Docker Compose | Platform service wrappers where needed |
| Coding specialists | Existing OpenCode, OpenHands or other supported harnesses | Optional registered agents, not core dependencies |

Pydantic AI's durable-execution integration is a candidate for minimizing custom model/tool activity code. Fabric may standardize heterogeneous harnesses. Preserve existing LangGraph integrations without making LangGraph a competing lifecycle authority. Compare Helix independently against the Temporal baseline. Do not install redundant observability systems. Evaluate licensing, maturity, current maintenance, actual APIs and supported platforms before pinning dependencies; avoid deprecated NeMo Agent Toolkit for new work.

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
    credential_env: NVIDIA_API_KEY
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
    credential_env: DEEPSEEK_API_KEY
    access_class: metered
  - id: local-inference
    adapter: openai-compatible
    base_url_env: LOCAL_MODEL_BASE_URL
    credential_env: LOCAL_MODEL_API_KEY
    access_class: local
```

Provider adapters must declare supported modalities, streaming, tool schemas, structured output, context limits, reasoning-state requirements, authentication, timeout and cost accounting. Test actual multi-turn tool calling (including provider-specific reasoning fields), not just text completion. Fallback must preserve capability, policy, privacy and budget constraints; do not substitute a model mid-call or silently change an incompatible conversation format. Reserve budgets before calls and reconcile usage afterwards; unknown usage must not be assumed zero.

## 6. Tool and capability registration

MCP is the preferred external interface. Also support typed Python functions, REST/OpenAPI APIs, allowlisted CLI tools, skills and specialized agents. Skills are instructions/resources, not executable permissions. The registry must distinguish a hosted endpoint, a locally installed SDK/application, an MCP server, a skill and an agent service.

Every registered capability declares:

- Stable namespaced ID, version, description, source/upstream project, license and maintenance status.
- Input and output schemas; transport; endpoint/launch reference; authentication reference (never the secret).
- Required model capabilities, operating system, CPU/RAM/GPU, dependencies and data locality.
- Allowed worker targets and tool permissions; read/write/execute effect classification.
- Timeout, concurrency, cost estimate/accounting, retry and idempotency semantics.
- Cancellation support, external execution handle and termination verification.
- Approval rules, data classification, output redaction, result/artifact reference and health probe.
- Validation status: proposed, installed, tested, approved, enabled, disabled, deprecated. Registration is not activation.

Example illustrative registry entry:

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
cancellation: cooperative
approval: policy
status: proposed
```

Use upstream MCP discovery and schema validation; do not let discovery grant execution rights. Pin reviewed schemas and versions where appropriate. Prevent namespace collisions, unexpected tool changes and privilege escalation. Load only tools authorized for the agent/task; do not indiscriminately inject every tool into model context.

## 7. NVIDIA capability catalog

These are evaluation candidates, not a claim that all are remotely hosted APIs, installed tools or approved dependencies. Prefer official skills/plugins and existing MCP implementations where available.

| Technology | Capability / registration approach |
|---|---|
| NVIDIA Build / Nemotron | Hosted inference provider profiles; model-backed specialist tools |
| Nemotron Embed / Rerank | Semantic search and retrieval ranking endpoints |
| NeMo Retriever / nv-ingest | Document ingestion, extraction and retrieval adapters |
| Riva / Parakeet | Speech recognition and speech-related services |
| Nemotron multimodal models | Image/document analysis tools |
| NVIDIA Agent Skills and Plugins | Reusable product instructions and available upstream MCP integrations |
| CUDA / CuPy | Approved numerical-computation tools |
| RAPIDS | GPU data analysis tools |
| Nsight / Compute Sanitizer | GPU profiling and debugging tools |
| PhysicsNeMo | Specialized physics simulation/research tools |
| Isaac Sim / Isaac Lab | Robotics simulation tools |
| MONAI | Medical imaging research capabilities |
| NVIDIA FLARE | Federated learning workflows |
| NeMo Gym / Compass | Agent evaluation and trace analysis candidates |
| NeMo Guardrails | Optional validation/policy integration |
| NeMo Fabric | Harness interoperability; evaluate supported tool/skill adapters |
| NeMo Relay | Optional runtime instrumentation and control |
| NeMo Helix | Alternative agent deployment and lifecycle platform |
| OpenShell / NemoClaw | Optional isolation/integrated runtime; verify Windows/WSL compatibility |
| NIM / TensorRT-LLM | Optional inference deployment/optimization |

A registered NVIDIA capability may internally invoke its own LLM, other MCP servers, internet search or specialized APIs. Expose a bounded external contract rather than its internal implementation. Assess installation, licensing, hardware requirements, security, and actual free/paid access separately. Maintain the catalog as current capabilities evolve.

## 8. Non-NVIDIA capabilities

Candidate integrations include Remote Commander-compatible execution, GitHub MCP, internet search (Brave/Tavily/Exa or alternatives), Playwright MCP, document conversion (MarkItDown/Docling), scientific computing (NumPy/SciPy/MATLAB where licensed), code analysis (Tree-sitter/language servers), PostgreSQL/DuckDB, Qdrant/pgvector, authorized AWS tools, and existing Windows Workspace and CH Workspace adapters.

Tools should be independent modules. Specialized coding, scientific, research and audit agents can be registered as tools with bounded task delegation. Child tasks inherit or narrow permissions and consume allocated portions of the parent's budget. Limit recursion, fan-out and concurrent calls. Correlate child lifecycle and propagate cancellation. No unbounded autonomous delegation.

## 9. Task and agent contracts

Agent definitions are versioned and immutable once referenced by a task. Specify harness, model capability/profile, approved tools, target constraints, instructions/skills, resource limits, approval policies, and output schema. Do not put credentials in definitions.

Task submission accepts an agent version, input or authorized artifact reference, target preference, idempotency key, resource/time/token/cost budget and approval policy. Return an opaque task ID promptly; execution must not depend on the MCP/HTTP client's connection.

Proposed additive operations:

| Operation | Purpose |
|---|---|
| agent.list / agent.describe | Discover agent versions and capabilities |
| agent_task.create / list / status | Submit and inspect durable tasks |
| agent_task.heartbeat | Report activity, last progress and staleness |
| agent_task.cancel | Request cooperative cancellation |
| agent_task.pause / resume | Pause/resume at a supported safe boundary |
| agent_task.approve | Submit authorized, proposal-bound approval |
| agent_task.events / result | Read sanitized history and authorized results |
| agent_task.retry / schedule | Linked retry and future execution |
| agent_task.usage | Tokens, cost, time and resource usage |
| worker.list / worker.status | Worker capability and readiness |
| tool.list / tool.describe | Discover approved capabilities and versions |

These are proposed names, not implemented APIs. Use existing upstream control/UI functions instead of duplicating orchestration logic. Existing workspace namespaces retain their meanings and access rules.

Task states: created, queued, running, waiting-for-approval, pause-requested, paused, retrying/recovering, cancellation-requested, finalizing, completed, failed, cancelled, timed-out, reconciliation-required. Define allowed transitions and terminal-state rules. A pause is not a promise to freeze arbitrary in-flight operations. A retry after ambiguous external effects requires reconciliation.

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

Indicative resource test targets only: hosted-inference worker 1–2 vCPU/1–2 GiB RAM; standalone small Temporal/PostgreSQL deployment 2–4 vCPU/4–8 GiB RAM; Helix evaluate separately against upstream requirements. Benchmark memory, CPU, disk and startup on both platforms before choosing production sizing.

## 12. Security and public repository rules

No credentials, tokens, private endpoint URLs, account/instance/device IDs, hostnames, IP addresses, internal file paths, private repository contents, user data, operational inventories, screenshots or unredacted logs in this public repository. Workspace names may be referenced at a conceptual level. Use placeholders and secret references only. Store actual deployment configuration and private acceptance evidence separately with restricted access.

Authenticate each external connection independently. Enforce scoped authorization on tasks, tools, artifacts and targets. Apply OS/container permissions at the real execution host; sandboxing a controller does not protect a separate remote computer. Treat external content and tool output as untrusted. Sensitive data must not enter unauthorized model calls or telemetry; define retention and encryption. Protect cancellation/approval ownership; approvals must bind exact operation and proposal. No automatic production changes or paid fallback without policy authorization.

Review public diffs and run secret scanning before publishing. A public design document does not authorize deploying or enabling any service.

## 13. Proposed package layout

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
    policy/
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

This repository can retain the public capability catalog, provider manifests, example configurations and architecture decisions while reusable runtime code may move to a dedicated repository. Final package boundaries are subject to feasibility testing.

## 14. Implementation sequence and evaluation gates

1. **P0 — Contract and inventory:** freeze provisional interfaces, identify existing workspace services and boundaries privately, review current upstream releases/licenses, define the test matrix and public/private documentation split.
2. **P1 — Comparative feasibility:** run equivalent tasks with (A) Pydantic AI/Harness + Temporal, (B) NeMo Fabric + supported harness + Temporal, and (C) NeMo Helix as independent platform. Evaluate free NVIDIA inference and DeepSeek, actual tool calls, interruption/recovery, cancellation, idle overhead, installation ease and custom code. B must prove recovery across harness boundary; C must prove durable semantics rather than merely background job submission. Retain only justified components.
3. **P2 — Portable minimum runtime:** lock selected dependencies, ship one agent and provider registry, MCP tool registration, local CLI/API, Docker Compose profiles, and automated Windows/WSL and Linux compatibility checks.
4. **P3 — Durable lifecycle:** implement only integration gaps for task creation/list/status, heartbeats, cancellation, safe pause/resume, retries, scheduling, approvals, budgets and artifact retrieval. Prove crash recovery and external-effect reconciliation.
5. **P4 — Distributed workers:** integrate authorized Windows and CH adapters, target selection, target-specific permissions, machine/worker liveness and disconnection handling.
6. **P5 — Capability expansion:** register NVIDIA and non-NVIDIA tools, specialized agents, embeddings/reranking, local inference, and optional observability/sandbox components. Validate each independently.
7. **P6 — Reviewed integration and deployment:** additive MCP task catalog, release packaging, rollback plan, private deployment configuration, end-to-end acceptance. No production activation until explicit review and approval.

## 15. Mandatory acceptance criteria

- Same locked core runs on Linux EC2 and Windows/WSL2; fresh install and uninstall/restart procedures are reproducible.
- Switch between compatible hosted/local endpoints without changing agent code; verify actual multi-turn tool calling and quota/budget behavior.
- Register an MCP tool, a non-MCP tool and a specialized agent without changing core runtime logic.
- Submit task, disconnect client, reconnect from a separate authorized client and inspect progress/results.
- Kill/restart worker; durable work recovers or reports a truthful unrecoverable state. Detect unavailable targets and stale heartbeats.
- Cancel queued/running/child tasks and verify task-owned remote process cancellation; reconcile ambiguous effects.
- Pause/resume at supported boundaries and verify approval cannot be bypassed.
- Prevent duplicate external writes on retry; preserve artifacts and audit history.
- Enforce permissions, budgets, concurrency and timeouts; deny unauthorized targets, tools, artifacts and cross-task cancellation.
- Prove existing workspace functionality remains intact through approved integration tests.
- Scan public source, docs and history for secret/private information; keep private operational evidence outside this repository.
- Measure resource usage and document limitations; do not claim production readiness based only on source tests.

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
- [LangGraph](https://github.com/langchain-ai/langgraph)
- [Deep Agents](https://github.com/langchain-ai/deepagents)
- [MCP specification](https://modelcontextprotocol.io/)
- [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)
- [LiteLLM](https://github.com/BerriAI/litellm)
- [Docker Compose](https://docs.docker.com/compose/)
- [OpenTelemetry](https://opentelemetry.io/)

All links are public upstream reference candidates. Product capabilities, availability and integration support must be reconfirmed during P0/P1. No benchmark, deployment, live endpoint acceptance or security certification is claimed by this draft.
