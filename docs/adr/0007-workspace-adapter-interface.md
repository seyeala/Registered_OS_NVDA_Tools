# ADR-0007: Public workspace adapter interface

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP17 says workspace adapters are "private integration work; only the public adapter interface lives here". Windows Workspace and CH Workspace are integration targets, not dependencies of a standalone deployment (architecture plan, section 1). This repository is public, so the interface must say nothing about how those systems work internally.

What the architecture plan asks of a workspace integration:

- **Additive, with existing protections kept** (sections 2 and 11): integrate with the workspaces' own job, artifact, tool and deployment contracts; never bypass their protections; existing namespaces keep their meanings and access rules (section 9).
- **Separate lifecycles, correlated** (section 3): "Workspace-native jobs retain their own lifecycle, with their handles correlated to parent tasks." The task engine owns the task; the artifact backend owns stored results.
- **Governance** (section 2): task ownership, approval boundaries, redaction, idempotency, verified cancellation, auditable results. Cross-task cancellation is denied (section 15, P3).
- **Cancellation** (sections 6 and 10): capabilities declare `cancellation: none | cooperative | verified`; on cancel, "cancel task-owned remote operations using tracked handles, verify termination or enter reconciliation-required, preserve partial results". Never kill unrelated processes. The P3 gate: "Task-owned remote processes verified stopped, or state is reconciliation-required".
- **Recovery** (section 10): idempotency keys and authoritative receipts, so a retried step does not repeat an external effect.
- **States** (section 9): map native states to the small public set; do not build a parallel state machine; `reconciliation-required` is the one addition.
- **Security** (section 12): no hosts, endpoints or credentials in this repository; secrets through `credential_ref`.

Upstream (Pydantic AI DBOS durability page, "Tools with Side Effects"; local copy checked against the pinned versions in ADR-0002): a tool with side effects runs as a DBOS step, and a crash in the middle of that step runs it again, so the external system must also receive an idempotency key, built from `DBOS.workflow_id`, `ctx.run_step` and `ctx.tool_call_id`. Stored step payloads should stay small (about 2 MB). Pydantic AI runs a plain `def` tool in a worker thread (`run_in_executor` in `pydantic_ai/_function_schema.py`, 2.82.0). DBOS cancels a workflow by interrupting it at the start of its next step, and a cancelled workflow runs again only through an explicit resume (DBOS workflow-management docs).

**Pydantic AI already has "workspaces", and they are a different thing.** `pydantic_ai.workspaces` (2.82.0) defines `WorkspaceBackend`: the file and command environment one agent run works in (a local directory, a container or a sandbox, reached through `ctx.workspace`), with `LocalWorkspaceBackend`, `WindowsWorkspaceBackend` (PowerShell subprocesses on the host) and its own `WorkspaceError`. The DBOS durability page records each workspace call as a step. The workspaces in the architecture plan are remote systems that run their own jobs, with their own lifecycle, artifacts and access rules. The runtime starts and follows jobs there; it does not run commands or edit files in them. Driving them through `WorkspaceBackend` would bypass their job contracts, which sections 2 and 11 forbid, so the upstream protocol is not reused. Two lessons are taken from it. Its protocols are "frozen once released: conformance is structural, so adding a member would silently break every existing backend", and the same holds for a `runtime_checkable` protocol here. And its names are taken, so this interface avoids `WorkspaceError`.

## Decision

