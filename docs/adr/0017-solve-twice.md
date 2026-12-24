# ADR-0017: Solve twice, settle what differs

**Status:** Proposed
**Date:** 2026-12-24

## Context

Mode `ultra` plans, covers the plan and reviews. Its data check (ADR-0015) helped on one kind of
task, long tables copied from tool results. In practice runs on texts that hold all their facts, the
planner thought for 10 to 40 minutes and gave nothing the executor could use, and no step checked the
answer independently. With programs that read pages (ADR-0016), one agent alone copies tables well.
A gain that holds for tasks in general has to come from something that is not about tables.

## Decision

A pattern `solve_twice` is added. One agent solves the task twice in separate conversations and lists
the parts of its answer. The same short answer twice is the result. Otherwise a third run gets both
solutions, goes back to the source for the parts that differ, and works out the answer.

This joins two known ideas: self-consistency (several samples, the commonest answer wins; Wang et al.
2022, arXiv 2203.11171) and settling disagreement between solvers (multi-agent debate; Du et al. 2023,
arXiv 2305.14325). Unlike a vote, it does not need one of the answers to be right: each may hold a
different mistake. Unlike a reviewer, it does not judge an answer by its looks.

It is a pattern and not a change to `ultra` until a comparison shows that it is better than one
agent. The tool catalogue says of each tool whether it is `repeatable`: it only reads, or runs in the
sandbox. An agent with any other tool solves the task once.

## Consequences

- It costs two to three times as much as mode `standard`, in tokens and in time.
- Both runs use the same model, so a mistake the model always makes passes. Another model for the
  `settler` role does not help there, because it is not asked when the two agree.
- `ultra` and its data check stay as they are.
