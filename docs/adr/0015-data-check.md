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
| Plan | planner | Also describes the table the task needs: what a row is, its key and value columns, how to write a value, how many rows. Only when the answer needs `data_min_rows` or more. |
| Collect | executor | Makes the lookups and replies with the table only. |
| Read again | reader (model, no tools) | Gets the stored results one at a time, with the row labels but **not** the values, and copies the values itself. It names rows the table lacks. |
| Compare | code | Lists rows whose readings differ, rows only one reading has, and a table shorter than planned. |
| Settle | executor | Looks up the listed rows again, once, and only if there are any. |
| Work | executor | Does the task from the checked table; then coverage, fills and review as before. |

- The reader reads what was already fetched, so nothing is fetched twice and nobody else is asked.
- Code picks the results that name the most rows without a second reading, and stops when every row
  has one, after 4 results in a row with nothing new, or after 40.
- A row is settled when any reading of it agrees with the table. Two agents making the same mistake
  in the same row, or a source that is wrong, is not caught.
- A differing row the executor does not settle goes to the reviewer. A shorter table does not fail
  the task: the planner's row count is a guess.
- Without a usable table the task goes on as if the check were off, with the results found.
- Not used when the executor has a tool that writes, because the data and the answer come from
  separate runs of the executor.
- It needs a role `reader`, an agent without tools; it may have its own endpoint like any role.
- The executor still types the checked table into its code once more, from one short list instead of
  dozens of pages. It is asked to let the code check the number of rows. Passing the table to the
  code directly would close this.

It costs one model request per result read again, so a mode that turns it on needs room in
`request_limit` and `total_tokens_limit`.

## Alternatives

- **A second full run and comparing tables:** twice the lookups, and rows named differently cannot
  be matched by code.
- **Letting code read the opened pages:** removes most copying, for every mode. Not excluded; it is
  a change to the tools, not to `ultra`.

## Verification

Offline tests: `tests/unit/test_data_check.py`. Whether it gives more right answers has to be
measured: old and new `ultra` on the practice questions first, then the web benchmark.
