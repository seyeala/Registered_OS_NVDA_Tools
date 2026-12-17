# ADR-0001: P1 compares two durable engines on one harness

**Status:** Accepted (2026-12-17): DBOS is the engine  
**Date:** 2026-12-16

## Context

Plan v0.1 compared three stacks in P1: Pydantic AI + Temporal, NeMo Fabric + a harness + Temporal, and NeMo Helix. An audit against current upstream documentation found that these are not like-for-like:

- NeMo Fabric is a harness-management layer that sits above a harness; its maintained adapters target coding-agent harnesses and its configuration schema is still alpha.
- NeMo Helix is a deployment platform. Its Docker and Kubernetes modes keep an agent container running, which is restart durability rather than replayable durable execution.
- Pydantic AI's durable-execution layer supports several engines, so the engine can change without changing agent code.
- The plan's own sizing for Temporal plus PostgreSQL (2–4 vCPU, 4–8 GiB) conflicts with the goal of running on a small instance. DBOS needs only a database.

## Decision

P1 compares exactly two arms with the same harness and the same agent code:

- **A:** Pydantic AI + DBOS
- **B:** Pydantic AI + Temporal

The reference task, scoring sheet, timebox and decision rule are defined in section 14 of the plan. As of plan v0.3, a one-day spike on arm A runs first; arm B is run only if the spike exposes a gap or before any production use. NeMo Fabric moves to P5 as an optional integration. NeMo Helix is limited to an optional one-day look.

### Outcome (2026-12-17)

**Arm A, Pydantic AI + DBOS, is the engine.** Both arms pass the same engine-parametrised lifecycle and integration tests (see Evidence). A is chosen because it:

- needs only a database (SQLite by default, Postgres for shared use), with no extra server to run, upgrade and back up, which fits the small-instance goal;
- resumed faster after a worker kill in the WP15 measurements (median 5.1 s from kill to the next tool call, against 14.1 s for B);
- has less engine code to maintain (294 against 513 lines of non-comment code, as measured in the Evidence table) and a smaller idle worker (173 against 204 MiB).

`ENGINE` stays `dbos` by default. The Temporal engine (ADR-0008) stays in the repository as a tested alternative and keeps its CI job, so it can be revisited if a gap appears, for example a need for activity retries or Temporal's tooling.

## Consequences

- The comparison isolates one variable (the engine), so the result is interpretable.
- Task states and extended operations are defined after the engine is chosen, not before.
- If neither arm passes the correctness checks, fall back to Hatchet or Restate and repeat the same reference task.

## Evidence

To be completed with a public summary of the P1 reference task (plan section 14); raw logs and deployment details stay private.

### Both arms on one harness (WP15, 2026-12-17)

Arm B now exists: `engine/temporal_engine.py` implements the same `TaskEngine` protocol as `engine/dbos_engine.py`, and `ENGINE` selects one. Agents, tools, patterns, modes, the CLI and the MCP server are the same code for both; ADR-0008 records arm B's design. Both arms pass the same engine tests: `tests/lifecycle` (4 tests) and `tests/integration`, arm A on SQLite, arm B against a local Temporal dev server. All 4 lifecycle tests drive the engine under test. When this comparison was made, `tests/integration` had 55 tests: 34 drove the engine under test and 21 checked configuration, DBOS's state mapping, or the evaluation script with a stub engine, and did not depend on the arm. It has since grown to 61: WP16 added 3 tests that always run on DBOS (`test_nvidia_retrieval_dbos.py`), and the final review added 3 that drive the engine under test, so 37 drive the engine under test, 3 run on DBOS whatever `ENGINE` says, and 21 do not depend on the arm. Both arms still pass them all. This is engineering evidence from the test harness, not the reference task or its scoring sheet.

Measured on one Linux development host (Python 3.12, `pydantic-ai` 2.82.0, `dbos` 3.8.0, `temporalio` 1.38.0, Temporal dev server from the `temporalio/temporal` image: CLI 1.10.2, server 1.32.3).

**Setup and footprint**

