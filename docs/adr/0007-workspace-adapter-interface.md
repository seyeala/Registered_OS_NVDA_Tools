# ADR-0007: Public workspace adapter interface

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP17 says workspace adapters are "private integration work; only the public adapter interface lives here". Windows Workspace and CH Workspace are integration targets, not dependencies of a standalone deployment (architecture plan, section 1). This repository is public, so the interface must say nothing about how those systems work internally.

What the architecture plan asks of a workspace integration:

- **Additive, with existing protections kept** (sections 2 and 11): integrate with the workspaces' own job, artifact, tool and deployment contracts; never bypass their protections; existing namespaces keep their meanings and access rules (section 9).
- **Separate lifecycles, correlated** (section 3): "Workspace-native jobs retain their own lifecycle, with their handles correlated to parent tasks." The task engine owns the task; the artifact backend owns stored results.
- **Governance** (section 2): task ownership, approval boundaries, redaction, idempotency, verified cancellation, auditable results. Cross-task cancellation is denied (section 15, P3).
- **Cancellation** (sections 6 and 10): capabilities declare `cancellation: none | cooperative | verified`; on cancel, "cancel task-owned remote operations using tracked handles, verify termination or enter reconciliation-required, preserve partial results". Never kill unrelated processes.
- **Recovery** (section 10): idempotency keys and authoritative receipts, so a retried step does not repeat an external effect.
- **States** (section 9): map native states to the small public set; do not build a parallel state machine; `reconciliation-required` is the one addition.
- **Security** (section 12): no hosts, endpoints or credentials in this repository; secrets through `credential_ref`.

Upstream (Pydantic AI DBOS durability page, "Tools with Side Effects"; local copy checked against the pinned versions in ADR-0002): a tool with side effects runs as a DBOS step, and a crash in the middle of that step runs it again, so the external system must also receive an idempotency key, built from `DBOS.workflow_id`, `ctx.run_step` and `ctx.tool_call_id`. Stored step payloads should stay small (about 2 MB). Pydantic AI runs a plain `def` tool in a worker thread (`run_in_executor` in `pydantic_ai/_function_schema.py`, 2.82.0).

## Decision

1. **A new contract module, `contracts/workspace.py`.** It holds a `WorkspaceAdapter` protocol (`runtime_checkable`, so the registry can reject a factory that returns something else), seven Pydantic models, three exception types and two constants:

   | Operation | Returns | Rule |
   |---|---|---|
   | `describe()` | `WorkspaceInfo` | Workspace id, `interface_version`, job kinds. No side effects. |
   | `submit(WorkspaceJobRequest)` | `WorkspaceJobHandle` | Starts the job and returns at once. Same idempotency key and same request: same handle, nothing new started. Same key, different request: `IdempotencyConflictError`. Unknown kind: `WorkspaceError`. |
   | `status(handle)` | `WorkspaceJobStatus` | `state` is a `TaskState`, mapped from the native status in one function of the adapter; `native_state` keeps the workspace's own word. |
   | `cancel(handle)` | `WorkspaceJobStatus` | Acts on the named job only. Harmless to repeat; a final job is left as it is. `cancelled` only once the workspace confirms the job stopped, else `reconciliation_required`. A non-final job whose kind has `cancellation: none` raises `WorkspaceError`. |
   | `artifacts(handle)` | `list[ArtifactRef]` | References to what the job stored so far, in any state. |

   Models: `WorkspaceProfile`, `WorkspaceJobKind`, `WorkspaceInfo`, `WorkspaceJobRequest`, `WorkspaceJobHandle`, `WorkspaceJobStatus`, `ArtifactRef`. Errors: `WorkspaceError`, and its subclasses `UnknownJobError` and `IdempotencyConflictError`. Constants: `WORKSPACE_INTERFACE_VERSION = 1` and `FINAL_JOB_STATES` (the states a job does not leave on its own, including `reconciliation_required`).

