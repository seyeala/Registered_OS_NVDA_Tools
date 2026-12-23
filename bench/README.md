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
