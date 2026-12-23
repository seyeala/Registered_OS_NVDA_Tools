"""WP8: a task survives SIGKILL of its worker, and no completed step runs again.

The worker runs as a subprocess; this test process is the client. A FunctionModel agent
calls a checkpointed, idempotent tool three times. The worker is killed during the second
call, after the first has completed; a new worker recovers the task and finishes it. The
interrupted call runs again (recovery repeats an unfinished step), the completed one does not.

Two files record the tool's calls. The counter file has one line per step, keyed so that a
step that runs again adds none: it shows the tool is idempotent. The execution log has one
line per execution, with the worker's pid: it shows which steps ran again, and where.

WP13: a task waiting for an approval survives SIGKILL too, and is not asked again.

The system database is a SQLite file, or a fresh Postgres database when
``$AGENT_RT_TEST_DATABASE_URL`` is set (see the ``system_database_url`` fixture). With
``ENGINE=temporal`` the same tests run on the Temporal engine, each in a fresh namespace on the
server at ``$TEMPORAL_ADDRESS`` (the ``temporal_scope`` fixture).
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from agent_runtime import api, config, engine
from agent_runtime.contracts import (
    PendingApproval,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskState,
)
from tests.conftest import ENGINE_UNDER_TEST

ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path(__file__).resolve().parent / "config"


class Env:
    def __init__(self, tmp: Path, url: str, sleep: float) -> None:
        self.counter = tmp / "counter.txt"
        self.exec_log = tmp / "executions.txt"
        self.asks = tmp / "asks.txt"
        self.model_log = tmp / "model.txt"
        self.url = url
        self.vars = {
            **os.environ,
            "AGENT_RT_CONFIG": str(CONFIG),
            "DBOS_SYSTEM_DATABASE_URL": self.url,
            "COUNTER_FILE": str(self.counter),
            "COUNTER_EXEC_LOG": str(self.exec_log),
            "COUNTER_SLEEP": str(sleep),
            "ASK_LOG": str(self.asks),
            "MODEL_LOG": str(self.model_log),
        }
        self.procs: list[subprocess.Popen[str]] = []
        self.startup: list[str] = []  # every worker's output up to "worker ready"

    def start_worker(self) -> subprocess.Popen[str]:
        proc = subprocess.Popen(
            [sys.executable, "-m", "tests.lifecycle.worker_entry"],
            cwd=ROOT,
            env=self.vars,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        self.procs.append(proc)
        assert proc.stdout is not None
        deadline = time.monotonic() + 60
        for line in proc.stdout:
            self.startup.append(line)
            if "worker ready" in line:
                return proc
            assert time.monotonic() < deadline, "worker did not start"
        raise AssertionError(f"worker exited with {proc.wait()} before it was ready")

    def lines(self) -> list[str]:
        return self.counter.read_text().splitlines() if self.counter.exists() else []

    def executions(self) -> list[tuple[str, int]]:
        """``(n, pid)`` for every execution of the tool, in order, never deduplicated."""
        if not self.exec_log.exists():
            return []
        rows = [line.split() for line in self.exec_log.read_text().splitlines()]
        return [(n, int(pid)) for n, pid in rows]

    def ran(self, proc: subprocess.Popen[str]) -> list[str]:
        """The call numbers the worker ``proc`` executed, in order."""
        return [n for n, pid in self.executions() if pid == proc.pid]

    def masked_counts(self, proc: subprocess.Popen[str]) -> list[int]:
        """How many masked tool results each model request of the worker ``proc`` held."""
        if not self.model_log.exists():
            return []
        rows = [line.split() for line in self.model_log.read_text().splitlines()]
        return [int(masked) for pid, masked in rows if int(pid) == proc.pid]

    def asked(self) -> list[str]:
        """One line per call of the worker's approval handler."""
        return self.asks.read_text().splitlines() if self.asks.exists() else []


@pytest.fixture
def env(
    tmp_path: Path, system_database_url: str, request: pytest.FixtureRequest
) -> Iterator[Env]:
    e = Env(tmp_path, system_database_url, sleep=getattr(request, "param", 2.0))
    yield e
    for proc in e.procs:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


@pytest.fixture
def client(env: Env) -> Iterator[tuple[RuntimeConfig, TaskEngine]]:
    cfg = config.load(CONFIG)
    eng = engine.create(cfg, env.url)
    yield cfg, eng
    eng.shutdown()  # type: ignore[attr-defined]


def wait_until(check: Callable[[], bool], timeout: float, what: str) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.1)


