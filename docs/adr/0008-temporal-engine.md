# ADR-0008: The Temporal engine

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP15 adds arm B of ADR-0001: `engine/temporal_engine.py` behind the same `TaskEngine` protocol as the DBOS engine, with the same semantics (ADR-0005), and no other module changed for it. WP8's tests must pass with `ENGINE=temporal`.

Checked upstream: the installed `pydantic-ai` 2.82.0 and `temporalio` 1.38.0 source, and the pydantic_ai pages "Durable Execution with Temporal" and "Handle Deferred Tool Calls". docs.temporal.io could not be reached from the build environment, so Temporal behaviour was checked in the SDK source and against a local dev server (`temporalio/temporal`, Temporal CLI 1.10.2, server 1.32.3).

- A `TemporalDurability` capability makes `agent.run()` durable inside a Temporal workflow: model requests, tool calls and MCP calls run as activities whose results the workflow history records. `AgentPlugin(agent)` registers an agent's activities on a worker; `PydanticAIPlugin` on the client sets Pydantic AI's payload converter and the exception types that fail a workflow (`UserError`, `AgentRunError` and others), and workers built from that client inherit it.
- The sandboxed workflow runner re-imports the agent's module, so module state made at setup is not what the workflow sees. The docs recommend `UnsandboxedWorkflowRunner` when registrations are made at setup, or passing the module through.
- `HandleDeferredToolCalls(handler, id=..., timeout=..., name=...)` with a token handler waits durably on Temporal. With an `id`, the handler runs in the activity `agent__<agent>__capability__<id>__ask` on the worker's agent, which the history records. The token is `<workflow id>:<event key>`; `resolve_external_event(client, token, payload)` signals the workflow (`pydantic_ai__external_event`), the first signal for a wait wins, and signalling a workflow that is not running raises `RPCError`. The timeout is a workflow timer; when it fires the calls are denied.
- The default run id is `<workflow run id>:<workflow.uuid4()>` (`get_default_run_id`, replay-safe); `tool_call_id` comes from the recorded model response.
- Every activity heartbeats in the background at half its heartbeat timeout. Only model activities get one by default (30 s); a `heartbeat_timeout` in the base `activity_config` applies to all of them. The default base config is a 60 s start-to-close timeout and Temporal's unlimited retries.
- `workflow.upsert_memo` is a workflow command (replay-safe); `describe()` returns the memo with no worker running. Queries would need a running worker.
- A workflow's `execution_timeout` is enforced by the server. The pydantic_ai page calls it a backstop, because it ends the workflow without recording the agent run's messages.
- Only `FailureError`s (an activity's failure, `ApplicationError`), `asyncio.TimeoutError` and the configured exception types fail a workflow; any other exception fails the workflow *task*, which Temporal retries until the code is fixed.
- `Worker.run()` checks the namespace and then polls; there is no "ready" callback, and a validation failure is raised without being logged. `DescribeTaskQueue` lists a queue's recent pollers by identity, including workers that stopped a short while ago.
- A requested cancellation stays on the closed workflow (`workflow_extended_info.cancel_requested`), also when the server's execution timeout or an operator's termination closed it before a worker acted on the request. A worker keeps a run that the server timed out in its workflow cache until it evicts it (least recently used first, or at shutdown); a run the worker itself ended (completed, failed, cancelled) is evicted at once.

## Decision

1. **One module, imported only when chosen.** `engine/temporal_engine.py` holds `TemporalEngine`, the workflow, the approval handler and `map_state`. The registry's `"temporal"` entry imports it inside the factory, so `ENGINE=dbos` never loads `temporalio` (checked by a unit test). `temporalio` may be imported only in `engine/` (import rule). `engine.create(cfg, database_url)` keeps its signature; Temporal ignores the URL. Settings: `TEMPORAL_ADDRESS` (default `localhost:7233`), `TEMPORAL_NAMESPACE` (`default`), `TEMPORAL_TASK_QUEUE` (`agent_runtime`).

2. **One unsandboxed workflow, `agent_runtime.run_task`.** It takes the ResolvedRun JSON, runs `patterns.execute` with `modes.usage_limits(run)` and returns `{output, usage}`. Task id = workflow id. `@workflow.defn(sandboxed=False)`, because:
   - Agents are built from the config when the worker starts, not at import (they depend on the config directory and the provider registry). The workflow reaches them through the module global `_agent_for`, as on DBOS; a sandbox would re-import the module and see `None`.
   - The alternative, passing `agent_runtime` and everything the agents use (pydantic_ai, model providers, MCP clients) through the sandbox, would leave the sandbox little to guard.
   - Determinism then rests on the code: the workflow does no I/O and reads no clock (`workflow.now()` only), and Temporal still checks on replay that the workflow issues the same commands.

3. **Agents and worker.** `start()` builds every agent with `patterns.agent_factory(config, engine)` and registers each with `AgentPlugin`. `durability_capabilities()` gives each agent `TemporalDurability(activity_config=...)` and an approval wait (point 6). The engine owns one client (`PydanticAIPlugin`) and one asyncio loop in a daemon thread; the synchronous methods run their coroutines there, so the CLI and the MCP server can call them from any thread.
   - `start()` checks the namespace, starts the worker as a task on that loop with an identity of its own, and returns once `DescribeTaskQueue` lists that identity among the queue's workflow pollers: the worker has passed its own checks and polls. If the worker stops first, `start()` raises its error; after 30 s it gives up.
   - A worker that later stops with an error is logged, and `check()` raises it from then on. `engine.serve()` calls `check()` of an engine that has one about once a second, then shuts the engine down and raises, so a dead worker ends the serving process instead of leaving it looking healthy. This is a change to `engine/__init__.py` (inside `engine/`); DBOS has no `check()` and is served as before.
   - `shutdown()` stops the worker, then the loop.

4. **What clients see comes from the memo.** The workflow keeps `progress`, `updated`, the usage of a failed pattern (`usage`) and the pending approval request (`approval`) in its memo; `submit` sets `agent` and `mode`. `status()` is one `describe()`, plus a history read while a request is published (point 6) and the failure of a failed workflow. Progress strings are the DBOS engine's. `map_state` is the one place statuses become `TaskState`:

   | Temporal | Condition | TaskState |
   |---|---|---|
   | any | cancellation requested | cancelled (final, as on DBOS) |
   | RUNNING | no `progress` yet (no worker ran it) | queued |
   | RUNNING | an undecided approval request is published | waiting |
   | RUNNING | otherwise | running |
   | COMPLETED | | completed |
   | FAILED | error type `RunTimedOut` | timed_out |
   | FAILED | otherwise | failed |
   | CANCELED | | cancelled |
   | TIMED_OUT | (`max_minutes`) | timed_out |
   | TERMINATED, CONTINUED_AS_NEW, PAUSED, other | | reconciliation_required |

5. **Submit, time limit, cancel, result.**
   - `submit` starts the workflow with `id_conflict_policy=USE_EXISTING` and `id_reuse_policy=REJECT_DUPLICATE`: the same task id returns the existing task, running or closed.
   - `max_minutes` is the workflow's `execution_timeout`. The server enforces it, also while no worker runs, and it bounds the whole task, approval waits included. It counts from submission; DBOS counts from dequeue. A timer in workflow code would count from the first workflow task and could record the usage spent, but it fires only while a worker runs; the server's timeout needs no workflow code and also holds while workers are down. As on DBOS, no usage is recorded for a task that timed out.
   - `cancel` requests cancellation of a running workflow. The task reports `cancelled` at once (point 4); the worker raises `CancelledError` in the workflow at its next activation, which also ends an approval wait. No `fail_external_event` is needed. As on DBOS, the state is final: `map_state` reports `cancelled` whenever a cancellation was requested, whatever closes the workflow afterwards. Without that, a task cancelled while no worker runs would turn `timed_out` when the server's deadline passes first.
   - A workflow the server times out closes at once, approval wait included: no timer fires and no decision is accepted for it any more. A worker that ran it keeps the closed run in its workflow cache, idle, until it is evicted (at most `max_cached_workflows`, default 1000, runs are cached; least recently used first) or the worker stops. DBOS instead keeps the run's wait parked until `cancel()` (ADR-0005).
   - `result` reads `{output, usage}` of a completed workflow, and the memo's `usage` for a stopped one.

6. **Approvals.** Each agent gets `HandleDeferredToolCalls(ask_for_approval, id="approval", timeout=..., name="approval")` (a subclass that removes the published request once the wait ends).
   - The handler runs in the recorded activity `agent__<agent>__capability__approval__ask`, so a recovered task does not ask again. It signals its own workflow (`agent_rt.approval_requested`) with the pending calls and the token; the workflow's signal handler puts them in the memo and sets the progress. A signal for a token already published, or arriving when no wait is open, is ignored (a retried or stalled attempt). After the wait, workflow code removes the request and sets "approval decided; running".
   - `approve()` checks the decisions as on DBOS, with the same errors, and calls `resolve_external_event`. The signal is in the history as soon as the call returns, so "decided" needs no extra mark: `status()` and `approve()` look in the history for a `pydantic_ai__external_event` signal carrying the request's event key. From then on the calls are not listed, and a second decision fails with "already decided", also while no worker runs. (The signal name is pydantic_ai's private constant; a unit test keeps the two equal.)
   - Approval timeout: `$AGENT_RT_APPROVAL_TIMEOUT_SECONDS`, default one day, as on DBOS.

