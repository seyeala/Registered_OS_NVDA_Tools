"""WP17: behaviour of the in-memory fake that the contract suite cannot see from outside,
and the harness that lets a private adapter join the contract suite."""

from __future__ import annotations

import pytest

from agent_runtime.contracts import (
    ConfigError,
    TaskState,
    WorkspaceAdapterError,
    WorkspaceJobRequest,
)
from agent_runtime.tools import workspaces
from tests.workspace import fake_adapter
from tests.workspace.contract import CASES_ENV, load_cases
from tests.workspace.fake_adapter import TOKEN_ENV, FakeWorkspaceAdapter, map_state


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeWorkspaceAdapter:
    monkeypatch.setenv(TOKEN_ENV, "fake-token-for-tests")
    adapter = workspaces.create(fake_adapter.profile())
    assert isinstance(adapter, FakeWorkspaceAdapter)
    return adapter


def _request(kind: str, key: str = "k1", **input: object) -> WorkspaceJobRequest:
    return WorkspaceJobRequest(parent_task_id="task-1", idempotency_key=key, kind=kind, input=input)


def test_every_native_state_maps_and_unknown_ones_need_reconciliation() -> None:
    assert {map_state(word) for word in fake_adapter.NATIVE_STATES} | {
        TaskState.reconciliation_required
    } == set(TaskState)
    assert map_state("SomethingNew") is TaskState.reconciliation_required


def test_resubmitting_starts_no_second_job(fake: FakeWorkspaceAdapter) -> None:
    first = fake.submit(_request("fake.wait"))
    assert fake.submit(_request("fake.wait")) == first
    assert fake.started == 1


def test_a_job_kind_without_cancellation_refuses_cancel_until_it_ends(
    fake: FakeWorkspaceAdapter,
) -> None:
    handle = fake.submit(_request("fake.echo", text="hi"))
    with pytest.raises(WorkspaceAdapterError, match="cannot be cancelled"):
        fake.cancel(handle)
    assert fake.status(handle).state is TaskState.running
    assert fake.status(handle).state is TaskState.completed
    assert fake.cancel(handle).state is TaskState.completed


def test_a_failed_job_reports_its_error_and_native_state(fake: FakeWorkspaceAdapter) -> None:
    handle = fake.submit(_request("fake.echo", fail=True))
    fake.status(handle)
    final = fake.status(handle)
    assert (final.state, final.native_state, final.error) == (
        TaskState.failed,
        "Error",
        "echo failed as asked",
    )
    assert fake.artifacts(handle) == []


def test_a_cancelled_job_keeps_its_partial_artifact(fake: FakeWorkspaceAdapter) -> None:
    # Makes the contract suite's partial-results check bite for the fake.
    handle = fake.submit(_request("fake.wait"))
    assert fake.artifacts(handle) == []
    fake.status(handle)
    stored = fake.artifacts(handle)
    assert [artifact.name for artifact in stored] == ["progress.txt"]
    assert fake.cancel(handle).state is TaskState.cancelled
    assert fake.artifacts(handle) == stored


def test_an_unset_credential_fails_with_the_variable_name(
    fake: FakeWorkspaceAdapter, monkeypatch: pytest.MonkeyPatch
) -> None:
    handle = fake.submit(_request("fake.wait"))
    monkeypatch.delenv(TOKEN_ENV)
    operations = [
        lambda: fake.submit(_request("fake.wait", key="k2")),
        lambda: fake.jobs("task-1"),
        lambda: fake.status(handle),
        lambda: fake.cancel(handle),
        lambda: fake.artifacts(handle),
    ]
    for operation in operations:
        with pytest.raises(WorkspaceAdapterError, match=TOKEN_ENV) as caught:
            operation()
        assert isinstance(caught.value.__cause__, ConfigError)
    assert fake.started == 1


def test_cases_named_by_the_environment_join_the_suite(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(CASES_ENV, raising=False)
    assert [case.id for case in load_cases()] == ["fake"]
    monkeypatch.setenv(CASES_ENV, f" {fake_adapter.__name__}:contract_cases , ")
    assert [case.id for case in load_cases()] == ["fake", "fake"]
    monkeypatch.setenv(CASES_ENV, "no_colon_here")
    with pytest.raises(ValueError, match="pkg.module:function"):
        load_cases()
