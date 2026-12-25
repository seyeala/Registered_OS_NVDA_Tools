"""WP12: scripts/eval_modes.py on a tiny task set.

The end-to-end test runs the script's ``main`` on scripted FunctionModel agents
(tests/scripted_models.py) under the sample modes, with an in-process DBOS worker on a
temporary SQLite file (with ``ENGINE=temporal``: a Temporal worker, see tests/conftest.py), so
every figure in the table can be asserted exactly. The other tests drive one run against a
stub engine to cover the states a scripted agent never reaches.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from agent_runtime.contracts import (
    ConfigError,
    RuntimeConfig,
    TaskResult,
    TaskState,
    TaskStatus,
)
from tests import scripted_models
from tests.conftest import SAMPLE_CONFIG, FakeEngine
from tests.unit.test_mode_records import enabling_errors, record_fields

ROOT = Path(__file__).resolve().parents[2]


def _load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("eval_modes", ROOT / "scripts" / "eval_modes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up while being defined
    spec.loader.exec_module(module)
    return module


eval_modes = _load_script()

TASKS = r"""
name: tiny@1
cases:
  - name: draft
    inputs: {agent: demo.assistant, input: Write a draft.}
    evaluators:
      - Contains: draft
      - Matches: '^draft v1$'
  - name: unknown-agent
    inputs: {agent: no.such.agent, input: Write a draft.}
    evaluators:
      - Contains: draft
"""

PROVIDERS = """
providers:
  - id: scripted
    adapter: scripted
    access_class: local
    models:
      - {id: writer, capabilities: [writer]}
      - {id: planner, capabilities: [planner]}
      - {id: picky, capabilities: [picky]}
"""

AGENTS = """
agents:
  - {id: demo.assistant, instructions: Follow the script., model_profile: scripted/writer}
  - {id: demo.planner, instructions: Follow the script., model_profile: scripted/planner}
  - {id: demo.reviewer, instructions: Follow the script., model_profile: scripted/picky}
  - {id: demo.reader, instructions: Follow the script., model_profile: scripted/picky}
  - {id: demo.lookup_planner, instructions: Follow the script., model_profile: scripted/planner}
