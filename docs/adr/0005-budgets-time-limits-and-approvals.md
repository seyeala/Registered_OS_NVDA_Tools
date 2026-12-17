# ADR-0005: Task time limits and tool approvals in the contracts

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP13 adds three things to a task:

1. **Budgets.** `ModeDef.budgets` becomes pydantic_ai `UsageLimits` for the whole task. This needs no contract change: `budgets` already exists as `dict[str, float]`, and its keys are now checked against the `UsageLimits` field names when the configuration loads and when a mode is resolved.
2. **A time limit.** `TaskRequest.max_minutes` already exists, but `ResolvedRun`, the only thing the engine receives, did not carry it.
3. **Tool approvals.** A tool with `approval: always` must not run until someone approves the call. The task must report `waiting` with the pending calls, a client must be able to approve or deny them, and the wait must survive a worker restart without asking twice. `TaskEngine` had no method for that, and `TaskStatus` had no field for the pending calls.

Checked upstream (installed `pydantic-ai` 2.82.0 and `dbos` 3.8.0 source, and the pydantic_ai docs on deferred tools, `HandleDeferredToolCalls` and durable execution with DBOS):

- `FunctionToolset(..., requires_approval=True)` and `AbstractToolset.approval_required()` (an `ApprovalRequiredToolset`) defer calls for approval. `DBOSDurability` still wraps the `MCPToolset` inside the wrapper (`WrapperToolset.visit_and_replace`).
- `HandleDeferredToolCalls(handler, timeout=..., name=...)` with a handler that takes a resume token waits durably on DBOS: a recorded step derives the token (`<workflow id>:<event key>`), a recorded step runs the handler, then the workflow waits in `DBOS.recv` with a `DBOS.sleep` timeout. `resolve_external_event(token, payload, client=DBOSClient(...))` and `fail_external_event(...)` end the wait from another process. On timeout, pending approvals are denied and the model is told so.
- DBOS lets a step set a workflow event ("Any workflow or step can call `DBOS.set_event`").
- Open-source DBOS keeps a workflow that waits in `recv` in `PENDING`; `SUSPENDED` is not used.
- `EnqueueOptions["workflow_timeout"]` (seconds) gives a workflow a deadline that starts at dequeue. A background sweep, about once a second, cancels workflows past their deadline (`CANCELLED`, with `completed_at` at or after `workflow_deadline_epoch_ms`). A user cancellation before the deadline records an earlier `completed_at`. The deadline comes from the dequeuing worker's clock; `completed_at` (sweep or user cancellation) from the system database's clock (`now()` on Postgres).
- `resolve_external_event` and `fail_external_event` send with the wait's topic as idempotency key: only the first message for a wait is stored, later ones are dropped without an error.
- A wait (`DBOS.recv`) checks that its workflow is not cancelled before it starts, and the request is published in the step before it. DBOS does not wake a wait when it cancels the workflow.
- Workflow attributes (`DBOSClient.update_workflow_attributes(..., merge=True)`) can be written from a client and are returned by `list_workflows`, on SQLite and Postgres.

## Decision

Contract changes:

- `ResolvedRun.max_minutes: int | None = None`, copied from `TaskRequest.max_minutes` by `modes.resolve`, which rejects values below 1.
- `PendingApproval` (`tool_call_id`, `tool_name`, `args`) and `TaskStatus.pending_approvals: list[PendingApproval] = []`, set while the task is `waiting`.
- `TaskEngine.approve(task_id, decisions: Mapping[str, bool]) -> None`: `True` approves a call, `False` denies it. It raises `KeyError` for an unknown task, like the other methods, and the new `ApprovalError` when the task is not waiting for an approval (also once its pending calls are decided), when a call id is not pending, or when a pending call is left undecided.

All new fields have defaults, so existing data and callers stay valid. `api.approve`, the CLI command `agent-rt approve TASK_ID --approve ID ... --deny ID ...` and the MCP tool `agent_task.approve` are thin layers over `TaskEngine.approve`.

Engine design (`engine/dbos_engine.py`):

