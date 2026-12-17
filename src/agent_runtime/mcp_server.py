"""MCP front end: the four ``api`` functions as MCP tools.

Tools: ``agent_task.create``, ``agent_task.status``, ``agent_task.cancel``, ``agent_task.result``.
Run: ``python -m agent_runtime.mcp_server`` or ``agent-rt-mcp`` (stdio transport). The server
is a client of the engine: it submits and reads tasks; a separate worker runs them.

Tool handlers are synchronous on purpose: MCPServer runs a sync handler on a worker thread,
so the blocking engine calls never run on the event loop. Engine calls are serialized
because ``TaskEngine`` implementations are not required to be thread-safe.
"""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable, Mapping
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from agent_runtime import api, config, engine
from agent_runtime.contracts import (
    ConfigError,
    RuntimeConfig,
    TaskEngine,
    TaskRequest,
    TaskResult,
    TaskStatus,
)

__all__ = ["SERVER_NAME", "build_server", "main"]

SERVER_NAME = "agent-runtime"

INSTRUCTIONS = (
    "Submit durable agent tasks and track them. agent_task.create returns at once with a "
    "task_id; poll agent_task.status while the state is queued, running or waiting, then read "
    "agent_task.result. Cancellation takes effect at the task's next step boundary."
)


def _message(exc: Exception) -> str:
    # str(KeyError("x")) is "'x'"; the message is the first argument.
    if isinstance(exc, KeyError) and exc.args:
        return str(exc.args[0])
    return str(exc)


def build_server(cfg: RuntimeConfig, eng: TaskEngine) -> MCPServer:
    """An MCP server whose tools call ``api`` with ``cfg`` and ``eng``."""
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    lock = threading.Lock()

    def call[T](fn: Callable[[], T]) -> T:
        """Run one engine call; expected failures become MCP tool errors."""
        with lock:
            try:
                return fn()
            except (ConfigError, KeyError) as exc:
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

    return server


def main() -> None:
    """Serve over stdio until the client disconnects, then release the engine client."""
    try:
        cfg = config.load(config.config_dir())
        eng = engine.create(cfg, config.database_url())
    except ConfigError as exc:
        sys.exit(f"agent-rt-mcp: {exc}")
    try:
        build_server(cfg, eng).run("stdio")
    except KeyboardInterrupt:
        pass
    finally:
        shutdown = getattr(eng, "shutdown", None)
        if shutdown is not None:
            shutdown()


if __name__ == "__main__":
    main()
