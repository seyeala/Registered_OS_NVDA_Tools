# Registered_OS_NVDA_Tools

Public planning and capability catalog for a modular, endpoint-agnostic and tool-agnostic autonomous agent runtime.

## Status

All work packages of the [build plan](docs/BUILD_PLAN.md), WP0–WP17, are built: a Python package, `agent_runtime`, that runs agent tasks durably. A client submits a task and gets its id back at once; a separate worker runs it. If the worker is killed, a new worker resumes the task from its last completed step (`scripts/demo_kill_resume.sh`). Models, tools, agents, patterns and modes come from the files in `config/`. Everything listed here has offline tests that need no keys.

- **Temporal engine.** Two durable engines behind one interface: DBOS, the default, and Temporal with `ENGINE=temporal` and `TEMPORAL_ADDRESS` ([ADR-0008](docs/adr/0008-temporal-engine.md); the two are compared in [ADR-0001](docs/adr/0001-p1-two-arm-engine-comparison.md)).
- **Postgres.** DBOS keeps its state in a SQLite file by default, or in Postgres; Docker Compose profiles run the database and a worker ([docs/POSTGRES.md](docs/POSTGRES.md), [ADR-0006](docs/adr/0006-postgres-compose-profiles.md)).
- **NVIDIA retrieval tools.** `nvidia.semantic_search` (an embedding endpoint) and `nvidia.rerank`, tested against a local fake endpoint; they stay `status: tested`, not loaded, until their live check is recorded ([ADR-0009](docs/adr/0009-nvidia-retrieval-tool-kinds.md), [docs/SMOKE_TEST.md](docs/SMOKE_TEST.md)).
- **Workspace adapter interface.** The public protocol, registry and contract tests for adapters to existing workspaces; the adapters themselves are private and none is included ([docs/WORKSPACE_ADAPTERS.md](docs/WORKSPACE_ADAPTERS.md), [ADR-0007](docs/adr/0007-workspace-adapter-interface.md)).
- **Budgets, time limits and approvals.** A mode's budgets cap the usage of the whole task, a request's `max_minutes` bounds its time, and a call to a tool with `approval: always` waits until someone approves or denies it (`agent-rt approve`), or until the approval timeout denies it ([ADR-0005](docs/adr/0005-budgets-time-limits-and-approvals.md)).
- **Mode evaluation.** Two modes: `standard@1` (one agent run, enabled) and `pro@1` (plan, execute, review; proposed). `scripts/eval_modes.py` runs a task set under each mode and writes a [table](docs/eval/results-offline.md) and one record per mode in `docs/eval/`; the committed ones are offline runs ([ADR-0004](docs/adr/0004-mode-enabling-needs-a-recorded-run.md)).
- **MCP server.** `agent-rt-mcp` offers the CLI's task operations as MCP tools: `agent_task.create`, `status`, `cancel`, `result` and `approve`.

What remains for the repository owner, because it needs keys or a machine this repository does not have:

- **Live provider check (WP9).** Run `scripts/smoke_live.py` against NVIDIA Build and DeepSeek and record pass or fail in [docs/SMOKE_TEST.md](docs/SMOKE_TEST.md). Written, not run.
- **NVIDIA live check (WP16).** Run `scripts/smoke_nvidia_retrieval.py`, record the result in [docs/SMOKE_TEST.md](docs/SMOKE_TEST.md), then set the two `nvidia.*` tool entries to `enabled`. Written, not run.
- **Real-provider evaluation (WP12).** `pro@1` can be enabled only with a recorded `scripts/eval_modes.py` run on real providers ([ADR-0004](docs/adr/0004-mode-enabling-needs-a-recorded-run.md)). The same run replaces the offline record `standard@1` is allowed for now.
- **WSL2 check (WP14).** The Postgres and Compose steps for Windows with WSL2 are written but not verified ([docs/POSTGRES.md](docs/POSTGRES.md)).

ADR-0001 is Accepted: DBOS is the engine. The other architecture decision records are still Proposed.

## Quick start

Needs [uv](https://docs.astral.sh/uv/). Everything below runs offline on the scripted `test` model.

```bash
uv sync
uv run pytest
```

Run a worker and submit a task from another terminal (both use `./config` and `./agent_runtime.sqlite` by default; see `.env.example`). Start the worker first: it creates the system database's tables.

```bash
uv run agent-rt worker
```

```bash
uv run agent-rt create --agent demo.assistant --input "hello"
uv run agent-rt status <task_id>
uv run agent-rt result <task_id>
uv run agent-rt approve <task_id> --approve <tool_call_id>   # a task in state waiting
```

The same operations as MCP tools, over stdio: `uv run agent-rt-mcp`. On Temporal instead of DBOS: set `ENGINE=temporal` and `TEMPORAL_ADDRESS` for the worker and the clients.

Kill-and-resume demo:

```bash
./scripts/demo_kill_resume.sh
```

## Design documents

- [Provisional agent runtime and capability registration plan](docs/PROVISIONAL_AGENT_RUNTIME_PLAN.md) — architecture, NVIDIA and non-NVIDIA tools, model endpoints, task lifecycle, deployment profiles, security and implementation roadmap. Current revision: v0.4.
- [Build plan](docs/BUILD_PLAN.md) — work packages, module contracts and acceptance tests for building the runtime. Start here to build.
- [AGENTS.md](AGENTS.md) — rules for coding agents.
- [Architecture decision records](docs/adr/README.md) — one file per decision.
- [Postgres and Docker Compose](docs/POSTGRES.md) — running on Postgres, with or without Compose.
- [Workspace adapters](docs/WORKSPACE_ADAPTERS.md) — the public adapter interface and its contract tests.
- [Live checks](docs/SMOKE_TEST.md) — the manual provider and NVIDIA retrieval checks and their results.
- [Mode evaluation](docs/eval/results-offline.md) — the table from `scripts/eval_modes.py`; one record per mode sits next to it.

The plan is a draft and may change following evaluation and testing. No deployment or operational readiness is implied. Keep credentials, private endpoints, operational details and private acceptance evidence outside this public repository.