1. **A new contract module, `contracts/workspace.py`.** It holds a `WorkspaceAdapter` protocol (`runtime_checkable`, so the registry can reject a factory that returns something else), seven Pydantic models, three exception types and two constants:

   | Operation | Returns | Rule |
   |---|---|---|
   | `describe()` | `WorkspaceInfo` | Workspace id, `interface_version`, job kinds. No side effects. |
   | `submit(WorkspaceJobRequest)` | `WorkspaceJobHandle` | Starts the job and returns at once. Same idempotency key and same request: same handle, nothing new started. Same key, different request: `IdempotencyConflictError`. Unknown kind: `WorkspaceAdapterError`. |
   | `jobs(parent_task_id)` | `list[WorkspaceJobHandle]` | Every job the workspace holds for that parent task, in any state, and no other task's. Read-only: never starts, changes or cancels a job. |
   | `status(handle)` | `WorkspaceJobStatus` | `state` is a `TaskState`, mapped from the native status in one function of the adapter; `native_state` keeps the workspace's own word. |
   | `cancel(handle)` | `WorkspaceJobStatus` | Acts on the named job only. Harmless to repeat; a final job is left as it is. `cancelled` only once the workspace confirms the job stopped, else `reconciliation_required`. A non-final job whose kind has `cancellation: none` raises `WorkspaceAdapterError` and runs on. |
   | `artifacts(handle)` | `list[ArtifactRef]` | References to what the job stored so far, in any state; partial results survive a cancel or failure. |

   Models: `WorkspaceProfile`, `WorkspaceJobKind`, `WorkspaceInfo`, `WorkspaceJobRequest`, `WorkspaceJobHandle`, `WorkspaceJobStatus`, `ArtifactRef`. Errors: `WorkspaceAdapterError`, and its subclasses `UnknownJobError` and `IdempotencyConflictError`. Constants: `WORKSPACE_INTERFACE_VERSION = 1` and `FINAL_JOB_STATES` (the states a job does not leave on its own, including `reconciliation_required`).

