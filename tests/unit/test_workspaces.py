"""WP17: the workspace adapter registry plugs adapters in by name or by import path."""

from __future__ import annotations

import pytest

from agent_runtime.contracts import ConfigError, WorkspaceAdapter
from agent_runtime.tools import workspaces
from tests.workspace import fake_adapter
from tests.workspace.fake_adapter import TOKEN_ENV, FakeWorkspaceAdapter


@pytest.fixture(autouse=True)
def empty_registry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspaces, "_ADAPTERS", {})


def test_no_adapter_ships_with_the_runtime() -> None:
    assert workspaces.names() == []


def test_a_registered_adapter_is_created_by_name() -> None:
    workspaces.register("test.fake")(FakeWorkspaceAdapter)
    assert workspaces.names() == ["test.fake"]
    adapter = workspaces.create(fake_adapter.profile(adapter="test.fake"))
    assert isinstance(adapter, FakeWorkspaceAdapter)
    assert adapter.profile.id == "test.fake-workspace"


def test_an_adapter_is_created_by_import_path_without_registering() -> None:
    adapter = workspaces.create(fake_adapter.profile())
    assert isinstance(adapter, WorkspaceAdapter)
    assert workspaces.names() == []


def test_creating_an_adapter_needs_no_credential(monkeypatch: pytest.MonkeyPatch) -> None:
    # Factories only construct: the secret is resolved when an operation needs it.
    monkeypatch.delenv(TOKEN_ENV, raising=False)
    assert workspaces.create(fake_adapter.profile()).describe().job_kinds


def test_an_unknown_adapter_name_lists_the_registered_ones() -> None:
    workspaces.register("test.fake")(FakeWorkspaceAdapter)
    with pytest.raises(ConfigError, match=r"unknown adapter 'nope'.*\['test.fake'\]"):
        workspaces.create(fake_adapter.profile(adapter="nope"))


@pytest.mark.parametrize(
    "target",
    [
        "tests.workspace.no_such_module:Factory",
        "tests.workspace.fake_adapter:Nope",
        ":Factory",  # an empty module name
    ],
)
def test_a_bad_import_path_is_a_config_error(target: str) -> None:
    with pytest.raises(ConfigError, match="cannot import adapter"):
        workspaces.create(fake_adapter.profile(adapter=target))


def test_an_import_path_to_something_not_callable_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="is a dict, not a factory"):
        workspaces.create(fake_adapter.profile(adapter="tests.workspace.fake_adapter:KINDS"))


@pytest.mark.parametrize(
    "factory",
    [lambda: object(), lambda profile: int(profile.options["port"])],
    ids=["wrong-signature", "bad-options"],
)
def test_a_factory_that_cannot_build_is_a_config_error(factory: object) -> None:
    workspaces.register("test.failing")(factory)  # type: ignore[arg-type]
    profile = fake_adapter.profile(adapter="test.failing", options={"port": "not-a-number"})
    with pytest.raises(ConfigError, match="'test.failing' could not be built"):
        workspaces.create(profile)


def test_a_factory_must_return_a_workspace_adapter() -> None:
    workspaces.register("test.broken")(lambda profile: object())
    with pytest.raises(ConfigError, match="does not implement WorkspaceAdapter"):
        workspaces.create(fake_adapter.profile(adapter="test.broken"))
