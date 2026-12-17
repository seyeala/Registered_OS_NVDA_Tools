# Evaluation record: pro@1

Produced by `scripts/eval_modes.py --records`; re-run the script to replace it.

- Mode: pro@1
- Pattern: plan_execute_review
- Status when run: proposed
- Date: 2026-12-17
- Config: config
- Task set: core@2 (scripts/eval_tasks.yaml), 5 tasks, repeat 1
- Engine: DBOSEngine, in-process worker on a temporary SQLite system database
- Models: demo.assistant: test:test (provider test, local, simulated); demo.planner: test:test (provider test, local, simulated); demo.reviewer: test:test (provider test, local, simulated)
- Simulated models: all
- Completed runs: 5/5

> This run used simulated models (Pydantic AI's TestModel or FunctionModel). It proves the
> harness, not a mode's quality: such a model does not try to answer, so its quality figure
> means nothing. Enabling a mode needs a run on a real provider (ADR-0004).

## Summary

| Mode | Status | Models | Runs | Quality | Failure rate | Failed | Timed out | Cancelled | Requests | Input tokens | Output tokens | Total tokens | Mean time (s) | Max time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| pro@1 | proposed | simulated | 5 | 0% (0/5) | 0% (0/5) | 0 | 0 | 0 | 7.0 | 629.8 | 66.0 | 695.8 | 0.99 | 1.04 |

## Runs

| Task | Run | State | Passed | Failed checks | Time (s) | Requests | Input tokens | Output tokens | Error |
|---|---|---|---|---|---|---|---|---|---|
| add | add | completed | no | `/\b42\b/` | 1.04 | 7 | 599 | 66 |  |
| word-count | word-count | completed | no | `/\b(5\|five)\b/` | 0.99 | 7 | 634 | 66 |  |
| two-tools | two-tools | completed | no | `/\b127\b/`, `/\b(6\|six)\b/` | 1.00 | 7 | 697 | 66 |  |
| colours | colours | completed | no | `/\bred\b/`, `/\bgreen\b/`, `/\bblue\b/` | 0.95 | 7 | 613 | 66 |  |
| explain | explain | completed | no | `/\b(checkpoint\w*\|persist\w*\|record\w*\|journal\w*\|log(s\|ged\|ging)?\|database\w*)\b/` | 0.95 | 7 | 606 | 66 |  |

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
