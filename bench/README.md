# Multi-step tool benchmark

**The full report, with the saved runs and how to repeat them, is in
[results/README.md](results/README.md).** This page describes the task sets.

Compares `standard@1` (one agent) with `pro@1` (plan, execute, review) on questions that need
several dependent tool calls over a small made-up shop (`shop_tools.py`). Every expected answer
is computed from the shop's data by `make_tasks.py`, not by a model.

- `tasks.yaml` (`multistep@1`): 8 tasks over customers with 2 to 5 orders.
- `tasks_long.yaml` (`multistep-long@1`): 8 tasks over customers with 7 to 11 orders, written
  after pro's reviewer fix was settled, so the fix was not tuned on it.

Both modes have the same budgets here. With `NVIDIA_API_KEY`, `NVIDIA_BASE_URL` and
`NVIDIA_CHAT_MODEL` set, and `bench` on `PYTHONPATH`:

    python scripts/eval_modes.py --config bench/config --tasks bench/tasks_long.yaml \
        --modes standard@1 pro@1 --repeat 5 --timeout 900 --log runs.jsonl

## Results, 2026-12-22

One model (NVIDIA's `nemotron-3.5-super-vl-120b-a12b`), 8 tasks, 5 runs each. Time and tokens are
means per run. Two sets of runs shared the machine at times, so times are approximate.

| Mode | `tasks.yaml` | Time | Tokens | `tasks_long.yaml` | Time | Tokens |
|---|---|---|---|---|---|---|
| `standard@1` | 38/40 | 27 s | 12,990 | 36/40 | 61 s | 51,808 |
| `pro@1` before the reviewer fix | 37/40 | 100 s | 29,381 | 37/40 | 147 s | 54,405 |
| `pro@1` | 39/40 | 63 s | 17,579 | 39/40 | 91 s | 43,131 |

`pro` is slower than `standard` on both sets and used fewer tokens on the long one. Its lead, 78 of
80 against 74 of 80, is too small to rule out chance (Fisher's exact test, p = 0.28). Every miss of
every mode was a wrong answer returned as completed.

## Hard set

`hard/` is a second, larger benchmark for `standard@1`, `pro@1` and `ultra@1`: 20 questions over a
made-up service company, needing between about 20 and 50 calls each. It was written after `ultra` was built
and before `ultra` had run on any real model.

- **Final set** `tasks_hard.yaml`, and a **pilot set** `tasks_pilot.yaml` with the same kinds of
  question over other random data (`BENCH_HARD_SEED=7`). Only `standard` runs the pilot, to check
  that the difficulty can separate the modes. No mode is changed after seeing the final set.
- All modes have the same budgets, model and tools.
- Three lists are paged. Only `list_assets` declares it (`more`), so `ultra` gets no help from
  code on the other two.
- `hard/score.py` counts wrong answers returned as completed apart from tasks that failed openly.

The rule for keeping `ultra` is in ADR-0012: at least 15 points above `standard`, not below `pro`,
at most twice `standard`'s tokens.

    PYTHONPATH=bench/hard python scripts/eval_modes.py --config bench/hard/config \
        --tasks bench/hard/tasks_hard.yaml --modes ultra@1 --repeat 5 --timeout 1800 --log ultra.jsonl

### Results, 2026-12-22 to 23

Same model as above, 20 tasks, 5 runs each. The pilot came first: `standard` got 30/40 with 94,473
tokens a run, inside the 60 to 85% range, so the difficulty was kept.

| Mode | Correct | 95% interval | Wrong, returned as done | Failed openly | Tokens | Model requests | Time |
|---|---|---|---|---|---|---|---|
| `standard@1` | 68/100 | 58 to 76% | 32 | 0 | 96,672 | 23.1 | 85 s |
| `pro@1` | 73/100 | 64 to 81% | 27 | 0 | 82,904 | 20.3 | 198 s |
| `ultra@1` | 95/100 | 89 to 98% | 4 | 1 | 50,814 | 11.5 | 165 s |

Tokens, requests and time are means per run. The three modes ran at the same time on one machine
and endpoint, so times are approximate.

- **`ultra` meets the rule in ADR-0012:** 27 points above `standard`, 22 above `pro`, about half of
  `standard`'s tokens.
- The five runs of a question are not independent, so the modes were also compared by question
  (paired sign-flip test over the 20 questions): `ultra` against `standard` p = 0.0005, against
  `pro` p = 0.003, `pro` against `standard` p = 0.61. `ultra` was never below `standard` on a
  question, and below `pro` on two, by one run each.
- `pro`'s 5 points over `standard` are within chance.
- Two misses, one of `standard` and one of `pro`, gave the right value without the required
  `ANSWER:` line. Counting them as right changes no conclusion.
- `ultra`'s misses are on three questions: `weight-2` and `net-cost-3` (two wrong answers each) and
  `weight-5` (failed as not verified).

Limits: one model; made-up data; one kind of work, long lookups followed by arithmetic, which is
what `ultra` was designed for; read-only tools. One of the three paged lists declares `more`, which
only `ultra` uses, and its share of the gain was not measured.

### `ultra` with its vote, 2026-12-23

The three questions `ultra` missed at least once, asked again five times each with `vote: auto`
(mode `ultra-vote@1` in `hard/config`): 14 of 15 right, against 11 of 15 for the first
runs alone, and 10 of 15 without a vote the day before. A run took 102,331 tokens against 50,868.
They were chosen because `ultra` missed them, and there are too few runs to prove that voting helps,
so this is no score for `ultra` in general. Details are in the [report](results/README.md).

### `ultra-twice` on the hard set: fixed before it ran

- The 20 questions of `tasks_hard.yaml`, 5 runs each, as the other modes had. No prompt and no part of
  the flow was changed for it, and its budgets are three times those of `standard` for its two or
  three runs together. A run without an answer counts as wrong.
- It is compared, question by question (paired sign-flip test), with the saved runs of `standard`
  (68/100) and `ultra` (95/100). It is better or worse only if p is below 0.05. Those runs are from two
  days earlier, so a change of the hosted model in between cannot be ruled out.
- Reported beside it: tokens, time, and how often the first of its answers alone was right.

Result, 2026-12-24 to 25:

| Mode | Correct | 95% interval | Wrong, returned as done | Failed openly | Tokens | Model requests |
|---|---|---|---|---|---|---|
| `ultra-twice@1` | 85/100 | 77 to 91% | 14 | 1 | 209,581 | 46.6 |

By these rules it is better than `standard` (+17 points, p = 0.004) and worse than `ultra` (-10
points, p = 0.03). The first of its answers alone was right in 75 of the 99 runs that finished. Time
was mostly waiting for the endpoint. The failed run reached the limit of 6 hours in that queue.

## General set

`mixed/` and `web/` compare `standard@1` with `ultra-twice@1` on 20 questions of five kinds: long
records, rules, logic, and two kinds of tables on the open web. The rules were fixed before the runs
([FINAL.md](mixed/FINAL.md)). Same model as above, 3 runs each, 2026-12-24:

| Mode | Correct | 95% interval | Wrong, returned as done | Failed openly | Tokens | Time |
|---|---|---|---|---|---|---|
| `standard@1` | 38/60 | 51 to 74% | 22 | 0 | 401,094 | 1,871 s |
| `ultra-twice@1` | 50/60 | 72 to 91% | 10 | 0 | 799,790 | 3,232 s |

`ultra-twice` is better by those rules: +20 points, 95% interval +7 to +33. `pro` and `ultra` have
not run on this set. Scores by kind and by question are in
the [report](results/README.md).
