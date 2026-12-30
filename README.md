# Registered_OS_NVDA_Tools

Public planning and capability catalog for a modular, endpoint-agnostic and tool-agnostic autonomous agent runtime.

## The four modes: Single, Pro, Ultra and Ultra-twice

![Single runs one agent. Pro adds planning and review. Ultra checks tool coverage and can repeat the full workflow until two answers agree, with up to three runs. Ultra-twice lets one agent solve the task twice and settles what differs.](docs/figures/nvda-ultra-paths.jpg)

[Full-size figure](docs/figures/nvda-ultra-paths.jpg) · [Editable TikZ source](docs/figures/nvda-ultra-paths.tex) · [Ultra design and voting rules](docs/adr/0012-ultra-mode.md) · [Ultra-twice design](docs/adr/0017-solve-twice.md)

### Benchmark results

![Share of right answers. Hard set: Single 68%, Pro 73%, Ultra 95%, Ultra-twice 85%. General set: Single 63%, Ultra-twice 83%. Coding: Single 15%, Single with a check 15%, Ultra-twice 32%.](docs/figures/benchmark-scores.svg)

Each question ran five times, or three times in the general and coding sets, on NVIDIA Nemotron 3.5 Super VL 120B A12B. Tokens and elapsed time are averages per task, including all attempts for a vote. Times are approximate because runs shared a rate-limited endpoint.

| Mode | Test set | Accuracy | Mean tokens | Mean time |
| --- | --- | ---: | ---: | ---: |
| Single (`standard`) | 20 hard questions | 68% (68/100) | 96,672 | 85 s |
| Pro | 20 hard questions | 73% (73/100) | 82,904 | 198 s |
| Ultra | 20 hard questions | 95% (95/100) | 50,814 | 165 s |
| Ultra-twice | 20 hard questions | 85% (85/100) | 209,581 | mostly waiting |
| Ultra | 3-question subset | 66.7% (10/15) | 50,868 | 181 s |
| Ultra with voting (`vote=auto`) | 3-question subset | 93.3% (14/15) | 102,331 | 428 s |
| Single (`standard`) | 20 general questions | 63% (38/60) | 401,094 | 1,871 s |
| Ultra-twice | 20 general questions | 83% (50/60) | 799,790 | 3,232 s |
| Single (`standard`) | 20 coding tasks | 15% (9/60) | 677,991 | not saved |
| Single + check (`verify`) | 20 coding tasks | 15% (9/60) | 1,927,813 | not saved |
| Ultra-twice | 20 coding tasks | 32% (19/60) | 1,882,572 | not saved |

**Compare modes only within one test set.** The hard questions are long lookups in one made-up database. The general questions are of five kinds: records, rules, logic, and two kinds of tables on the open web. Pro and Ultra have not run on the general ones. A coding task is a small Python project to mend and extend, and counts only if every hidden test passes; Pro and Ultra have not run on these either.

**Which mode for what.** For long lookups Ultra is best: 10 points above Ultra-twice (p = 0.03) for a quarter of the tokens. Ultra-twice beat Single on all three sets: by 17 points on the hard one (p = 0.004), by 20 on the general one (95% interval 7 to 33) and by 17 on the coding tasks (3 to 30), there for almost three times the tokens.

**On coding, solving twice helped and checking did not.** The checking step runs the project's tests and has a second agent look for faults; it scored the same as Single. Ultra-twice was ahead of it by 17 points, which is not shown to be more than chance (-2 to 33). Of the 180 tries 17 reached the limit of 6 hours, 10 of them Ultra-twice's, and count as wrong. Repeated once, they bring the scores to 9, 10 and 21 of 60.

**The scores were measured with larger budgets than those in `config/`.** On the hard set 68 of Single's 100 runs, 4 of Pro's, none of Ultra's and 29 of Ultra-twice's used more than `config/` allows and would have been stopped there. The general set ran with 25 times the token budgets (5,000,000 tokens for Single, 15,000,000 for Ultra-twice). Of each mode's 60 runs, 16 used more than `config/` allows, almost all on web tables. For such tasks, raise the mode's budgets first.

**On web questions alone the evidence is thin.** Ultra-twice got 14 of 15 right and Single 11 of 15, on five questions. Pro and Ultra have no fair web score.

