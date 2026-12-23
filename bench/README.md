# Multi-step tool benchmark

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

## Hard set

`hard/` is a second, larger benchmark for `standard@1`, `pro@1` and `ultra@1`: 20 questions over a
made-up service company, needing about 30 to 45 calls each. It was written after `ultra` was built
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
