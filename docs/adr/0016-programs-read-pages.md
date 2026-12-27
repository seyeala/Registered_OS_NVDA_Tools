# ADR-0016: Programs read whole pages, and a task keeps what it has

**Status:** Proposed
**Date:** 2026-12-24

## Context

In a practice run, mode `ultra` with the data check (ADR-0015) gave the right answer in 10 of the 11
tries that answered, and no answer at all in 5 of 16. The causes were general:

- A model request that writes a long answer can take longer than the client waits. The client then
  dropped it and began again, up to six times, and the task failed.
- A plan the model wrote badly ended the task.
- One conversation held so many pages that the token limit ended the task with nothing.
- The model typed long data out by hand, and a second agent typed it again. That is slow, and it is
  where the wrong values came from.

## Decision

1. **A program can be given whole web pages.** `ToolEntry` gets `pages` (default `false`), for kind
   `python-sandbox`. With it `run_python` takes `pages`, a list of addresses. The worker loads them
   exactly as `web.open` does, with the same refusal of private addresses and the same saved web,
   and the program finds their text in the list `PAGES`. The container still has no network.
2. **The data check knows tables made by programs.** The executor may answer `TABLE FROM PROGRAM`;
   the table is then what its last program printed, so nobody retypes it. A program does not slip in
   single rows: if it is wrong, it is wrong in many. So the reader reads only 30 rows spread over
   the table, and when one differs the executor corrects the program, not the row. The later prompt
   gets the program, so the answer is computed from the same rows. The pages the reader needs are
   loaded in recorded steps, one for each page; a page over 1.5 MB is left out.
3. **An agent hands in before its budget ends.** `run_agent(hand_in=True)` keeps back a quarter of
   the tokens left and three requests. When the rest is used, the agent is asked once for the best
   result it can give from what it has. The task's limits do not change, and an answer that arrives after that mark
   counts. `plan_cover_verify` has the reviewer look at what was handed in. Used by the pattern
   `single` and by the executor of `plan_cover_verify`. Since 2026-12-27 also by the executor of
   `plan_execute_review` (mode `pro`), which returns its latest finished draft when the budget ends
   during a review or a revision; before, it failed with nothing.
4. **A plan is not required.** `plan_cover_verify` asks a second time for a plan that cannot be read,
   then goes on without one, and has the reviewer look at the result.
5. **Time for a request** is a setting of the provider (`timeout_s`). It has to be longer than the
   longest answer takes, because a request that is cut off starts from nothing. With `stream: true`
   answers arrive piece by piece and are returned whole. The hosted endpoint we use cuts an answer
   that takes more than about five minutes when it is not streamed. A stream that breaks off, or
   ends without its last piece, is asked for again.

## Consequences

- An operator who switches `pages` on lets the agent load web pages through the code tool, also when
  it has no web tool. It is off unless the entry says so.
- A task that would have failed at its limit can now end with an answer made from incomplete work.
  In `plan_cover_verify` the coverage check and the reviewer still judge it; in `single` nothing does.
- The sandbox returns up to 20,000 characters of output instead of 10,000.