2. **Why it is shaped so.**
   - **Job states reuse `TaskState`** rather than a second enum, as section 9 asks. Each adapter maps its native statuses in one function, the same rule the engine follows for DBOS statuses.
   - **Every handle names its workspace and parent task.** An operation on a handle whose job does not exist, or belongs to another task or workspace, raises `UnknownJobError`. The two cases are not told apart, so a handle cannot be used to probe for other tasks' jobs.
   - **The idempotency key is required.** A durable engine runs an interrupted step again, and section 10 forbids repeating effects. Resubmitting with the same key also recovers a handle lost in a crash between submit and the step being recorded, so the interface needs no list-jobs operation.
   - **Cancellation vocabulary comes from section 6**, declared per job kind in `describe()`, so the runtime knows beforehand whether a job can be stopped. `cancel` returns the observed state rather than a promise.
   - **Artifacts are references, not content.** Section 3 makes the artifact backend the owner of stored results, and section 11 keeps the workspaces' access rules. Content is read through the workspace's own artifact interface, so it never passes through workflow payloads.
   - **Synchronous**, like `TaskEngine`. Pydantic AI runs synchronous tools in a worker thread, and DBOS steps wrap synchronous functions, so either consumer can call an adapter.
   - **`WorkspaceProfile` mirrors `ProviderProfile`.** It has `endpoint_env` and `credential_ref` (names and references only), `timeout_seconds`, and `options` for non-secret adapter settings. Its `id` goes into every handle, so it must be stable, like an `MCPToolset` id.
   - **`interface_version`** lets the runtime refuse an adapter built against another version of this interface. Any incompatible change to the protocol bumps it and needs a new ADR.

3. **The plug-in seam is a small registry in `tools/workspaces.py`.** Section 3 of the architecture plan places workspace adapters behind the tool registry, so the registry lives in `tools/` and the import table does not change. `register(name)`, `names()` and `create(profile)` follow the other registries. A profile's `adapter` is a registered name or an import path `pkg.module:factory`, so a private adapter installed beside the runtime plugs in with no edit to this package. That is the same idea as a Python tool's `target`. No adapter ships here. `create` only constructs the adapter; factories must not contact the workspace, and they resolve `credential_ref` when an operation needs the secret.

4. **Contract tests run against an in-memory fake, which lives only under `tests/workspace/`.** The suite (`test_contract.py`) is parametrised over `AdapterCase`s: the fake's, plus those named by `AGENT_RT_WORKSPACE_CONTRACT_CASES`. A private adapter runs the same suite, unchanged, from a checkout of this repository.

5. **Not built here** (each needs a decision of its own):
   - A `workspace` tool kind that exposes adapter operations to agents. It would change `ToolEntry.kind`. The tool would also need the current task id from the engine, because `parent_task_id` must never come from model output. Today the only way to get it is `DBOS.workflow_id`, which `tools/` may not import.
   - The engine cancelling a task's workspace jobs when the task is cancelled (section 10).
   - Loading profiles from configuration (a `workspaces.yaml` and a `RuntimeConfig` field).
   - Health and liveness reporting (sections 10 and 15, P4) and reading artifact content.

## Consequences

- `contracts` gains one module. It still imports nothing internal except its own `task` module. No import rule changes.
- Seven new models join the WP1 round-trip and rejection test.
- Nothing in the runtime calls an adapter yet. The interface has been exercised against the fake only, never against a real workspace.
- Private adapters depend on this package and implement the protocol. If the interface changes, they find out from `interface_version` and the contract suite.

## Evidence

`uv run ruff check` and `uv run pytest` pass, offline. The contract suite passes against the fake. Seven deliberately broken copies of the fake were run through the suite via `AGENT_RT_WORKSPACE_CONTRACT_CASES`, and each one failed at least one contract test (not idempotent, no conflict check, ignores the parent task, cancels every job, leaks the credential in an error, wrong interface version, changes state on a repeated cancel). The broken copies are not committed. The documented `uv run --with-editable <path>` route was checked with a throwaway external package.
