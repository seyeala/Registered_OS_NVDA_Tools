# Architecture decision records

One file per decision, numbered in order: `NNNN-short-title.md`.

Each record has: **Status** (proposed, accepted, superseded), **Date**, **Context**, **Decision**, **Consequences**, and **Evidence** (public summary only; private acceptance evidence stays outside this repository).

| ADR | Title | Status |
|---|---|---|
| [0001](0001-p1-two-arm-engine-comparison.md) | P1 compares two durable engines on one harness | Accepted: DBOS |
| [0002](0002-pinned-versions.md) | Pinned dependency versions for the day-one spike | Proposed |
| [0003](0003-runtime-config-in-contracts.md) | `RuntimeConfig` and `ConfigError` live in `contracts` | Proposed |
| [0004](0004-mode-enabling-needs-a-recorded-run.md) | A mode is enabled only with a recorded evaluation run on real models | Proposed |
| [0005](0005-budgets-time-limits-and-approvals.md) | Task time limits and tool approvals in the contracts | Proposed |
| [0006](0006-postgres-compose-profiles.md) | SQLite stays the default; Postgres through Compose profiles | Proposed |
| [0007](0007-workspace-adapter-interface.md) | Public workspace adapter interface | Proposed |
| [0008](0008-temporal-engine.md) | The Temporal engine | Proposed |
| [0009](0009-nvidia-retrieval-tool-kinds.md) | NVIDIA embedding and rerank endpoints as tool kinds | Proposed |
| [0010](0010-extension-seams-as-built.md) | What adding a pattern, engine, tool kind or front end touches | Proposed |
| [0011](0011-agentic-flow-architecture.md) | A layered architecture for long, tool-using agent tasks, and the runtime fixes it needs | Proposed |
| [0012](0012-ultra-mode.md) | Mode `ultra`: a planned, coverage-checked flow, with an endpoint per role and skills | Proposed |
| [0013](0013-web-and-code-tools.md) | Web search, web pages and running code | Proposed |
| [0014](0014-recorded-pairs.md) | Mode `ultra` records pairs of runs as training data | Proposed |
| [0015](0015-data-check.md) | Mode `ultra` checks the data copied from tool results | Proposed |
| [0016](0016-programs-read-pages.md) | Programs read whole pages, and a task keeps what it has | Proposed |
| [0017](0017-solve-twice.md) | Solve twice, settle what differs | Proposed |
| [0018](0018-media-tools.md) | Pictures, video and sound, and single tools of an MCP server | Proposed |
| [0019](0019-fem-tools.md) | Finite element analysis from registered equations | Proposed |
| [0020](0020-phononic-bands.md) | Phononic bands of crystals, in 2D and 3D, of solids and fluids | Proposed |
| [0021](0021-crystals-from-first-principles.md) | Crystals from first principles and from a trained model | Proposed |
