# ADR-0003: `RuntimeConfig` and `ConfigError` live in `contracts`

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP2 defines `config.load(dir) -> RuntimeConfig`, and later packages pass that object around: `agents.build(agent_def, config, engine)`, the pattern's agent factory, and the engine, which must build every agent between `DBOS(...)` and `DBOS.launch()`.

The import table in BUILD_PLAN section 4 does not let `agents`, `patterns` or `engine` import `config`. If `RuntimeConfig` lived in `config/`, those modules could only type it as `Any`.

## Decision

Add two types to `contracts/registry.py`:

- `RuntimeConfig`: the validated set of providers, tools, agents and modes (keyed by id; modes keyed `id@version`), with a `mode(id, version=None)` lookup.
- `ConfigError`: raised for invalid or incomplete configuration (bad YAML, unknown references, unset secrets).

`config/` keeps the loading logic (`load`, `resolve_secret`) and re-exports both names.

## Consequences

- No import rule changes; every module already may import `contracts`.
- `contracts` still imports nothing internal.

## Evidence

`tests/unit/test_contracts.py` round-trips `RuntimeConfig`; `tests/unit/test_import_rules.py` passes.
