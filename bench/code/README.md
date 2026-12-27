# Coding benchmark

Small Python projects with faults and a request, judged by tests the agent never sees.

- **What the agent gets:** the request (`tasks/<name>/issue.md`), the project's files and its own tests,
  through four tools (`workbench.py`): list the files, read one, make a new version and run its tests,
  and show what a version changed.
- **Every run has a copy of its own.** `run_tests` builds the project anew in a container without network
  and applies the agent's changes to it. A version has an id made from its content; the agent hands in
  an id. So no run can disturb another, and a task may be solved twice.
- **Right** means that every hidden test and every test of the project passes (`score.py`). Changes the
  agent made to the project's tests are undone first.
- **Modes:** `standard@1` (one agent), `verify@1` (the project's tests, then a second agent that looks
  for faults; both send the work back, twice at most) and `ultra-twice@1` (two solutions, then a third
  run that sees both and may test them).
- **Tasks** whose names end in `-p` are practice. [`AUTHORS.md`](AUTHORS.md) has the rules they were
  written by.

**Result** (2026-12-26, 3 tries of each of the 20 tasks, by the rules of [`FINAL.md`](FINAL.md)):
`standard` 9 of 60, `verify` 9, `ultra-twice` 19. `ultra-twice` is better than `standard` by 17 points
(95% interval 3 to 30); `verify` is not shown to be. Tables and limits are in the
[report](../results/README.md#coding-tasks).

To run one mode (needs a key, Docker and the image `python:3.12-slim`):

    export BENCH_CODE_STORE=/tmp/code-store PYTHONPATH=bench/code
    uv run python scripts/eval_modes.py --config bench/code/config --tasks bench/code/tasks_code.yaml \
        --modes standard@1 --repeat 3 --timeout 21600 --log standard.jsonl
    uv run python bench/code/score.py standard.jsonl --csv code.csv
