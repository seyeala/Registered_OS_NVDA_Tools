"""WP15: the parts of the Temporal engine that need no Temporal server.

The engine itself runs against a server in the engine tests (tests/lifecycle and
tests/integration with ``ENGINE=temporal``, see tests/conftest.py).
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic_ai.capabilities import HandleDeferredToolCalls
from pydantic_ai.durable_exec.temporal import TemporalDurability
from temporalio import activity, workflow
from temporalio.exceptions import ApplicationError

from agent_runtime import engine, patterns
from agent_runtime.contracts import ConfigError, RuntimeConfig, TaskState
from agent_runtime.engine import temporal_engine
from agent_runtime.engine.temporal_engine import TemporalEngine, map_state

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("TEMPORAL_ADDRESS", "TEMPORAL_NAMESPACE", "TEMPORAL_TASK_QUEUE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(temporal_engine.APPROVAL_TIMEOUT_ENV, raising=False)


def test_state_mapping() -> None:
    assert map_state("RUNNING", started=False) is TaskState.queued
    assert map_state("RUNNING") is TaskState.running
    assert map_state("RUNNING", awaiting_approval=True) is TaskState.waiting
    # Cancelled as soon as it is requested, before a worker acts on it.
    assert map_state("RUNNING", cancel_requested=True) is TaskState.cancelled
    assert map_state("RUNNING", started=False, cancel_requested=True) is TaskState.cancelled
    assert map_state("RUNNING", cancel_requested=True, awaiting_approval=True) is (
        TaskState.cancelled
    )
    assert map_state("COMPLETED") is TaskState.completed
    assert map_state("COMPLETED", awaiting_approval=True) is TaskState.completed
    assert map_state("FAILED", "UsageLimitExceeded") is TaskState.failed
    assert map_state("FAILED", "RunTimedOut") is TaskState.timed_out
    assert map_state("CANCELED") is TaskState.cancelled
    assert map_state("TIMED_OUT") is TaskState.timed_out  # max_minutes
    for status in ("TERMINATED", "CONTINUED_AS_NEW", "PAUSED", "UNSPECIFIED"):
        assert map_state(status) is TaskState.reconciliation_required


def test_settings_default_to_a_local_dev_server(
    sample_config: RuntimeConfig, clean_env: None
) -> None:
    eng = engine.create(sample_config, "unused", name="temporal")  # connects on first use
    assert isinstance(eng, TemporalEngine)
    assert (eng.address, eng.namespace, eng.task_queue) == (
        "localhost:7233",
        "default",
        "agent_runtime",
    )
    assert eng.approval_timeout == 24 * 60 * 60
    eng.shutdown()  # nothing to release


def test_settings_come_from_the_environment(
    sample_config: RuntimeConfig, clean_env: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ENGINE", "temporal")
    monkeypatch.setenv("TEMPORAL_ADDRESS", "127.0.0.1:7999")
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "agents")
    monkeypatch.setenv("TEMPORAL_TASK_QUEUE", "tasks")
    monkeypatch.setenv(temporal_engine.APPROVAL_TIMEOUT_ENV, "90")
    eng = engine.create(sample_config, "unused")
    assert isinstance(eng, TemporalEngine)
    assert (eng.address, eng.namespace, eng.task_queue) == ("127.0.0.1:7999", "agents", "tasks")
    assert eng.approval_timeout == 90


@pytest.mark.parametrize("raw", ["0", "-1", "inf", "soon"])
def test_bad_approval_timeout_is_a_config_error(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv(temporal_engine.APPROVAL_TIMEOUT_ENV, raw)
    with pytest.raises(ConfigError, match="must be a number of seconds > 0"):
        TemporalEngine(sample_config)


def test_checkpoint_leaves_the_tool_alone(sample_config: RuntimeConfig) -> None:
    """Every tool call already is an activity; the tool needs no wrapper."""

    def tool() -> str:
        return "x"

    assert TemporalEngine(sample_config).checkpoint(tool) is tool


def test_agents_get_durability_and_an_approval_wait(
    sample_config: RuntimeConfig, clean_env: None
) -> None:
    eng = TemporalEngine(sample_config)
    durability, wait = eng.durability_capabilities()
    assert isinstance(durability, TemporalDurability)
    assert isinstance(wait, HandleDeferredToolCalls)
    assert (wait.id, wait.name, wait.timeout) == ("approval", "approval", timedelta(days=1))

    # Registered on the worker by AgentPlugin: the handler runs in the capability's activity.
    agent = patterns.agent_factory(sample_config, eng)("demo.scribe")
    bound = TemporalDurability.from_agent(agent)
    assert bound is not None
    names = {activity._Definition.must_from_callable(fn).name for fn in bound.temporal_activities}
    assert "agent__demo.scribe__capability__approval__ask" in names
    assert "agent__demo.scribe__toolset__demo.save_note__call_tool" in names


def test_one_unsandboxed_workflow_with_a_stable_name() -> None:
    defn = workflow._Definition.from_class(temporal_engine.RunTask)
    assert defn is not None
    assert defn.name == "agent_runtime.run_task"
    assert defn.sandboxed is False
    assert set(defn.signals) == {temporal_engine.APPROVAL_REQUESTED_SIGNAL}


def test_external_event_signal_matches_pydantic_ai() -> None:
    """status() finds decisions in the history by the name of the signal pydantic_ai sends."""
    from pydantic_ai.durable_exec.temporal._external_events import _SIGNAL_NAME

    assert temporal_engine.EXTERNAL_EVENT_SIGNAL == _SIGNAL_NAME


def test_error_text_names_the_error_type() -> None:
    err = ApplicationError("task budget exceeded (tight@1): x", type="UsageLimitExceeded")
    assert temporal_engine._error_text(err) == (
        "UsageLimitExceeded: task budget exceeded (tight@1): x"
    )
    assert temporal_engine._error_text(ValueError("bad")) == "ValueError: bad"


def test_dbos_deployments_do_not_import_temporalio(tmp_path: Path) -> None:
    code = (
        "import sys\n"
        "from agent_runtime import config, engine\n"
        "eng = engine.create(config.load('config'), 'sqlite:///' + sys.argv[1])\n"
        "assert type(eng).__name__ == 'DBOSEngine', eng\n"
        "assert not [m for m in sys.modules if m.split('.')[0] == 'temporalio']\n"
    )
    env = {k: v for k, v in os.environ.items() if k != "ENGINE"}
    proc = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path / "sys.sqlite")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