def test_kill_and_resume(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    cfg, eng = client
    first = env.start_worker()
    # WP18: two agents share test.append_count and two entries share its function, yet each
    # entry is one step, registered once.
    assert not [line for line in env.startup if "Duplicate registration" in line], env.startup
    task = api.create(TaskRequest(agent="test.counter", input="go"), config=cfg, engine=eng)

    # Kill the worker while the second tool call is sleeping inside its step; the first call
    # has completed, so its step is recorded.
    wait_until(lambda: len(env.lines()) == 2, 60, "the second tool call")
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.running  # nobody finished it
    assert env.ran(first) == ["1", "2"]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )

    result = api.result(task.task_id, engine=eng)
    assert result.output == "counted 3"
    # No completed step ran again: the new worker ran the interrupted call and the last one.
    assert env.ran(second) == ["2", "3"], env.executions()
    numbers = [line.split()[0] for line in env.lines()]
    assert numbers == ["1", "2", "3"], env.lines()  # the call that ran again wrote no line
    # The tool keys on run_id:run_step:tool_call_id. The recovered run has the run id the
    # first worker drew, so the key of a step that runs again stays the same.
    run_ids = {line.split()[1].rsplit(":", 2)[0] for line in env.lines()}
    assert len(run_ids) == 1, env.lines()


def test_kill_and_resume_masked(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    """WP19: a recovered task sends the same masked requests an uninterrupted one would.

    With ``mask_after: 1`` an uninterrupted run's four requests hold 0, 0, 1 and 2 masked
    results. The worker dies during the second tool call, after two requests; the new worker
    replays those from the record and sends the last two, which must be masked the same way.
    """
    cfg, eng = client
    first = env.start_worker()
    request = TaskRequest(agent="test.counter", input="go", mode="masked")
    task = api.create(request, config=cfg, engine=eng)
    assert task.mode == "masked@1"

    wait_until(lambda: len(env.lines()) == 2, 60, "the second tool call")
    first.kill()
    first.wait()
    assert env.masked_counts(first) == [0, 0]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )
    assert api.result(task.task_id, engine=eng).output == "counted 3"
    assert env.ran(second) == ["2", "3"], env.executions()
    assert env.masked_counts(second) == [1, 2]


@pytest.mark.parametrize("endpoint", [None, "scripted_b/picky"])
def test_kill_and_resume_pro_mode(
    env: Env, client: tuple[RuntimeConfig, TaskEngine], endpoint: str | None
) -> None:
    """WP11: a multi-agent task recovers too. Planner, executor and reviewer run one after
    another in one workflow; the worker dies during the executor's second run (the revision).
    ADR-0012: so does a task that chose another endpoint for its reviewer."""
    cfg, eng = client
    first = env.start_worker()
    overrides = {"roles.reviewer.model_profile": endpoint} if endpoint else {}
    request = TaskRequest(agent="test.counter", input="go", mode="pro", overrides=overrides)
    task = api.create(request, config=cfg, engine=eng)
    assert task.mode == "pro@1"

    # Lines 1-3 come from the first draft; line 4 is the revision's first tool call.
    wait_until(lambda: len(env.lines()) == 4, 90, "the revision's first tool call")
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.running
    assert env.ran(first) == ["1", "2", "3", "1"]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )

    result = api.result(task.task_id, engine=eng)
    assert result.output == "counted 3"
    # No completed step ran again: not the draft's calls, only the revision's, from the
    # interrupted one on.
    assert env.ran(second) == ["1", "2", "3"], env.executions()
    numbers = [line.split()[0] for line in env.lines()]
    assert numbers == ["1", "2", "3", "1", "2", "3"], env.lines()
    # Rebuilt from recorded steps after the restart: planner 1 + executor 4 + reviewer 1,
    # twice for executor and reviewer.
    assert result.usage["requests"] == 1 + 4 + 1 + 4 + 1
    assert result.usage["tool_calls"] == 6
    reviewer = f"test.reviewer[{endpoint}]" if endpoint else "test.reviewer"
    assert result.record is not None
    assert [a.agent for a in result.record.agents] == ["test.planner", "test.counter", reviewer]


def test_kill_and_resume_ultra_mode(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    """ADR-0012: the worker dies while the executor fills a gap the coverage check found. The
    new worker replays the tool list, the plan and the first run, and finishes the fill."""
    cfg, eng = client
    first = env.start_worker()
    request = TaskRequest(agent="test.forgetful", input="go", mode="ultra")
    task = api.create(request, config=cfg, engine=eng)

    wait_until(lambda: len(env.lines()) == 2, 90, "the fill's tool call")
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.running
    assert env.ran(first) == ["1", "2"]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )
    result = api.result(task.task_id, engine=eng)
    assert result.output == "counted 2"
    assert env.ran(second) == ["2"], env.executions()
    # Planner 1, two runs of the worker with 2 requests each, reviewer 1 (there was a gap).
    assert result.usage["requests"] == 6
    assert result.record is not None
    agents = ["test.lookup_planner", "test.forgetful", "test.approver"]
    assert [a.agent for a in result.record.agents] == agents


