# Postgres and Docker Compose (WP14)

SQLite stays the default system database for the spike and for `uv run pytest`. Postgres is for a worker and its clients in separate processes or containers, and for production. See [ADR-0006](adr/0006-postgres-compose-profiles.md).

## What is here

| File | Purpose |
|---|---|
| `compose.yaml` | Postgres 16 (healthcheck, named volume `agent-runtime_pgdata`) and a worker, selected by Compose profiles |
| `Dockerfile` | Worker image: Python 3.12 slim, `uv sync --locked --no-dev`, non-root user `agent`, runs `agent-rt worker` |
| `.dockerignore` | Keeps `.env`, local databases, `.git` and tests out of the build context |
| `.env.example` | Names of the variables below; copy to `.env` (never committed) |

### Compose profiles

| Profile | Starts | Use it for | Deployment profile (architecture plan, section 11) |
|---|---|---|---|
| `db` | Postgres | Running the Postgres tests, or a worker and CLI on the host with `uv run` | Development on Linux or WSL2 |
| `worker` | Postgres and one worker container | A worker and its database on one host | Standalone Windows (Linux containers in WSL2) and standalone EC2 |

The distributed profile (controller and workers on separate hosts) is not covered: it reuses the same image pointed at a shared Postgres and needs authenticated connections, which are later work.

Postgres is published on `127.0.0.1` only (port `AGENT_RT_PG_PORT`, default 5432). The worker publishes no ports.

### Variables

| Name | Needed by | Meaning |
|---|---|---|
| `POSTGRES_PASSWORD` | both profiles | Password for the `agent_rt` Postgres user. Compose refuses to start without it, and every Compose command for this project needs it, `down` included. Choose your own, using **URL-safe characters only** (letters, digits, `-`, `.`, `_`, `~`), for example `openssl rand -hex 24`. See below. |
| `AGENT_RT_PG_PORT` | both profiles (optional) | Host port for Postgres, default 5432 |
| `AGENT_RT_TEST_DATABASE_URL` | tests (optional) | A Postgres **server** URL; its database part is ignored. When set, the engine tests use Postgres instead of SQLite |
| Provider variables (`NVIDIA_API_KEY`, ...) | `worker` profile | Read from `.env` if it exists; the sample config's demo agent needs none |

The worker container gets `DBOS_SYSTEM_DATABASE_URL=postgresql://agent_rt:<password>@postgres:5432/agent_runtime` from `compose.yaml`, and reads its configuration from `./config`, mounted read-only at `/app/config`.

**Why URL-safe only.** The same `POSTGRES_PASSWORD` value is the server's password and is pasted unencoded into that URL (and into the URLs in the commands below). A character such as `@`, `:`, `/`, `?`, `#` or `%` breaks the URL; percent-encoding it does not help either, because the server would then store the encoded text as the password while the URL decodes it to something else.

## Linux

Requires Docker Engine with the Compose plugin (v2.24 or later, for the optional `env_file`).

```bash
cp .env.example .env          # then set POSTGRES_PASSWORD in .env
docker compose --profile db up -d
docker compose --profile db ps   # wait for "healthy"
```

### Run the Postgres tests

`AGENT_RT_TEST_DATABASE_URL` names the server, user and password; the database part of the URL is ignored (writing `/postgres` is a harmless convention). Each test gets a new database called `agent_rt_test_<random>` on that server and drops it afterwards (`DROP DATABASE ... WITH (FORCE)`), so the tests never touch `agent_runtime` or each other. DBOS creates and drops these databases through the server's `postgres` database, whatever the URL says, so the user must be able to connect to `postgres` and needs `CREATEDB`. The Compose user `agent_rt` is a superuser, so it has both.

```bash
set -a; source .env; set +a
export AGENT_RT_TEST_DATABASE_URL="postgresql://agent_rt:${POSTGRES_PASSWORD}@localhost:${AGENT_RT_PG_PORT:-5432}/postgres"
uv run pytest -v tests/lifecycle tests/integration
```

With the variable unset, the same tests use a SQLite file in a temporary directory, exactly as before.

How DBOS treats a Postgres URL (checked in the installed `dbos` 3.8.0 source and the DBOS configuration reference): the URL has the form `postgresql://user:password@host:port/database`; DBOS always connects with the psycopg 3 driver (installed with `dbos`); on launch it connects to the server's `postgres` database and runs `CREATE DATABASE` if the named database does not exist, then applies its migrations. A `DBOSClient` never creates or migrates the database, so start a worker once before using the CLI against a new database.