7. **Errors.** A `UsageLimitExceeded` becomes a new one naming the mode, as on DBOS. Any other exception the workflow code raises that would only fail the workflow task, an input the worker cannot read (`ResolvedRun` validation) included, becomes a non-retryable `ApplicationError` of the same type name, so the task fails as it does on DBOS instead of looking queued while Temporal retries it forever; Temporal's own errors are left alone. Before failing, the workflow records the usage spent. `status().error` is `"<type>: <message>"` of the error, unwrapped from `ActivityError`.

8. **`checkpoint(fn)` returns `fn`.** `TemporalDurability` already runs every tool call as an activity whose result the history records; a recovered workflow replays the result. An activity cut off by a crash runs again with the same serialized `RunContext`, and a replayed workflow draws the same run id, so a tool keyed on `run_id`, `run_step` and `tool_call_id` stays idempotent. `tests/lifecycle/test_kill_resume.py::test_kill_and_resume` now checks that the tool saw one run id before and after recovery (on both engines).

9. **Recovery timing.** Every activity: start-to-close 10 min, heartbeat timeout 10 s (heartbeats every 5 s), at most 5 attempts (backoff from 1 s). The worker's sticky queue timeout is 5 s (default 10 s). A killed worker's activity is retried once it misses its heartbeat. A shorter heartbeat timeout recovers sooner but retries activities whose worker is only stalled (a blocked event loop); bounded attempts make a failing tool or provider fail the task, as on DBOS, but a worker crash costs an attempt too. A shorter sticky timeout recovers sooner; a busy worker misses its cache more often and replays histories.

