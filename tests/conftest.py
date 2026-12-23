"""Shared test helpers."""

from __future__ import annotations

import asyncio
import importlib
import os
import uuid
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import urlsplit

import pytest

from agent_runtime import config
from agent_runtime.contracts import ResolvedRun, RuntimeConfig, TaskResult, TaskStatus
from tests import fake_nim

# Tests run offline: stop Pydantic AI's release check. Worker subprocesses inherit this.
os.environ["PYDANTIC_AI_NO_VERSION_CHECK"] = "1"

SAMPLE_CONFIG = Path(__file__).resolve().parents[1] / "config"

# A Postgres server URL, e.g. postgresql://USER:PASSWORD@localhost:5432/postgres. When set,
# engine tests run against Postgres instead of SQLite (see docs/POSTGRES.md). Its database part
# is ignored: each test names its own, and DBOS creates and drops it via the `postgres` database.
TEST_DATABASE_ENV = "AGENT_RT_TEST_DATABASE_URL"

# The engine the engine tests run on: DBOS by default; with ENGINE=temporal, the Temporal engine
# against the server at $TEMPORAL_ADDRESS (e.g. a dev server), one fresh namespace per test (see
# the ``temporal_scope`` fixture). Worker and CLI subprocesses inherit both variables.
ENGINE_UNDER_TEST = os.environ.get("ENGINE") or "dbos"
ENGINE_CLASSES = {"dbos": "DBOSEngine", "temporal": "TemporalEngine"}
TEMPORAL_ADDRESS_ENV = "TEMPORAL_ADDRESS"


def engine_module() -> ModuleType:
    """The module of the engine under test (``agent_runtime.engine.<name>_engine``)."""
    return importlib.import_module(f"agent_runtime.engine.{ENGINE_UNDER_TEST}_engine")


def engine_class() -> type:
    """The class of the engine under test."""
    return getattr(engine_module(), ENGINE_CLASSES[ENGINE_UNDER_TEST])


class FakeEngine:
    """A TaskEngine with no durability, for building agents in unit tests."""

    def __init__(self) -> None:
        self.checkpointed: list[str] = []

    def start(self) -> None: ...
    def submit(self, run: ResolvedRun, task_id: str) -> str:
        return task_id
    def status(self, task_id: str) -> TaskStatus:
        raise NotImplementedError
    def cancel(self, task_id: str) -> None: ...
    def result(self, task_id: str) -> TaskResult:
        raise NotImplementedError
    def approve(
        self, task_id: str, decisions: Mapping[str, bool], answer: str | None = None
    ) -> None:
        raise NotImplementedError
    def durability_capabilities(self) -> list[Any]:
        return []
    def checkpoint(self, fn: Callable) -> Callable:
        self.checkpointed.append(fn.__name__)
        return fn


