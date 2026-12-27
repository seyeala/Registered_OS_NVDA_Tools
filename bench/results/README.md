# Benchmark report: `standard`, `pro`, `ultra` and `ultra-twice`

What was tested from 2026-12-22 to 26, what came out, and how to do it again. The answers of 815
runs and the scores of 197 coding runs are saved, so every table can be rebuilt without a model or a key. Runs that were
left out are listed under [Limits](#limits).

## In short

- On 20 hard lookup questions, 5 runs each, `ultra` got 95 of 100 right, `pro` 73 and `standard`
  68, and `ultra` used the fewest tokens.
- `ultra-twice` (below) got 85 on the same questions: better than `standard` (p = 0.004) and worse than
  `ultra` (p = 0.03), for four times `ultra`'s tokens. It was not shown to be better than `pro` (p = 0.09).
- `pro` was not shown to be better than `standard`: its 5 points are within chance.
- With its vote on, `ultra` got 14 of 15 right on the three questions it had missed before. The first
  run alone got 11 of those 15, so the vote added 3, for about twice the tokens. That is promising,
  but too few runs to prove that voting helps.
- Those sets are made-up data and one kind of work. They say nothing about general tasks.
- On 20 questions of five other kinds, 3 runs each, solving twice and settling what differs
  (`ultra-twice`) got 50 of 60 right and `standard` 38. By the rule written down before the runs it is
  better: +20 points, 95% interval +7 to +33. It used twice the tokens and 1.7 times the time.
- So `ultra` is the best mode measured for long lookups. On the general set `ultra-twice` beat `standard`,
  but `ultra` has not run there, so which of the two is better on such tasks is not known.
- On 20 coding tasks, 3 runs each, `ultra-twice` solved 19 of 60 and `standard` 9. By the rule written
  down before the runs it is better: +17 points, 95% interval +3 to +30, for 2.8 times the tokens of a
  finished run. `verify`, one agent whose work is tested and looked over by a second one, solved 9, as
  many as `standard` for as many tokens as `ultra-twice`. That `ultra-twice` is better than `verify` is
  not shown (-2 to +33).
- All of this is one model.

## What was tested

One question: do several agents, or checks by code, give more correct answers than one agent with
the same model and tools?

| Mode | How it works |
|---|---|
| `standard@1` | One agent with tools. |
| `pro@1` | A planner, the same agent, then a reviewer that may send the work back. |
| `ultra@1` | A planner lists the lookups, the agent works, code checks that each planned kind of lookup was made often enough and that lists which declare more pages were read to the end, and a reviewer runs only when something was flagged ([ADR-0012](../../docs/adr/0012-ultra-mode.md)). |
| `ultra` with its vote | All of `ultra` again from the start until two runs agree, three runs at most. |
| `ultra-twice@1` | One agent solves the task twice, separately. The same answer twice is the result; otherwise a third run gets both solutions and goes back to the source for the parts that differ ([ADR-0017](../../docs/adr/0017-solve-twice.md)). |
| `verify@1` (coding only) | One agent works; the project's own tests must pass, then a second agent looks for faults. What they find goes back, twice at most. |

| Set | Questions | Runs of each | Purpose |
|---|---|---|---|
| `multistep-before`, `multistep-after` | 8, `bench/tasks.yaml` | 5 | `pro` before and after a fix to its reviewer |
| `long-before`, `long-after` | 8, `bench/tasks_long.yaml` | 5 | The same, on longer questions written after the fix |
| `pilot` | 20, `bench/hard/tasks_pilot.yaml` | 2 | Is the hard set hard enough? `standard` should get 60 to 85% |
| `hard` | 20, `bench/hard/tasks_hard.yaml` | 5 | The main comparison |
| `vote` | 3, `bench/hard/tasks_missed.yaml` | 5 | The questions `ultra` missed at least once in `hard`, with its vote on |
| `general` | 20: `bench/mixed/tasks_mixed.yaml` and 5 of `bench/web/tasks_web.yaml` | 3 | `ultra-twice` against `standard` on different kinds of work |
| `code` | 20, `bench/code/tasks_code.yaml` | 3 | `verify` and `ultra-twice` against `standard` on coding |
| `code-repeat` | the 17 runs of `code` that reached the time limit | 1 | What the limit cost |

The `general` set has long texts that hold every fact (`records`, `policy`), logic (`proof`), and
tables to be found on the open web (`formula1`, `goals`). Its rules were fixed before it ran, in
[`FINAL.md`](../mixed/FINAL.md). Its agent has web search, opening pages and a Python sandbox
(`bench/web/config`).

The `code` set has small Python projects with faults and a request. A run counts only if every hidden
test and every test of the project passes. Its rules were fixed before it ran, in
[`FINAL.md`](../code/FINAL.md); the tools and the scoring are described in
[`bench/code`](../code/README.md).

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
three runs has that budget. In the `hard` and `general` sets `ultra-twice` had three times the budget of `standard`
for its two or three runs together. The rule for keeping `ultra` was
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
| hard | `ultra-twice@1` | 85/100 | 77 to 91% | 14 | 1 | 209,581 | 46.6 | 81.3 | 6860 s |
| vote | `ultra@1` | 14/15 | 70 to 99% | 1 | 0 | 102,331 | 24.3 | 82.9 | 428 s |
| general | `standard@1` | 38/60 | 51 to 74% | 22 | 0 | 401,094 | 7.5 | 10.1 | 1871 s |
| general | `ultra-twice@1` | 50/60 | 72 to 91% | 10 | 0 | 799,790 | 17.0 | 18.9 | 3232 s |

### Hard set, by question

| Question | Right answer | `standard@1` | `pro@1` | `ultra@1` | `ultra-twice@1` | `ultra`'s misses | `ultra-twice`'s misses |
| --- | --- | --- | --- | --- | --- | --- | --- |
| net-cost-1 | 3,733.45 | 3/5 | 4/5 | 5/5 | 5/5 |  |  |
| weight-1 | 70.20 | 2/5 | 5/5 | 5/5 | 5/5 |  |  |
| dearest-1 | W-5652 | 3/5 | 5/5 | 5/5 | 5/5 |  |  |
| net-cost-2 | 4,896.02 | 1/5 | 3/5 | 5/5 | 1/5 |  | 3035.54 |
| weight-2 | 53.65 | 3/5 | 1/5 | 3/5 | 3/5 | 37.35, 54.85 | 37.35 |
| dearest-2 | W-2348 | 3/5 | 5/5 | 5/5 | 5/5 |  |  |
| net-cost-3 | 5,686.38 | 2/5 | 4/5 | 3/5 | 2/5 | 5686.32, 5686.98 | 5044.48, 3447.64, failed |
| weight-3 | 76.80 | 2/5 | 2/5 | 5/5 | 4/5 |  | 60.70 |
| dearest-3 | W-6155 | 5/5 | 5/5 | 5/5 | 5/5 |  |  |
| net-cost-4 | 3,043.90 | 5/5 | 3/5 | 5/5 | 5/5 |  |  |
| weight-4 | 47.75 | 5/5 | 4/5 | 5/5 | 5/5 |  |  |
| dearest-4 | W-6064 | 5/5 | 4/5 | 5/5 | 5/5 |  |  |
| net-cost-5 | 2,977.28 | 3/5 | 5/5 | 5/5 | 5/5 |  |  |
| weight-5 | 33.15 | 4/5 | 5/5 | 4/5 | 4/5 | failed | 32.55 |
| dearest-5 | W-8578 | 5/5 | 5/5 | 5/5 | 5/5 |  |  |
| net-cost-6 | 4,612.84 | 1/5 | 3/5 | 5/5 | 3/5 |  | 1850.98, 2309.64 |
| weight-6 | 36.45 | 3/5 | 2/5 | 5/5 | 4/5 |  | 7.00 |
| dearest-6 | W-6961 | 4/5 | 4/5 | 5/5 | 5/5 |  |  |
| hours-harbour | 84 | 5/5 | 2/5 | 5/5 | 5/5 |  |  |
| hours-mill | 84.50 | 4/5 | 2/5 | 5/5 | 4/5 |  | 66.50 |

### Hard set, modes compared

| Hard set | Difference | Questions better / equal / worse | p |
| --- | --- | --- | --- |
| `ultra@1` against `standard@1` | +27 points | 12 / 8 / 0 | 0.0005 |
| `ultra@1` against `pro@1` | +22 points | 12 / 6 / 2 | 0.0032 |
| `pro@1` against `standard@1` | +5 points | 9 / 4 / 7 | 0.6092 |
| `ultra-twice@1` against `standard@1` | +17 points | 9 / 11 / 0 | 0.0039 |
| `ultra-twice@1` against `pro@1` | +12 points | 10 / 7 / 3 | 0.0886 |
| `ultra-twice@1` against `ultra@1` | -10 points | 0 / 14 / 6 | 0.0312 |

### Hard set, what solving twice added

| `ultra-twice` on the hard set | Runs | First answer right | Returned answer right |
| --- | --- | --- | --- |
| The two agreed | 63 | 55 | 55 |
| They differed, a third run settled it | 36 | 20 | 30 |
| **All that finished** | 99 | 75 | 85 |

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

### General set, by kind of question

| Kind | `standard` | `ultra-twice` | Tokens `standard` | Tokens `ultra-twice` | Time `standard` | Time `ultra-twice` |
| --- | --- | --- | --- | --- | --- | --- |
| records | 3/15 | 7/15 | 92,945 | 240,785 | 21 min | 49 min |
| policy | 12/15 | 14/15 | 140,141 | 341,413 | 20 min | 46 min |
| proof | 12/15 | 15/15 | 101,431 | 254,776 | 17 min | 31 min |
| formula1 | 5/9 | 9/9 | 1,773,036 | 2,949,152 | 91 min | 124 min |
| goals | 6/6 | 5/6 | 515,090 | 1,481,737 | 30 min | 34 min |
| **all** | 38/60 | 50/60 | 401,094 | 799,790 | 31 min | 54 min |

### General set, modes compared

| What | Value |
| --- | --- |
| Difference | +20 points |
| 95% interval, drawn by question | +7 to +33 points |
| Questions better / equal / worse | 10 / 8 / 2 |
| p (sign flip by question) | 0.0200 |
| A vote of the three `standard` runs: right / wrong / not sure | 12 / 1 / 7 of 20 |

### General set, by question

| Question | `standard` | Its misses | `ultra-twice` | Its misses |
| --- | --- | --- | --- | --- |
| records-1 | 1/3 | 11243, 6717 | 2/3 | 11952 |
| records-2 | 0/3 | 7844, 8790, 9938 | 1/3 | 7640, 8790 |
| records-3 | 1/3 | 12925, 14861 | 1/3 | 14641, 14641 |
| records-4 | 0/3 | 11602, 13595, 12390 | 2/3 | 14737 |
| records-5 | 1/3 | 9898, 9392 | 1/3 | 10832, 10832 |
| policy-1 | 3/3 |  | 3/3 |  |
| policy-2 | 2/3 | 1465 | 3/3 |  |
| policy-3 | 1/3 | 1680, 1634 | 3/3 |  |
| policy-4 | 3/3 |  | 3/3 |  |
| policy-5 | 3/3 |  | 2/3 | 1881 |
| proof-1 | 2/3 | 6 10 11 14 20 21 25 33 | 3/3 |  |
| proof-2 | 3/3 |  | 3/3 |  |
| proof-3 | 1/3 | 17 18 20 34, 17 18 20 34 | 3/3 |  |
| proof-4 | 3/3 |  | 3/3 |  |
| proof-5 | 3/3 |  | 3/3 |  |
| formula1-1 | 2/3 | 1694 | 3/3 |  |
| formula1-2 | 1/3 | 2035, 2037 | 3/3 |  |
| formula1-3 | 2/3 | 2164 | 3/3 |  |
| goals-1 | 3/3 |  | 3/3 |  |
| goals-2 | 3/3 |  | 2/3 | 221 |

### Coding tasks

| Mode | Solved | 95% interval | Reached the time limit | Solved, with those repeated | Tokens of a finished run | Requests |
| --- | --- | --- | --- | --- | --- | --- |
| `standard@1` | 9/60 | 8 to 26% | 1 | 9/60 | 677,991 | 17.7 |
| `verify@1` | 9/60 | 8 to 26% | 6 | 10/60 | 1,927,813 | 43.8 |
| `ultra-twice@1` | 19/60 | 21 to 44% | 10 | 21/60 | 1,882,572 | 49.0 |

### Coding tasks, modes compared

| Coding tasks | Difference | 95% interval, drawn by task | With repeats | 95% interval |
| --- | --- | --- | --- | --- |
| `ultra-twice@1` against `standard@1` | +16.7 points | +3.3 to +30.0 | +20.0 points | +5.0 to +33.3 |
| `verify@1` against `standard@1` | +0.0 points | -8.3 to +8.3 | +1.7 points | -6.7 to +10.0 |
| `ultra-twice@1` against `verify@1` | +16.7 points | -1.7 to +33.3 | +18.3 points | -1.7 to +36.7 |

### Coding tasks, by task

| Task | `standard@1` | `verify@1` | `ultra-twice@1` | `standard@1`, with repeats | `verify@1`, with repeats | `ultra-twice@1`, with repeats |
| --- | --- | --- | --- | --- | --- | --- |
| cache | 0/3 | 1/3 | 1/3 | 0/3 | 1/3 | 1/3 |
| config | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 |
| csvtool | 1/3 | 0/3 | 2/3 | 1/3 | 0/3 | 3/3 |
| diffmerge | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| events | 0/3 | 0/3 | 2/3 | 0/3 | 0/3 | 2/3 |
| grid | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| inventory | 1/3 | 1/3 | 0/3 | 1/3 | 1/3 | 0/3 |
| layout | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| ledger | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 1/3 |
| loans | 2/3 | 3/3 | 0/3 | 2/3 | 3/3 | 0/3 |
| parser | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 |
| permissions | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 | 0/3 |
| queue | 0/3 | 0/3 | 2/3 | 0/3 | 0/3 | 2/3 |
| routes | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 1/3 |
| schedule | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 1/3 |
| template | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 1/3 |
| textdoc | 2/3 | 1/3 | 2/3 | 2/3 | 1/3 | 2/3 |
| tickets | 1/3 | 1/3 | 2/3 | 1/3 | 1/3 | 2/3 |
| versions | 2/3 | 1/3 | 3/3 | 2/3 | 1/3 | 3/3 |
| workflow | 0/3 | 1/3 | 1/3 | 0/3 | 1/3 | 1/3 |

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
- **The general set.** The interval draws the 20 questions again 20,000 times (bootstrap), so it allows
  for the three runs of a question being alike. Most of the gain is on `records` and `formula1`,
  where `standard` was weakest. On `goals`, which `standard` always got right, `ultra-twice` lost one.
- **`ultra-twice` on the hard set.** In 63 of 99 finished runs the two solutions agreed, and 8 of those
  agreed on a wrong answer, which nothing then catches: in 3 of the 5 runs of `net-cost-2` both
  gave 3035.54. In the other 36 the third run brought the right answers from 20 to 30. Five times it found
  an answer that neither solution had, and twice it lost a right one. `ultra` made fewer of
  these mistakes; its check that every lookup was made may be why, but its parts were not tested alone.
- **Coding.** The interval is drawn by task, as for the general set. `ultra-twice` did better than
  `standard` on 11 of the 20 tasks and worse on 2: `loans`, where it solved none of 3 and the others
  5 of 6 between them, and `inventory`. In the planned runs no mode
  solved `config`, `diffmerge`, `grid`, `layout`, `parser` or `permissions`.
  Three comparisons were made, and the lower end of the one that passed is only 3 points above zero.
- **Settling against voting.** A vote of the three saved `standard` runs would have been right on 12 of
  the 20 questions and not sure on 7. `ultra-twice` was right in 50 of 60 runs with two or three runs
  each. So reading the source again where two solutions differ seems to give more than counting
  answers. This compares saved runs and is no live test of voting.

## Limits

- `hard`: `ultra-twice` ran on 2026-12-24 and 25, two to three days after the other modes, so a change
  of the hosted model in between cannot be ruled out. Its time is mostly waiting for the endpoint,
  which let 3 to 7 requests a minute through, and says nothing about the mode. Its one open failure
  (`net-cost-3`) reached the limit of 6 hours in that queue; it counts as wrong, and its tokens as 0.
- `hard`: the budgets were larger than those of `config/`: 1,500,000 tokens, and 4,500,000 for
  `ultra-twice`. 68 of the 100 runs of `standard`, 4 of `pro`, none of `ultra` and 29 of `ultra-twice`
  used more tokens, requests or calls than `config/` allows.
- `hard`: the last answer of the last run of some processes was not copied in time. It is taken to be
  the answer that was returned (10 of the 100 runs).
- `general`: `ultra-twice` also asks each run to list the parts of its answer, which `standard` does
  not. How much of the gain that alone gives was not measured. Its inner answers were not saved.
- `general`: `ultra` and its data check (ADR-0015) were not run on this set, so nothing here compares
  them with `ultra-twice`. In practice runs the data check was slow and often did not finish.
- `general`: in practice, on other questions, `ultra-twice` got 11 of its 12 finished tries right and
  lost 4, three to a time limit of 2 hours and one to a fault. `standard` got 18 of 27. The faults were
  repaired and the limit raised to 6 hours for both modes before the final runs, in which no run failed.
- `general`: the token budgets were 25 times those of `config/`: 5,000,000 tokens for `standard` and
  15,000,000 for `ultra-twice`. 16 of the 60 runs of each used more than `config/` allows, almost all
  on web tables. With those limits they would have been stopped, so the scores hold for the larger ones.
- `general`: the questions of each kind come from one generator or one web page family. Five kinds are
  more than one, and still not every task.
- `code`: 17 of the 180 runs reached the limit of 6 hours, 1 of `standard`, 6 of `verify` and 10 of
  `ultra-twice`, much of it waiting for the shared endpoint. They count as wrong. Each was run once
  more afterwards, with the endpoint less busy, and none reached the limit; 3 of the 17 were solved.
  The scores with those repeats are given beside the planned ones and are not the main result, because
  only the modes that are slow gain from them.
- `code`: one run of `verify` (`config`, try 3) ended at the model's own limit for one answer and counts
  as wrong. Tokens are means of the runs that finished; the time of a run was not saved.
- `code`: the budgets were 5,000,000 tokens for `standard` and 15,000,000 for the other two. `pro` and
  `ultra` did not run on it. The tasks were written by AI agents.
- One model. All sets but `general` and `code` are one kind of work: long lookups followed by arithmetic, which
  `ultra` was designed for, with tools that only read.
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

    # the hard set: standard@1, pro@1, ultra@1 and ultra-twice@1
    PYTHONPATH=bench/hard uv run python scripts/eval_modes.py --config bench/hard/config \
        --tasks bench/hard/tasks_hard.yaml --modes ultra@1 --repeat 5 --timeout 1800 --log ultra.jsonl

    # (ultra-twice@1 ran with --timeout 21600, because the endpoint was slow)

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

    # the general set; the same with bench/web/tasks_web.yaml, of which the first three formula1 and
    # the first two goals questions count (the others were not run). It needs a SearXNG server and
    # Docker (docs/adr/0013-web-and-code-tools.md) and AGENT_RT_SEARCH_URL
    uv run python scripts/eval_modes.py --config bench/web/config --tasks bench/mixed/tasks_mixed.yaml \
        --modes standard@1 ultra-twice@1 --repeat 3 --timeout 21600 --log general.jsonl

    uv run python bench/hard/score.py ultra.jsonl vote.jsonl

For the coding tasks see [`bench/code`](../code/README.md).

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
| `hard`, `ultra-twice` | `b271015`, with the requests sent through a later `bench/pace.py` |
| `code`, `code-repeat` | `3ae9c6b`, with all requests sent through `bench/pace.py --per-minute 25` |
| `general` | `fb3bef3`, with all requests sent through `bench/pace.py --per-minute 18` |

The vote therefore appears as `ultra@1` in the saved runs; `ultra-vote@1` is the same mode with
that line in it. All ran on Python 3.12 on Windows with the versions in `uv.lock`.

## The saved runs

`multistep.csv`, `hard.csv`, `hard-twice.csv`, `vote.csv` and `general.csv` have one row per run: `set`, `mode`, `task`, `run`,
`state`, `last_line` (of the answer), `requests`, `tool_calls`, `input_tokens`, `output_tokens`,
`seconds` and `error`. `vote.csv` and `hard-twice.csv` add `inner_answers`, the last line of each run behind the vote.
`code.csv` has the verdict of the hidden tests instead of an answer: `right`, `reason` (the tests that
failed) and `version`; its `seconds` are 0 because they were not saved.
Three second runs finished too late to be saved and are shown as `(not saved)`.
