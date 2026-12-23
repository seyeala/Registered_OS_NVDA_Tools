"""Mode evaluation (WP12): quality, cost, time and failure rate of each mode on a task set.

    uv run python scripts/eval_modes.py [--modes standard pro ...] [--config DIR]
        [--tasks FILE] [--repeat N] [--timeout SECONDS] [--out FILE] [--records DIR]
        [--log FILE]
    uv run python scripts/eval_modes.py --replay-from LOG [--tasks FILE] --replay-out FILE

Every task goes through the real runtime path: an in-process worker of the configured engine
(``$ENGINE``, default DBOS) on a temporary SQLite system database. Tasks are submitted with
``api.create`` and read back with ``api.status`` and ``api.result``, one at a time.
``--modes`` takes ``id`` (highest version) or ``id@version``; the default is every mode in
the config.

A run still unfinished after ``--timeout`` is cancelled and counted as timed out. The script
does not wait for it to stop: cancellation takes effect at the run's next step boundary, so
its current step (a model request or tool call) may still be running while the next run
starts, and the tokens that step uses are not counted anywhere.

The task set (default ``scripts/eval_tasks.yaml``) is a Pydantic Evals dataset. Each case
gives the ``agent`` and ``input`` of one task; its evaluators must be deterministic checks on
the output: ``Matches`` (below), or Pydantic Evals' built-in ``Contains``, ``Equals`` and
``EqualsExpected``. Any other evaluator (an LLM judge, for one) is refused.

The result, a Markdown document with one table row per mode, goes to stdout and to ``--out``.
``--records DIR`` also writes one record per mode to ``DIR/<id>@<version>.md``. A mode may be
set to ``status: enabled`` only with a record made on real models (ADR-0004, enforced by
tests/unit/test_mode_records.py). The record says which models produced it: the configured
model and sampling settings of each agent, and the model names the provider reported (WP25).

``--log FILE`` writes one JSON line per run, the run's reproducible record: mode, task, agent,
input, state, output, usage, the error's type, failed checks and the task's ``RunRecord``. It
holds no time, date or task id, so two runs that behave the same give identical logs.

Replay (WP25): ``--replay-from LOG --replay-out FILE`` builds a task set from the tasks a log
recorded, and exits. Each case keeps the task's agent and input, the recorded output (when
the run completed) as its expected output, and the deterministic checks the task had in
``--tasks``; the set adds ``EqualsExpected``, so a replay that answers differently is reported.
Run it like any task set (``--tasks FILE``) against the modes to compare.

On the sample config every agent uses the offline test model: such a run proves the harness,
not a mode's quality. With a config whose agents use real providers, the script calls those
providers with the operator's keys (see .env.example), which may cost money. The automated
tests never do. Set ``PYDANTIC_AI_NO_VERSION_CHECK=1`` to keep an offline run fully offline.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel
from pydantic_evals import Case, Dataset, increment_eval_metric, set_eval_attribute
from pydantic_evals.evaluators import (
    Contains,
    Equals,
    EqualsExpected,
    EvaluationReason,
    Evaluator,
    EvaluatorContext,
)
from pydantic_evals.reporting import EvaluationReport

from agent_runtime import api, config, engine, models, modes
from agent_runtime.contracts import (
    ConfigError,
    ModeDef,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskState,
    agent_ref,
)

REPO = Path(__file__).resolve().parents[1]
DEFAULT_TASKS = Path(__file__).with_name("eval_tasks.yaml")
DEFAULT_TIMEOUT = 600.0  # seconds one run may take before it is cancelled
POLL_SECONDS = 0.05

# ``Model.system`` of Pydantic AI's offline models, TestModel and FunctionModel.
SIMULATED_SYSTEMS = frozenset({"test", "function"})

_PENDING = frozenset({TaskState.queued, TaskState.running, TaskState.waiting})
COMPLETED = TaskState.completed.value
TIMED_OUT = TaskState.timed_out.value
CANCELLED = TaskState.cancelled.value
FAILED = TaskState.failed.value


# -- task set ----------------------------------------------------------------------------


class TaskInput(BaseModel):
    """The inputs of one case: the agent that runs the task, and the task text."""

    agent: str
    input: str


@dataclass
class Matches(Evaluator):
    """Pass when the regular expression ``pattern`` is found in the output, ignoring case."""

    pattern: str

    def __post_init__(self) -> None:
        try:  # a bad pattern fails when the task set loads, not at every run
            re.compile(self.pattern, re.IGNORECASE)
        except re.error as exc:
            raise ValueError(f"bad regular expression {self.pattern!r}: {exc}") from exc

    def get_default_evaluation_name(self) -> str:
        return f"/{self.pattern}/"

    def evaluate(self, ctx: EvaluatorContext) -> EvaluationReason:
        found = re.search(self.pattern, str(ctx.output or ""), re.IGNORECASE) is not None
        return EvaluationReason(value=found, reason=None if found else "no match")


TaskSet = Dataset[TaskInput, str, Any]

# The only checks a task set may use: each decides from the output alone, without a model.
CHECKS: tuple[type[Evaluator], ...] = (Matches, Contains, Equals, EqualsExpected)


def _load_error(exc: BaseException) -> str:
    if isinstance(exc, ExceptionGroup):  # Pydantic Evals groups its evaluator errors
        return "; ".join(_load_error(inner) for inner in exc.exceptions)
    return " ".join(str(exc).split())


def load_tasks(path: Path) -> TaskSet:
    """Load the task set. Every case needs a check, and every check must be deterministic."""
    try:
        tasks = TaskSet.from_file(path, custom_evaluator_types=[Matches])
    except (OSError, ValueError, yaml.YAMLError, ExceptionGroup) as exc:
        raise ConfigError(f"{path}: {_load_error(exc)}") from exc
    scopes = [("the task set", tasks.evaluators)]
    scopes += [(f"case {case.name!r}", case.evaluators) for case in tasks.cases]
    for scope, evaluators in scopes:
        for evaluator in evaluators:
            if not isinstance(evaluator, CHECKS):
                raise ConfigError(
                    f"{path}: {scope} uses {type(evaluator).__name__}, which is not a "
                    f"deterministic check; use one of {[c.__name__ for c in CHECKS]}"
                )
    if tasks.report_evaluators:
        raise ConfigError(f"{path}: report evaluators are not used by this script")
    unchecked = [case.name for case in tasks.cases if not case.evaluators]
    if unchecked and not tasks.evaluators:
        raise ConfigError(f"{path}: cases without any check: {unchecked}")
    return tasks


# -- models ------------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelUse:
    """The model one agent of a mode runs on."""

    agent: str
    model: str  # "system:model_name", as Pydantic AI reports it
    provider: str
    access: str
    simulated: bool
    settings: dict[str, Any]  # sampling settings sent with its requests (WP25)


def mode_agents(mode: ModeDef, task_agents: Sequence[str]) -> list[str]:
    """Agents a mode's runs may use, as ``agent_ref``: those that play its roles (the task's own
    agent as the executor, unless the mode names one), run its steps or check them."""
    uses = [use for agent_id in task_agents for use in mode.agent_uses(agent_id)]
    return list(dict.fromkeys(agent_ref(*use) for use in uses))


def model_uses(mode: ModeDef, task_agents: Sequence[str], cfg: RuntimeConfig) -> list[ModelUse]:
    """Build each agent's model (no network call) to report what will produce the results."""
    uses: list[ModelUse] = []
    variants = cfg.agent_variants()
    for agent_id in mode_agents(mode, task_agents):
        agent = variants.get(agent_id)
        if agent is None:
            continue  # its tasks fail, and the run says why
        provider = cfg.providers[agent.model_profile.partition("/")[0]]
        model = models.build(agent.model_profile, cfg)
        settings = dict(models.sampling_settings(agent.model_profile, cfg, model))
        uses.append(
            ModelUse(
                agent=agent_id,
                model=model.model_id,
                provider=provider.id,
                access=provider.access_class,
                simulated=model.system in SIMULATED_SYSTEMS,
                settings=settings,
            )
        )
    return uses


