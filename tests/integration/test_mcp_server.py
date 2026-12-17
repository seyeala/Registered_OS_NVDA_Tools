"""WP10: an MCP client drives the agent_task tools against an in-process worker.
WP13 adds agent_task.approve.

The MCP server runs as a stdio subprocess, exactly as an MCP host would start it. The worker
runs in this process on a temporary SQLite file that both share (with ``ENGINE=temporal``: on
the Temporal namespace both use, see tests/conftest.py).
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, TextIO

import anyio
import pytest
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters, get_default_environment, stdio_client

from agent_runtime import engine
from agent_runtime.contracts import RuntimeConfig, TaskResult, TaskStatus
from agent_runtime.demo.tools import NOTES_ENV
from tests.conftest import ENGINE_CLASSES, ENGINE_UNDER_TEST, SAMPLE_CONFIG, engine_class

ROOT = Path(__file__).resolve().parents[2]
TOOLS = {
    "agent_task.create",
    "agent_task.status",
    "agent_task.cancel",
    "agent_task.result",
    "agent_task.approve",
}
SERVER = [sys.executable, "-m", "agent_runtime.mcp_server"]
# The server's main(), with the engine's shutdown wrapped to report on stderr what it released.
ENGINE_MODULE = f"agent_runtime.engine.{ENGINE_UNDER_TEST}_engine"
PROBED_SERVER = f"""\
import os, sys
from agent_runtime import mcp_server
from {ENGINE_MODULE} import {ENGINE_CLASSES[ENGINE_UNDER_TEST]} as Engine

shutdown = Engine.shutdown

def reporting_shutdown(self):
    opened = self._client is not None
    shutdown(self)
    print(f"engine shutdown: client opened={{opened}} released={{self._client is None}}",
          file=sys.stderr, flush=True)

