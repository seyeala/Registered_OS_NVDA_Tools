# Final comparison of `standard` and `ultra-twice`: fixed before it ran

Written down before the first run, so that the result cannot choose its own rules.

- Questions: the 15 of `tasks_mixed.yaml`, and formula1-1 to -3 and goals-1 to -2 of
  `../web/tasks_web.yaml`, the first of each kind. No mode has run on them, and no prompt was changed
  after looking at them.
- Three tries of each question in each mode, both modes at the same time, 6 hours at most for a try.
- Measure: the share of tries with the right answer. A try without an answer counts as wrong.
- `ultra-twice` is better if its share is higher and the interval of the difference, drawn again by
  question (bootstrap over the 20 questions, 95%), lies above zero. Otherwise it is not shown to be
  better. Time and tokens are reported beside it.
- Runs that a fault of the benchmark itself ended are named, and repeated for both modes alike.
- Practice, on other questions of the same kinds, showed `ultra-twice` ahead. It is not counted.