# -- running -----------------------------------------------------------------------------


@dataclass
class Run:
    """One run of one task under one mode."""

    task: str
    name: str  # the task id, with "[i/n]" appended when --repeat is above 1
    state: str  # a TaskState value; "timed_out" when the script cancelled it at --timeout
    passed: bool  # completed, and every check of the task passed
    failed_checks: list[str]
    seconds: float | None
    usage: dict[str, int]
    error: str | None = None
    agent: str = ""
    input: str = ""
    output: str = ""
    record: dict[str, Any] | None = None  # the task's RunRecord, as JSON (WP25)


def make_task(
    cfg: RuntimeConfig, eng: TaskEngine, mode_label: str, timeout: float
) -> Callable[[TaskInput], str]:
    """The function Pydantic Evals runs per case: submit one task and wait for its end.

    Synchronous, because ``api`` is: Pydantic Evals runs it in a worker thread.
    """
    count = 0

    def run_task(task: TaskInput) -> str:
        nonlocal count
        count += 1
        started = time.monotonic()
        state, error, output, record = _submit_and_wait(task, cfg, eng, mode_label, timeout)
        detail = f": {error}" if error else ""
        print(
            f"{mode_label} run {count}: {state} in {time.monotonic() - started:.1f}s{detail}",
            file=sys.stderr,
        )
        set_eval_attribute("state", state)
        if error:
            set_eval_attribute("error", error)
        if record is not None:
            set_eval_attribute("record", record)
        return output

    return run_task