**Voting was tested only on the three questions Ultra missed at least once.** The two rows of the 3-question subset compare the original runs on those questions with a later voting test. In that test, the first attempt alone got 11/15 right, and voting raised the score to 14/15. See the [benchmark report and limitations](bench/results/README.md).

### 3D tasks

![Final pictures of the 12 runs: a DNA double helix, the Parthenon and the solar system, each made by Single, Pro, Ultra and Ultra-twice.](docs/figures/3d-tasks.jpg)

Each mode built three 3D models with Blender: a DNA double helix, the Parthenon and the solar system. It had to look up the real measurements, compute the positions with Python, render a picture and a short animation, check them with the measuring tools and write a report. Each task ran once per mode, on 2026-12-27, with the same model as above.

| Mode | DNA | Parthenon | Solar system | Mean tokens |
| --- | --- | --- | --- | ---: |
| Single (`standard`) | finished | finished, no animation | finished | 3.4 million |
| Pro | finished | failed, out of tokens | finished | 4.5 million |
| Ultra | work done, but marked failed by a bug | finished | finished | 4.7 million |
| Ultra-twice | finished, animation from an earlier version | handed in unfinished | finished | 14.1 million |

**No mode clearly won.** Ultra came closest to finishing all three with a picture and an animation. Pro's failed Parthenon run had made both too, but returned nothing. Pro made the best-looking solar system. Ultra-twice used about four times Single's tokens and was not better.

**No model is fully right.** Ultra's Parthenon has no roof, and in Single's and Pro's the columns stand sideways to the steps. None of the DNA models is good. The agents worked from measurements and never saw their pictures, so such faults went unnoticed.

**These are examples, not a score.** One run per task is too few to rank the modes, and the looks were judged by eye, not by a test. Budgets were raised to 6 million tokens a task, and 18 million for Ultra-twice. The runs also showed faults in this package, which are now fixed: Pro lost its work when its tokens ran out, Ultra failed finished work, and a bracket too many in a long scene got a misleading answer that cost Ultra-twice much of its Parthenon budget. The tasks have not been run again since ([list of faults](bench/web/BUGS.md)).

## Status

All work packages of the [build plan](docs/BUILD_PLAN.md), WP0–WP17, are built: a Python package, `agent_runtime`, that runs agent tasks durably. A client submits a task and gets its id back at once; a separate worker runs it. If the worker is killed, a new worker resumes the task from its last completed step (`scripts/demo_kill_resume.sh`). Models, tools, agents, patterns and modes come from the files in `config/`. Everything listed here has offline tests that need no keys.

