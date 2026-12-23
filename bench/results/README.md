# Benchmark report: `standard`, `pro` and `ultra`

What was tested on 2026-12-22 and 23, what came out, and how to do it again. The answers of the 595
runs reported here are saved, so every table can be rebuilt without a model or a key. Runs that were
left out are listed under [Limits](#limits).

## In short

- On 20 hard lookup questions, 5 runs each, `ultra` got 95 of 100 right, `pro` 73 and `standard`
  68, and `ultra` used the fewest tokens.
- `pro` was not shown to be better than `standard`: its 5 points are within chance.
- With its vote on, `ultra` got 14 of 15 right on the three questions it had missed before. The first
  run alone got 11 of those 15, so the vote added 3, for about twice the tokens. That is promising,
  but too few runs to prove that voting helps.
- This is one model, made-up data and one kind of work. It says nothing about general tasks.

## What was tested

One question: do several agents, or checks by code, give more correct answers than one agent with
the same model and tools?

| Mode | How it works |
|---|---|
| `standard@1` | One agent with tools. |
| `pro@1` | A planner, the same agent, then a reviewer that may send the work back. |
| `ultra@1` | A planner lists the lookups, the agent works, code checks that each planned kind of lookup was made often enough and that lists which declare more pages were read to the end, and a reviewer runs only when something was flagged ([ADR-0012](../../docs/adr/0012-ultra-mode.md)). |
| `ultra` with its vote | All of `ultra` again from the start until two runs agree, three runs at most. |

| Set | Questions | Runs of each | Purpose |
|---|---|---|---|
| `multistep-before`, `multistep-after` | 8, `bench/tasks.yaml` | 5 | `pro` before and after a fix to its reviewer |
| `long-before`, `long-after` | 8, `bench/tasks_long.yaml` | 5 | The same, on longer questions written after the fix |
| `pilot` | 20, `bench/hard/tasks_pilot.yaml` | 2 | Is the hard set hard enough? `standard` should get 60 to 85% |
| `hard` | 20, `bench/hard/tasks_hard.yaml` | 5 | The main comparison |
| `vote` | 3, `bench/hard/tasks_missed.yaml` | 5 | The questions `ultra` missed at least once in `hard`, with its vote on |

A hard question looks like this (`weight-2`, right answer 53.65):

> What is the total weight in kg of the parts used in the closed work orders at the site Harbour
> House in region South? Give 2 decimals. Use the tools for every fact; do not guess. End with one
> line: ANSWER: <value>

The agent has nine small tools, such as `list_work_orders`, `get_part` and `calculate`
(`bench/hard/service_tools.py`), and needs between about 20 and 50 calls, depending on the question. It has to read every page of the
lists and leave out work orders that were replaced. The data is random but fixed by a seed.

**Scoring.** The right answers are computed from the data by code. For the hard and pilot sets this is
done a second time by separate code that uses only the agent's tools, and the two must agree
(`make_hard_tasks.py`). The second calculation of costs and weights was added after the runs; it
changed no answer. The two smaller sets are computed once (`bench/make_tasks.py`). An answer counts when its last line is `ANSWER:` and the right value.
No model judges anything.

**Fairness.** All modes had the same model, tools and budgets; with the vote, each of the up to
three runs has that budget. The rule for keeping `ultra` was
written before the hard set was run (ADR-0012), and no mode was changed after seeing it. The vote
was added later, because of what `ultra` missed.

**Model.** NVIDIA's `nvidia/nemotron-3.5-super-vl-120b-a12b` for every role, on NVIDIA's hosted API
with its default settings (no temperature or seed set).

## Results

`report.py` writes this part from the saved runs. Tokens, requests, tool calls and time are means
per run; `before` and `after` refer to the reviewer fix, which does not touch `standard`.

<!-- report.py: start -->

### All sets

| Set | Mode | Correct | 95% interval | Wrong, returned as done | Failed openly | Tokens | Requests | Tool calls | Time |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| multistep-before | `standard@1` | 38/40 | 83 to 99% | 2 | 0 | 12,990 | 7.1 | 10.4 | 27 s |
| multistep-before | `pro@1` | 37/40 | 80 to 97% | 3 | 0 | 29,381 | 16.0 | 20.6 | 100 s |
| multistep-after | `pro@1` | 39/40 | 87 to 100% | 1 | 0 | 17,579 | 9.7 | 11.6 | 63 s |
| long-before | `pro@1` | 37/40 | 80 to 97% | 3 | 0 | 54,405 | 20.8 | 37.5 | 147 s |
| long-after | `standard@1` | 36/40 | 77 to 96% | 4 | 0 | 51,808 | 15.2 | 20.9 | 61 s |
| long-after | `pro@1` | 39/40 | 87 to 100% | 1 | 0 | 43,131 | 15.1 | 21.0 | 91 s |
| pilot | `standard@1` | 30/40 | 60 to 86% | 10 | 0 | 94,473 | 24.3 | 30.8 | 87 s |
| hard | `standard@1` | 68/100 | 58 to 76% | 32 | 0 | 96,672 | 23.1 | 34.5 | 85 s |
| hard | `pro@1` | 73/100 | 64 to 81% | 27 | 0 | 82,904 | 20.3 | 40.1 | 198 s |
| hard | `ultra@1` | 95/100 | 89 to 98% | 4 | 1 | 50,814 | 11.5 | 38.5 | 165 s |
| vote | `ultra@1` | 14/15 | 70 to 99% | 1 | 0 | 102,331 | 24.3 | 82.9 | 428 s |

### Hard set, by question

| Question | Right answer | `standard@1` | `pro@1` | `ultra@1` | `ultra`'s misses |
| --- | --- | --- | --- | --- | --- |
| net-cost-1 | 3,733.45 | 3/5 | 4/5 | 5/5 |  |
| weight-1 | 70.20 | 2/5 | 5/5 | 5/5 |  |
| dearest-1 | W-5652 | 3/5 | 5/5 | 5/5 |  |
| net-cost-2 | 4,896.02 | 1/5 | 3/5 | 5/5 |  |
| weight-2 | 53.65 | 3/5 | 1/5 | 3/5 | 37.35, 54.85 |
| dearest-2 | W-2348 | 3/5 | 5/5 | 5/5 |  |
| net-cost-3 | 5,686.38 | 2/5 | 4/5 | 3/5 | 5686.32, 5686.98 |
| weight-3 | 76.80 | 2/5 | 2/5 | 5/5 |  |
| dearest-3 | W-6155 | 5/5 | 5/5 | 5/5 |  |
| net-cost-4 | 3,043.90 | 5/5 | 3/5 | 5/5 |  |
| weight-4 | 47.75 | 5/5 | 4/5 | 5/5 |  |
| dearest-4 | W-6064 | 5/5 | 4/5 | 5/5 |  |
| net-cost-5 | 2,977.28 | 3/5 | 5/5 | 5/5 |  |
| weight-5 | 33.15 | 4/5 | 5/5 | 4/5 | failed |
| dearest-5 | W-8578 | 5/5 | 5/5 | 5/5 |  |
| net-cost-6 | 4,612.84 | 1/5 | 3/5 | 5/5 |  |
| weight-6 | 36.45 | 3/5 | 2/5 | 5/5 |  |
| dearest-6 | W-6961 | 4/5 | 4/5 | 5/5 |  |
| hours-harbour | 84 | 5/5 | 2/5 | 5/5 |  |
| hours-mill | 84.50 | 4/5 | 2/5 | 5/5 |  |

### Hard set, modes compared

| Hard set | Difference | Questions better / equal / worse | p |
| --- | --- | --- | --- |
| `ultra@1` against `standard@1` | +27 points | 12 / 8 / 0 | 0.0005 |
| `ultra@1` against `pro@1` | +22 points | 12 / 6 / 2 | 0.0032 |
| `pro@1` against `standard@1` | +5 points | 9 / 4 / 7 | 0.6092 |

### What a vote would have given, from the saved answers of the hard set

| Mode | One run right | Vote right | Vote wrong | Vote not sure |
| --- | --- | --- | --- | --- |
| `standard@1` | 68% | 70.5% | 9.5% | 20.0% |
| `pro@1` | 73% | 76.5% | 13.5% | 10.0% |
| `ultra@1` | 95% | 97.0% | 0.0% | 3.0% |

### Live vote on the questions `ultra` had missed

| Question | Without a vote, 2026-12-22 | First run alone, 2026-12-23 | With the vote, 2026-12-23 | Tokens without | Tokens with |
| --- | --- | --- | --- | --- | --- |
| weight-2 | 3/5 | 3/5 | 4/5 | 36,313 | 89,099 |
| net-cost-3 | 3/5 | 3/5 | 5/5 | 72,631 | 147,910 |
| weight-5 | 4/5 | 5/5 | 5/5 | 43,661 | 69,986 |
| **All three** | **10/15** | **11/15** | **14/15** | 50,868 | 102,331 |

### Every live vote

| Question | Try | Answer of each run | Returned | Right | Tokens | Time |
| --- | --- | --- | --- | --- | --- | --- |
| weight-2 | 1 | 37.35 / 53.65 / 37.35 | 37.35 | **no** | 81,313 | 354 s |
| weight-2 | 2 | 37.35 / 53.65 / 53.65 | 53.65 | yes | 96,452 | 358 s |
| weight-2 | 3 | 53.65 / 53.65 | 53.65 | yes | 74,101 | 225 s |
| weight-2 | 4 | 53.65 / 54.85 / 53.65 | 53.65 | yes | 114,664 | 552 s |
| weight-2 | 5 | 53.65 / (not saved) | 53.65 | yes | 78,965 | 384 s |
| net-cost-3 | 1 | 5686.38 / 5686.38 | 5686.38 | yes | 152,801 | 712 s |
| net-cost-3 | 2 | 5682.78 / 5686.38 / 5686.38 | 5686.38 | yes | 171,456 | 702 s |
| net-cost-3 | 3 | 5741.38 / 5686.38 / 5686.38 | 5686.38 | yes | 176,932 | 620 s |
| net-cost-3 | 4 | 5686.38 / 5686.38 | 5686.38 | yes | 116,481 | 367 s |
| net-cost-3 | 5 | 5686.38 / (not saved) | 5686.38 | yes | 121,878 | 466 s |
| weight-5 | 1 | 33.15 / 33.15 | 33.15 | yes | 60,063 | 326 s |
| weight-5 | 2 | 33.15 / 33.15 | 33.15 | yes | 75,701 | 346 s |
| weight-5 | 3 | 33.15 / 33.15 | 33.15 | yes | 67,043 | 264 s |
| weight-5 | 4 | 33.15 / 33.15 | 33.15 | yes | 80,279 | 408 s |
| weight-5 | 5 | 33.15 / (not saved) | 33.15 | yes | 66,843 | 340 s |

<!-- report.py: end -->

## How to read them

- **`ultra` against the others.** The five runs of a question are not independent, so p compares
  the modes question by question (paired sign-flip test, two-sided).
- **The 95% intervals** (Wilson) treat every run as independent, so they are somewhat too narrow.
- **The estimate of the vote** takes every three of the five saved answers to a question. It
  predicted no wrong answer for `ultra`. The live test had one: `weight-2`, try 1, where 37.35 came
  up twice. A vote cannot catch a mistake that the model repeats.
- **The live vote.** The first run alone was right in 11 of 15, the vote in 14: it corrected three
  answers, missed one and spoiled none. Three corrections against none could still be chance
  (sign test, p = 0.25). The three questions were chosen because `ultra` had missed
  them, so 14 of 15 is not a score for `ultra` in general, and part of the gain over 10 of 15 is
  expected when missed questions are simply asked again.

## Limits

- One model, and one kind of work: long lookups followed by arithmetic, which `ultra` was designed
  for. The tools only read.
- One of the three paged lists tells the runtime that it has more pages (`more` in `tools.yaml`).
  Only `ultra` uses that, and its share of the gain was not measured.
- The parts of `ultra` were not tested one by one, so which of them helps is not known.
- Several runs shared one machine and one rate-limited endpoint, so times are approximate.
- Two misses in `hard`, one of `standard` and one of `pro`, gave the right value without the
  `ANSWER:` line.
- Runs left out, all on `bench/tasks.yaml`: a first trial (8 runs each, `standard` 7 right and `pro`
  7 right), and 40 runs of a `pro` variant in which a checker looks every fact up again
  (`execute_verify`). **That variant got 40 of 40 right**, with 33,610 tokens and 70 s a run. It was
  dropped to keep one version of `pro`, before its score was known, not because it did badly. It was
  never run on the long or hard sets, and `pro` after its fix got 39 of 40 on this set, so whether it
  is better is open.
- Not saved here: the answers above their last line, and the agents' tool calls.

## Do it again

### Rebuild the tables (no key, seconds; only `uv sync` needs a network)

    uv sync
    uv run python bench/results/report.py

`--write` puts them into this file. Every saved answer is scored again against its question.

### Check the questions and their answers (no key)

    PYTHONPATH=bench/hard uv run python bench/hard/make_hard_tasks.py
    PYTHONPATH=bench/hard BENCH_HARD_SEED=7 uv run python bench/hard/make_hard_tasks.py
    uv run python bench/make_tasks.py
    git diff --exit-code bench

### Ask the model again (needs a key, costs tokens)

Set `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` (`https://integrate.api.nvidia.com/v1`) and
`NVIDIA_CHAT_MODEL` (the model above) in the environment. Then, one command per mode:

    # the hard set: standard@1, pro@1 and ultra@1
    PYTHONPATH=bench/hard uv run python scripts/eval_modes.py --config bench/hard/config \
        --tasks bench/hard/tasks_hard.yaml --modes ultra@1 --repeat 5 --timeout 1800 --log ultra.jsonl

    # the live vote
    PYTHONPATH=bench/hard uv run python scripts/eval_modes.py --config bench/hard/config \
        --tasks bench/hard/tasks_missed.yaml --modes ultra-vote@1 --repeat 5 --timeout 3600 \
        --log vote.jsonl

    # the pilot
    PYTHONPATH=bench/hard BENCH_HARD_SEED=7 uv run python scripts/eval_modes.py \
        --config bench/hard/config --tasks bench/hard/tasks_pilot.yaml --modes standard@1 \
        --repeat 2 --timeout 1800 --log pilot.jsonl

    # the two smaller sets
    PYTHONPATH=bench uv run python scripts/eval_modes.py --config bench/config \
        --tasks bench/tasks_long.yaml --modes standard@1 pro@1 --repeat 5 --timeout 900 --log long.jsonl
    PYTHONPATH=bench uv run python scripts/eval_modes.py --config bench/config \
        --tasks bench/tasks.yaml --modes standard@1 pro@1 --repeat 5 --timeout 900 --log multistep.jsonl

    uv run python bench/hard/score.py ultra.jsonl vote.jsonl

On Windows set `PYTHONPATH` as an environment variable first, and `BENCH_HARD_SEED=7` for the pilot
only: with the wrong seed the questions are asked over other data and right answers count as wrong.

The scores will not come out exactly
the same: the model's answers vary from run to run, and the hosted model may change.

### The code that was run

| Sets | Commit |
|---|---|
| `multistep-before`, `long-before` | `7a5992a`, with `bench/` of `6a21dc4` |
| `multistep-after`, `long-after` | `decc989`, with `bench/` of `6a21dc4` |
| `pilot`, `hard` | `d2baa39` |
| `vote` | `820cbfe`, with `vote: auto` added to `bench/hard/config/modes/ultra.v1.yaml`; the questions are those of `tasks_missed.yaml`, saved in a later commit |

The vote therefore appears as `ultra@1` in the saved runs; `ultra-vote@1` is the same mode with
that line in it. All ran on Python 3.12 on Windows with the versions in `uv.lock`.

## The saved runs

`multistep.csv`, `hard.csv` and `vote.csv` have one row per run: `set`, `mode`, `task`, `run`,
`state`, `last_line` (of the answer), `requests`, `tool_calls`, `input_tokens`, `output_tokens`,
`seconds` and `error`. `vote.csv` adds `inner_answers`, the last line of each run behind the vote.
Three second runs finished too late to be saved and are shown as `(not saved)`.