Engine.shutdown = reporting_shutdown
print(f"server pid {{os.getpid()}}", file=sys.stderr, flush=True)
mcp_server.main()
"""
# Runs the probed server, then reports its exit code on stderr. The stdio client kills the
# server if it has not exited within a short grace period after disconnecting, and then no
# exit code is printed.
REPORTING_SERVER = [
    sys.executable,
    "-c",
    "import subprocess, sys; "
    "code = subprocess.call([sys.executable, '-c', sys.argv[1]]); "
    "print(f'server exit code {code}', file=sys.stderr)",
    PROBED_SERVER,
]
RELEASED = "engine shutdown: client opened=True released=True"


# The engine under test and, for Temporal, where its server and namespace are.
ENGINE_ENV = ("ENGINE", "TEMPORAL_ADDRESS", "TEMPORAL_NAMESPACE", "TEMPORAL_TASK_QUEUE")


def server_env(url: str, config_dir: Path = SAMPLE_CONFIG) -> dict[str, str]:
    """Only what the server needs; the stdio client adds PATH, HOME and the like."""
    return {
        "AGENT_RT_CONFIG": str(config_dir),
        "DBOS_SYSTEM_DATABASE_URL": url,
        "PYDANTIC_AI_NO_VERSION_CHECK": "1",
    } | {name: os.environ[name] for name in ENGINE_ENV if os.environ.get(name)}


@pytest.fixture
def worker(
    sample_config: RuntimeConfig, tmp_path: Path, temporal_scope: str | None
) -> Iterator[str]:
    """A worker serving the task queue; yields the system database URL."""
    url = f"sqlite:///{tmp_path / 'sys.sqlite'}"
    eng = engine.create(sample_config, url, name=ENGINE_UNDER_TEST)
    assert isinstance(eng, engine_class())
    eng.start()
    try:
        yield url
    finally:
        eng.shutdown()  # type: ignore[attr-defined]


@pytest.fixture
def server_log(tmp_path: Path) -> Iterator[TextIO]:
    with open(tmp_path / "mcp_server.log", "w+") as f:
        yield f


@asynccontextmanager
async def mcp_client(
    url: str, errlog: TextIO, argv: list[str] = SERVER
) -> AsyncIterator[Client]:
    params = StdioServerParameters(command=argv[0], args=argv[1:], env=server_env(url), cwd=ROOT)
    with anyio.fail_after(120):
        async with Client(stdio_client(params, errlog=errlog)) as client:
            yield client


async def wait_for_log(log: TextIO, text: str, timeout: float = 60) -> str:
    """Poll the server log until it contains ``text``; return the whole log.

    Reads the file by name: the server shares ``log``'s file offset, so seeking it while the
    server runs would make the server overwrite its own output.
    """
    deadline = time.monotonic() + timeout
    while text not in (content := Path(log.name).read_text()):
        assert time.monotonic() < deadline, f"{text!r} not in server log:\n{content}"
        await anyio.sleep(0.1)
    return content


async def call(client: Client, tool: str, **args: Any) -> dict[str, Any]:
    """Call a tool that must succeed; return its structured result."""
    out = await client.call_tool(tool, args)
    assert not out.is_error, out.content
    assert out.structured_content is not None
    return out.structured_content


async def call_error(client: Client, tool: str, **args: Any) -> str:
    """Call a tool that must fail; return the error text."""
    out = await client.call_tool(tool, args)
    assert out.is_error, out
    return " ".join(getattr(block, "text", "") for block in out.content)


async def test_submit_poll_and_read_a_task(worker: str, server_log: TextIO) -> None:
    async with mcp_client(worker, server_log) as client:
        listed = await client.list_tools()
        assert {t.name for t in listed.tools} == TOOLS

        out = await client.call_tool(
            "agent_task.create",
            {"agent": "demo.assistant", "input": "hello there", "idempotency_key": "k1"},
        )
        assert not out.is_error, out.content
        # The text content is the TaskStatus JSON; structured content carries the same.
        created = TaskStatus.model_validate_json(out.content[0].text)  # type: ignore[union-attr]
        assert out.structured_content == created.model_dump(mode="json")
        task_id = created.task_id
        assert created.agent == "demo.assistant"
        assert created.mode == "standard@1"

        deadline = time.monotonic() + 60
        while (await call(client, "agent_task.status", task_id=task_id))["state"] != "completed":
            assert time.monotonic() < deadline, "task did not complete"
            await anyio.sleep(0.2)

        result = TaskResult.model_validate(await call(client, "agent_task.result", task_id=task_id))
        assert result.state == "completed"
        assert result.output

        # Cancelling a finished task leaves it completed.
        assert (await call(client, "agent_task.cancel", task_id=task_id))["state"] == "completed"

        # Same idempotency key -> same task.
        again = await call(
            client, "agent_task.create", agent="demo.assistant", input="hello there",
            idempotency_key="k1",
        )
        assert again["task_id"] == task_id

    server_log.seek(0)
    log = server_log.read()
    assert "Traceback" not in log
    # Engine calls run off the event loop, so DBOS never warns about blocking it.
    assert "event loop" not in log


async def test_errors_are_tool_errors(worker: str, server_log: TextIO) -> None:
    async with mcp_client(worker, server_log) as client:
        for tool in ("agent_task.status", "agent_task.cancel", "agent_task.result"):
            assert "no task with id 'nope'" in await call_error(client, tool, task_id="nope")
        text = await call_error(client, "agent_task.approve", task_id="nope", approve=["c1"])
        assert "no task with id 'nope'" in text

        text = await call_error(client, "agent_task.create", agent="ghost", input="x")
        assert "unknown agent 'ghost'" in text

        text = await call_error(
            client, "agent_task.create", agent="demo.assistant", input="x",
            overrides={"budget": 1},
        )
        assert "does not allow overriding 'budget'" in text

        text = await call_error(
            client, "agent_task.create", agent="demo.assistant", input="x", mode="nope"
        )
        assert "unknown mode 'nope'" in text

        # The server is still serving after the errors.
        created = await call(client, "agent_task.create", agent="demo.assistant", input="x")
        assert created["agent"] == "demo.assistant"

    server_log.seek(0)
    assert "Traceback" not in server_log.read()


async def wait_for_state(client: Client, task_id: str, state: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while (status := await call(client, "agent_task.status", task_id=task_id))["state"] != state:
        assert time.monotonic() < deadline, f"task did not reach {state}: {status}"
        await anyio.sleep(0.2)
    return status


async def test_approve_a_waiting_task(
    worker: str, server_log: TextIO, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """WP13: demo.scribe's save_note needs approval; the client sees it and approves it."""
    notes = tmp_path / "notes.txt"
    monkeypatch.setenv(NOTES_ENV, str(notes))  # the tool runs in this process's worker
    async with mcp_client(worker, server_log) as client:
        created = await call(client, "agent_task.create", agent="demo.scribe", input="note it")
        task_id = created["task_id"]

        status = await wait_for_state(client, task_id, "waiting")
        [pending] = status["pending_approvals"]
        assert pending["tool_name"] == "save_note"
        assert not notes.exists()
        call_id = pending["tool_call_id"]

        text = await call_error(client, "agent_task.approve", task_id=task_id, approve=["nope"])
        assert "has no pending tool call 'nope'" in text
        text = await call_error(client, "agent_task.approve", task_id=task_id)
        assert "undecided: [" in text

        approved = await call(client, "agent_task.approve", task_id=task_id, approve=[call_id])
        assert approved["task_id"] == task_id
        await wait_for_state(client, task_id, "completed")
        assert len(notes.read_text().splitlines()) == 1

        text = await call_error(client, "agent_task.approve", task_id=task_id, deny=[call_id])
        assert "is not waiting for an approval (state: completed)" in text

    server_log.seek(0)
    assert "Traceback" not in server_log.read()


async def test_disconnect_releases_the_engine_and_exits(
    worker: str, server_log: TextIO
) -> None:
    async with mcp_client(worker, server_log, REPORTING_SERVER) as client:
        # Opens the engine's database client, which shutdown must release.
        await call(client, "agent_task.create", agent="demo.assistant", input="x")

    server_log.seek(0)
    log = server_log.read()
    assert RELEASED in log
    assert "server exit code 0" in log
    assert "Traceback" not in log


@pytest.mark.parametrize("signum", [signal.SIGTERM, signal.SIGINT], ids=["SIGTERM", "SIGINT"])
async def test_stop_signal_releases_the_engine_and_exits(
    worker: str, server_log: TextIO, signum: signal.Signals
) -> None:
    async with mcp_client(worker, server_log, REPORTING_SERVER) as client:
        await call(client, "agent_task.create", agent="demo.assistant", input="x")
        # Signal the server while the client still holds its stdin open, as a host may.
        pid = int(re.search(r"server pid (\d+)", await wait_for_log(server_log, "server pid"))[1])
        os.kill(pid, signum)
        log = await wait_for_log(server_log, "server exit code")

    assert RELEASED in log
    assert "server exit code 0" in log
    assert "Traceback" not in log


def test_bad_config_is_a_clear_startup_error(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'sys.sqlite'}"
    env = get_default_environment() | server_env(url, tmp_path / "missing")
    proc = subprocess.run(
        SERVER, cwd=ROOT, env=env, input="", capture_output=True, text=True, timeout=60
    )
    assert proc.returncode == 1
    assert proc.stderr.startswith("agent-rt-mcp: invalid configuration")
    assert "Traceback" not in proc.stderr
