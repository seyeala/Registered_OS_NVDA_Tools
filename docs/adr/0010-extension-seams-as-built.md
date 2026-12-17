# ADR-0010: What adding a pattern, engine, tool kind or front end touches

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN section 7 ("How to extend without touching core") says an orchestration pattern is one file in `patterns/`, a durable engine one file in `engine/`, a new tool kind one loader in `tools/`, and a front end one file. Section 1 says adding a new kind means one adapter file, "never editing core code".

The final review of WP0–WP17 checked this against the merged code. A module dropped into one of those packages is never imported, so it never registers:

- Patterns register from the modules that the last line of `patterns/__init__.py` imports by name (`plan_execute_review`, `single`). A new `patterns/echo.py` with `@register("echo")` left `patterns.get("echo")` an unknown pattern.
- Engines are the literal dict `_ENGINES` in `engine/__init__.py`. A new `engine/null_engine.py` left `engine.create(..., name="null")` an unknown engine. WP15 itself had to add `temporal` to that dict, although WP15 says "no other module changes".
- Tool loaders register in `tools/__init__.py` or in a module it imports. `ToolEntry.kind` is a `Literal` in `contracts/registry.py`, so a new kind also needs a contract change and an ADR, as ADR-0009 already notes.
- A new front-end module must also be added to the import table, in section 4 and in `ALLOWED` in `tests/unit/test_import_rules.py`, or that test fails.

No code path is broken: the registries work, but each needs one explicit line. Section 7's "Files touched" column is wrong.

## Decision

1. **Keep explicit registration.** A new pattern, engine or tool kind is added by its module plus one line in its package's `__init__.py`: an import for patterns and tool loaders, an entry in `_ENGINES` for engines. That line is what makes a module part of the runtime, so a reviewer sees it, the order of registration is fixed, and an engine's dependencies (`temporalio`) are imported only when that engine is selected.
2. **Correct the build plan.** Section 7 names those lines, the contract change and ADR a tool kind needs, and the import-table entry a front end needs. Section 1 points to section 7 instead of promising that core code is never edited.

Alternatives not taken:

- Discovering modules automatically (`pkgutil.iter_modules` over `patterns/`, `engine/` and `tools/`). It would match the old table for patterns and tool loaders, but imports every module found, including any file left in the package, and would import `temporalio` in every DBOS deployment unless engines were found by file name instead. A tool kind would still need the contract change.
- Making `ToolEntry.kind` a `str` checked against the registered loaders. This changes a contract, removes the schema check of the field in configuration files, and is a decision for its own ADR when a new kind is needed.

## Consequences

- Section 7 is accurate for the merged code; nothing in `src/` changes.
- "Config only" stays true for models, tools of an existing kind, agents and modes.
- A new kind of thing is a small change in one package plus its test, not a change outside that package (except a tool kind's contract line).

## Evidence

In a scratch copy of the package, during the final review: adding `patterns/echo.py`, `engine/null_engine.py` and a `tools/rest.py` loader left all three unregistered (`unknown pattern 'echo'`, `unknown engine 'null'`, `tools.kinds()` without `rest`); `ToolEntry(kind="rest")` failed validation; and a new top-level `rest_server.py` failed `test_every_top_level_module_is_in_the_table`.
