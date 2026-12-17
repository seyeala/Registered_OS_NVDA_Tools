# Workspace adapters

A workspace adapter lets the runtime start a job in an existing workspace (for example Windows Workspace or CH Workspace), follow it, find it again, cancel it and list what it stored. The workspace keeps the job's lifecycle and its artifacts. The runtime keeps the task and a handle that ties the job to the task.

This repository holds **only the public interface**. Real adapters are private. The design and its reasons are in [ADR-0007](adr/0007-workspace-adapter-interface.md).

| Lives here (public) | Stays private |
|---|---|
| The protocol and models: `src/agent_runtime/contracts/workspace.py` | The adapter package and its client code |
| The registry: `src/agent_runtime/tools/workspaces.py` | Endpoints, hostnames, account or tenant ids, native job names if they are sensitive |
| The contract suite and an in-memory fake: `tests/workspace/` | Credentials, deployment configuration, results of runs against a real workspace |

**Not to be confused with `pydantic_ai.workspaces`.** Pydantic AI's `WorkspaceBackend` (including `WindowsWorkspaceBackend`) is the file and command environment one agent run works in. The workspaces here are separate systems that run their own jobs. This interface's errors come from `agent_runtime.contracts`, and its base error is `WorkspaceAdapterError`. `pydantic_ai.workspaces.WorkspaceError` is unrelated.

## The interface

```python
class WorkspaceAdapter(Protocol):
    def describe(self) -> WorkspaceInfo: ...
    def submit(self, request: WorkspaceJobRequest) -> WorkspaceJobHandle: ...
    def jobs(self, parent_task_id: str) -> list[WorkspaceJobHandle]: ...
    def status(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus: ...
    def cancel(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus: ...
    def artifacts(self, handle: WorkspaceJobHandle) -> list[ArtifactRef]: ...
```