- **Temporal engine.** Two durable engines behind one interface: DBOS, the default, and Temporal with `ENGINE=temporal` and `TEMPORAL_ADDRESS` ([ADR-0008](docs/adr/0008-temporal-engine.md); the two are compared in [ADR-0001](docs/adr/0001-p1-two-arm-engine-comparison.md)).
- **Postgres.** DBOS keeps its state in a SQLite file by default, or in Postgres; Docker Compose profiles run the database and a worker ([docs/POSTGRES.md](docs/POSTGRES.md), [ADR-0006](docs/adr/0006-postgres-compose-profiles.md)).
- **NVIDIA retrieval tools.** `nvidia.semantic_search` (an embedding endpoint) and `nvidia.rerank`, tested against a local fake endpoint and enabled after their live check passed on NVIDIA Build ([ADR-0009](docs/adr/0009-nvidia-retrieval-tool-kinds.md), [docs/SMOKE_TEST.md](docs/SMOKE_TEST.md)).
- **Workspace adapter interface.** The public protocol, registry and contract tests for adapters to existing workspaces; the adapters themselves are private and none is included ([docs/WORKSPACE_ADAPTERS.md](docs/WORKSPACE_ADAPTERS.md), [ADR-0007](docs/adr/0007-workspace-adapter-interface.md)).
- **Budgets, time limits and approvals.** A mode's budgets cap the usage of the whole task, a request's `max_minutes` bounds its time, and a call to a tool with `approval: always` waits until someone approves or denies it (`agent-rt approve`), or until the approval timeout denies it ([ADR-0005](docs/adr/0005-budgets-time-limits-and-approvals.md)).
- **Mode evaluation.** Modes `standard@1` (one agent run, enabled), `pro@1` (plan, execute, review; proposed), `ultra@1` and `ultra-twice@1` (both below). `scripts/eval_modes.py` runs a task set under each mode and writes a [table](docs/eval/results-offline.md) and one record per mode in `docs/eval/`; the committed ones are offline runs ([ADR-0004](docs/adr/0004-mode-enabling-needs-a-recorded-run.md)).
- **Web and code tools.** `web.search`, `web.open` and `code.run_python`, which runs an agent's code in a container without network or host files. Off until an operator enables them ([ADR-0013](docs/adr/0013-web-and-code-tools.md)).
- **Media tools.** `media.*` cuts and converts video and sound with ffmpeg, `graphics.*` builds, renders and checks 3D scenes with Blender from a description, and `workspace.status` asks the operator's agent workbench what works. An agent sees one folder and cannot run scripts in either program. An MCP entry can now offer single tools of a server (`only`). Off until an operator enables them ([ADR-0018](docs/adr/0018-media-tools.md)).
- **FEM tools.** `fem.*` solves stress, large stretch and heat problems with an FEA service on the worker's machine that runs NVIDIA Warp and CalculiX. An agent describes a case for one of the service's own tested equations; it cannot add an equation or run a script there. Off until an operator enables them ([ADR-0019](docs/adr/0019-fem-tools.md)).
- **Phononic bands.** `phononic.bands` finds the frequencies and modes of sound and vibration in a crystal, and the gaps where no wave passes, by finite elements with phase-shifted periodic edges. A call gives the type of crystal (1D, 2D or 3D), the unit cell and the materials. The cell may hold any number of parts, solid, fluid or empty, in any place, so hexagonal crystals, coated rods and pillars on plates work too. It counts the modes a second way, so none is left out unseen. Off until an operator enables it ([ADR-0020](docs/adr/0020-phononic-bands.md)).
- **Materials from first principles.** `crystal.find` looks up measured crystals in the [Crystallography Open Database](https://www.crystallography.net/cod/). `dft.material` calculates a crystal with [Quantum ESPRESSO](https://www.quantum-espresso.org): its relaxed cell, density and energy and, if wanted, its elastic constants, electron bands or vibrations. `atoms.relax` relaxes many crystals at once with a trained model and the optimizers of [NVIDIA ALCHEMI](https://github.com/NVIDIA/nvalchemi-toolkit), in seconds but less exactly. A call gives the crystal as tables do; the settings and their checks are done by the tool, and its elastic constants go as they are into `phononic.bands`. Off until an operator enables them ([ADR-0021](docs/adr/0021-crystals-from-first-principles.md)).
- **Endpoints per role, and skills.** A mode can run each role on its own model endpoint, or let a task choose one from a list (`--set roles.reviewer.model_profile=PROVIDER/chat`). An agent can list skills, folders of instructions under `config/skills/` that it reads when needed. Both work in every mode ([ADR-0012](docs/adr/0012-ultra-mode.md)).
- **Mode `ultra`.** `ultra@1` (proposed) plans the tool calls, lets code check that each was made and that paged lists were read to the end, sends the work back for what is missing, and calls a reviewer only when something was flagged. An answer that stays incomplete fails the task instead of being returned. In a benchmark of long lookup questions on one model it got 95 of 100 right, against 68 for `standard` and 73 for `pro`. Voting requires read-only tools and comparable answers. With `--set vote=auto`, Ultra starts a second run if the first made at least `vote_min_calls` tool calls (default 10). If the first two answers differ, Ultra runs the full workflow a third time. If no two answers agree, the task fails ([report](bench/results/README.md), [ADR-0012](docs/adr/0012-ultra-mode.md)).
- **Mode `ultra-twice`.** `ultra-twice@1` (proposed) lets one agent solve a task twice, separately, and sends a third run back to the source for the parts that differ. On 20 questions of five kinds it got 50 of 60 right, against 38 for one agent, for twice the tokens. On the 20 hard lookup questions it got 85 of 100, against 68 for `standard` and 95 for `ultra`, and on 20 coding tasks it solved 19 of 60, against 9 ([report](bench/results/README.md), [ADR-0017](docs/adr/0017-solve-twice.md)).
- **Training data from `ultra`.** Beside each `ultra` task, one plain run of the same agent does the same question, and both are saved in full: tool calls, results and answers. `scripts/export_pairs.py` turns them into fine-tuning sets, keeping only pairs where a known answer or a vote says `ultra` is right. On by default; `--set pair=false` turns it off for a task ([ADR-0014](docs/adr/0014-recorded-pairs.md)).
- **MCP server.** `agent-rt-mcp` offers the CLI's task operations as MCP tools: `agent_task.create`, `status`, `cancel`, `result` and `approve`.

What remains for the repository owner, because it needs keys or a machine this repository does not have:

- **Live provider check (WP9).** Passed on NVIDIA Build on 2026-12-17 ([docs/SMOKE_TEST.md](docs/SMOKE_TEST.md)); DeepSeek not yet run (needs a key).
- **NVIDIA live check (WP16).** Passed on 2026-12-17 with `nvidia/nemotron-3.5-embed-8b` and `nvidia/nemotron-3.5-rerank-8b`; both tools are enabled ([docs/SMOKE_TEST.md](docs/SMOKE_TEST.md)).
- **Real-provider evaluation (WP12).** `pro@1` can be enabled only with a recorded `scripts/eval_modes.py` run on real providers ([ADR-0004](docs/adr/0004-mode-enabling-needs-a-recorded-run.md)). The same run replaces the offline record `standard@1` is allowed for now.
- **WSL2 check (WP14).** The Postgres and Compose steps for Windows with WSL2 are written but not verified ([docs/POSTGRES.md](docs/POSTGRES.md)).

ADR-0001 is Accepted: DBOS is the engine. The other architecture decision records are still Proposed.

## Architectures and sources

The modes and patterns build on published work. They are our own simpler versions, not copies of the papers' systems, so the papers' results do not carry over; what we measured is in the [benchmark report](bench/results/README.md).

| Here | Idea | Source |
|---|---|---|
| `standard` (one agent with tools) | Reason, call a tool, read the result, repeat | Yao et al., [ReAct](https://arxiv.org/abs/2210.03629), 2022 |
| `pro` (plan, execute, review) | Make a plan first, then carry it out | Wang et al., [Plan-and-Solve](https://arxiv.org/abs/2305.04091), 2023 |
| | A second model call judges the answer and sends it back with feedback | Anthropic, [Building effective agents](https://www.anthropic.com/research/building-effective-agents) (evaluator-optimizer), 2024; Madaan et al., [Self-Refine](https://arxiv.org/abs/2303.17651), 2023 |
| `ultra` (plan, work, check by code, review if flagged) | Plan the tool calls before making any | Xu et al., [ReWOO](https://arxiv.org/abs/2305.18323), 2023 |
| | Plan from the tools' catalog, and let code check the work against the plan | Shrestha et al., [Capability-Grounded Agentic Planning](https://arxiv.org/abs/2610.41040), 2026 |
| | A typed plan with light checks instead of a large reviewer on every call | Pandey et al., [Typed Plans, Lightweight Judges](https://arxiv.org/abs/2612.17231), 2026 |
| `ultra-twice` (solve twice, settle what differs) | Let separate solutions correct each other where they differ | Du et al., [Multiagent Debate](https://arxiv.org/abs/2305.14325), 2023 |
| `ultra` with `vote` | Answer several times and keep the answer that agrees most | Wang et al., [Self-Consistency](https://arxiv.org/abs/2203.11171), 2022 |
| Pattern `execute_verify` | A checker verifies the answer, and its findings go back to the agent | Anthropic, as above; Shinn et al., [Reflexion](https://arxiv.org/abs/2303.11366), 2023 |
| File tools (`files.*`) | Small tools made for agents, with feedback after each edit | Yang et al., [SWE-agent](https://arxiv.org/abs/2405.15793), 2024 |
| `context.mask_after` | Replace old tool results with a short placeholder | Lindenbauer et al., [The Complexity Trap](https://arxiv.org/abs/2508.21433), 2025 |
| Skills | Folders of instructions that an agent reads when needed | Anthropic, [Agent Skills](https://www.anthropic.com/engineering/equipping-agents-for-the-real-world-with-agent-skills), 2025 |

Our own parts, without a source we know of: `ultra`'s check that paged lists were read to the end, and the rule that starts a vote only when the first run made many tool calls. The reasons for each design are in [ADR-0011](docs/adr/0011-agentic-flow-architecture.md) and [ADR-0012](docs/adr/0012-ultra-mode.md).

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
