"""WP7: every CLI command prints JSON, errors included, with the message as the engine or the
config loader wrote it. No worker runs here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_runtime import cli
from tests.conftest import SAMPLE_CONFIG, FakeEngine

runner = CliRunner()


class BrokenEngine(FakeEngine):
    def __init__(self, exc: Exception) -> None:
        super().__init__()
        self.exc = exc

    def status(self, task_id: str):
        raise self.exc


@pytest.fixture(autouse=True)
def sample(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AGENT_RT_CONFIG", str(SAMPLE_CONFIG))


def error_of(*args: str) -> str:
    out = runner.invoke(cli.app, list(args))
    assert out.exit_code == 1, out.output
    return json.loads(out.stdout)["error"]


@pytest.mark.parametrize(
    "exc",
    [KeyError("no task with id 'nope'"), RuntimeError("Failed client connect: refused")],
)
def test_engine_errors_are_json(monkeypatch: pytest.MonkeyPatch, exc: Exception) -> None:
    monkeypatch.setattr(cli.engine, "create", lambda cfg, url: BrokenEngine(exc))
    expected = {
        KeyError: "no task with id 'nope'",  # the closing quote is kept
        RuntimeError: "RuntimeError: Failed client connect: refused",
    }[type(exc)]
    assert error_of("status", "nope") == expected


def test_config_error_keeps_its_closing_quote(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli.engine, "create", lambda cfg, url: FakeEngine())
    error = error_of("create", "--agent", "demo.assistant", "--input", "hi", "--mode", "standard@x")
    assert error == "mode 'standard@x': version must be a whole number, as in 'id@1'"


def test_a_database_no_worker_has_set_up_is_a_json_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """DBOS: a worker creates the system database's tables. Before one has run, a client
    command still prints JSON."""
    monkeypatch.delenv("ENGINE", raising=False)
    monkeypatch.setenv("DBOS_SYSTEM_DATABASE_URL", f"sqlite:///{tmp_path / 'fresh.sqlite'}")
    assert error_of("status", "nope").startswith("OperationalError: ")


def test_set_passes_mode_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--set name=value``: JSON values keep their type, others are text."""
    seen: list[dict] = []

    def create(request, **kwargs):
        seen.append(request.overrides)
        raise KeyError("stop")

    monkeypatch.setattr(cli.engine, "create", lambda cfg, url: FakeEngine())
    monkeypatch.setattr(cli.api, "create", create)
    task = ["create", "--agent", "demo.assistant", "--input", "x", "--mode", "pro"]
    profile = "roles.reviewer.model_profile"
    assert error_of(*task, "--set", "review_rounds=2", "--set", f"{profile}=test/chat") == "stop"
    assert seen == [{"review_rounds": 2, profile: "test/chat"}]
    assert runner.invoke(cli.app, [*task, "--set", "review_rounds"]).exit_code == 2