All operations are synchronous. An adapter must keep these rules. The contract suite checks what it can see through the interface; [the list below](#what-the-contract-suite-checks) says which rules only you can verify.

1. **`describe` reports, and changes nothing.** It returns `workspace` (the profile id), `interface_version` (equal to `WORKSPACE_INTERFACE_VERSION`) and the job kinds. Each kind declares `effects` (`read`, `write` or `execute`) and `cancellation` (`none`, `cooperative` or `verified`), using the same words as tool registry entries.
2. **`submit` is idempotent and returns at once.** It does not wait for the job. A request with an idempotency key the adapter has already seen, and the same parent task, kind and input, returns the same handle and starts nothing. The same key with any difference raises `IdempotencyConflictError`. A kind that `describe` does not list raises `WorkspaceAdapterError`. Pass the key to the workspace if it can deduplicate. Otherwise the adapter must record keys itself, durably.
3. **`jobs` finds a task's jobs and starts nothing.** `jobs(parent_task_id)` returns the handle of every job the workspace holds for that parent task, in any state, finished ones included, and no other task's. It is how the runtime reaches a job whose handle was never recorded, for example when a worker died inside the submitting step and the task was then cancelled. If the workspace cannot list jobs by parent task, record each job (its key, parent task and job id) durably before the workspace can act on it.
4. **Handles are correlated and checked.** A handle carries `workspace`, `job_id` (the workspace's own id, opaque to the runtime), `parent_task_id`, `kind` and `idempotency_key`. `status`, `cancel` and `artifacts` raise `UnknownJobError` when the job does not exist, or belongs to another parent task or another workspace, and do not say which.
5. **States are mapped in one place.** Write one function that turns native statuses into `TaskState`, and map an unknown status to `reconciliation_required`. Workspace-side approval or pause becomes `waiting`. `native_state` keeps the workspace's own word for the audit trail.
6. **Cancellation is observed, not assumed.** `cancel` acts on the named job and no other, and it is harmless to repeat. A job in a final state (`FINAL_JOB_STATES`) is left as it is. Report `cancelled` only once the workspace confirms the job stopped. If that cannot be confirmed, report `reconciliation_required`. For a non-final job whose kind has `cancellation: none`, raise `WorkspaceAdapterError` and leave the job running.
7. **Artifacts are references.** `artifacts` returns `ArtifactRef`s in any state, including partial results of a failed or cancelled job. A `ref` is opaque and is resolved only through the workspace's own artifact interface, under its access rules. It holds no content and no credential.
8. **Failures raise one type.** Every operation that fails raises `WorkspaceAdapterError` or a subclass. That includes a credential that cannot be resolved (catch the `ConfigError` from `resolve_secret` and re-raise it, naming the reference, never the value) and errors from your client library (chain them with `raise ... from exc`).
9. **Nothing secret comes back.** No credential value may appear in a returned model or in an exception message. Status text from the workspace is untrusted: redact it if it can contain secrets.

The handle is small and JSON-safe, so a durable engine can record it in a step. Keep `input` small too: pass large data by reference.

## What the contract suite checks

`tests/workspace/test_contract.py` checks, for each case:

- `describe`: the profile id, the interface version, unique kind names, the declared cancellation of the case's jobs.
- Handles correlated to the request, and the same handle for the same key and request.
- `IdempotencyConflictError` when a key is reused with another kind, another input of the same kind, or another parent task.
- `WorkspaceAdapterError` for an unknown kind.
- A job that completes and lists at least one artifact.
- `jobs` lists exactly the task's jobs, keeps listing them once final, and shows none of another task's.
- `UnknownJobError` from `status`, `cancel` and `artifacts` for a handle of another task, another workspace or a missing job, with the real job left untouched.
- `cancel` stops the named job only, keeps partial artifacts stored before the cancel, is harmless to repeat, and leaves a finished job as it is.
- `cancel` of an unfinished job whose kind has `cancellation: none` raises `WorkspaceAdapterError`, and the job still completes.
- The credential value appears in no result and in no error from `submit`, `status`, `cancel` or `artifacts`.
- With the credential unset, `submit` raises `WorkspaceAdapterError` and starts nothing.

What the suite cannot see through the interface, and you must verify against the workspace yourself:

- A resubmit and a `jobs` call start nothing in the workspace. The suite sees only that no second handle appears.
- Your idempotency and job records survive a restart of the adapter's process.
- Your state table covers every native status, unknown ones map to `reconciliation_required`, and workspace approval or pause maps to `waiting`.
- `cancelled` is reported only after the workspace confirms termination.
- Partial results the workspace stores during a run are listed. The suite checks this only if the cancellable job has stored something by the time it is cancelled.
- Errors from your client library are wrapped, and workspace status text is redacted.
- The factory contacts nothing.

## Plugging an adapter in

An adapter is built from a `WorkspaceProfile`:

```yaml
# illustrative; profiles are not loaded from configuration yet (see "Not built yet")
id: workspace.example            # unique and stable: written into every handle
adapter: example_adapter.factory:make_adapter   # a registered name, or pkg.module:factory
endpoint_env: EXAMPLE_WORKSPACE_URL             # the variable's name, never the URL
credential_ref: env://EXAMPLE_WORKSPACE_TOKEN   # never the secret
timeout_seconds: 60
options: {}                                     # non-secret adapter settings only
```

`agent_runtime.tools.workspaces.create(profile)` returns the adapter. It looks `adapter` up in the registry (`register(name)`, `names()`). If the name is not registered and has the form `pkg.module:factory`, it imports the factory from that path, so a private package installed in the same environment plugs in without any change to this repository. No adapter is registered by default.

`create` raises `ConfigError` in four cases:

- The name is unknown.
- The import path does not lead to a callable.
- The factory fails with `TypeError` or `ValueError`.
- The result does not implement `WorkspaceAdapter`.

A factory takes the profile and only constructs the adapter. It must not contact the workspace, because adapters may be built at worker start-up before the engine launches. Resolve `credential_ref` with `agent_runtime.config.resolve_secret` when an operation needs the secret, and do not store the value in fields that are logged or serialised.

## Writing a private adapter

Keep `agent-runtime` out of the package's `dependencies`: the environment the adapter is installed into provides it. List it only in a dependency group for your own development, pinned to this repository with a source, so no resolver ever looks it up on a package index (see [Security notes](#security-notes)):

```toml
# pyproject.toml of the private package
[project]
name = "example-adapter"
dependencies = []          # your client libraries only, never "agent-runtime"

[dependency-groups]
dev = ["agent-runtime"]

[tool.uv.sources]
agent-runtime = { path = "../agent-runtime-checkout", editable = true }  # or a pinned git source
```

```python
# example_adapter/factory.py
from agent_runtime.config import resolve_secret
from agent_runtime.contracts import (
    WORKSPACE_INTERFACE_VERSION, TaskState, WorkspaceInfo, WorkspaceJobKind, WorkspaceProfile,
)

NATIVE_STATES: dict[str, TaskState] = {}  # the workspace's status words -> TaskState


def map_state(native: str) -> TaskState:
    return NATIVE_STATES.get(native, TaskState.reconciliation_required)


class ExampleAdapter:
    def __init__(self, profile: WorkspaceProfile) -> None:
        self.profile = profile  # no I/O here

    def describe(self) -> WorkspaceInfo:
        return WorkspaceInfo(
            workspace=self.profile.id,
            interface_version=WORKSPACE_INTERFACE_VERSION,
            job_kinds=[WorkspaceJobKind(name="KIND", effects="read", cancellation="verified")],
        )

    # submit / jobs / status / cancel / artifacts: call the workspace's own interfaces with
    # resolve_secret(self.profile.credential_ref), raise WorkspaceAdapterError on failure,
    # and keep the rules above.


def make_adapter(profile: WorkspaceProfile) -> ExampleAdapter:
    return ExampleAdapter(profile)
```

`tests/workspace/fake_adapter.py` is a complete, runnable example of the same shape. Its native status words are invented and do not describe any real workspace.

## Running the contract tests against a private adapter

The suite in `tests/workspace/test_contract.py` runs once per `AdapterCase`. A case gives a profile and the jobs to run:

- `finishing_job`: completes on its own and stores at least one artifact.
- `cancellable_job`: stays unfinished until cancelled. Its kind's cancellation is not `none`. If it has stored a partial artifact by the time the suite cancels it, the suite checks that the artifact is kept. It must differ from `finishing_job` in kind or input.
- `variant_input`: another valid input for `finishing_job`'s kind. Reusing a key with it must be a conflict.
- `uncancellable_job`: a job of a kind whose cancellation is `none`, unfinished right after submit, that then completes on its own. It is required when `describe` lists such a kind, and is otherwise left as `None`.

`wait_seconds` and `poll_seconds` bound the polling. `env` sets variables for each test and is meant for fakes only. A real adapter reads its real environment.

In the private package, add a function that returns the cases. It runs inside this repository's test session, so it can import the harness:

```python
# example_adapter/contract_cases.py
def cases():
    from agent_runtime.contracts import WorkspaceProfile
    from tests.workspace.contract import AdapterCase, JobSpec

    return [
        AdapterCase(
            id="example",
            profile=WorkspaceProfile(
                id="workspace.example",
                adapter="example_adapter.factory:make_adapter",
                endpoint_env="EXAMPLE_WORKSPACE_URL",
                credential_ref="env://EXAMPLE_WORKSPACE_TOKEN",
            ),
            finishing_job=JobSpec(kind="KIND_THAT_FINISHES", input={"param": "value"}),
            cancellable_job=JobSpec(kind="KIND_THAT_RUNS_UNTIL_CANCELLED"),
            variant_input={"param": "another value"},
            uncancellable_job=None,  # or a JobSpec, if a kind has cancellation "none"
            wait_seconds=300,
            poll_seconds=5,
        )
    ]
```

Then, from a checkout of this repository, with the private variables set in your shell (never in a committed file):

```bash
AGENT_RT_WORKSPACE_CONTRACT_CASES=example_adapter.contract_cases:cases \
  uv run --with-editable PATH/TO/PRIVATE/ADAPTER pytest tests/workspace
```

`uv run --with-editable` installs the private package, and the dependencies it lists, into a separate overlay environment resolved from your package index. That overlay does not see that this checkout already provides `agent-runtime`. That is why the package must not list `agent-runtime` in `dependencies`: uv would fetch the unrelated PyPI project of that name. A path source would not help either: uv would resolve the runtime's whole dependency tree again, outside this repository's lockfile. With the layout above, the suite runs against this checkout's `agent_runtime` and its locked dependencies.

`AGENT_RT_WORKSPACE_CONTRACT_CASES` takes a comma-separated list of `pkg.module:function` targets. The fake's cases always run as well. Every test uses a fresh parent task id and cancels the jobs it left running, but it does start real jobs, and one test unsets the credential variable inside the test process while it runs. Point it at a workspace where that is allowed. Keep the results of such runs with the private evidence, not in this repository.

## Security notes

- **Never commit** endpoints, hostnames, IP addresses, account or tenant ids, internal paths or credentials (AGENTS.md; architecture plan, section 12). Profiles name environment variables (`endpoint_env`) and secret references (`credential_ref`); the values are set at deployment.
- **Never resolve `agent-runtime` from a package index.** This project is not published, and the name `agent-runtime` on PyPI belongs to an unrelated project. A requirement on it without a pinned path or git source installs that project instead: a dependency-confusion risk. Pin it as shown above, or leave it to the environment.
- **Authenticate each connection on its own terms.** An adapter uses the credential its profile names. It does not reuse the runtime's or another workspace's identity, and it does not widen what that credential may do.
- **Keep the workspace's protections.** An adapter is additive. It must not bypass the workspace's approvals, read-only modes or access rules. A job waiting for workspace approval is `waiting`, and the adapter never approves it.
- **Ownership comes from the runtime, never from the model.** When adapters are exposed to agents, the runtime must fill in `parent_task_id` itself, for `submit` and for `jobs`. The adapter's handle check stops one task from acting on another task's jobs only if that id is real. `jobs` is for the runtime's own use, such as cancellation and reconciliation.
- **Idempotency keys must be stable across recovery.** In a durable run, derive them from the task id, the run step and the tool call id, as the Pydantic AI DBOS guide does for side-effecting tools.

## Not built yet

These seams are documented here and in ADR-0007, but not implemented:

- A `workspace` tool kind that exposes `submit`, `status`, `cancel` and `artifacts` to agents. It needs `ToolEntry.kind` extended (a contract change) and a way for tools to learn the current task id from the engine.
- The engine cancelling a task's workspace jobs when the task is cancelled, found through its tracked handles and `jobs(parent_task_id)`, and recording `reconciliation_required` when termination cannot be confirmed.
- Loading `WorkspaceProfile`s from a `workspaces.yaml` in the config directory.
- Workspace health and liveness, and reading artifact content.
