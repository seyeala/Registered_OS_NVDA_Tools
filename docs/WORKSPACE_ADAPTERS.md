# Workspace adapters

A workspace adapter lets the runtime start a job in an existing workspace (for example Windows Workspace or CH Workspace), follow it, cancel it and list what it stored. The workspace keeps the job's lifecycle and its artifacts. The runtime keeps the task and a handle that ties the job to the task.

This repository holds **only the public interface**. Real adapters are private. The design and its reasons are in [ADR-0007](adr/0007-workspace-adapter-interface.md).

| Lives here (public) | Stays private |
|---|---|
| The protocol and models: `src/agent_runtime/contracts/workspace.py` | The adapter package and its client code |
| The registry: `src/agent_runtime/tools/workspaces.py` | Endpoints, hostnames, account or tenant ids, native job names if they are sensitive |
| The contract suite and an in-memory fake: `tests/workspace/` | Credentials, deployment configuration, results of runs against a real workspace |

## The interface

```python
class WorkspaceAdapter(Protocol):
    def describe(self) -> WorkspaceInfo: ...
    def submit(self, request: WorkspaceJobRequest) -> WorkspaceJobHandle: ...
    def status(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus: ...
    def cancel(self, handle: WorkspaceJobHandle) -> WorkspaceJobStatus: ...
    def artifacts(self, handle: WorkspaceJobHandle) -> list[ArtifactRef]: ...
```

All operations are synchronous. An adapter must keep these rules; the contract suite checks each one.

1. **`describe` reports, and changes nothing.** It returns `workspace` (the profile id), `interface_version` (equal to `WORKSPACE_INTERFACE_VERSION`) and the job kinds. Each kind declares `effects` (`read`, `write` or `execute`) and `cancellation` (`none`, `cooperative` or `verified`), using the same words as tool registry entries.
2. **`submit` is idempotent and returns at once.** It does not wait for the job. A request with an idempotency key the adapter has already seen, and the same parent task, kind and input, returns the same handle and starts nothing. The same key with any difference raises `IdempotencyConflictError`. A kind that `describe` does not list raises `WorkspaceError`. Pass the key to the workspace if it can deduplicate; otherwise the adapter must record keys itself, durably.
3. **Handles are correlated and checked.** A handle carries `workspace`, `job_id` (the workspace's own id, opaque to the runtime), `parent_task_id`, `kind` and `idempotency_key`. `status`, `cancel` and `artifacts` raise `UnknownJobError` when the job does not exist, or belongs to another parent task or another workspace, and do not say which.
4. **States are mapped in one place.** Write one function that turns native statuses into `TaskState`, and map an unknown status to `reconciliation_required`. Workspace-side approval or pause becomes `waiting`. `native_state` keeps the workspace's own word for the audit trail.
5. **Cancellation is observed, not assumed.** `cancel` acts on the named job and no other, and it is harmless to repeat. A job in a final state (`FINAL_JOB_STATES`) is left as it is. Report `cancelled` only once the workspace confirms the job stopped. If that cannot be confirmed, report `reconciliation_required`. For a non-final job whose kind has `cancellation: none`, raise `WorkspaceError`.
6. **Artifacts are references.** `artifacts` returns `ArtifactRef`s in any state, including partial results of a failed or cancelled job. A `ref` is opaque and is resolved only through the workspace's own artifact interface, under its access rules. It holds no content and no credential.
7. **Nothing secret comes back.** No credential value may appear in a returned model or in an exception message. Status text from the workspace is untrusted: redact it if it can contain secrets.

The handle is small and JSON-safe, so a durable engine can record it in a step. Keep `input` small too: pass large data by reference.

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

`agent_runtime.tools.workspaces.create(profile)` returns the adapter. It looks `adapter` up in the registry (`register(name)`, `names()`). If the name is not registered and has the form `pkg.module:factory`, it imports the factory from that path, so a private package installed in the same environment plugs in without any change to this repository. No adapter is registered by default. `create` raises `ConfigError` when the name is unknown, the import fails, or the factory returns something that does not implement `WorkspaceAdapter`.

A factory takes the profile and only constructs the adapter. It must not contact the workspace, because adapters may be built at worker start-up before the engine launches. Resolve `credential_ref` with `agent_runtime.config.resolve_secret` when an operation needs the secret, and do not store the value in fields that are logged or serialised.

## Writing a private adapter

```python
# example_adapter/factory.py, in a private package that depends on agent-runtime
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

    # submit / status / cancel / artifacts: call the workspace's own interfaces with
    # resolve_secret(self.profile.credential_ref), keep the rules above.


def make_adapter(profile: WorkspaceProfile) -> ExampleAdapter:
    return ExampleAdapter(profile)
```

`tests/workspace/fake_adapter.py` is a complete, runnable example of the same shape. Its native status words are invented and do not describe any real workspace.

## Running the contract tests against a private adapter

The suite in `tests/workspace/test_contract.py` runs once per `AdapterCase`. A case gives a profile and two jobs the workspace can run:

- `finishing_job`: completes on its own and stores at least one artifact.
- `cancellable_job`: stays unfinished until cancelled. Its kind's cancellation is not `none`.

The two jobs must differ in kind or input. `wait_seconds` and `poll_seconds` bound the polling. `env` sets variables for each test and is meant for fakes only. A real adapter reads its real environment.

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

`AGENT_RT_WORKSPACE_CONTRACT_CASES` takes a comma-separated list of `pkg.module:function` targets. The fake's cases always run as well. Every test uses a fresh parent task id and cancels the jobs it left running, but it does start real jobs: point it at a workspace where that is allowed. Keep the results of such runs with the private evidence, not in this repository.

## Security notes

- **Never commit** endpoints, hostnames, IP addresses, account or tenant ids, internal paths or credentials (AGENTS.md; architecture plan, section 12). Profiles name environment variables (`endpoint_env`) and secret references (`credential_ref`); the values are set at deployment.
- **Authenticate each connection on its own terms.** An adapter uses the credential its profile names. It does not reuse the runtime's or another workspace's identity, and it does not widen what that credential may do.
- **Keep the workspace's protections.** An adapter is additive. It must not bypass the workspace's approvals, read-only modes or access rules. A job waiting for workspace approval is `waiting`, and the adapter never approves it.
- **Ownership comes from the runtime, never from the model.** When adapters are exposed to agents, the runtime must fill in `parent_task_id` itself. The adapter's handle check stops one task from acting on another task's jobs only if that id is real.
- **Idempotency keys must be stable across recovery.** In a durable run, derive them from the task id, the run step and the tool call id, as the Pydantic AI DBOS guide does for side-effecting tools.

## Not built yet

These seams are documented here and in ADR-0007, but not implemented:

- A `workspace` tool kind that exposes `submit`, `status`, `cancel` and `artifacts` to agents. It needs `ToolEntry.kind` extended (a contract change) and a way for tools to learn the current task id from the engine.
- The engine cancelling a task's workspace jobs when the task is cancelled, and recording `reconciliation_required` when termination cannot be confirmed.
- Loading `WorkspaceProfile`s from a `workspaces.yaml` in the config directory.
- Workspace health and liveness, and reading artifact content.