### Run a worker on the host, database in Compose

```bash
export DBOS_SYSTEM_DATABASE_URL="postgresql://agent_rt:${POSTGRES_PASSWORD}@localhost:${AGENT_RT_PG_PORT:-5432}/agent_runtime"
uv run agent-rt worker &
uv run agent-rt create --agent demo.assistant --input "count these words"
uv run agent-rt status <task_id>
```

### Run the worker in Compose

```bash
docker compose --profile worker up -d --build
docker compose --profile worker logs -f worker        # wait for {"worker": "ready"}
docker compose --profile worker exec worker agent-rt create --agent demo.assistant --input hi
docker compose --profile worker exec worker agent-rt status <task_id>
```

The CLI on the host works too, with `DBOS_SYSTEM_DATABASE_URL` set as in the previous section. `docker compose stop worker` sends SIGTERM and the worker exits cleanly; a task it left running is recovered when the worker starts again.

**One worker per system database for now.** Every worker uses the DBOS default executor ID (`local`), and on start-up a worker recovers all unfinished tasks of its executor ID, including tasks another live worker is still running. So do not run a host worker and the Compose worker on the same database, and do not `--scale worker=N`. Several workers need distinct, stable executor IDs, which the engine does not set yet.

### Recorded pairs

Mode `ultra` saves training data in the volume `agent-runtime_pairs` ([ADR-0014](adr/0014-recorded-pairs.md)). To export it, copy it out first:

```bash
docker compose --profile worker cp worker:/home/agent/training_pairs ./training_pairs
```

```bash
uv run python scripts/export_pairs.py --out training_sets
```

### Stop and clean up

```bash
docker compose --profile worker down        # keep the volumes
docker compose --profile worker down -v     # also delete the database and the recorded pairs
```

Two traps:

- **Always pass a profile.** Every service in `compose.yaml` belongs to a profile, so `ps`, `logs` and `down` without `--profile` see no services. A plain `docker compose down -v` exits 0, prints nothing and leaves the containers and the `agent-runtime_pgdata` volume in place. `--profile worker` covers both services (Postgres is in both profiles); `COMPOSE_PROFILES=db,worker` in the environment works too.
- **Keep `POSTGRES_PASSWORD` set for teardown.** Compose interpolates the whole file for every command, so `down` fails with `required variable POSTGRES_PASSWORD is missing a value` if neither the environment nor `.env` provides it.

## Windows with WSL2 (not yet verified)

**Status: not yet verified.** The steps below are expected to work but have not been run. Record the result here when they have.

Use Docker Desktop with the WSL2 backend, and run everything from a WSL2 Linux shell (for example Ubuntu), not from PowerShell:

1. In Docker Desktop, enable *Settings → General → Use the WSL 2 based engine* and *Settings → Resources → WSL integration* for your distribution.
2. Clone the repository inside the Linux file system (under your WSL home directory), not under `/mnt/c`. Bind mounts and file watching are slow and permissions differ on the Windows drives.
3. Install uv inside WSL2 and run `uv sync`.
4. Follow the Linux steps above unchanged. Ports published on `127.0.0.1` by Docker Desktop are reachable as `localhost` from the WSL2 shell.

Docker Engine installed directly inside the WSL2 distribution (without Docker Desktop) should behave like Linux.

Things to check when verifying: `docker compose --profile db up -d` reaches `healthy`; `uv run pytest -v tests/lifecycle tests/integration` passes with `AGENT_RT_TEST_DATABASE_URL` set; the kill-and-resume tests still pass, with exactly three counter lines and no completed tool call run again (they rely on SIGKILL of a worker subprocess inside WSL2).

## CI

The `postgres` job in `.github/workflows/ci.yml` runs `tests/lifecycle` and `tests/integration` against a `postgres:16-alpine` service container. That container lives only for the job, so it uses `POSTGRES_HOST_AUTH_METHOD: trust` and no password. The `test` job keeps running the whole suite on SQLite.

## Building the image behind a TLS-inspecting proxy

`docker build .` downloads uv and the locked packages from PyPI. If your network re-signs TLS with its own CA, the build fails with certificate errors. Do not add the CA to the committed `Dockerfile`; build from a local base image that trusts it instead, for example:

```bash
docker buildx build --load \
  --build-context python:3.12-slim=docker-image://my-python-with-ca:local \
  -t agent-runtime:local .
```

where `my-python-with-ca:local` is `python:3.12-slim` plus your CA and `SSL_CERT_FILE` / `PIP_CERT` pointing at it.