| | A: DBOS | B: Temporal |
|---|---|---|
| Server to run | None: a SQLite file, or a Postgres database (ADR-0006) | A Temporal server. Tests use the single-process dev server (192 MB image, in-memory store, about 55 MiB RSS when fresh, about 360 MiB after a few hundred test workflows). A production server with its own database was not measured. |
| Python package | `dbos`: 3.2 MB installed | `temporalio` (13 MB wheel, 48 MB installed, 35 MB of it the Rust core) and `nexus-rpc` |
| Idle worker process (lifecycle config) | 173 MiB RSS | 204 MiB RSS |
| Worker start to "worker ready" (median of 3) | 2.0 s | 2.3 s, until the server lists the new worker among the queue's pollers |
| Engine module | `dbos_engine.py`: 439 lines, 294 without docstrings, comments and blank lines | `temporal_engine.py`: 734 lines, 513 without |

Arm B's module is larger mainly because DBOS gives a synchronous client and a database the client can read, while Temporal's client is async and its server holds the state: B adds an event-loop thread for synchronous callers, a memo-based view of progress and pending approvals, a signal that publishes them, a history read to see whether a wait is already decided, and a readiness check and failure report for the background worker.

**Recovery in the kill test** (`test_kill_and_resume` as it was at WP15: the worker is killed with SIGKILL during the first of three tool calls that each sleep 2 s; a new worker is started at once; median of three runs, spread within 0.2 s)

| | A: DBOS | B: Temporal |
|---|---|---|
| How it recovers | The new worker recovers its pending workflows at launch and runs the interrupted step again. | The server sees the interrupted activity miss its heartbeat (10 s timeout), retries it (1 s backoff) on a live worker, and that worker replays the history. |
| Kill to the next tool call | 5.1 s | 14.1 s |
| Kill to task completed | 9.0 s | 18.2 s |
| Side effects | exactly three counter lines, one run id | exactly three counter lines, one run id |
| Engine tests, wall time (4 lifecycle + 55 integration, before WP16 merged) | 187 s | 122 s (72 s + 50 s) |

The counter file is deduplicated by run id, run step and tool call id, so its three lines show that the tool is idempotent, not that no step ran again. Since the final review the test kills the worker during the second call, after the first has completed, and checks a log of every execution: on both arms the new worker ran only the interrupted call and the last one, so no completed step ran again. The times above were not measured again with the new test.

B's extra recovery time is mostly the heartbeat timeout, a setting (ADR-0008, point 9): shorter recovers sooner but retries activities of a worker that is only stalled. In this test both arms recover on the newly started worker; B would also retry the activity on a worker that was already running, A was tested only with recovery at worker launch.

**Feature parity**

| | A: DBOS | B: Temporal |
|---|---|---|
| Budgets | Task-wide `UsageLimits`; over budget fails naming the limit, usage spent is reported | Same |
| Approvals | Wait recorded, survives restart, not asked twice; decide, deny, timeout, cancel; a decision is final even with no worker running | Same; a decision is seen in the workflow history instead of a workflow attribute |
| Time limit (`max_minutes`) | DBOS workflow timeout, from dequeue, enforced by a worker; a timed-out task's wait stays parked until `cancel()` | Workflow execution timeout, from submission, enforced by the server also with no worker; closes the task at once, wait included (a worker that ran it keeps the closed run in its cache, idle, until it is evicted) |
| Cancel | Reported at once and final; takes effect at the next step; also fails a parked wait | Reported at once and final, also when the deadline passes before a worker acts on it; takes effect at the worker's next activation, which also ends a wait |
| Progress | Workflow events | Workflow memo |
| Status without a worker | Yes (system database) | Yes (`describe` and history) |
| Submit idempotency | Workflow id, kept as long as the database keeps the workflow | Workflow id, kept for the namespace's retention period |
| Side-effecting tools | `checkpoint()` makes a DBOS step | Every tool call is an activity; `checkpoint()` is a no-op |
| Failing tool or provider | The task fails (steps do not retry) | Retried up to 5 attempts, then the task fails |

**Operational notes**

- A needs only a database the application already runs; anyone with access to it can read tasks and resolve waits. B needs a Temporal server (and, in production, its database) to run, upgrade and back up; anyone who may signal workflows in the namespace can resolve waits.
- Changing workflow code under running tasks: A pins `APP_VERSION`; B needs `workflow.patched()`, worker versioning, or a drained queue.
- B keeps closed tasks only for the namespace's retention period, and bounds memo and history sizes; A keeps them until the database is cleaned.
- B's `status()` makes one to three server calls (more for a long history: it reads the history while an approval request is published); A's makes a few database queries.