def _submit_and_wait(
    task: TaskInput, cfg: RuntimeConfig, eng: TaskEngine, mode_label: str, timeout: float
) -> tuple[str, str | None, str, dict[str, Any] | None]:
    """Return the run's state, error, output and record; add its usage to the case's
    metrics."""
    request = TaskRequest(agent=task.agent, input=task.input, mode=mode_label)
    try:
        task_id = api.create(request, config=cfg, engine=eng).task_id
    except ConfigError as exc:
        return FAILED, f"ConfigError: {exc}", "", None
    deadline = time.monotonic() + timeout
    while (status := api.status(task_id, engine=eng)).state in _PENDING:
        if time.monotonic() >= deadline:
            api.cancel(task_id, engine=eng)
            return TIMED_OUT, None, "", None
        time.sleep(POLL_SECONDS)
    result = api.result(task_id, engine=eng)
    for name, value in result.usage.items():
        increment_eval_metric(name, value)
    record = result.record.model_dump(mode="json") if result.record else None
    return result.state.value, status.error, result.output or "", record


def runs_from(report: EvaluationReport) -> list[Run]:
    runs: list[Run] = []
    for case in report.cases:
        state = str(case.attributes.get("state", FAILED))
        failed = [name for name, result in case.assertions.items() if result.value is not True]
        failed += [failure.name for failure in case.evaluator_failures]
        runs.append(
            Run(
                task=case.source_case_name or case.name,
                name=case.name,
                state=state,
                passed=state == COMPLETED and bool(case.assertions) and not failed,
                failed_checks=failed,
                seconds=case.task_duration,
                usage={name: int(value) for name, value in case.metrics.items()},
                error=case.attributes.get("error"),
                agent=case.inputs.agent,
                input=case.inputs.input,
                output=str(case.output or ""),
                record=case.attributes.get("record"),
            )
        )
    for failure in report.failures:  # the task function itself raised
        runs.append(
            Run(
                task=failure.source_case_name or failure.name,
                name=failure.name,
                state=FAILED,
                passed=False,
                failed_checks=[],
                seconds=None,
                usage={},
                error=failure.error_message,
                agent=failure.inputs.agent,
                input=failure.inputs.input,
            )
        )
    return runs


def evaluate_mode(
    cfg: RuntimeConfig,
    eng: TaskEngine,
    mode: ModeDef,
    tasks: TaskSet,
    *,
    repeat: int = 1,
    timeout: float = DEFAULT_TIMEOUT,
) -> list[Run]:
    """Run every task of ``tasks`` ``repeat`` times under ``mode``, one run at a time."""
    label = f"{mode.id}@{mode.version}"
    report = tasks.evaluate_sync(
        make_task(cfg, eng, label, timeout),
        name=label,
        max_concurrency=1,
        progress=False,
        repeat=repeat,
    )
    return runs_from(report)


# -- summary -----------------------------------------------------------------------------


@dataclass
class ModeEval:
    mode: ModeDef
    models: list[ModelUse]
    runs: list[Run]

    @property
    def label(self) -> str:
        return f"{self.mode.id}@{self.mode.version}"

    @property
    def simulated(self) -> str:
        """``all``, ``some`` or ``none``: how many of the mode's models are simulated."""
        flags = [use.simulated for use in self.models]
        if all(flags):
            return "all"
        return "some" if any(flags) else "none"


