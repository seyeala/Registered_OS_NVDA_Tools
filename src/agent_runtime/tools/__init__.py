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

Checkpointed steps (ADR-0011): a tool that is checkpointed is named after its entry
(``<kind>[<entry id>]``), so two entries that share a Python function get two steps, and it
is wrapped once per engine however many agents use it, so DBOS registers each step once.

Trace (ADR-0011): when ``$AGENT_RT_TOOL_TRACE`` names a file, every call of a Python or
endpoint tool appends one JSON line to it: time, entry id, agent, run id, tool call id,
arguments, result size in characters, seconds and error. A checkpointed call is traced inside
its step, so a recovered task that replays the recorded result does not trace it again; a
read tool is not checkpointed and is traced each time it runs. MCP tools are traced the same
way, around the MCP call.

Kind ``aci`` is a file tool confined to one root: a numbered ``read``, a ``search`` and two
small edits (a line range, a JSON value), each edit followed by an optional check; see
``tools/aci.py`` (ADR-0011 layer 3). Its edits are checkpointed.

Kind ``web`` searches the web or opens a page (``tools/web.py``), and kind ``python-sandbox`` runs
code the agent wrote in a locked container (``tools/sandbox.py``); see ADR-0013. Both are
checkpointed: a repeated call could give another result.

Skills (ADR-0012) are not registry entries: an agent that lists some gets one ``read_skill``
tool for them; see ``tools/skills.py``.

