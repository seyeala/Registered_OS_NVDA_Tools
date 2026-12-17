"""WP7: the four CLI commands against an in-process worker."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_runtime import engine
from agent_runtime.cli import app
from agent_runtime.contracts import RuntimeConfig
from agent_runtime.engine.dbos_engine import DBOSEngine
from tests.conftest import SAMPLE_CONFIG

runner = CliRunner()


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[DBOSEngine]:
    url = f"sqlite:///{tmp_path / 'sys.sqlite'}"
    monkeypatch.setenv("DBOS_SYSTEM_DATABASE_URL", url)
    monkeypatch.setenv("AGENT_RT_CONFIG", str(SAMPLE_CONFIG))
    eng = engine.create(sample_config, url, name="dbos")
    assert isinstance(eng, DBOSEngine)
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()


def cli(*args: str) -> dict:
    out = runner.invoke(app, list(args))
    assert out.exit_code == 0, out.output
    return json.loads(out.stdout)


def test_create_status_result_cancel(worker: DBOSEngine) -> None:
    created = cli("create", "--agent", "demo.assistant", "--input", "hello there", "--key", "k1")
    task_id = created["task_id"]
    assert created["mode"] == "standard@1"

    deadline = time.monotonic() + 60
    while cli("status", task_id)["state"] != "completed":
        assert time.monotonic() < deadline, "task did not complete"
        time.sleep(0.2)

    result = cli("result", task_id)
    assert result["state"] == "completed"
    assert result["output"]

    # Cancelling a finished task leaves it completed.
    assert cli("cancel", task_id)["state"] == "completed"

    # Same idempotency key -> same task.
    again = cli("create", "--agent", "demo.assistant", "--input", "hello there", "--key", "k1")
    assert again["task_id"] == task_id


def test_unknown_task_is_a_json_error(worker: DBOSEngine) -> None:
    out = runner.invoke(app, ["status", "nope"])
    assert out.exit_code == 1
    assert "no task with id" in json.loads(out.stdout)["error"]


def test_unknown_agent_is_a_json_error(worker: DBOSEngine) -> None:
    out = runner.invoke(app, ["create", "--agent", "ghost", "--input", "x"])
    assert out.exit_code == 1
    assert "unknown agent 'ghost'" in json.loads(out.stdout)["error"]
