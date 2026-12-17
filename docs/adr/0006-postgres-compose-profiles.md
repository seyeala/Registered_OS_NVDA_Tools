# ADR-0006: SQLite stays the default; Postgres through Compose profiles

**Status:** Proposed
**Date:** 2026-12-17

## Context

BUILD_PLAN WP14 asks for the WP8 kill-and-resume test to pass against Postgres in Docker Compose, on Linux and under WSL2. Until now every engine test and the default `DBOS_SYSTEM_DATABASE_URL` used a SQLite file. BUILD_PLAN section 8 lists SQLite shared by client and worker as a risk, with local Postgres as the fallback.

The architecture plan (section 11) describes standalone Windows (Linux containers in WSL2), standalone EC2 and distributed deployments, and proposes Compose profiles as part of the packaging.

Checked upstream (installed `dbos` 3.8.0 source and the DBOS configuration reference):

- `system_database_url` takes `postgresql://user:password@host:port/database`; DBOS always uses the psycopg 3 driver, which `dbos` already installs. No new dependency is needed.
- On launch, DBOS connects to the server's `postgres` database and creates the named database if it is missing, then migrates it. `DBOSClient` never creates or migrates.
- `DBOS.reset_system_database(system_database_url=...)` drops a Postgres system database with `DROP DATABASE IF EXISTS ... WITH (FORCE)`.
- The executor ID defaults to `local` (or `$DBOS__VMID`), and a launching worker recovers all pending workflows of its executor ID.

## Decision

1. **SQLite remains the default** for the spike, for `uv run pytest` and for the default database URL. It needs no service and keeps the offline suite simple.
2. **Postgres is selected by URL only.** No engine or config code changes: `DBOS_SYSTEM_DATABASE_URL` for workers and clients, `AGENT_RT_TEST_DATABASE_URL` (a server URL) for tests.
3. **Engine tests run on either database.** A shared `system_database_url` fixture returns a SQLite file, or, when `AGENT_RT_TEST_DATABASE_URL` is set, a uniquely named database on that server that DBOS creates and the fixture drops afterwards. The lifecycle, DBOS integration and CLI tests use it; no assertion changed. A CI job runs them against a Postgres service container.
   The fixture drops the database with `DBOS.reset_system_database`, so `tests/conftest.py` imports `dbos`. The import rule "`dbos` only in `engine/`" (AGENTS.md rule 4, BUILD_PLAN section 4) governs the runtime package `src/agent_runtime`, which is what `tests/unit/test_import_rules.py` checks; test code already imports restricted modules (for example `pydantic_ai.models.function` for `FunctionModel`). Calling DBOS's own reset drops exactly the database DBOS created, without importing its psycopg driver directly or adding a database helper to `src/`.
4. **Two Compose profiles.** `db` starts Postgres only (development and tests, on Linux or WSL2). `worker` adds a worker container built from the `Dockerfile` (standalone Windows-in-WSL2 or EC2). The distributed profile is out of scope. Postgres is published on `127.0.0.1` only; its password is a required variable with no default, never committed. The password must use URL-safe characters only, because Compose pastes the same value into the worker's database URL unencoded.
5. **The image installs uv from PyPI** (pinned) rather than copying it from the uv container image, so the build needs only the Docker Hub base image and PyPI.

## Consequences

- Moving a deployment to Postgres is a URL change; nothing else in the runtime changes.
- The Postgres tests need a server user that may create databases and connect to the `postgres` database (the Compose user is a superuser).
- Every Compose service is in a profile, so `down`, `ps` and `logs` need `--profile` too; a plain `docker compose down -v` does nothing.
- **One worker per system database** until the engine sets a distinct, stable executor ID per worker; a second worker with the default ID would recover tasks the first is still running. Documented in `docs/POSTGRES.md`.
- WSL2 is documented but not yet verified, so WP14's WSL2 half stays open.

## Evidence

On Linux (Docker Engine 29, Compose v5) with `docker compose --profile db up -d`, `tests/lifecycle` and `tests/integration` pass against Postgres 16; the same tests pass on SQLite with the variable unset. The `Dockerfile` builds, and the `worker` profile completes a demo task submitted from the host CLI. WSL2: not yet run.