def test_kill_and_resume_a_vote(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    """ADR-0012: the worker dies in the second of the two runs that agree. The new worker
    replays the first run and finishes the second."""
    cfg, eng = client
    first = env.start_worker()
    request = TaskRequest(
        agent="test.forgetful_reader", input="go", mode="ultra", overrides={"vote": "always"}
    )
    task = api.create(request, config=cfg, engine=eng)

    wait_until(lambda: len(env.lines()) == 3, 90, "the second run's tool call")
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.running
    assert env.ran(first) == ["1", "2", "1"]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )
    result = api.result(task.task_id, engine=eng)
    assert result.output == "counted 2"
    # On DBOS, calls that only read are not checkpointed, so the replay makes the first run's
    # again, with the same ids, because the models' answers are replayed. Temporal records every
    # call, so only the interrupted one is made again. No third run follows on either.
    replayed = ["1", "2"] if ENGINE_UNDER_TEST == "dbos" else []
    assert env.ran(second) == [*replayed, "1", "2"], env.executions()
    assert [line.split()[0] for line in env.lines()] == ["1", "2", "1", "2"], env.lines()
    assert result.usage["requests"] == 2 * 6  # two runs like the one above
    assert result.usage["tool_calls"] == 2 * 2


def test_kill_and_resume_workflow(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    """WP24: a workflow killed in step 2 resumes at step 2 without running step 1 again.

    Each of the three steps calls the tool three times; steps 1 and 2 hand off
    ``{"counted": 3}``. The worker dies during step 2's second call."""
    cfg, eng = client
    first = env.start_worker()
    request = TaskRequest(agent="test.counter", input="go", mode="steps")
    task = api.create(request, config=cfg, engine=eng)
    assert task.mode == "steps@1"

    # Lines 1-3 come from step 1; lines 4-5 are step 2's first two tool calls.
    wait_until(lambda: len(env.lines()) == 5, 90, "step 2's second tool call")
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.running
    assert env.ran(first) == ["1", "2", "3", "1", "2"]

    second = env.start_worker()
    wait_until(
        lambda: eng.status(task.task_id).state is TaskState.completed, 120, "task completion"
    )

    result = api.result(task.task_id, engine=eng)
    assert result.output == "counted 3"
    # Step 1 did not run again; step 2 resumed at its interrupted call.
    assert env.ran(second) == ["2", "3", "1", "2", "3"], env.executions()
    numbers = [line.split()[0] for line in env.lines()]
    assert numbers == ["1", "2", "3"] * 3, env.lines()
    # Four requests per step (three tool calls and the answer), rebuilt after the restart.
    assert result.usage["requests"] == 12
    assert result.usage["tool_calls"] == 9
    # WP25: the record is rebuilt from recorded responses, step 1's included.
    assert result.record is not None and result.record.mode == "steps@1"
    steps = ("test.count_a", "test.count_b", "test.counter")
    assert [(a.agent, a.reported) for a in result.record.agents] == [
        (agent, ["function:counting:"]) for agent in steps
    ]


@pytest.mark.parametrize("env", [5.0], indirect=True)
def test_cancel_running_task(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    cfg, eng = client
    env.start_worker()
    task = api.create(TaskRequest(agent="test.counter", input="go"), config=cfg, engine=eng)
    wait_until(lambda: len(env.lines()) == 1, 60, "the first tool call")

    status = api.cancel(task.task_id, engine=eng)
    assert status.state is TaskState.cancelled

    # Cancellation is cooperative: the running step finishes, the next one never starts.
    time.sleep(7)
    assert eng.status(task.task_id).state is TaskState.cancelled
    assert len(env.lines()) == 1
    assert api.result(task.task_id, engine=eng).output is None


@pytest.mark.parametrize("env", [0.0], indirect=True)
def test_waiting_task_survives_restart(env: Env, client: tuple[RuntimeConfig, TaskEngine]) -> None:
    """WP13: kill the worker while a task waits for an approval. The new worker keeps waiting
    without asking again, and the approved tool runs once."""
    cfg, eng = client
    first = env.start_worker()
    task = api.create(TaskRequest(agent="test.gated", input="go"), config=cfg, engine=eng)
    pending = [PendingApproval(tool_call_id="count-1", tool_name="append_count", args={"n": 1})]

    status = wait_for_state(eng, task.task_id, TaskState.waiting, 60)
    assert status.pending_approvals == pending
    assert env.lines() == []  # the tool has not run
    assert env.asked() == ["['count-1']"]
    first.kill()
    first.wait()
    assert eng.status(task.task_id).state is TaskState.waiting  # the request is recorded

    env.start_worker()
    # The recovered task replays its recorded steps and waits again; give it time to get there.
    time.sleep(3)
    status = eng.status(task.task_id)
    assert status.state is TaskState.waiting
    assert status.pending_approvals == pending
    assert env.lines() == []
    assert env.asked() == ["['count-1']"]  # not asked twice

    api.approve(task.task_id, approve=["count-1"], engine=eng)
    wait_for_state(eng, task.task_id, TaskState.completed, 60)
    assert api.result(task.task_id, engine=eng).output == "tool said: recorded 1"
    assert [line.split()[0] for line in env.lines()] == ["1"]
    assert [n for n, _ in env.executions()] == ["1"]  # ran once, after approval
    assert env.asked() == ["['count-1']"]


def wait_for_state(eng: TaskEngine, task_id: str, state: TaskState, timeout: float):
    wait_until(lambda: eng.status(task_id).state is state, timeout, f"state {state}")
    return eng.status(task_id)