- **Time limit: the DBOS workflow timeout.** `max_minutes` becomes the task's `workflow_timeout`. It bounds the whole task (every agent of the pattern and every approval wait), is enforced by DBOS rather than by workflow code (no clock in the workflow), and survives restarts. `map_state` remains the only place that maps DBOS statuses: `CANCELLED` at, after or up to `DEADLINE_SLACK_MS` (2 s) before the deadline is `timed_out`; earlier, `cancelled`. The slack is there because the deadline and the cancellation time come from different clocks (worker and database); without it, a database clock a few milliseconds behind would report some timeouts as `cancelled`. Per-run pydantic_ai timeouts were not used: they bound one agent run, not the task.
- **Approvals: one durable wait per agent.** `durability_capabilities()` gives every agent a `HandleDeferredToolCalls` with a token handler. The handler runs in the recorded `.ask` step and publishes the pending calls and the token as the workflow event `approval`; after the wait, workflow code clears it. A `PENDING` workflow with that event set, and not yet decided, is `waiting`. A recovered task replays the recorded step, so it does not ask again. The token stays on the engine's side; status shows only tool names, arguments and call ids.
- **A decision is final.** `approve()` sends the decision, then records the wait's token in the workflow attribute `agent_rt_approval_decided`. From then on status no longer lists the wait's calls (the task shows `running` until a worker picks the decision up), and another `approve()` for that wait fails with `ApprovalError` ("already decided"), also while no worker runs. Without the mark, a second, contradicting decision would be accepted and silently dropped (see the idempotency key above). The mark names one wait, so a later wait of the same run is listed and decided normally.
- **Approval timeout:** `$AGENT_RT_APPROVAL_TIMEOUT_SECONDS`, default one day. Then the calls are denied and the run continues.
- **Cancelling a task** also fails a wait it has published (`fail_external_event`), so the worker does not hold the cancelled run until the approval timeout. `cancel()` cancels the workflow first and reads the request after: a run that has not started waiting cannot start any more, and one that has published its request is seen. This also ends the wait of a task that timed out while it waited.
- **`approval: policy`** is treated as `never` until a policy engine exists.
- `APP_VERSION` stays `"1"`: a task in flight from before this change never deferred a call, so it replays the same steps.

## Consequences

- Clients can see and decide approvals without access to tokens or DBOS.
- Anyone with access to the system database can resolve a wait; protect it like the rest of the task data.
- A time limit acts at the next step boundary: a model request or tool call that is running finishes first. A task that times out while waiting for an approval reports `timed_out` at once, but its worker coroutine stays parked until the approval timeout, or until someone calls `cancel()` on the task (its state stays `timed_out`).
- `timed_out` versus `cancelled` assumes the workers' and the database's clocks agree to within 2 s. A user cancellation in the last 2 s before the deadline reports `timed_out`.
- Approvals are not yet bound to the exact proposal the approver saw. A decision binds the task's current wait and its tool call ids. If a wait ends without `approve()` (approval timeout or cancellation) and the model then repeats a call under the same tool call id with other arguments, a decision made on the earlier status applies to the new call. Most providers draw a new id for every call; `TestModel` and some OpenAI-compatible servers do not. Binding a decision to its proposal needs an opaque wait id in `TaskStatus` that `approve` must echo, which is a further contract change.
- Two clients that decide the same wait at the same moment can both pass the check; the first message stored wins and the other is dropped.
- Usage spent so far is reported for a task whose pattern failed (for example over budget), but not for a cancelled or timed-out task: after cancellation the workflow can record nothing more.
- If the WP13 approval step names (`APPROVAL_WAIT`) change, tasks that are waiting at the time cannot be recovered; bump `APP_VERSION` then.

## Evidence

- The pydantic_ai DBOS durable-execution docs state in one place that token handlers raise `UserError` on DBOS "until a DBOS waiter lands (#13200)", and in the newer section "Waiting for approvals and answers" that they work. The installed 2.82.0 source has the DBOS waiter, and a spike plus `tests/integration/test_budgets_and_approvals.py` show approve, deny, timeout and cancel round trips on DBOS.
- `tests/lifecycle/test_kill_resume.py::test_waiting_task_survives_restart`: a worker killed while a task waits is replaced; the task is still `waiting`, the handler was called once, and the tool runs once after approval.
- `tests/integration/test_budgets_and_approvals.py`: over-budget tasks fail naming the limit; `max_minutes` ends a task `timed_out`, a cancel before the deadline `cancelled`. A decision made while no worker runs takes the calls out of status at once, a second decision fails, and a new worker acts on the first. A run that waits twice lists only the current wait's call. A wait that ends by timeout is withdrawn while the run goes on. `cancel()` ends the wait of a task that timed out while waiting.
- `tests/integration/test_cli.py` and `tests/integration/test_mcp_server.py` cover `agent-rt approve` and `agent_task.approve`; `tests/unit/test_contracts.py` round-trips the new models.
- The tests above pass on SQLite and, with `AGENT_RT_TEST_DATABASE_URL` pointing at a local Postgres 16, on Postgres.
