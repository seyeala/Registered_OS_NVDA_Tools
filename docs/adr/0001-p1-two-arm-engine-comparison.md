# ADR-0001: P1 compares two durable engines on one harness

**Status:** Proposed  
**Date:** 2026-12-16

## Context

Plan v0.1 compared three stacks in P1: Pydantic AI + Temporal, NeMo Fabric + a harness + Temporal, and NeMo Helix. An audit against current upstream documentation found that these are not like-for-like:

- NeMo Fabric is a harness-management layer that sits above a harness; its maintained adapters target coding-agent harnesses and its configuration schema is still alpha.
- NeMo Helix is a deployment platform. Its Docker and Kubernetes modes keep an agent container running, which is restart durability rather than replayable durable execution.
- Pydantic AI's durable-execution layer supports several engines, so the engine can change without changing agent code.
- The plan's own sizing for Temporal plus PostgreSQL (2–4 vCPU, 4–8 GiB) conflicts with the goal of running on a small instance. DBOS needs only a database.

## Decision

P1 compares exactly two arms with the same harness and the same agent code:

- **A:** Pydantic AI + DBOS
- **B:** Pydantic AI + Temporal

The reference task, scoring sheet, timebox and decision rule are defined in section 14 of the plan. As of plan v0.3, a one-day spike on arm A runs first; arm B is run only if the spike exposes a gap or before any production use. NeMo Fabric moves to P5 as an optional integration. NeMo Helix is limited to an optional one-day look.

## Consequences

- The comparison isolates one variable (the engine), so the result is interpretable.
- Task states and extended operations are defined after the engine is chosen, not before.
- If neither arm passes the correctness checks, fall back to Hatchet or Restate and repeat the same reference task.

## Evidence

None yet. To be filled with a public summary of P1 results; raw logs and deployment details stay private.