@dataclass
class Summary:
    runs: int
    passed: int
    completed: int
    timed_out: int
    cancelled: int
    requests: float | None
    input_tokens: float | None
    output_tokens: float | None
    mean_seconds: float | None
    max_seconds: float | None

    @property
    def failed(self) -> int:
        return self.runs - self.completed - self.timed_out - self.cancelled

    @property
    def total_tokens(self) -> float | None:
        if self.input_tokens is None or self.output_tokens is None:
            return None
        return self.input_tokens + self.output_tokens


def summarize(runs: Sequence[Run]) -> Summary:
    completed = [run for run in runs if run.state == COMPLETED]

    def mean_usage(key: str) -> float | None:
        values = [run.usage.get(key, 0) for run in completed]
        return statistics.fmean(values) if values else None

    seconds = [run.seconds for run in runs if run.seconds is not None]
    return Summary(
        runs=len(runs),
        passed=sum(run.passed for run in runs),
        completed=len(completed),
        timed_out=sum(run.state == TIMED_OUT for run in runs),
        cancelled=sum(run.state == CANCELLED for run in runs),
        requests=mean_usage("requests"),
        input_tokens=mean_usage("input_tokens"),
        output_tokens=mean_usage("output_tokens"),
        mean_seconds=statistics.fmean(seconds) if seconds else None,
        max_seconds=max(seconds) if seconds else None,
    )


# -- Markdown ----------------------------------------------------------------------------

SUMMARY_HEADER = (
    "Mode",
    "Status",
    "Models",
    "Runs",
    "Quality",
    "Failure rate",
    "Failed",
    "Timed out",
    "Cancelled",
    "Requests",
    "Input tokens",
    "Output tokens",
    "Total tokens",
    "Mean time (s)",
    "Max time (s)",
)
RUNS_HEADER = (
    "Task",
    "Run",
    "State",
    "Passed",
    "Failed checks",
    "Time (s)",
    "Requests",
    "Input tokens",
    "Output tokens",
    "Error",
)
_MODELS_LABEL = {"all": "simulated", "some": "mixed", "none": "real"}

COLUMNS = """\
- **Runs**: tasks times `--repeat`, one at a time.
- **Quality**: share of runs that completed and passed every check of their task.
- **Failure rate**: share of runs that did not complete, split into Failed, Timed out and
  Cancelled. A run still unfinished after `--timeout` is cancelled and counted as timed out;
  its current step may still run, overlapping the next run, until the cancellation takes
  effect at its next step boundary.
- **Requests**, **Input tokens**, **Output tokens**, **Total tokens**: mean per completed run,
  from `TaskResult.usage`, across every agent of the task. Unfinished runs report no usage,
  so tokens spent by failed, timed-out or cancelled runs are not counted.
- **Mean time**, **Max time**: wall-clock seconds per run, from submission until the client
  sees the final state, including the wait for a worker to pick the task up."""

SIMULATED_NOTE = """\
> This run used simulated models (Pydantic AI's TestModel or FunctionModel). It proves the
> harness, not a mode's quality: such a model does not try to answer, so its quality figure
> means nothing. Enabling a mode needs a run on a real provider (ADR-0004)."""


def _pct(part: int, whole: int) -> str:
    return f"{round(100 * part / whole)}% ({part}/{whole})" if whole else "n/a"


def _num(value: float | None, digits: int = 1) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(c) for c in row) + " |" for row in rows]
    return lines


def summary_row(ev: ModeEval) -> list[str]:
    s = summarize(ev.runs)
    return [
        ev.label,
        ev.mode.status,
        _MODELS_LABEL[ev.simulated],
        str(s.runs),
        _pct(s.passed, s.runs),
        _pct(s.runs - s.completed, s.runs),
        str(s.failed),
        str(s.timed_out),
        str(s.cancelled),
        _num(s.requests),
        _num(s.input_tokens),
        _num(s.output_tokens),
        _num(s.total_tokens),
        _num(s.mean_seconds, 2),
        _num(s.max_seconds, 2),
    ]


def _error_kind(error: str | None) -> str:
    """Only the error's type goes into a record: messages may carry endpoints or bodies."""
    if not error:
        return ""
    head = error.split(":", 1)[0].strip()
    return head if head.isidentifier() else "error"


