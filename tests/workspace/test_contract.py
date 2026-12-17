"""WP17: the contract every WorkspaceAdapter must pass, run once per ``AdapterCase``.

Here it runs against the in-memory fake. A private adapter runs the same tests by naming its
cases in ``$AGENT_RT_WORKSPACE_CONTRACT_CASES`` (see contract.py). The tests use only the
public interface and a fresh parent task id each, so they can run against a shared workspace.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterator

import pytest

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import (
    FINAL_JOB_STATES,
    WORKSPACE_INTERFACE_VERSION,
    ArtifactRef,
    IdempotencyConflictError,
    TaskState,
    UnknownJobError,
    WorkspaceAdapter,
    WorkspaceError,
    WorkspaceInfo,
    WorkspaceJobHandle,
    WorkspaceJobStatus,
)
from agent_runtime.tools import workspaces
from tests.workspace.contract import (
    AdapterCase,
    Jobs,
    JobSpec,
    jobs_for,
    load_cases,
    wait_until_final,
)

CANCELLED = {TaskState.cancelled, TaskState.reconciliation_required}


@pytest.fixture(params=load_cases(), ids=lambda case: case.id)
def case(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> AdapterCase:
    for name, value in request.param.env.items():
        monkeypatch.setenv(name, value)
    return request.param


@pytest.fixture
def adapter(case: AdapterCase) -> WorkspaceAdapter:
    return workspaces.create(case.profile)


@pytest.fixture
def jobs(adapter: WorkspaceAdapter) -> Iterator[Jobs]:
    yield from jobs_for(adapter)


def test_adapter_is_built_from_its_profile(adapter: WorkspaceAdapter) -> None:
    assert isinstance(adapter, WorkspaceAdapter)


def test_describe_lists_the_contract_jobs(case: AdapterCase, adapter: WorkspaceAdapter) -> None:
    info = adapter.describe()
    assert info.workspace == case.profile.id
    assert info.interface_version == WORKSPACE_INTERFACE_VERSION
    kinds = {kind.name: kind for kind in info.job_kinds}
    assert len(kinds) == len(info.job_kinds), "job kind names must be unique"
    assert case.finishing_job.kind in kinds
    assert kinds[case.cancellable_job.kind].cancellation != "none"
    assert WorkspaceInfo.model_validate_json(info.model_dump_json()) == info


def test_submit_returns_a_handle_correlated_to_the_parent_task(
    case: AdapterCase, jobs: Jobs
) -> None:
    request = jobs.request(case.finishing_job)
    handle = jobs.adapter.submit(request)
    jobs.handles.append(handle)
    assert handle.workspace == case.profile.id
    assert handle.parent_task_id == request.parent_task_id
    assert handle.kind == request.kind
    assert handle.idempotency_key == request.idempotency_key
    assert handle.job_id
    assert WorkspaceJobHandle.model_validate_json(handle.model_dump_json()) == handle


def test_submit_with_the_same_key_returns_the_same_job(case: AdapterCase, jobs: Jobs) -> None:
    key = f"{jobs.parent_task_id}:same"
    first = jobs.submit(case.cancellable_job, key=key)
    again = jobs.submit(case.cancellable_job, key=key)
    assert again == first


def test_reusing_a_key_for_another_request_is_a_conflict(case: AdapterCase, jobs: Jobs) -> None:
    finishing, cancellable = case.finishing_job, case.cancellable_job
    assert (finishing.kind, finishing.input) != (cancellable.kind, cancellable.input)
    key = f"{jobs.parent_task_id}:reused"
    jobs.submit(finishing, key=key)
    with pytest.raises(IdempotencyConflictError):
        jobs.submit(cancellable, key=key)
    with pytest.raises(IdempotencyConflictError):
        jobs.submit(finishing, key=key, parent_task_id=f"other-{uuid.uuid4()}")


def test_an_unknown_job_kind_is_rejected(jobs: Jobs) -> None:
    with pytest.raises(WorkspaceError):
        jobs.submit(JobSpec(kind=f"contract.no-such-kind-{uuid.uuid4().hex}"))


def test_a_finishing_job_completes_and_lists_its_artifacts(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    handle = jobs.submit(case.finishing_job)
    first = adapter.status(handle)
    assert first.handle == handle
    assert first.native_state
    final = wait_until_final(adapter, handle, case)
    assert final.state is TaskState.completed, final.error
    assert WorkspaceJobStatus.model_validate_json(final.model_dump_json()) == final
    artifacts = adapter.artifacts(handle)
    assert artifacts, "the finishing job must store at least one artifact"
    for artifact in artifacts:
        assert artifact.ref and artifact.name
        assert ArtifactRef.model_validate_json(artifact.model_dump_json()) == artifact


@pytest.mark.parametrize("operation", ["status", "cancel", "artifacts"])
def test_handles_of_other_tasks_and_workspaces_are_rejected(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs, operation: str
) -> None:
    handle = jobs.submit(case.cancellable_job)
    forged = [
        handle.model_copy(update={"parent_task_id": f"other-{uuid.uuid4()}"}),
        handle.model_copy(update={"workspace": f"other-{uuid.uuid4()}"}),
        handle.model_copy(update={"job_id": f"no-such-job-{uuid.uuid4().hex}"}),
    ]
    call: Callable[[WorkspaceJobHandle], object] = getattr(adapter, operation)
    for other in forged:
        with pytest.raises(UnknownJobError):
            call(other)
    # Cross-task cancellation is denied: the real job is untouched.
    assert adapter.status(handle).state not in FINAL_JOB_STATES


def test_cancel_stops_the_named_job_and_no_other(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    target = jobs.submit(case.cancellable_job)
    bystander = jobs.submit(case.cancellable_job)
    assert target != bystander
    assert adapter.cancel(target).handle == target
    assert wait_until_final(adapter, target, case).state in CANCELLED
    assert adapter.status(bystander).state not in FINAL_JOB_STATES
    assert isinstance(adapter.artifacts(target), list)  # partial results stay readable


def test_cancel_is_harmless_to_repeat(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    handle = jobs.submit(case.cancellable_job)
    adapter.cancel(handle)
    settled = wait_until_final(adapter, handle, case)
    assert adapter.cancel(handle).state is settled.state


def test_cancel_leaves_a_finished_job_as_it_is(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    handle = jobs.submit(case.finishing_job)
    assert wait_until_final(adapter, handle, case).state is TaskState.completed
    assert adapter.cancel(handle).state is TaskState.completed
    assert adapter.status(handle).state is TaskState.completed


def test_no_credential_appears_in_results_or_errors(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    ref = case.profile.credential_ref
    secret = resolve_secret(ref) if ref else None
    texts = [adapter.describe().model_dump_json()]
    finishing = jobs.submit(case.finishing_job)
    cancellable = jobs.submit(case.cancellable_job)
    texts += [finishing.model_dump_json(), adapter.status(cancellable).model_dump_json()]
    texts.append(adapter.cancel(cancellable).model_dump_json())
    texts.append(wait_until_final(adapter, finishing, case).model_dump_json())
    texts += [a.model_dump_json() for a in adapter.artifacts(finishing)]
    failures: list[Callable[[], object]] = [
        lambda: jobs.submit(JobSpec(kind=f"contract.no-such-kind-{uuid.uuid4().hex}")),
        lambda: jobs.submit(case.cancellable_job, key=finishing.idempotency_key),
        lambda: adapter.status(finishing.model_copy(update={"parent_task_id": "other"})),
    ]
    for fail in failures:
        with pytest.raises(WorkspaceError) as caught:
            fail()
        texts.append(str(caught.value))
    if secret:
        leaked = [text for text in texts if secret in text]
        assert not leaked, "a credential value appeared in an adapter result or error"
