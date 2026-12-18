"""WP7: the four CLI commands against an in-process worker. WP13: the approve command."""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from typer.testing import CliRunner

from agent_runtime import engine
from agent_runtime.cli import app
from agent_runtime.contracts import RuntimeConfig, TaskEngine
from agent_runtime.demo.tools import NOTES_ENV
from tests.conftest import ENGINE_UNDER_TEST, SAMPLE_CONFIG, engine_class

runner = CliRunner()


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, system_database_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TaskEngine]:
    monkeypatch.setenv("DBOS_SYSTEM_DATABASE_URL", system_database_url)
    monkeypatch.setenv("AGENT_RT_CONFIG", str(SAMPLE_CONFIG))
    eng = engine.create(sample_config, system_database_url, name=ENGINE_UNDER_TEST)
    assert isinstance(eng, engine_class())
    eng.start()
    try:
        yield eng
    finally:
        eng.shutdown()  # type: ignore[attr-defined]


def cli(*args: str) -> dict:
    out = runner.invoke(app, list(args))
    assert out.exit_code == 0, out.output
    return json.loads(out.stdout)


def test_create_status_result_cancel(worker: TaskEngine) -> None:
    created = cli("create", "--agent", "demo.assistant", "--input", "hello there", "--key", "k1")
    task_id = created["task_id"]
    assert created["mode"] == "standard@1"

    wait_for(task_id, "completed")

    result = cli("result", task_id)
    assert result["state"] == "completed"
    assert result["output"]

    # Cancelling a finished task leaves it completed.
    assert cli("cancel", task_id)["state"] == "completed"

    # Same idempotency key -> same task.
    again = cli("create", "--agent", "demo.assistant", "--input", "hello there", "--key", "k1")
    assert again["task_id"] == task_id


def test_unknown_task_is_a_json_error(worker: TaskEngine) -> None:
    out = runner.invoke(app, ["status", "nope"])
    assert out.exit_code == 1
    assert "no task with id" in json.loads(out.stdout)["error"]


def test_unknown_agent_is_a_json_error(worker: TaskEngine) -> None:
    out = runner.invoke(app, ["create", "--agent", "ghost", "--input", "x"])
    assert out.exit_code == 1
    assert "unknown agent 'ghost'" in json.loads(out.stdout)["error"]


def test_approve_a_waiting_task(
    worker: TaskEngine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP13: demo.scribe's save_note needs approval; approve it from the CLI."""
    notes = tmp_path / "notes.txt"
    monkeypatch.setenv(NOTES_ENV, str(notes))
    task_id = cli("create", "--agent", "demo.scribe", "--input", "note something")["task_id"]

    status = wait_for(task_id, "waiting")
    [pending] = status["pending_approvals"]
    assert pending["tool_name"] == "save_note"
    assert not notes.exists()  # nothing written before the approval
    call_id = pending["tool_call_id"]

    for args, error in [
        (["ghost", "--approve", call_id], "no task with id 'ghost'"),
        ([task_id, "--approve", "nope"], "has no pending tool call 'nope'"),
        ([task_id], "undecided: ["),
        ([task_id, "--approve", call_id, "--deny", call_id], "both approved and denied"),
        ([task_id, "--approve", call_id, "--answer", "yes"], "not for an answer"),  # WP23
    ]:
        out = runner.invoke(app, ["approve", *args])
        assert out.exit_code == 1, out.output
        assert error in json.loads(out.stdout)["error"]

    approved = cli("approve", task_id, "--approve", call_id)
    assert approved["task_id"] == task_id
    wait_for(task_id, "completed")
    assert len(notes.read_text().splitlines()) == 1

    out = runner.invoke(app, ["approve", task_id, "--approve", call_id])
    assert out.exit_code == 1
    assert "is not waiting for an approval (state: completed)" in json.loads(out.stdout)["error"]


FINAL_STATES = {"completed", "failed", "cancelled", "timed_out", "reconciliation_required"}


def wait_for(task_id: str, state: str) -> dict:
    """Poll until the task is in ``state``; fail at once, with its status, if it ends in another
    state."""
    deadline = time.monotonic() + 60
    while (status := cli("status", task_id))["state"] != state:
        assert status["state"] not in FINAL_STATES, f"task ended before {state}: {status}"
        assert time.monotonic() < deadline, f"task did not reach {state}: {status}"
        time.sleep(0.2)
    return status
