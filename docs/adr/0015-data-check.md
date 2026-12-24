# ADR-0015: Mode `ultra` checks the data copied from tool results

**Status:** Proposed. Built, off by default; no recorded benchmark yet
**Date:** 2026-12-23

## Context

In the practice runs of the web benchmark, `ultra` opened the right pages and still gave wrong
totals. A question that needs about 245 race results was right in 1 of 3 runs (`standard` 2 of 3,
`pro` 2 of 3). Compared with the true results, the wrong runs whose code was read had left out or
miscopied single values while retyping them from pages into code. The coverage check sees that a
page was opened, not whether its numbers were copied right, and the reviewer sees results cut to
2,000 characters. A vote on final answers does not help either: one wrong value changes the total,
so three runs gave three different answers.

## Decision

A mode field `data_check` (`never`, the default, or `auto`) and `data_min_rows` (20), for pattern
`plan_cover_verify`:

| Step | Who | What |
|---|---|---|
| Plan | planner | Also describes the table the task needs: what a row is, its key and value columns, how to write a value, how many rows. Only when the answer needs `data_min_rows` or more. A plan without a table is asked about it once more, by itself. |
| Collect | executor | Makes the lookups and replies with the table only. |
| Read again | reader (model, no tools) | Gets the stored results one at a time, with the row labels but **not** the values, and copies the values itself. It names rows the table lacks. |
| Compare | code | Lists rows whose readings differ, rows only one reading has, and says when the table is shorter than planned. |
| Settle | executor | Looks the listed rows up again and answers each by its number. Once, and only if there are any. |
| Work | executor | Does the task from the table; then coverage, fills and review as before. |

- The reader reads what was already fetched, so nothing is fetched twice.
- The executor says which results it copied from. The reader gets those first, the ones that name
  the most unread rows before the others, and at most 6 more. Parts of one page are joined, and a
  table that is still cut keeps its header.
- Reading stops when every row has a second reading, when no result names an unread row, after 120
  results, after 3 failed requests in a row,
  or when less than 15 requests or a quarter of the tokens are left for the answer.
- Only listed rows can change, and by number, so a retyped table or a name spelled differently
  cannot bring in new mistakes.
- A row is settled when any second reading agrees with the table, or when the third look agrees
  with one of the two. Anything else is **open**: the later prompts and the reviewer are told which
  rows are not confirmed, and the reviewer runs unless `review` is `never`. Open rows alone do not
  fail the task.
- The table is given to the executor with its row count and the sum of each numeric column, so its
  code can check that it was copied completely.
- A second reading that fails, a description of the table that is not valid, or no usable table
  (after asking once more) never fails the task.
- Not caught: both agents making the same mistake in the same row, and a source that is wrong.
- Not used when the executor has a tool that writes, because the data and the answer come from
  separate runs of the executor.
- It needs a role `reader`, an agent without tools; it may have its own endpoint like any role.

It costs one model request per result read again, about 100 for a question with 50 pages of two
parts. The sample budgets of `ultra` (50 requests) stop it early; raise them with it.

## Alternatives

- **A second full run and comparing tables:** twice the lookups, and rows named differently cannot
  be matched by code.
- **Letting code read the opened pages:** removes most copying, for every mode. Not excluded; it is
  a change to the tools, not to `ultra`.

## Verification

Offline tests: `tests/unit/test_data_check.py`.

A simulation, no model: the true results of the 245 rows, a first table with 2% wrong and 3%
missing rows, and a reader and a third look that each slip in 2% of rows. The table was completely
right in none of the runs before the check, and after it in 53% (100 runs, three season tables) to
68% (25 runs, one page per race); with a faultless third look 86%. In 8% to 10% of all runs a wrong
table had no open row. The slip rates are assumed, so this shows that the steps work, not what a
model will reach.

Whether it gives more right answers has to be measured: old and new `ultra` on the practice
questions first, then the web benchmark.