2. **Why it is shaped so.**
   - **Job states reuse `TaskState`** rather than a second enum, as section 9 asks. Each adapter maps its native statuses in one function, the same rule the engine follows for DBOS statuses.
   - **Every handle names its workspace and parent task.** An operation on a handle whose job does not exist, or belongs to another task or workspace, raises `UnknownJobError`. The two cases are not told apart, so a handle cannot be used to probe for other tasks' jobs.
   - **The idempotency key is required.** A durable engine runs an interrupted step again, and section 10 forbids repeating effects. When the submitting step runs again, resubmitting with the same key returns the handle the crash lost.
   - **`jobs(parent_task_id)` is part of the interface from the start.** Resubmitting recovers a handle only if the submitting step runs again. If the worker dies after the workspace accepted a job but before the step was recorded, and the task is then cancelled, DBOS never runs that step again. The handle is never recorded, and the engine does not know the request needed to resubmit. Calling `submit` on a cancel path would also start the job if it never reached the workspace. Without a read-only lookup, the job would run on untracked and the task would report `cancelled` when section 10 and the P3 gate require `reconciliation_required`. `jobs` lets the cancellation path find every job of the task, recorded or not. It lists by parent task, not by key, because the key includes a tool call id that may not have been recorded either. Adding it later would break every adapter at the `isinstance` check in `create`, which is why it is added now. The parent task id comes from the runtime, never from a model (see the guide's security notes), so the lookup does not let one task see another's jobs.
   - **One error type.** Every failed operation raises `WorkspaceAdapterError` or a subclass, including when the credential cannot be resolved and when the adapter's client library fails. A caller such as the future cancellation path then catches one type and records `reconciliation_required`. The message may name the credential reference, never its value. The name differs from `pydantic_ai.workspaces.WorkspaceError` so that neither import is mistaken for the other.
   - **Cancellation vocabulary comes from section 6**, declared per job kind in `describe()`, so the runtime knows beforehand whether a job can be stopped. `cancel` returns the observed state rather than a promise.
   - **Artifacts are references, not content.** Section 3 makes the artifact backend the owner of stored results, and section 11 keeps the workspaces' access rules. Content is read through the workspace's own artifact interface, so it never passes through workflow payloads.
   - **Synchronous**, like `TaskEngine`. Pydantic AI runs synchronous tools in a worker thread, and DBOS steps wrap synchronous functions, so either consumer can call an adapter.
   - **`WorkspaceProfile` mirrors `ProviderProfile`.** It has `endpoint_env` and `credential_ref` (names and references only), `timeout_seconds`, and `options` for non-secret adapter settings. Its `id` goes into every handle, so it must be stable, like an `MCPToolset` id.
   - **`interface_version`** lets the runtime refuse an adapter built against another version of this interface. Any incompatible change to the protocol bumps it and needs a new ADR.

3. **The plug-in seam is a small registry in `tools/workspaces.py`.** Section 3 of the architecture plan places workspace adapters behind the tool registry, so the registry lives in `tools/` and the import table does not change. `register(name)`, `names()` and `create(profile)` follow the other registries. A profile's `adapter` is a registered name or an import path `pkg.module:factory`, so a private adapter installed beside the runtime plugs in with no edit to this package. That is the same idea as a Python tool's `target`. No adapter ships here. `create` only constructs the adapter; factories must not contact the workspace, and they resolve `credential_ref` when an operation needs the secret. An unknown name, an import path that does not lead to a callable, a factory that fails with `TypeError` or `ValueError`, and a result that is not a `WorkspaceAdapter` all become a `ConfigError`.

4. **Contract tests run against an in-memory fake, which lives only under `tests/workspace/`.** The suite (`test_contract.py`) is parametrised over `AdapterCase`s: the fake's, plus those named by `AGENT_RT_WORKSPACE_CONTRACT_CASES`. A case supplies a job that finishes, a job that runs until cancelled, a second valid input for the finishing kind, and, when the workspace has a kind with `cancellation: none`, a job of that kind. A private adapter runs the same suite, unchanged, from a checkout of this repository. Rules the interface cannot show from outside, such as a resubmit starting nothing in the workspace, are listed in docs/WORKSPACE_ADAPTERS.md for the adapter's author to verify.

5. **Not built here** (each needs a decision of its own):
   - A `workspace` tool kind that exposes adapter operations to agents. It would change `ToolEntry.kind`. The tool would also need the current task id from the engine, because `parent_task_id` must never come from model output. Today the only way to get it is `DBOS.workflow_id`, which `tools/` may not import.
   - The engine cancelling a task's workspace jobs when the task is cancelled (section 10), using its tracked handles and `jobs(parent_task_id)`.
   - Loading profiles from configuration (a `workspaces.yaml` and a `RuntimeConfig` field).
   - Health and liveness reporting (sections 10 and 15, P4) and reading artifact content.

## Consequences

- `contracts` gains one module. It still imports nothing internal except its own `task` module. No import rule changes.
- Seven new models join the WP1 round-trip and rejection test.
- Every adapter must be able to list a task's jobs. A workspace that cannot do so itself needs the adapter to record each job, durably and before the workspace can act on it, which it already needs for idempotency when the workspace cannot deduplicate.
- Nothing in the runtime calls an adapter yet. The interface has been exercised against the fake only, never against a real workspace.
- Private adapters depend on this package and implement the protocol. If the interface changes, they find out from `interface_version`, the registry's `isinstance` check and the contract suite.
- This project is not published to a package index, and the name `agent-runtime` on PyPI belongs to an unrelated project. Private adapters must not resolve it from an index (docs/WORKSPACE_ADAPTERS.md).

## Evidence

`uv run ruff check` and `uv run pytest` pass, offline. The contract suite (17 tests per case) passes against the fake. Deliberately broken copies of the fake were run through the suite via `AGENT_RT_WORKSPACE_CONTRACT_CASES`, and each failed at least one contract test. They covered:

- not idempotent;
- conflict check on kind only, ignoring input;
- ignores the parent task;
- cancels every job;
- cancels a kind whose cancellation is `none`;
- drops partial artifacts on cancel;
- leaks the credential in a `cancel` or `artifacts` error;
- `jobs` lists other tasks' jobs, or drops finished ones;
- lets a `ConfigError` escape when the credential is unset;
- submits without its credential.

The copies are not committed.

The install route was checked offline with throwaway packages and `uv run --offline --with-editable` (uv 0.11.32):

- A package that lists `agent-runtime` in `dependencies` makes uv resolve it from the package index for the overlay environment ("agent-runtime was not found in the cache"), even though the checkout provides it.
- Pinning it with a `[tool.uv.sources]` path source makes uv resolve the runtime's whole dependency tree again, outside the lockfile.
- A package that lists `agent-runtime` only in a dependency group imports this checkout's `agent_runtime`.

PyPI's JSON metadata for `agent-runtime` (version 0.0.1) names the AutoGen developers.
