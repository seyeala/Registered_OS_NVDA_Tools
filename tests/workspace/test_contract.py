"""WP17: the contract every WorkspaceAdapter must pass, run once per ``AdapterCase``.

Here it runs against the in-memory fake. A private adapter runs the same tests by naming its
cases in ``$AGENT_RT_WORKSPACE_CONTRACT_CASES`` (see contract.py). The tests use only the
public interface and a fresh parent task id each, so they can run against a shared workspace.
What the interface cannot show (for example that a resubmit starts nothing in the workspace)
is listed in docs/WORKSPACE_ADAPTERS.md for the adapter's author to verify.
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
    WorkspaceAdapterError,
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
    assert case.variant_input != finishing.input, "variant_input must differ from the input"
    key = f"{jobs.parent_task_id}:reused"
    jobs.submit(finishing, key=key)
    other_kind = cancellable
    other_input = JobSpec(kind=finishing.kind, input=case.variant_input)
    for other in [other_kind, other_input]:
        with pytest.raises(IdempotencyConflictError):
            jobs.submit(other, key=key)
    with pytest.raises(IdempotencyConflictError):
        jobs.submit(finishing, key=key, parent_task_id=f"other-{uuid.uuid4()}")


def test_an_unknown_job_kind_is_rejected(jobs: Jobs) -> None:
    with pytest.raises(WorkspaceAdapterError):
        jobs.submit(JobSpec(kind=f"contract.no-such-kind-{uuid.uuid4().hex}"))


def test_jobs_lists_the_parent_tasks_jobs_and_no_others(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    assert adapter.jobs(jobs.parent_task_id) == []
    finishing = jobs.submit(case.finishing_job)
    cancellable = jobs.submit(case.cancellable_job)
    other_task = f"other-{uuid.uuid4()}"
    stranger = jobs.submit(case.cancellable_job, parent_task_id=other_task)

    def listed() -> list[WorkspaceJobHandle]:
        handles = adapter.jobs(jobs.parent_task_id)
        assert len(handles) == 2, handles
        assert finishing in handles and cancellable in handles
        return handles

    listed()
    assert adapter.jobs(other_task) == [stranger]
    # Final jobs stay listed, and listing starts nothing.
    wait_until_final(adapter, finishing, case)
    adapter.cancel(cancellable)
    wait_until_final(adapter, cancellable, case)
    for handle in listed():
        assert WorkspaceJobHandle.model_validate_json(handle.model_dump_json()) == handle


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
    adapter.status(target)
    stored = adapter.artifacts(target)
    assert adapter.cancel(target).handle == target
    assert wait_until_final(adapter, target, case).state in CANCELLED
    assert adapter.status(bystander).state not in FINAL_JOB_STATES
    kept = adapter.artifacts(target)
    lost = [artifact for artifact in stored if artifact not in kept]
    assert not lost, "partial results stored before the cancel must be kept"


def test_cancel_is_harmless_to_repeat(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    handle = jobs.submit(case.cancellable_job)
    adapter.cancel(handle)
    settled = wait_until_final(adapter, handle, case)
    assert adapter.cancel(handle).state is settled.state


def test_a_kind_without_cancellation_refuses_cancel_and_runs_on(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs
) -> None:
    kinds = {kind.name: kind for kind in adapter.describe().job_kinds}
    if case.uncancellable_job is None:
        none_kinds = sorted(name for name, kind in kinds.items() if kind.cancellation == "none")
        assert not none_kinds, f"kinds {none_kinds} have cancellation 'none': set uncancellable_job"
        return
    assert kinds[case.uncancellable_job.kind].cancellation == "none"
    handle = jobs.submit(case.uncancellable_job)
    with pytest.raises(WorkspaceAdapterError) as caught:
        adapter.cancel(handle)
    assert not isinstance(caught.value, UnknownJobError)
    assert wait_until_final(adapter, handle, case).state is TaskState.completed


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
    failures: list[Callable[[], object]] = []
    if case.uncancellable_job is not None:
        uncancellable = jobs.submit(case.uncancellable_job)
        failures.append(lambda: adapter.cancel(uncancellable))  # refused while unfinished
        texts.append(uncancellable.model_dump_json())
    finishing = jobs.submit(case.finishing_job)
    cancellable = jobs.submit(case.cancellable_job)
    forged = finishing.model_copy(update={"parent_task_id": f"other-{uuid.uuid4()}"})
    failures += [
        lambda: jobs.submit(JobSpec(kind=f"contract.no-such-kind-{uuid.uuid4().hex}")),
        lambda: jobs.submit(case.cancellable_job, key=finishing.idempotency_key),
        lambda: adapter.status(forged),
        lambda: adapter.cancel(forged),
        lambda: adapter.artifacts(forged),
    ]
    for fail in failures:
        with pytest.raises(WorkspaceAdapterError) as caught:
            fail()
        texts.append(str(caught.value))
    texts += [finishing.model_dump_json(), adapter.status(cancellable).model_dump_json()]
    texts.append(adapter.cancel(cancellable).model_dump_json())
    texts.append(wait_until_final(adapter, finishing, case).model_dump_json())
    texts += [a.model_dump_json() for a in adapter.artifacts(finishing)]
    texts += [a.model_dump_json() for a in adapter.artifacts(cancellable)]
    texts += [h.model_dump_json() for h in adapter.jobs(jobs.parent_task_id)]
    if secret:
        leaked = [text for text in texts if secret in text]
        assert not leaked, "a credential value appeared in an adapter result or error"


def test_an_unavailable_credential_is_an_adapter_error_and_starts_nothing(
    case: AdapterCase, adapter: WorkspaceAdapter, jobs: Jobs, monkeypatch: pytest.MonkeyPatch
) -> None:
    ref = case.profile.credential_ref
    if not ref:
        pytest.skip("the profile names no credential")
    scheme, _, name = ref.partition("://")
    assert scheme == "env", "credential_ref supports only env://NAME"
    with monkeypatch.context() as patch:
        patch.delenv(name, raising=False)
        cold = workspaces.create(case.profile)  # a fresh adapter: nothing cached
        with pytest.raises(WorkspaceAdapterError) as caught:
            cold.submit(jobs.request(case.finishing_job))
    assert not isinstance(caught.value, UnknownJobError | IdempotencyConflictError)
    assert adapter.jobs(jobs.parent_task_id) == []
