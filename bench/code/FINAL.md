# Final comparison on coding tasks: fixed before it ran

Written down before the first run on a final task, so that the result cannot choose its own rules.

- **Tasks:** the 20 of `tasks_code.yaml`. No mode has run on them, and no prompt, tool or mode was
  changed after looking at them.
- **Runs:** three tries of each task in each of `standard@1`, `verify@1` and `ultra-twice@1`, all at the
  same time, 6 hours at most for a try, code `3ae9c6b`. `verify` and `ultra-twice` may use three times
  the budget of `standard`.
- **Measure:** the share of tries in which every hidden test and every test of the project passes
  (`score.py`). A try that hands nothing in counts as wrong.
- **Rule:** `verify` or `ultra-twice` is better than `standard` if its share is higher and the 95%
  interval of the difference, drawn again by task (bootstrap over the 20 tasks), lies above zero.
  Otherwise it is not shown to be better. The two are compared with each other in the same way. These
  are three comparisons, so one that only just passes is weak evidence.
- Tokens and time are reported beside it. Runs that a fault of the benchmark itself ended are named,
  and repeated for all modes alike.

Practice, on six other tasks with one try each, is not counted: `standard` 3 of 6, `verify` 3 of 6,
`ultra-twice` 4 of 5 with one still running. `standard`'s score, about half, was the difficulty wanted,
so no task was changed.

The tasks are fair as far as we can check: for 25 of the 26 somebody who saw only what the agent sees
wrote a solution, and all 25 pass the hidden tests. Those who wrote and checked the tasks were
themselves AI agents.