def run_row(run: Run) -> list[str]:
    checks = ", ".join(f"`{name}`" for name in run.failed_checks)
    return [
        run.task,
        run.name,
        run.state,
        "yes" if run.passed else "no",
        checks,
        _num(run.seconds, 2),
        str(run.usage.get("requests", "")),
        str(run.usage.get("input_tokens", "")),
        str(run.usage.get("output_tokens", "")),
        _error_kind(run.error),
    ]


@dataclass
class Meta:
    date: str
    config: str
    tasks: str
    task_set: str
    cases: int
    repeat: int
    engine: str


def _shown(path: Path) -> str:
    """``path`` relative to the repository, else its name only: never a local directory."""
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return path.name


def _meta_lines(meta: Meta) -> list[str]:
    return [
        f"- Date: {meta.date}",
        f"- Config: {meta.config}",
        f"- Task set: {meta.task_set} ({meta.tasks}), {meta.cases} tasks, repeat {meta.repeat}",
        f"- Engine: {meta.engine}, in-process worker on a temporary SQLite system database",
    ]


def _settings_text(settings: dict[str, Any]) -> str:
    return ", ".join(f"{name} {value}" for name, value in sorted(settings.items()))


def _models_line(uses: Sequence[ModelUse]) -> str:
    parts = [
        f"{u.agent}: {u.model} (provider {u.provider}, {u.access}"
        + (f", {_settings_text(u.settings)}" if u.settings else "")
        + (", simulated)" if u.simulated else ")")
        for u in uses
    ]
    return "- Models: " + ("; ".join(parts) or "none")


def reported_models(runs: Sequence[Run]) -> dict[str, list[str]]:
    """The model names each agent's provider reported, over all runs, in first-seen order."""
    reported: dict[str, list[str]] = {}
    for run in runs:
        for entry in (run.record or {}).get("agents", []):
            names = reported.setdefault(entry["agent"], [])
            names += [name for name in entry.get("reported", []) if name not in names]
    return reported


def _reported_line(runs: Sequence[Run]) -> str:
    parts = [
        f"{agent}: {', '.join(names) or 'none'}" for agent, names in reported_models(runs).items()
    ]
    return "- Reported models: " + ("; ".join(parts) or "none")


def render_results(meta: Meta, evals: Sequence[ModeEval]) -> str:
    lines = [
        "# Mode evaluation",
        "",
        "Produced by `scripts/eval_modes.py`.",
        "",
        *_meta_lines(meta),
        "",
        *_table(SUMMARY_HEADER, [summary_row(ev) for ev in evals]),
        "",
        "## Models",
        "",
        *_table(
            ("Mode", "Agent", "Model", "Reported", "Settings", "Provider", "Access", "Simulated"),
            [
                [
                    ev.label,
                    u.agent,
                    u.model,
                    ", ".join(reported_models(ev.runs).get(u.agent, [])),
                    _settings_text(u.settings),
                    u.provider,
                    u.access,
                    "yes" if u.simulated else "no",
                ]
                for ev in evals
                for u in ev.models
            ],
        ),
        "",
        "## Columns",
        "",
        COLUMNS,
    ]
    if any(ev.simulated != "none" for ev in evals):
        lines += ["", SIMULATED_NOTE]
    return "\n".join(lines) + "\n"


def render_record(meta: Meta, ev: ModeEval) -> str:
    """One mode's record. tests/unit/test_mode_records.py reads its ``- Mode:``,
    ``- Simulated models:`` and ``- Completed runs:`` lines; keep them as they are."""
    s = summarize(ev.runs)
    lines = [
        f"# Evaluation record: {ev.label}",
        "",
        "Produced by `scripts/eval_modes.py --records`; re-run the script to replace it.",
        "",
        f"- Mode: {ev.label}",
        f"- Pattern: {ev.mode.pattern}",
        f"- Status when run: {ev.mode.status}",
        *_meta_lines(meta),
        _models_line(ev.models),
        _reported_line(ev.runs),
        f"- Simulated models: {ev.simulated}",
        f"- Completed runs: {s.completed}/{s.runs}",
        "",
    ]
    if ev.simulated != "none":
        lines += [SIMULATED_NOTE, ""]
    lines += [
        "## Summary",
        "",
        *_table(SUMMARY_HEADER, [summary_row(ev)]),
        "",
        "## Runs",
        "",
        *_table(RUNS_HEADER, [run_row(run) for run in ev.runs]),
        "",
        "## Columns",
        "",
        COLUMNS,
    ]
    return "\n".join(lines) + "\n"


