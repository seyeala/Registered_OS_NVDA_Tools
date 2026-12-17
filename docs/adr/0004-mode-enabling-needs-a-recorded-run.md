# ADR-0004: A mode is enabled only with a recorded evaluation run on real models

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP12 asks for `scripts/eval_modes.py`, which runs a small task set under each mode and tabulates quality, cost, time and failure rate, and states: "A mode may be set to `enabled` only with a recorded run." `ModeDef.status` is a free-form string; `standard@1` has been `enabled` since the sample config was added (WP2), and WP11 added `pro@1` as `proposed` until an evaluation enables it.

The automated suite runs offline, on Pydantic AI's `TestModel` and `FunctionModel`. Those models do not try to answer a task: `TestModel` calls every tool with generated arguments and returns a summary of the results, and a `FunctionModel` returns whatever its script says. A run on them shows that the harness, engine and pattern work and how many requests a mode makes, but says nothing about the quality of a mode's answers. Real providers need the owner's keys and cost money, so they are never called by the automated tests.

Checked upstream: Pydantic Evals 2.82.0, installed with `pydantic-ai`, provides datasets in YAML, deterministic evaluators (`Contains`), custom evaluators, `repeat` and `max_concurrency=1`, per-case attributes and metrics, and task durations. BUILD_PLAN design rule 7 says to reuse upstream, so the harness uses it rather than its own runner.

## Decision

1. **Harness.** `scripts/eval_modes.py` runs a Pydantic Evals dataset (`scripts/eval_tasks.yaml`, task set `core@2`) under each mode through the runtime itself: an in-process worker on a temporary SQLite system database, with `api.create`, `api.status` and `api.result`, one task at a time. Checks must be deterministic: `Matches` (a regular expression, defined by the script) or Pydantic Evals' `Contains`, `Equals` and `EqualsExpected`. The script refuses a task set with any other evaluator, such as `LLMJudge` or `GEval`, which would call a judge model. A run passes when it completed and every check of its task passed.
2. **Records.** `--records docs/eval` writes one file per mode, `docs/eval/<id>@<version>.md`. It states the date, config directory, task set and version, engine, the model (`system:model_name`, as Pydantic AI reports it) and provider of every agent the mode uses, a `- Simulated models: none|some|all` line and a `- Completed runs: N/M` line, followed by the summary row and one row per run. Errors appear as their exception type only, so a record carries no endpoint or response body.
3. **The rule.** A mode file may say `status: enabled` only if its record exists, says `Simulated models: none`, and has at least one completed run. `tests/unit/test_mode_records.py` enforces this for every mode in `config/`. A record from simulated models never enables a mode, and neither does a record in which every run failed (a bad key or an unreachable endpoint says nothing about the mode).
4. **Exception.** `standard@1` was enabled before this rule as the day-one mode (one agent run, no orchestration). Its committed record is an offline run, allowed by name in the test until the owner records a run on a real provider. The test then fails until the name is removed from the list, so the exception cannot outlive its reason.
5. **`pro@1` stays `proposed`.** Its committed record is the same offline run. Enabling it needs the owner to run `uv run python scripts/eval_modes.py --config DIR --modes standard pro --records docs/eval`, where `DIR` is a config whose agents (the same ids) use real providers, review the table, set `status: enabled` and commit both. Paths in a record are relative to the repository; a config directory or task set outside it appears by its name only, whatever the working directory.
6. **No numeric threshold.** The rule requires a recorded real run with at least one completed run, not a minimum quality or maximum failure rate. The completed-run floor only rules out a record that measured nothing. The owner judges the figures; a threshold can be added by a later ADR once real runs exist to calibrate it.

## Consequences

- Enabling a mode is a reviewed change that includes its evidence.
- Re-running the script offline with `--records docs/eval` overwrites records. If that replaces a real run of an enabled mode, the test fails, which is intended. Because a mode leaves the exception list once it has a real record (decision 4), this holds for `standard@1` too.
- A run still unfinished after `--timeout` is cancelled and counted as timed out, but the script does not wait for it to stop. The engine marks the task cancelled at once, while cancellation takes effect only at the run's next step boundary, so its current step (a model request or tool call) may overlap the next run, and the tokens it spends are not counted. The runtime offers no engine-neutral way to wait for the step to end, so the records say so instead.
- Quality on the offline run is 0% for both modes, because the test model does not answer. The committed offline table is evidence that the harness works, not a comparison of the modes.
- `status` is still not checked at run time: `modes.resolve` runs a `proposed` mode if asked. Whether it should refuse is a separate decision.
- The task set has five small tasks; real comparisons will want more, and a new version of the set whenever its cases change.
- Pydantic Evals is used from a script and its tests, not from `src/agent_runtime`, so the import table is unchanged. Because they import it directly, `pyproject.toml` names `pydantic-evals` in the `dev` dependency group rather than relying on `pydantic-ai` to bring it in; `uv.lock` keeps it at 2.82.0, the version `pydantic-ai` 2.82.0 requires.

## Evidence

`uv run python scripts/eval_modes.py --modes standard pro --out docs/eval/results-offline.md --records docs/eval` on the sample config (test model, offline) produced the committed table and records. `tests/unit/test_mode_records.py` passes, and fails for an enabled mode with no record, an offline record, a mixed record, another mode's record, a record with no completed run or no run count, and for an exception-list entry whose record is on real models. `tests/integration/test_eval_modes.py` runs the script end to end on a two-task set with scripted agents, from a working directory above the files, and checks that a bad task set (missing file, bad YAML, unknown or non-deterministic evaluator, bad regular expression, missing input) exits with code 2 and a one-line error. No run on a real provider has been made.
