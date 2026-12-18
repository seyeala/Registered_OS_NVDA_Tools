"""MCP front end: the ``api`` functions as MCP tools.

Tools: ``agent_task.create``, ``agent_task.status``, ``agent_task.cancel``, ``agent_task.result``,
``agent_task.approve``.
Run: ``python -m agent_runtime.mcp_server`` or ``agent-rt-mcp`` (stdio transport). The server
is a client of the engine: it submits and reads tasks; a separate worker runs them.

Tool handlers are synchronous on purpose: MCPServer runs a sync handler on a worker thread,
so the blocking engine calls never run on the event loop. Engine calls are serialized
because ``TaskEngine`` implementations are not required to be thread-safe.

The server releases the engine client when the client disconnects (stdin closes) and on
SIGTERM or SIGINT. Errors other than an unknown agent, mode, override or task id, or an
approval the task cannot take, reach the client as the SDK's generic tool error and are logged
here with a traceback.
"""

from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
import traceback
from collections.abc import Callable, Mapping
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from agent_runtime import api, config, engine
from agent_runtime.contracts import (
    ApprovalError,
    ConfigError,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskResult,
    TaskStatus,
)

__all__ = ["SERVER_NAME", "build_server", "main"]

SERVER_NAME = "agent-runtime"
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT)

INSTRUCTIONS = (
    "Submit durable agent tasks and track them. agent_task.create returns at once with a "
    "task_id; poll agent_task.status while the state is queued, running or waiting, then read "
    "agent_task.result. Cancellation takes effect at the task's next step boundary. A task in "
    "state waiting lists tool calls in pending_approvals; it continues once "
    "agent_task.approve approves or denies every one of them. A decision is final: the calls "
    "leave pending_approvals at once, so do not send it again."
)


def _message(exc: Exception) -> str:
    # str(KeyError("x")) is "'x'"; the message is the first argument.
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def build_server(
    cfg: RuntimeConfig, eng: TaskEngine, lock: threading.Lock | None = None
) -> MCPServer:
    """An MCP server whose tools call ``api`` with ``cfg`` and ``eng``.

    Every engine call holds ``lock`` (a new one if not given), so whoever releases the engine
    can first wait for a call in flight.
    """
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    if lock is None:
        lock = threading.Lock()

    def call[T](fn: Callable[[], T]) -> T:
        """Run one engine call; expected failures become MCP tool errors."""
        with lock:
            try:
                return fn()
            except (ApprovalError, ConfigError, KeyError) as exc:
                raise ToolError(_message(exc)) from None

    @server.tool(name="agent_task.create")
    def create(
        agent: str,
        input: str,
        mode: str = "standard",
        overrides: Mapping[str, Any] = {},
        idempotency_key: str | None = None,
        max_minutes: int | None = None,
    ) -> TaskStatus:
        """Submit a task and return its status at once. The same idempotency_key returns the
        same task."""
        request = TaskRequest(
            agent=agent,
            input=input,
            mode=mode,
            overrides=dict(overrides),
            idempotency_key=idempotency_key,
            max_minutes=max_minutes,
        )
        return call(lambda: api.create(request, config=cfg, engine=eng))

    @server.tool(name="agent_task.status")
    def status(task_id: str) -> TaskStatus:
        """Return a task's status."""
        return call(lambda: api.status(task_id, engine=eng))

    @server.tool(name="agent_task.cancel")
    def cancel(task_id: str) -> TaskStatus:
        """Cancel a task and return its status. Takes effect at the task's next step boundary."""
        return call(lambda: api.cancel(task_id, engine=eng))

    @server.tool(name="agent_task.result")
    def result(task_id: str) -> TaskResult:
        """Return a task's result. The output is set once the state is completed."""
        return call(lambda: api.result(task_id, engine=eng))

    @server.tool(name="agent_task.approve")
    def approve(
        task_id: str,
        approve: list[str] | None = None,
        deny: list[str] | None = None,
        answer: str | None = None,
    ) -> TaskStatus:
        """Approve or deny, by tool_call_id, the pending_approvals of a task in state waiting.
        Every pending call must be approved or denied. A decision is final. Returns the task's
        status. A call with tool_name gate.escalate asks a person a question (in its args):
        deny it to fail the task, approve it to accept the output, or approve it with an
        answer to have the output revised with that answer."""
        return call(
            lambda: api.approve(
                task_id, approve=approve or [], deny=deny or [], answer=answer, engine=eng
            )
        )

    return server


def main() -> None:
    """Serve over stdio until the client disconnects or SIGTERM/SIGINT; release the engine."""
    try:
        cfg = config.load(config.config_dir())
        eng = engine.create(cfg, config.database_url())
    except ConfigError as exc:
        sys.exit(f"agent-rt-mcp: {exc}")
    lock = threading.Lock()

    def release() -> None:
        # Ignore further stop signals first, so stop() cannot run again on this thread while
        # it holds the lock. The lock lets an engine call in flight finish first.
        for sig in STOP_SIGNALS:
            signal.signal(sig, signal.SIG_IGN)
        with lock:
            shutdown = getattr(eng, "shutdown", None)
            if shutdown is not None:
                shutdown()

    def stop(signum: int, frame: object) -> None:
        # The stdio transport reads stdin on a non-daemon thread that only EOF ends, so while
        # the host keeps stdin open the interpreter cannot exit normally. Release the engine
        # here, then exit at once: status 0, as a worker stopped by SIGTERM exits.
        code = 0
        try:
            release()
        except Exception:
            traceback.print_exc()
            code = 1
        for stream in (sys.stdout, sys.stderr):
            with contextlib.suppress(OSError, ValueError):
                stream.flush()
        os._exit(code)

    for sig in STOP_SIGNALS:
        signal.signal(sig, stop)
    try:
        build_server(cfg, eng, lock).run("stdio")
    finally:
        release()


if __name__ == "__main__":
    main()