# -- run log and replay (WP25) -------------------------------------------------------------


def log_entry(ev: ModeEval, run: Run) -> dict[str, Any]:
    """One run's reproducible record: what it was given, what it did and what it ran on.

    No time, date or task id: two runs that behave the same give the same entry.
    """
    return {
        "mode": ev.label,
        "task": run.task,
        "run": run.name,
        "agent": run.agent,
        "input": run.input,
        "state": run.state,
        "passed": run.passed,
        "failed_checks": run.failed_checks,
        "output": run.output,
        "usage": run.usage,
        "error": _error_kind(run.error),
        "record": run.record,
    }


def render_log(evals: Sequence[ModeEval]) -> str:
    lines = [
        json.dumps(log_entry(ev, run), sort_keys=True, ensure_ascii=False)
        for ev in evals
        for run in ev.runs
    ]
    return "".join(line + "\n" for line in lines)


LOG_KEYS = ("task", "mode", "agent", "input", "state", "output")
"""The log fields ``replay_set`` reads."""


def read_log(path: Path) -> list[dict[str, Any]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
        entries = [json.loads(line) for line in lines if line.strip()]
    except (OSError, ValueError) as exc:
        raise ConfigError(f"{path}: {exc}") from exc
    for number, entry in enumerate(entries, start=1):
        missing = [k for k in LOG_KEYS if not isinstance(entry, dict) or k not in entry]
        if missing:
            raise ConfigError(f"{path}: entry {number} lacks {', '.join(missing)}")
    return entries


def replay_set(entries: Sequence[dict[str, Any]], tasks: TaskSet | None = None) -> TaskSet:
    """A task set built from logged runs: one case per task, from its first completed run in
    the log (else its first run), with its agent and input, its output as the expected output
    when the run completed, and the deterministic checks the task had in ``tasks``.
    ``EqualsExpected`` applies to every case; a case from a run that did not complete is
    checked only by those checks."""
    checks = {case.name: case.evaluators for case in tasks.cases} if tasks else {}
    chosen: dict[str, dict[str, Any]] = {}
    for entry in entries:
        name = entry["task"]
        if name not in chosen or (
            chosen[name]["state"] != COMPLETED and entry["state"] == COMPLETED
        ):
            chosen[name] = entry
    cases: dict[str, Case[TaskInput, str, Any]] = {}
    for name, entry in chosen.items():
        completed = entry["state"] == COMPLETED
        cases[name] = Case(
            name=name,
            inputs=TaskInput(agent=entry["agent"], input=entry["input"]),
            expected_output=entry["output"] if completed else None,
            metadata={"recorded_mode": entry["mode"], "recorded_state": entry["state"]},
            evaluators=tuple(checks.get(name, ())),
        )
    shared = [*(tasks.evaluators if tasks else []), EqualsExpected()]
    unique = list({repr(evaluator): evaluator for evaluator in shared}.values())
    source = tasks.name if tasks and tasks.name else "log"
    return TaskSet(name=f"replay of {source}", cases=list(cases.values()), evaluators=unique)


def write_replay(log: Path, out: Path, tasks: TaskSet | None) -> int:
    entries = read_log(log)
    if tasks is not None:
        known = {case.name for case in tasks.cases}
        for name in sorted({entry["task"] for entry in entries} - known):
            print(f"warning: task {name!r} is not in {tasks.name or 'the task set'}; "
                  "its replay case has no checks of its own", file=sys.stderr)
    replay = replay_set(entries, tasks)
    out.parent.mkdir(parents=True, exist_ok=True)
    replay.to_file(out, schema_path=None, custom_evaluator_types=[Matches])
    print(f"wrote {len(replay.cases)} replay tasks to {_shown(out)}", file=sys.stderr)
    return 0


# -- command line ------------------------------------------------------------------------


def select_modes(cfg: RuntimeConfig, refs: Sequence[str] | None) -> list[ModeDef]:
    """The modes ``refs`` name (``id`` or ``id@version``), else every mode, without repeats."""
    if not refs:
        return [cfg.modes[key] for key in sorted(cfg.modes)]
    chosen = [cfg.mode(*modes.parse_mode(ref)) for ref in refs]
    return list({f"{m.id}@{m.version}": m for m in chosen}.values())


def evaluate(
    cfg: RuntimeConfig,
    tasks: TaskSet,
    mode_defs: Sequence[ModeDef],
    *,
    repeat: int = 1,
    timeout: float = DEFAULT_TIMEOUT,
) -> tuple[list[ModeEval], str]:
    """Evaluate each mode on a fresh in-process worker; return the results and engine name."""
    task_agents = [case.inputs.agent for case in tasks.cases]
    # Before the worker starts, so a missing key or model id fails fast.
    uses = [model_uses(mode, task_agents, cfg) for mode in mode_defs]
    with tempfile.TemporaryDirectory(prefix="agent-rt-eval-") as tmp:
        eng = engine.create(cfg, f"sqlite:///{Path(tmp) / 'eval.sqlite'}")
        eng.start()
        try:
            evals = [
                ModeEval(
                    mode,
                    mode_uses,
                    evaluate_mode(cfg, eng, mode, tasks, repeat=repeat, timeout=timeout),
                )
                for mode, mode_uses in zip(mode_defs, uses, strict=True)
            ]
        finally:
            shutdown = getattr(eng, "shutdown", None)
            if shutdown is not None:
                shutdown()
    return evals, type(eng).__name__


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument(
        "--config", type=Path, help="config directory (default: $AGENT_RT_CONFIG, else ./config)"
    )
    parser.add_argument("--modes", nargs="+", help="modes, as id or id@version (default: all)")
    parser.add_argument(
        "--tasks", type=Path, default=DEFAULT_TASKS, help="task set (default: %(default)s)"
    )
    parser.add_argument("--repeat", type=int, default=1, help="runs per task and mode (default: 1)")
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TIMEOUT,
        help="seconds a run may take before it is cancelled (default: %(default)g)",
    )
    parser.add_argument("--out", type=Path, help="also write the result to this file")
    parser.add_argument("--records", type=Path, help="write DIR/<id>@<version>.md per mode")
    parser.add_argument("--log", type=Path, help="write one JSON line per run to this file")
    parser.add_argument(
        "--replay-from", type=Path, help="build a replay task set from this run log, and exit"
    )
    parser.add_argument("--replay-out", type=Path, help="where --replay-from writes the set")
    args = parser.parse_args(argv)
    if args.repeat < 1:
        parser.error("--repeat must be at least 1")
    if args.timeout < 0:
        parser.error("--timeout must not be negative")
    if (args.replay_from is None) != (args.replay_out is None):
        parser.error("--replay-from and --replay-out go together")
    return args


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    config_dir = args.config or config.config_dir()
    if args.replay_from is not None:
        try:  # the default task set is optional here: it only supplies the tasks' checks
            named = args.tasks != DEFAULT_TASKS or args.tasks.exists()
            tasks = load_tasks(args.tasks) if named else None
            return write_replay(args.replay_from, args.replay_out, tasks)
        except ConfigError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
    try:
        cfg = config.load(config_dir)
        # No second run beside each task (ADR-0014): it would slow the task that is measured, and
        # a task set used to compare modes must stay out of training data.
        for mode in cfg.modes.values():
            mode.pair = False
        tasks = load_tasks(args.tasks)
        mode_defs = select_modes(cfg, args.modes)
        evals, engine_name = evaluate(
            cfg, tasks, mode_defs, repeat=args.repeat, timeout=args.timeout
        )
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    meta = Meta(
        date=datetime.now(UTC).date().isoformat(),
        config=_shown(config_dir),
        tasks=_shown(args.tasks),
        task_set=tasks.name or args.tasks.stem,
        cases=len(tasks.cases),
        repeat=args.repeat,
        engine=engine_name,
    )
    text = render_results(meta, evals)
    sys.stdout.write(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    if args.records:
        args.records.mkdir(parents=True, exist_ok=True)
        for ev in evals:
            (args.records / f"{ev.label}.md").write_text(render_record(meta, ev))
    if args.log:
        args.log.parent.mkdir(parents=True, exist_ok=True)
        args.log.write_text(render_log(evals), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