Retries: ``ToolEntry.max_retries`` is how many times the model may retry a call that failed
validation or raised ``ModelRetry`` (pydantic_ai's tool ``max_retries``; its default is 1).
"""

from __future__ import annotations

import functools
import importlib
import inspect
import json
import os
import shlex
import sys
import threading
import time
import weakref
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from fastmcp.client.transports import SSETransport, StdioTransport, StreamableHttpTransport
from pydantic_ai import RunContext, RunUsage, ToolFailed
from pydantic_ai._run_context import get_current_run_context
from pydantic_ai.mcp import MCPToolset
from pydantic_ai.toolsets import AbstractToolset, FunctionToolset

from agent_runtime.config import resolve_secret
from agent_runtime.contracts import AgentDef, ConfigError, RuntimeConfig, SkillDef, ToolEntry
from agent_runtime.tools import aci, nvidia_retrieval, sandbox, skills, web

__all__ = [
    "TRACE_ENV",
    "Checkpoint",
    "Loader",
    "agent_skills",
    "build_toolsets",
    "catalog",
    "kinds",
    "page_text",
    "register_kind",
    "requires_approval",
    "skills",
    "skills_toolset",
]

Checkpoint = Callable[[Callable[..., Any]], Callable[..., Any]]
Loader = Callable[[ToolEntry, Checkpoint], AbstractToolset[Any]]

_KINDS: dict[str, Loader] = {}

# Names the JSON Lines file that tool calls are traced to; unset, nothing is traced.
TRACE_ENV = "AGENT_RT_TOOL_TRACE"
PAGE_SECONDS = 40  # to load a page again for a second reading
MAX_PAGE_BYTES = 1_500_000  # one recorded step may hold: Temporal refuses more than 2 MB
_trace_lock = threading.Lock()

# The checkpointed tool of each entry, per engine (the owner of the ``checkpoint`` given), so
# an entry several agents use is wrapped, and registered as a step, once.
_checkpointed: weakref.WeakKeyDictionary[Any, dict[tuple[str, int], Callable[..., Any]]] = (
    weakref.WeakKeyDictionary()
)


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


async def catalog(agent: Any, config: RuntimeConfig) -> list[dict[str, Any]]:
    """The agent's tools that come from registry entries; see ``agents.tool_catalog``."""
    ctx: RunContext[Any] = RunContext(deps=None, model=agent.model, usage=RunUsage())
    out: list[dict[str, Any]] = []
    for toolset in agent.toolsets:
        ids: list[str | None] = []
        toolset.apply(lambda leaf, ids=ids: ids.append(leaf.id))  # wrappers have no id
        entry = next((config.tools[i] for i in ids if i in config.tools), None)
        if entry is None:
            continue
        async with toolset:
            found = await toolset.get_tools(ctx)
        wanted = {nvidia_retrieval.tool_name(name): name for name in entry.only}
        if unknown := sorted(old for new, old in wanted.items() if new not in found):
            raise ConfigError(f"tool {entry.id!r}: only names unknown tools {unknown}")
        if isinstance(entry.more, dict) and (unknown := sorted(set(entry.more) - set(found))):
            raise ConfigError(f"tool {entry.id!r}: more names unknown tools {unknown}")
        for name, tool in found.items():
            schema = tool.tool_def.parameters_json_schema
            out.append(
                {
                    "name": name,
                    "description": tool.tool_def.description,
                    "parameters": schema,
                    "effects": entry.effects,
                    "more": _more(entry, name, schema),
                    # Whether its argument ``pages`` gives web pages to a program (ADR-0016).
                    "pages": entry.kind == "python-sandbox" and entry.pages,
                    # Whether it leaves nothing behind: it only reads, or runs in the sandbox.
                    "repeatable": entry.effects == "read" or entry.kind == "python-sandbox",
                }
            )
    return out


async def page_text(url: str) -> str | None:
    """The whole text of a page, or ``None`` when it cannot be had or is too large to record."""
    try:
        text = (await web.load(url, PAGE_SECONDS))["text"]
    except ToolFailed:
        return None
    return text if len(json.dumps(text)) <= MAX_PAGE_BYTES else None


async def definitions(agent: Any) -> list[dict[str, Any]]:
    """Every tool the agent's model is offered; see ``agents.offered_tools``."""
    ctx: RunContext[Any] = RunContext(deps=None, model=agent.model, usage=RunUsage())
    out: list[dict[str, Any]] = []
    for toolset in agent.toolsets:
        async with toolset:
            found = await toolset.get_tools(ctx)
        out += [
            {
                "name": name,
                "description": tool.tool_def.description or "",
                "parameters": tool.tool_def.parameters_json_schema,
            }
            for name, tool in found.items()
        ]
    return out


def _more(entry: ToolEntry, name: str, schema: dict[str, Any]) -> dict[str, str] | None:
    rule = entry.more.get(name) if isinstance(entry.more, dict) else entry.more
    if rule is None:
        return None
    if rule.argument not in schema.get("properties", {}):
        if entry.kind == "mcp" and not isinstance(entry.more, dict):
            return None  # one rule for a whole server: it holds for the tools that page
        raise ConfigError(
            f"tool {entry.id!r}: more.argument {rule.argument!r} is no argument of {name!r}"
        )
    return rule.model_dump()


def agent_skills(agent_def: AgentDef, config: RuntimeConfig) -> dict[str, SkillDef]:
    """The agent's skills, by id."""
    unknown = [skill_id for skill_id in agent_def.skills if skill_id not in config.skills]
    if unknown:
        raise ConfigError(f"agent {agent_def.id!r} names unknown skills {unknown}")
    return {skill_id: config.skills[skill_id] for skill_id in agent_def.skills}


def skills_toolset(found: dict[str, SkillDef]) -> AbstractToolset[Any]:
    """The ``read_skill`` tool for these skills. It only reads, so it is traced, not recorded."""
    entry = ToolEntry(id="agent_runtime.skills", kind="python", effects="read", approval="never")
    return _function_toolset(entry, traced(skills.make_reader(found), entry))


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


def _trace(entry: ToolEntry, args: Any, started: float, result: Any, error: str | None) -> None:
    """Append one tool call to the trace file, if ``$AGENT_RT_TOOL_TRACE`` names one.

    Never raises: a trace that cannot be built or written must not change the call's outcome
    (a checkpointed write tool has already done its work) nor hide the tool's own error.
    """
    path = os.environ.get(TRACE_ENV)
    if not path:
        return
    try:
        ctx = get_current_run_context()
        record = {
            "time": datetime.now(UTC).isoformat(),
            "tool": entry.id,
            "effects": entry.effects,
            "agent": getattr(ctx.agent, "name", None) if ctx is not None else None,
            "run_id": ctx.run_id if ctx is not None else None,
            "tool_call_id": ctx.tool_call_id if ctx is not None else None,
            "args": args,
            "result_chars": None if error is not None else _size(result),
            "seconds": round(time.monotonic() - started, 3),
            "error": error,
        }
        line = json.dumps(record, default=repr)
        with _trace_lock, open(path, "a", encoding="utf-8") as out:
            out.write(line + "\n")
    except Exception as exc:  # noqa: BLE001 - tracing must never fail the tool call
        print(f"agent_runtime: cannot write tool trace {path!r}: {exc!r}", file=sys.stderr)


def _size(result: Any) -> int | None:
    """The result's length in characters as text, or ``None`` if it has no JSON form."""
    if isinstance(result, str):
        return len(result)
    try:
        return len(json.dumps(result, default=repr))
    except (TypeError, ValueError):
        return None


def _call_args(fn: Callable[..., Any], args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
    """The call's arguments by name, leaving out a ``RunContext`` (durable engines pass a
    subclass of it)."""
    try:
        bound = inspect.signature(fn).bind_partial(*args, **kwargs)
    except TypeError:
        return {"args": [a for a in args if not isinstance(a, RunContext)], "kwargs": kwargs}
    return {k: v for k, v in bound.arguments.items() if not isinstance(v, RunContext)}


def traced(fn: Callable[..., Any], entry: ToolEntry) -> Callable[..., Any]:
    """``fn`` wrapped to trace each call, named ``<kind>[<entry id>]`` for its checkpoint step.

    The wrapper keeps ``fn``'s name, docstring and signature, so the model sees the same tool.
    """
    if inspect.iscoroutinefunction(fn):

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            try:
                result = await fn(*args, **kwargs)
            except BaseException as exc:
                _trace(entry, _call_args(fn, args, kwargs), started, None, repr(exc))
                raise
            _trace(entry, _call_args(fn, args, kwargs), started, result, None)
            return result

    else:

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            started = time.monotonic()
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                _trace(entry, _call_args(fn, args, kwargs), started, None, repr(exc))
                raise
            _trace(entry, _call_args(fn, args, kwargs), started, result, None)
            return result

    # Durable engines name the checkpoint step after the qualified name: one name per entry.
    wrapper.__qualname__ = f"{entry.kind}[{entry.id}]"
    return wrapper


def _tool(
    entry: ToolEntry,
    checkpoint: Checkpoint,
    make: Callable[[], Callable[..., Any]],
    *,
    durable: bool,
) -> Callable[..., Any]:
    """The entry's tool function, traced; with ``durable``, checkpointed once per engine."""
    if not durable:
        return traced(make(), entry)
    owner = getattr(checkpoint, "__self__", checkpoint)
    try:
        done = _checkpointed.setdefault(owner, {})
    except TypeError:  # an owner that cannot be weakly referenced: no sharing
        done = {}
    key = (entry.id, entry.version)
    if key not in done:
        done[key] = checkpoint(traced(make(), entry))
    return done[key]


def _function_toolset(entry: ToolEntry, fn: Callable[..., Any]) -> FunctionToolset[Any]:
    return FunctionToolset(
        [fn],
        id=entry.id,
        max_retries=entry.max_retries,
        requires_approval=requires_approval(entry),
    )


@register_kind("python")
def _python(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    if not entry.target:
        raise ConfigError(f"python tool {entry.id!r} needs a target")
    target = entry.target
    # Side effects must be recorded so a recovered task does not repeat them.
    fn = _tool(entry, checkpoint, lambda: _import_target(target), durable=entry.effects != "read")
    return _function_toolset(entry, fn)


@register_kind("mcp")
def _mcp(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    """The transport is the one ``transport`` names (default ``stdio``), never one guessed from
    the URL. ``credential_ref`` is sent as a bearer token, so it applies only to ``http``,
    ``streamable-http`` and ``sse``."""
    transport = entry.transport or "stdio"
    client: Any
    if transport == "stdio":
        # A command that names the operator's own paths comes from the environment.
        command = entry.target or os.environ.get(entry.endpoint_env or "")
        if not command:
            raise ConfigError(
                f"stdio MCP tool {entry.id!r} needs a target command, or endpoint_env naming an "
                "environment variable that holds it"
            )
        if entry.credential_ref:
            raise ConfigError(
                f"stdio MCP tool {entry.id!r}: credential_ref applies only to the http, "
                "streamable-http and sse transports"
            )
        argv = shlex.split(command)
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
    toolset: AbstractToolset[Any] = MCPToolset(
        client,
        id=entry.id,
        init_timeout=entry.timeout_seconds,  # the default, 5 seconds, is short for a slow start
        read_timeout=entry.timeout_seconds,
        max_retries=entry.max_retries,
        process_tool_call=_mcp_tracer(entry),
    )
    if entry.only:
        toolset = toolset.filtered(lambda ctx, tool: tool.name in entry.only)
        # Model endpoints refuse names with a dot, which servers use.
        safe = {nvidia_retrieval.tool_name(name): name for name in entry.only}
        if len(safe) < len(set(entry.only)):
            raise ConfigError(f"tool {entry.id!r}: only names tools that differ in signs alone")
        toolset = toolset.renamed({new: old for new, old in safe.items() if new != old})
    return toolset.approval_required() if requires_approval(entry) else toolset


def _mcp_tracer(entry: ToolEntry) -> Any:
    """A ``process_tool_call`` hook that traces each MCP call (see the module docstring)."""

    async def trace_call(ctx: Any, call_tool: Any, name: str, args: dict[str, Any]) -> Any:
        started = time.monotonic()
        record_args = {"mcp_tool": name, "arguments": args}
        try:
            result = await call_tool(name, args)
        except BaseException as exc:
            _trace(entry, record_args, started, None, repr(exc))
            raise
        _trace(entry, record_args, started, result, None)
        return result

    return trace_call


@register_kind("nvidia-embedding")
def _nvidia_embedding(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    return _endpoint_toolset(entry, checkpoint, lambda: nvidia_retrieval.embedding_tool(entry))


@register_kind("nvidia-rerank")
def _nvidia_rerank(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    return _endpoint_toolset(entry, checkpoint, lambda: nvidia_retrieval.rerank_tool(entry))


def _endpoint_toolset(
    entry: ToolEntry, checkpoint: Checkpoint, make: Callable[[], Callable[..., Any]]
) -> AbstractToolset[Any]:
    # A call is network I/O, so it is checkpointed whatever its effects: a recovered task
    # replays the recorded result instead of calling the endpoint again, and the workflow
    # stays deterministic (the DBOS durability docs ask for I/O to run in a step).
    return _function_toolset(entry, _tool(entry, checkpoint, make, durable=True))


@register_kind("aci")
def _aci(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    aci.make_tool(entry)  # refuse a bad entry when it is loaded, not when it is called
    fn = _tool(entry, checkpoint, lambda: aci.make_tool(entry), durable=entry.effects != "read")
    return _function_toolset(entry, fn)


@register_kind("web")
def _web(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    web.make_tool(entry)  # refuse a bad entry when it is loaded, not when it is called
    return _endpoint_toolset(entry, checkpoint, lambda: web.make_tool(entry))


@register_kind("python-sandbox")
def _python_sandbox(entry: ToolEntry, checkpoint: Checkpoint) -> AbstractToolset[Any]:
    sandbox.make_tool(entry)
    return _endpoint_toolset(entry, checkpoint, lambda: sandbox.make_tool(entry))
