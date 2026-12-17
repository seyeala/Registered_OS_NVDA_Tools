"""Tool registry: tool kind -> loader that returns a pydantic_ai toolset.

This is the only module that imports MCP client classes.
"""

from __future__ import annotations

import importlib
import os
import shlex
import sys
from collections.abc import Callable
from typing import Any

from fastmcp.client.transports import StdioTransport
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, ToolEntry

__all__ = ["Checkpoint", "Loader", "build_toolsets", "kinds", "register_kind"]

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
    return FunctionToolset([fn], id=entry.id)


@register_kind("mcp")
def _mcp(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    transport = entry.transport or "stdio"
    auth = resolve_secret(entry.credential_ref) if entry.credential_ref else None
    if transport == "stdio":
        if not entry.target:
            raise ConfigError(f"stdio MCP tool {entry.id!r} needs a target command")
        argv = shlex.split(entry.target)
        if argv[0] == "python":
            # Run the server with this interpreter, so it sees the same environment.
            argv[0] = sys.executable
        client: Any = StdioTransport(command=argv[0], args=argv[1:])
    elif transport in ("http", "streamable-http", "sse"):
        url = os.environ.get(entry.endpoint_env or "")
        if not url:
            raise ConfigError(f"MCP tool {entry.id!r} needs endpoint_env set to a URL")
        client = url
    else:
        raise ConfigError(f"MCP tool {entry.id!r}: unsupported transport {transport!r}")
    # The id must be unique and stable: DBOS derives step names from it.
    return MCPToolset(client, id=entry.id, auth=auth, read_timeout=entry.timeout_seconds)
