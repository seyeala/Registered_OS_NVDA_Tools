# Evaluation record: standard@1

Produced by `scripts/eval_modes.py --records`; re-run the script to replace it.

- Mode: standard@1
- Pattern: single
- Status when run: enabled
- Date: 2026-12-17
- Config: config
- Task set: core@1 (scripts/eval_tasks.yaml), 5 tasks, repeat 1
- Engine: DBOSEngine, in-process worker on a temporary SQLite system database
- Models: demo.assistant: test:test (provider test, local, simulated)
- Simulated models: all

> This run used simulated models (Pydantic AI's TestModel or FunctionModel). It proves the
> harness, not a mode's quality: such a model does not try to answer, so its quality figure
> means nothing. Enabling a mode needs a run on a real provider (ADR-0004).

## Summary

| Mode | Status | Models | Runs | Quality | Failure rate | Failed | Timed out | Cancelled | Requests | Input tokens | Output tokens | Total tokens | Mean time (s) | Max time (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| standard@1 | enabled | simulated | 5 | 0% (0/5) | 0% (0/5) | 0 | 0 | 0 | 2.0 | 140.8 | 27.0 | 167.8 | 1.23 | 2.71 |

## Runs

| Task | Run | State | Passed | Failed checks | Time (s) | Requests | Input tokens | Output tokens | Error |
|---|---|---|---|---|---|---|---|---|---|
| add | add | completed | no | `/\b42\b/` | 2.71 | 2 | 132 | 27 |  |
| word-count | word-count | completed | no | `/\b(5\|five)\b/` | 0.42 | 2 | 142 | 27 |  |
| two-tools | two-tools | completed | no | `/\b127\b/`, `/\b(6\|six)\b/` | 0.99 | 2 | 160 | 27 |  |
| colours | colours | completed | no | `/\bred\b/`, `/\bgreen\b/`, `/\bblue\b/` | 1.05 | 2 | 136 | 27 |  |
| explain | explain | completed | no | `/\b(checkpoint\|persist\|record\|journal\|log\|database)/` | 1.00 | 2 | 134 | 27 |  |

## Columns

- **Runs**: tasks times `--repeat`, one at a time.
- **Quality**: share of runs that completed and passed every check of their task.
- **Failure rate**: share of runs that did not complete, split into Failed, Timed out and
  Cancelled. A run still unfinished after `--timeout` is cancelled and counted as timed out.
- **Requests**, **Input tokens**, **Output tokens**, **Total tokens**: mean per completed run,
  from `TaskResult.usage`, across every agent of the task. Unfinished runs report no usage.
- **Mean time**, **Max time**: wall-clock seconds per run, from submission until the client
  sees the final state, including the wait for a worker to pick the task up.
