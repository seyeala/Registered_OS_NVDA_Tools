# ADR-0014: Mode `ultra` records pairs of runs as training data

- **Status:** Proposed
- **Date:** 2026-12-23

## Context

On long lookup questions `ultra` was right more often than one plain run of the same model
([report](../../bench/results/README.md)). A model fine-tuned on how `ultra` gets there might do it
in one run. That needs, for the same question, what both did: every tool call, its result and
the answer.

## Decision

**A second task, not a new mode.** A mode field `pair` (default `false`; `true` in the sample
`ultra@1`; overridable per task) makes `api.create` submit two tasks: the one asked for, and one
run of the same executor, tools, endpoint and budgets, with id `<task id>-single`. Both are ordinary
durable tasks that run at the same time. The caller gets the first and never waits for the second.
Cancelling the first cancels both.

**What is saved.** When its pattern ends, also with an error, each side writes
`<task id>.mode.json` or `<task id>.single.json` in `$AGENT_RT_PAIRS_DIR`: the task, mode, state,
output or error, usage, models and every agent's messages with its role and attempt, which attempt
gave the answer and whether a vote chose it. The single side also saves the definitions of the
executor's tools: asking the tools' servers takes time, and nobody waits for that side. The file
is written in the recorded step both engines already have, so a recovered task writes the same
history. Whatever goes wrong while saving, the task keeps its result.

**No pair** when the executor has a tool that writes or asks for approval, because nothing may
be done twice. `code.run_python` is allowed: its code has no network and no host files.

**Export.** `scripts/export_pairs.py` writes `sft.jsonl` (the mode's right runs) and
`preference.jsonl` (the mode's run over the single run, where only the mode is right). `ultra` can be
wrong, so it needs a reason to call an answer right: a known answer (`--answers`), or a vote.
`--unchecked` trusts all answers, and teaches `ultra`'s mistakes too. The planner's list and the
executor's calls become one conversation of one agent, because one model is to be trained.

Contract changes: `ModeDef.pair`, `ResolvedRun.pair` and `PairSide`.

## Consequences

- Each `ultra` task costs one plain run more, and both share the endpoint's rate limit. Nothing
  holds the second run back when the endpoint is busy; if its requests keep failing, the pair has
  no single side to compare with.
- The files hold prompts and full tool results: private data if the tools read any. They are
  readable by the worker's user only (on Windows, whoever the folder allows) and are never deleted
  by the runtime. The training sets made from them are just as private. Git ignores both under their
  usual names.
- An answer in a sentence cannot be compared, so it is never called wrong. Tasks that ask for a
  last line `ANSWER: ...` give the most pairs.
- Submitting again with the key of an existing task starts no single run.
- Upgrade every worker before submitting: an older one ignores the new field and saves nothing.
- `scripts/eval_modes.py` turns pairs off, so benchmark questions stay out of the training data and
  timings are not disturbed.
- A history above 1.5 million characters compressed is left out, because Temporal refuses larger
  step arguments; the file then says so.
- A task cancelled or timed out saves nothing.
- Before training, check that the model's and the endpoint's terms allow training on its output.

## Evidence

Offline tests: `tests/unit/test_pairs.py`, `tests/integration/test_pairs_engine.py`. No model has been
fine-tuned on these files yet, so whether it helps is not known.
