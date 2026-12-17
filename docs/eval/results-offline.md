# Mode evaluation

Produced by `scripts/eval_modes.py`.

- Date: 2026-12-17
- Config: config
- Task set: core@2 (scripts/eval_tasks.yaml), 5 tasks, repeat 1
- Engine: DBOSEngine, in-process worker on a temporary SQLite system database

| Mode | Status | Models | Runs | Quality | Failure rate | Failed | Timed out | Cancelled | Requests | Input tokens | Output tokens | Total tokens | Mean time (s) | Max time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| standard@1 | enabled | simulated | 5 | 0% (0/5) | 0% (0/5) | 0 | 0 | 0 | 2.0 | 140.8 | 27.0 | 167.8 | 1.22 | 2.65 |
| pro@1 | proposed | simulated | 5 | 0% (0/5) | 0% (0/5) | 0 | 0 | 0 | 7.0 | 629.8 | 66.0 | 695.8 | 0.99 | 1.04 |

## Models

| Mode | Agent | Model | Provider | Access | Simulated |
|---|---|---|---|---|---|
| standard@1 | demo.assistant | test:test | test | local | yes |
| pro@1 | demo.assistant | test:test | test | local | yes |
| pro@1 | demo.planner | test:test | test | local | yes |
| pro@1 | demo.reviewer | test:test | test | local | yes |

## Columns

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
  sees the final state, including the wait for a worker to pick the task up.

> This run used simulated models (Pydantic AI's TestModel or FunctionModel). It proves the
> harness, not a mode's quality: such a model does not try to answer, so its quality figure
> means nothing. Enabling a mode needs a run on a real provider (ADR-0004).