"""


def scripted_config_dir(root: Path) -> Path:
    """The sample modes, with scripted agents under the ids they name. No tools."""
    root.mkdir()
    (root / "providers.yaml").write_text(PROVIDERS)
    (root / "agents.yaml").write_text(AGENTS)
    (root / "tools.yaml").write_text("tools: []\n")
    shutil.copytree(SAMPLE_CONFIG / "modes", root / "modes")
    return root


def table_rows(text: str) -> list[dict[str, str]]:
    """The rows of the first Markdown table in ``text``, by column name."""
    lines = text[text.index("\n|") + 1 :].split("\n\n", 1)[0].splitlines()
    header = [cell.strip() for cell in lines[0].strip("|").split("|")]
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in lines[2:]]
    return [dict(zip(header, row, strict=True)) for row in rows]


def first_table(text: str) -> dict[str, dict[str, str]]:
    """The first Markdown table in ``text``, keyed by its first column."""
    return {next(iter(row.values())): row for row in table_rows(text)}


@pytest.fixture
def tasks_file(tmp_path: Path) -> Path:
    path = tmp_path / "tasks.yaml"
    path.write_text(TASKS)
    return path


def test_table_and_records_for_standard_and_pro(
    tmp_path: Path,
    tasks_file: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
    temporal_scope: str | None,  # the script's engine is $ENGINE
) -> None:
    config_dir = scripted_config_dir(tmp_path / "config")
    out, records = tmp_path / "results.md", tmp_path / "records"
    # From a directory above the files: their paths must still not show where they live.
    monkeypatch.chdir(tmp_path.parent)
    scripted_models.CALLS.clear()
    try:
        code = eval_modes.main(
            [
                "--config", str(config_dir),
                "--tasks", str(tasks_file),
                "--modes", "standard", "pro",
                "--out", str(out),
                "--records", str(records),
            ]
        )  # fmt: skip
    finally:
        scripted_models.CALLS.clear()
    assert code == 0

    text = out.read_text()
    assert capsys.readouterr().out == text
    assert tmp_path.name not in text  # no local directories, absolute or relative
    assert "- Config: config\n" in text
    assert "- Task set: tiny@1 (tasks.yaml), 2 tasks, repeat 1" in text
    table = first_table(text)
    assert list(table) == ["standard@1", "pro@1"]
    standard, pro = table["standard@1"], table["pro@1"]
    # "draft" completes in both modes; "unknown-agent" fails before it reaches the engine.
    assert standard["Runs"] == pro["Runs"] == "2"
    assert standard["Failure rate"] == pro["Failure rate"] == "50% (1/2)"
    assert standard["Failed"] == pro["Failed"] == "1"
    # standard answers "draft v1"; pro's single revision answers "draft v2".
    assert standard["Quality"] == "50% (1/2)"
    assert pro["Quality"] == "0% (0/2)"
    assert standard["Requests"] == "1.0"  # the writer once
    assert pro["Requests"] == "5.0"  # planner, writer, reviewer, writer, reviewer
    assert standard["Models"] == pro["Models"] == "simulated"
    assert float(standard["Max time (s)"]) >= float(standard["Mean time (s)"]) > 0
    models = table_rows(text[text.index("## Models") :])
    assert [(row["Mode"], row["Agent"], row["Provider"], row["Simulated"]) for row in models] == [
        ("standard@1", "demo.assistant", "scripted", "yes"),
        ("pro@1", "demo.assistant", "scripted", "yes"),
        ("pro@1", "demo.planner", "scripted", "yes"),
        ("pro@1", "demo.reviewer", "scripted", "yes"),
    ]
    assert all(row["Model"].startswith("function:") for row in models)  # FunctionModel

    standard_record = (records / "standard@1.md").read_text()
    pro_record = (records / "pro@1.md").read_text()
    assert record_fields(standard_record)["Mode"] == "standard@1"
    assert record_fields(pro_record)["Simulated models"] == "all"
    assert record_fields(pro_record)["Completed runs"] == "1/2"
    assert tmp_path.name not in standard_record + pro_record
    runs = first_table(pro_record[pro_record.index("## Runs") :])
    assert runs["draft"]["State"] == "completed"
    assert runs["draft"]["Failed checks"] == "`/^draft v1$/`"
    assert runs["unknown-agent"]["State"] == "failed"
    assert runs["unknown-agent"]["Error"] == "ConfigError"

    # The records feed the enabling rule: an offline record cannot enable pro.
    cfg = eval_modes.config.load(config_dir)
    cfg.modes["pro@1"].status = "enabled"
    assert enabling_errors(cfg, records, frozenset({"standard@1"})) == [
        "mode 'pro@1' is enabled on a run with all models simulated; "
        "enabling needs a recorded run on real models"
    ]


def test_a_replay_set_built_from_recorded_tasks_replays_identically(
    tmp_path: Path,
    tasks_file: Path,
    capsys: pytest.CaptureFixture[str],
    temporal_scope: str | None,
) -> None:
    """WP25: record a run, build a replay set from it, run the set twice: identical logs."""
    # A DBOS log handler made while another test captured stderr writes to a closed stream,
    # which fails the next DBOS start; DBOS adds a fresh one when it finds none.
    dbos_logger = logging.getLogger("dbos")
    for handler in list(dbos_logger.handlers):
        if getattr(getattr(handler, "stream", None), "closed", False):
            dbos_logger.removeHandler(handler)
    config_dir = scripted_config_dir(tmp_path / "config")
    common = ["--config", str(config_dir), "--modes", "standard", "pro"]
    recorded, replay = tmp_path / "recorded.jsonl", tmp_path / "replay.yaml"
    try:
        records = tmp_path / "records"
        argv = [*common, "--tasks", str(tasks_file), "--log", str(recorded)]
        assert eval_modes.main([*argv, "--records", str(records)]) == 0
        argv = ["--replay-from", str(recorded), "--tasks", str(tasks_file)]
        assert eval_modes.main([*argv, "--replay-out", str(replay)]) == 0
        logs = []
        for i in (1, 2):
            log = tmp_path / f"replay-{i}.jsonl"
            assert eval_modes.main([*common, "--tasks", str(replay), "--log", str(log)]) == 0
            logs.append(log.read_text())
    finally:
        scripted_models.CALLS.clear()
    capsys.readouterr()
    assert logs[0] == logs[1]

    # The log: what each run was given, did and ran on; nothing that differs between runs.
    first = [json.loads(line) for line in recorded.read_text().splitlines()]
    draft = next(e for e in first if (e["mode"], e["task"]) == ("standard@1", "draft"))
    assert (draft["agent"], draft["input"], draft["output"]) == (
        "demo.assistant",
        "Write a draft.",
        "draft v1",
    )
    assert draft["record"] == {
        "mode": "standard@1",
        "pattern": "single",
        "agents": [
            {
                "agent": "demo.assistant",
                "model": "function:function:writer:",  # system:model_name of a FunctionModel
                "reported": ["function:writer:"],
                "settings": {},
            }
        ],
    }
    assert not {"seconds", "task_id", "date"} & set(draft)
    assert "- Reported models: demo.assistant: function:writer:" in (
        records / "standard@1.md"
    ).read_text()

    # The replay set: the recorded inputs, outputs as expected outputs, the tasks' own checks.
    replay_set = eval_modes.load_tasks(replay)
    assert [case.name for case in replay_set.cases] == ["draft", "unknown-agent"]
    case = replay_set.cases[0]
    assert (case.inputs.agent, case.expected_output) == ("demo.assistant", "draft v1")
    assert [type(e).__name__ for e in case.evaluators] == ["Contains", "Matches"]
    assert [type(e).__name__ for e in replay_set.evaluators] == ["EqualsExpected"]
    assert replay_set.cases[1].expected_output is None  # it failed when recorded

    # Replayed, standard answers as recorded; pro answers "draft v2", which the replay reports.
    entries = {(e["mode"], e["task"]): e for e in map(json.loads, logs[0].splitlines())}
    assert entries["standard@1", "draft"]["passed"] is True
    assert "EqualsExpected" in entries["pro@1", "draft"]["failed_checks"]


def test_replay_needs_both_paths(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    with pytest.raises(SystemExit):
        eval_modes.main(["--replay-from", str(tmp_path / "log.jsonl")])
    assert "--replay-from and --replay-out go together" in capsys.readouterr().err


def _entry(task: str, mode: str, state: str, output: str | None) -> dict[str, Any]:
    return {
        "task": task,
        "mode": mode,
        "agent": "demo.assistant",
        "input": "Write a draft.",
        "state": state,
        "output": output,
    }


def test_a_replay_case_comes_from_a_completed_run_when_the_log_has_one() -> None:
    entries = [
        _entry("draft", "standard@1", "failed", None),
        _entry("draft", "pro@1", "completed", "draft v1"),
        _entry("draft", "pro@2", "completed", "draft v2"),
        _entry("other", "standard@1", "failed", None),
    ]
    replay = eval_modes.replay_set(entries)
    by_name = {case.name: case for case in replay.cases}
    assert by_name["draft"].expected_output == "draft v1"
    assert by_name["draft"].metadata == {"recorded_mode": "pro@1", "recorded_state": "completed"}
    assert by_name["other"].expected_output is None


def test_a_malformed_log_or_a_missing_task_set_exits_with_an_error(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    log = tmp_path / "log.jsonl"
    out = tmp_path / "replay.yaml"
    log.write_text(json.dumps({"task": "draft"}) + "\n")
    assert eval_modes.main(["--replay-from", str(log), "--replay-out", str(out)]) == 2
    assert "entry 1 lacks mode, agent, input, state, output" in capsys.readouterr().err
    log.write_text(json.dumps(_entry("draft", "standard@1", "completed", "x")) + "\n")
    missing = tmp_path / "no-such-tasks.yaml"
    argv = ["--replay-from", str(log), "--replay-out", str(out), "--tasks", str(missing)]
    assert eval_modes.main(argv) == 2
    assert "no-such-tasks.yaml" in capsys.readouterr().err
    assert not out.exists()


def test_a_logged_task_missing_from_the_task_set_is_warned_about(
    capsys: pytest.CaptureFixture[str], tasks_file: Path, tmp_path: Path
) -> None:
    log = tmp_path / "log.jsonl"
    log.write_text(json.dumps(_entry("renamed", "standard@1", "completed", "x")) + "\n")
    out = tmp_path / "replay.yaml"
    argv = ["--replay-from", str(log), "--replay-out", str(out), "--tasks", str(tasks_file)]
    assert eval_modes.main(argv) == 0
    assert "task 'renamed' is not in tiny@1" in capsys.readouterr().err


def test_bad_config_exits_with_an_error(
    tasks_file: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    argv = ["--config", str(SAMPLE_CONFIG), "--tasks", str(tasks_file), "--modes", "turbo"]
    code = eval_modes.main(argv)
    assert code == 2
    assert "unknown mode 'turbo'" in capsys.readouterr().err


def test_every_task_needs_a_check(tmp_path: Path) -> None:
    path = tmp_path / "tasks.yaml"
    path.write_text("name: x\ncases:\n  - name: bare\n    inputs: {agent: a, input: b}\n")
    with pytest.raises(ConfigError, match=r"cases without any check: \['bare'\]"):
        eval_modes.load_tasks(path)


def _case(evaluators: str, inputs: str = "{agent: demo.assistant, input: hi}") -> str:
    return f"name: x\ncases:\n  - name: a\n    inputs: {inputs}\n    evaluators: {evaluators}\n"


@pytest.mark.parametrize(
    "text,message",
    [
        (None, "No such file"),
        ("name: x\ncases: [\n", "expected the node content"),
        (_case("[{Matchez: hi}]"), "Evaluator 'Matchez' is not in"),
        (_case("[{Matches: hi}]", inputs="{agent: demo.assistant}"), "inputs.input Field required"),
        (_case("[{Matches: '(open'}]"), "bad regular expression '(open'"),
        (_case("[{LLMJudge: is it ok}]"), "case 'a' uses LLMJudge, which is not a deterministic"),
        (
            "name: x\nevaluators: [{GEval: {criteria: c, evaluation_steps: [s]}}]\n"
            "cases:\n  - {name: a, inputs: {agent: demo.assistant, input: hi}}\n",
            "the task set uses GEval, which is not a deterministic",
        ),
        (
            _case("[{Contains: hi}]") + "report_evaluators: [ConfusionMatrixEvaluator]\n",
            "report evaluators are not used",
        ),
    ],
    ids=[
        "missing-file",
        "bad-yaml",
        "unknown-check",
        "no-input",
        "bad-regex",
        "llm-judge",
        "llm-judge-on-the-set",
        "report-evaluator",
    ],
)
def test_bad_task_sets_exit_with_an_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], text: str | None, message: str
) -> None:
    """A bad task set is a clear error before any worker starts, never a traceback."""
    path = tmp_path / "tasks.yaml"
    if text is not None:
        path.write_text(text)
    code = eval_modes.main(["--config", str(SAMPLE_CONFIG), "--tasks", str(path)])
    err = capsys.readouterr().err
    assert code == 2
    assert err.startswith(f"error: {path}: ") and message in err, err


def test_paths_are_shown_relative_to_the_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path.parent)
    assert eval_modes._shown(ROOT / "config") == "config"
    assert eval_modes._shown(eval_modes.DEFAULT_TASKS) == "scripts/eval_tasks.yaml"
    assert eval_modes._shown(tmp_path / "private" / "config") == "config"
    assert eval_modes._shown(Path(tmp_path.name) / "tasks.yaml") == "tasks.yaml"


class StubEngine(FakeEngine):
    """Reports every task in one fixed state, and records cancellations."""

    def __init__(self, state: TaskState, error: str | None = None) -> None:
        super().__init__()
        self.state, self.error = state, error
        self.cancelled: list[str] = []

    def status(self, task_id: str) -> TaskStatus:
        now = datetime.now(UTC)
        return TaskStatus(
            task_id=task_id,
            state=self.state,
            agent="demo.assistant",
            mode="standard@1",
            created_at=now,
            updated_at=now,
            error=self.error,
        )

    def cancel(self, task_id: str) -> None:
        self.cancelled.append(task_id)

    def result(self, task_id: str) -> TaskResult:
        return TaskResult(task_id=task_id, state=self.state)


@pytest.mark.parametrize(
    "state,error,expected,error_kind,cancels",
    [
        (TaskState.queued, None, "timed_out", "", True),  # still queued at --timeout
        (TaskState.cancelled, None, "cancelled", "", False),
        (TaskState.failed, "UsageLimitExceeded: limit", "failed", "UsageLimitExceeded", False),
    ],
    ids=["timed-out", "cancelled", "failed"],
)
def test_unfinished_runs_are_counted_as_failures(
    sample_config: RuntimeConfig,
    tasks_file: Path,
    state: TaskState,
    error: str | None,
    expected: str,
    error_kind: str,
    cancels: bool,
) -> None:
    eng = StubEngine(state, error)
    tasks = eval_modes.load_tasks(tasks_file)
    tasks.cases = tasks.cases[:1]  # the agent that exists
    runs = eval_modes.evaluate_mode(
        sample_config, eng, sample_config.mode("standard"), tasks, timeout=0
    )
    assert [(run.state, run.passed, run.usage) for run in runs] == [(expected, False, {})]
    assert bool(eng.cancelled) is cancels
    assert eval_modes.run_row(runs[0])[-1] == error_kind

    summary = eval_modes.summarize(runs)
    assert (summary.failed, summary.timed_out, summary.cancelled) == (
        int(expected == "failed"),
        int(expected == "timed_out"),
        int(expected == "cancelled"),
    )
    assert summary.requests is None  # no completed run, so no usage to average