@pytest.fixture(autouse=True)
def pairs_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Where mode ultra saves its pairs (ADR-0014): never in the working directory."""
    monkeypatch.setenv("AGENT_RT_PAIRS_DIR", str(tmp_path / "pairs"))
    return tmp_path / "pairs"


@pytest.fixture
def sample_config() -> RuntimeConfig:
    return config.load(SAMPLE_CONFIG)


@pytest.fixture
def fake_engine() -> FakeEngine:
    return FakeEngine()


@pytest.fixture
def nim(monkeypatch: pytest.MonkeyPatch) -> Iterator[fake_nim.FakeNim]:
    """A fake NVIDIA retrieval endpoint on 127.0.0.1, with the env vars of the sample's
    nvidia.* tool entries pointing at it (tests/fake_nim.py)."""
    with fake_nim.running() as fake:
        monkeypatch.setenv("NVIDIA_EMBED_URL", fake.embed_url)
        monkeypatch.setenv("NVIDIA_EMBED_MODEL", fake_nim.EMBED_MODEL)
        monkeypatch.setenv("NVIDIA_RERANK_URL", fake.rerank_url)
        monkeypatch.setenv("NVIDIA_RERANK_MODEL", fake_nim.RERANK_MODEL)
        monkeypatch.setenv("NVIDIA_API_KEY", fake_nim.API_KEY)
        for name in ("NO_PROXY", "no_proxy"):  # never send these requests through a proxy
            monkeypatch.setenv(name, "127.0.0.1,localhost")
        yield fake


def fresh_database_url(server: str) -> str:
    """``server`` with its database replaced by a new, unique ``agent_rt_test_*`` name."""
    parts = urlsplit(server)
    if not parts.scheme.startswith("postgresql"):
        raise ValueError(f"{TEST_DATABASE_ENV} must be a postgresql:// URL")
    return parts._replace(path=f"/agent_rt_test_{uuid.uuid4().hex[:16]}").geturl()


def _drop_postgres(url: str) -> None:
    """Drop the system database ``url`` names (DROP DATABASE IF EXISTS ... WITH (FORCE)).

    A test fixture, not runtime code: the "dbos only in engine/" import rule governs
    ``src/agent_runtime`` (tests/unit/test_import_rules.py), as tests already import
    ``pydantic_ai.models.function``. Using DBOS's own reset drops exactly what DBOS created.
    See ADR-0006.
    """
    from dbos import DBOS

    DBOS.reset_system_database(system_database_url=url)


async def _register_namespace(address: str, namespace: str) -> None:
    """Register ``namespace`` on the Temporal server at ``address`` (a test fixture's helper)."""
    from google.protobuf.duration_pb2 import Duration
    from temporalio.api.workflowservice.v1 import RegisterNamespaceRequest
    from temporalio.client import Client

    client = await Client.connect(address)
    await client.workflow_service.register_namespace(
        RegisterNamespaceRequest(
            namespace=namespace, workflow_execution_retention_period=Duration(seconds=24 * 3600)
        )
    )


@pytest.fixture
def temporal_scope(monkeypatch: pytest.MonkeyPatch) -> str | None:
    """With ENGINE=temporal: a fresh namespace on the test server, set as $TEMPORAL_NAMESPACE
    for this test and the processes it starts, so no task outlives its test. Else ``None``.

    Like ``system_database_url`` for DBOS. The namespaces are not deleted: the test server is
    a throwaway dev server.
    """
    if ENGINE_UNDER_TEST != "temporal":
        return None
    address = os.environ.get(TEMPORAL_ADDRESS_ENV)
    if not address:
        pytest.fail(f"ENGINE=temporal needs {TEMPORAL_ADDRESS_ENV}, a Temporal server for tests")
    namespace = f"agent-rt-test-{uuid.uuid4().hex[:16]}"
    asyncio.run(_register_namespace(address, namespace))
    monkeypatch.setenv("TEMPORAL_NAMESPACE", namespace)
    return namespace


@pytest.fixture
def system_database_url(tmp_path: Path, temporal_scope: str | None) -> Iterator[str]:
    """The engine's system database for one test.

    With ENGINE=temporal the engine keeps its state on the Temporal server instead, in the
    namespace ``temporal_scope`` set up; the URL is then unused.

    By default a SQLite file in ``tmp_path``. With ``$AGENT_RT_TEST_DATABASE_URL`` set to a
    Postgres server URL, a uniquely named database on that server, dropped afterwards.
    DBOS creates the database when the first worker launches (connecting to the server's
    ``postgres`` database to do so), so the user needs the CREATEDB privilege.
    """
    server = os.environ.get(TEST_DATABASE_ENV)
    if not server:
        yield f"sqlite:///{tmp_path / 'sys.sqlite'}"
        return
    url = fresh_database_url(server)
    _drop_postgres(url)  # fails fast if the server is unreachable; a no-op otherwise
    try:
        yield url
    finally:
        _drop_postgres(url)