10. **Tests.** Engine tests run on DBOS by default. With `ENGINE=temporal` and `TEMPORAL_ADDRESS` set, the same tests run on the Temporal engine; the `temporal_scope` fixture registers a fresh namespace per test (as `system_database_url` gives each DBOS test its own database), and worker, CLI and MCP subprocesses inherit it. The few assertions that observe engine internals have a Temporal branch: whether a worker still holds a run (DBOS: its log; Temporal: the workflow is closed and temporalio's workflow cache, a private attribute, no longer has the run), and how a test submits input the worker cannot read (around `submit()`). A CI job starts a dev server (pinned by digest) and runs `tests/lifecycle` and `tests/integration` that way. `tests/unit/test_temporal_engine.py` needs no server and always runs.

## Consequences

- Parity with the DBOS engine for budgets, approvals (wait, decide, deny, timeout, cancel, restart, two waits per run), cancel, progress and idempotent submit; differences:
  - `max_minutes` counts from submission, not dequeue, and a task that times out closes at once on the server, wait included (DBOS leaves a timed-out wait parked until `cancel()`); the worker's cache keeps the closed run until it is evicted.
  - A task cancelled before any worker ran it reports `cancelled` but stays open on the server until a worker picks it up or its deadline passes; it reports `cancelled` either way.
  - Closed workflows are deleted after the namespace's retention period; after that, `status()` raises `KeyError` and the task id can be used again.
  - Any error the pattern raises fails the task. A non-determinism error (code changed under a running task) does not: Temporal retries that workflow task until a compatible worker runs it.
- Changing the workflow code in a way that changes its commands breaks replay of tasks in flight; there is no `APP_VERSION` here. Use `workflow.patched()` or worker versioning, or drain the queue first. Changing `APPROVAL_WAIT` or the activity names breaks recovery of waiting tasks.
- Anyone who may signal workflows in the namespace can resolve a wait (the token is in the history). Protect the namespace like the DBOS system database.
- Memo and history sizes are bounded by the server (pending call arguments are in the memo). Very large tool arguments or results need the payload offloading the pydantic_ai page describes; not built here.
- `status()` reads the history while a request is published, which grows with the task.
- Every activity has the same limits: `ToolEntry.timeout_seconds` is not mapped to a tool activity's timeout (it still sets the MCP read timeout, as on DBOS), nor `ToolEntry.retry` to its retry policy.
- Recovery after a kill takes longer than on DBOS (measured in ADR-0001), mostly the heartbeat timeout.
- `pydantic-ai[dbos,temporal]` installs `temporalio` (and `nexus-rpc`) for every deployment; with `ENGINE=dbos` it is installed but never imported.

## Evidence

- With a local dev server: `ENGINE=temporal TEMPORAL_ADDRESS=... uv run pytest tests/lifecycle` passes all 4 tests (kill and resume with exactly three counter lines and one run id, pro mode, cancel, an approval wait across a restart), and `tests/integration` passed all 55 it had then, 34 of which drove the Temporal engine (the others checked configuration, DBOS's `map_state`, or the evaluation script with a stub engine).
- At the final review, with WP16 merged, `tests/integration` has 61 tests: 37 drive the Temporal engine, 3 (`test_nvidia_retrieval_dbos.py`) always run on DBOS, and 21 do not depend on the engine. All of them and the 4 lifecycle tests pass with `ENGINE=temporal`; the kill test now also shows, from a log of every tool execution, that the new worker runs only the interrupted call and the next one.
- The default suite (`uv run pytest`, DBOS, no server) stays green.
- Measurements are in ADR-0001.
