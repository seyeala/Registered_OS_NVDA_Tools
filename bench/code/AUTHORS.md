# Writing a task

A task is a folder `tasks/<name>/`. `rooms-p` is the example; read all of it first.

- `project/`: a small Python package of 3 to 6 modules, 150 to 400 lines, standard library only, with a
  `README.md` that states how it must behave, and `tests/` (with `__init__.py`, using `unittest`)
  whose tests pass on the project as it is. Those tests are ordinary and incomplete, as real ones are.
- `issue.md`: what is wanted, as a user or colleague would write it: faults described by what people
  see, not by where the cause is, and mostly also something new to add, described exactly.
- `solution/`: the changed or new files of one right solution, whole.
- `hidden/test_hidden.py`: 8 to 14 `unittest` tests that decide whether a solution is right.

Rules:

1. Fair: every hidden assertion must follow from `issue.md` and `README.md` alone. If two careful
   readers could disagree about it, state it there or leave it out. Error types, order of results,
   ties, empty input and rounding must be stated if they are tested. Never test wording of messages
   or private names.
2. Hard for a good programmer in a hurry, not a puzzle: 3 to 5 separate things must be got right,
   some in modules the issue does not name, some where two rules meet (a limit and a tie, an undo
   after a merge, an expiry at the very minute). A fix that only treats the example in the issue
   must fail.
3. Put real faults in the project, of the kind people make: a boundary, shared mutable state, a
   stale cache, an order that is not stable, a rule applied before instead of after another. Say in
   no comment that something is wrong. README.md is right; the code is not.
4. Deterministic: no clock, network, files outside a temporary folder, threads or random numbers
   without a seed. Everything runs in under two seconds. Python 3.12.
5. Your own subject and code, not a well-known exercise or library.
6. The project's own tests pass before and after the solution; hidden tests pass only after it.

Check with: `uv run pytest -q tests/unit/test_bench_code.py -k <name>`
