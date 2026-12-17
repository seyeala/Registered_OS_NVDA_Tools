"""Tool registry: tool kind -> loader that returns a pydantic_ai toolset.

This is the only module that imports MCP client classes.

Approval (``ToolEntry.approval``):

- ``always``: every call is deferred until someone approves or denies it (pydantic_ai's
  ``requires_approval`` for python tools, ``ApprovalRequiredToolset`` for MCP tools). The
  engine supplies the capability that waits for the decision (``durability_capabilities``);
  without one, an agent run that calls such a tool ends without running it.
- ``never``: calls run at once.
- ``policy``: treated as ``never`` until a policy engine exists.

Kinds ``nvidia-embedding`` and ``nvidia-rerank`` turn an NVIDIA retrieval endpoint into one
tool; the request and response handling is in ``tools/nvidia_retrieval.py`` (ADR-0009).
"""

from __future__ import annotations

import importlib
import os
import shlex
import sys
from collections.abc import Callable
from typing import Any

from fastmcp.client.transports import SSETransport, StdioTransport, StreamableHttpTransport
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, ToolEntry
from agent_runtime.tools import nvidia_retrieval

__all__ = [
    "Checkpoint",
    "Loader",
    "build_toolsets",
    "kinds",
    "register_kind",
    "requires_approval",
]

Checkpoint = Callable[[Callable[..., Any]], Callable[..., Any]]
Loader = Callable[[ToolEntry, Checkpoint], AbstractToolset[Any]]

_KINDS: dict[str, Loader] = {}


def register_kind(kind: str) -> Callable[[Loader], Loader]:
    """Register a loader for tools whose ``kind`` is ``kind``."""

    def deco(fn: Loader) -> Loader:
        _KINDS[kind] = fn
        return fn

    return deco


def kinds() -> list[str]:
    return sorted(_KINDS)


def build_toolsets(
    agent_def: AgentDef, config: RuntimeConfig, checkpoint: Checkpoint
) -> list[AbstractToolset[Any]]:
    """Toolsets for the agent's tools. Only entries with ``status: enabled`` are loaded."""
    out: list[AbstractToolset[Any]] = []
    for tool_id in agent_def.tools:
        entry = config.tools.get(tool_id)
        if entry is None:
            raise ConfigError(f"agent {agent_def.id!r} names unknown tool {tool_id!r}")
        if entry.status != "enabled":
            continue
        loader = _KINDS.get(entry.kind)
        if loader is None:
            raise ConfigError(f"unknown tool kind {entry.kind!r}; valid kinds: {kinds()}")
        out.append(loader(entry, checkpoint))
    return out


def requires_approval(entry: ToolEntry) -> bool:
    """Whether calls to the tool wait for a decision: only ``approval: always`` (``policy`` is
    treated as ``never`` until a policy engine exists)."""
    return entry.approval == "always"


def _import_target(target: str) -> Callable[..., Any]:
    module_name, sep, attr = target.partition(":")
    if not sep:
        raise ConfigError(f"python tool target {target!r} must look like 'pkg.module:function'")
    try:
        return getattr(importlib.import_module(module_name), attr)
    except (ImportError, AttributeError) as exc:
        raise ConfigError(f"cannot import python tool target {target!r}: {exc}") from exc


@register_kind("python")
def _python(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    if not entry.target:
        raise ConfigError(f"python tool {entry.id!r} needs a target")
    fn = _import_target(entry.target)
    if entry.effects != "read":
        # Side effects must be recorded so a recovered task does not repeat them.
        fn = checkpoint(fn)
    return FunctionToolset([fn], id=entry.id, requires_approval=requires_approval(entry))


@register_kind("mcp")
def _mcp(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    """The transport is the one ``transport`` names (default ``stdio``), never one guessed from
    the URL. ``credential_ref`` is sent as a bearer token, so it applies only to ``http``,
    ``streamable-http`` and ``sse``."""
    transport = entry.transport or "stdio"
    client: Any
    if transport == "stdio":
        if not entry.target:
            raise ConfigError(f"stdio MCP tool {entry.id!r} needs a target command")
        if entry.credential_ref:
            raise ConfigError(
                f"stdio MCP tool {entry.id!r}: credential_ref applies only to the http, "
                "streamable-http and sse transports"
            )
        argv = shlex.split(entry.target)
        if argv[0] == "python":
            # Run the server with this interpreter, so it sees the same environment.
            argv[0] = sys.executable
        # The server's stderr goes to the process's own stderr, not to whatever sys.stderr is
        # when the server starts: a host that swaps sys.stderr for an object with no file
        # descriptor (a test runner capturing output) would otherwise fail every start.
        client = StdioTransport(command=argv[0], args=argv[1:], log_file=sys.__stderr__)
    elif transport in ("http", "streamable-http", "sse"):
        url = os.environ.get(entry.endpoint_env or "")
        if not url:
            raise ConfigError(f"MCP tool {entry.id!r} needs endpoint_env set to a URL")
        auth = resolve_secret(entry.credential_ref) if entry.credential_ref else None
        if transport == "sse":
            client = SSETransport(url, auth=auth, sse_read_timeout=entry.timeout_seconds)
        else:
            client = StreamableHttpTransport(url, auth=auth)
    else:
        raise ConfigError(f"MCP tool {entry.id!r}: unsupported transport {transport!r}")
    # The id must be unique and stable: DBOS derives step names from it.
    toolset = MCPToolset(client, id=entry.id, read_timeout=entry.timeout_seconds)
    return toolset.approval_required() if requires_approval(entry) else toolset


@register_kind("nvidia-embedding")
def _nvidia_embedding(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    return _endpoint_toolset(entry, checkpoint, nvidia_retrieval.embedding_tool(entry))


@register_kind("nvidia-rerank")
def _nvidia_rerank(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    return _endpoint_toolset(entry, checkpoint, nvidia_retrieval.rerank_tool(entry))


def _endpoint_toolset(
    entry: ToolEntry, checkpoint: Checkpoint, fn: Callable[..., Any]
) -> AbstractToolset[Any]:
    # A call is network I/O, so it is checkpointed whatever its effects: a recovered task
    # replays the recorded result instead of calling the endpoint again, and the workflow
    # stays deterministic (the DBOS durability docs ask for I/O to run in a step).
    return FunctionToolset(
        [checkpoint(fn)], id=entry.id, requires_approval=requires_approval(entry)
    )
