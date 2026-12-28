# ADR-0019: Finite element analysis from registered equations

**Status:** Proposed
**Date:** 2026-12-28

## Context

An operator's machine has a finite element service: a command that queues jobs and answers in JSON, as
the graphics service of ADR-0018 does. It solves with NVIDIA Warp and CalculiX. Each of its equations is
a contract (what it covers and what not, parameters with units and limits, tests against known answers),
and it solves with an equation only while those tests pass on that machine. It can also run CAD scripts
and equations that a user wrote, which are Python programs with the user's full access.

## Decision

1. **Three tools** (`tools/fem.py`, `kind: python`): `fem_equations` lists the equations, or gives one
   contract with a case that works and the registered materials; `fem_solve` queues a case;
   `fem_result` waits for it, returns its numbers with their units, and puts its files into the media folder.
2. **A case is data.** The service checks it, units and limits included, and its answer says what to
   correct. A STEP file is named by its path in the media folder.
3. **Only the service's own equations.** An equation that someone added to the service is Python code, so
   it is neither listed nor solved. There is no tool for CAD scripts or for registering anything.
4. Jobs, keys and files work as in ADR-0018, with the same code.

All are off in `config/` until an operator enables them.

## Consequences

- The numbers solve the stated equation; whether that equation, the supports and the material fit a real
  part is not checked. The result repeats what the equation does not cover.
- One solid and one material per case, no contact and no change over time: limits of the service.
