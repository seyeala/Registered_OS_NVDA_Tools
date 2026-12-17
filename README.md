# Registered_OS_NVDA_Tools

Public planning and capability catalog for a modular, endpoint-agnostic and tool-agnostic autonomous agent runtime.

## Status

The day-one spike (BUILD_PLAN WP0–WP9) is built: a Python package, `agent_runtime`, that runs agent tasks durably on Pydantic AI + DBOS with a SQLite system database. A task survives the worker being killed and resumes from its last completed step (`scripts/demo_kill_resume.sh`). The live provider check (WP9) is written but has not been run; see [docs/SMOKE_TEST.md](docs/SMOKE_TEST.md).

## Quick start

Needs [uv](https://docs.astral.sh/uv/). Everything below runs offline on the scripted `test` model.

```bash
uv sync
uv run pytest
```

Run a worker and submit a task from another terminal (both use `./config` and `./agent_runtime.sqlite` by default; see `.env.example`):

```bash
uv run agent-rt worker
```

```bash
uv run agent-rt create --agent demo.assistant --input "hello"
uv run agent-rt status <task_id>
uv run agent-rt result <task_id>
```

Kill-and-resume demo:

```bash
./scripts/demo_kill_resume.sh
```

## Design documents

- [Provisional agent runtime and capability registration plan](docs/PROVISIONAL_AGENT_RUNTIME_PLAN.md) — architecture, NVIDIA and non-NVIDIA tools, model endpoints, task lifecycle, deployment profiles, security and implementation roadmap. Current revision: v0.4.
- [Build plan](docs/BUILD_PLAN.md) — work packages, module contracts and acceptance tests for building the runtime. Start here to build.
- [AGENTS.md](AGENTS.md) — rules for coding agents.
- [Architecture decision records](docs/adr/README.md) — one file per decision.

The plan is a draft and may change following evaluation and testing. No deployment or operational readiness is implied. Keep credentials, private endpoints, operational details and private acceptance evidence outside this public repository.
