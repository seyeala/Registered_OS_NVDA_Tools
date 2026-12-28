"""WP4: tool registry loads python and MCP tools; non-enabled tools are hidden.
WP13: tools with ``approval: always`` wait for a decision."""

from __future__ import annotations

import io
import sys
from typing import Any

import pytest
from fastmcp.client.transports import SSETransport, StreamableHttpTransport
from pydantic_ai import Agent, DeferredToolRequests
from pydantic_ai.messages import ToolReturnPart
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import ApprovalRequiredToolset

from agent_runtime import config, tools
from agent_runtime.contracts import ConfigError, RuntimeConfig, ToolEntry
from tests.conftest import FakeEngine


def _tool_returns(result) -> dict[str, object]:
    return {
        part.tool_name: part.content
        for msg in result.all_messages()
        for part in msg.parts
        if isinstance(part, ToolReturnPart)
    }


async def test_agent_calls_both_demo_tools(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    defn = sample_config.agents["demo.assistant"]
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    model = TestModel()
    agent = Agent(model, name="t.tools", toolsets=toolsets)
    async with agent:
        result = await agent.run("count and add")
    names = {t.name for t in model.last_model_request_parameters.function_tools}
    assert names == {"word_count", "add"}
    returns = _tool_returns(result)
    assert set(returns) == {"word_count", "add"}
    assert isinstance(returns["add"], int)


def test_proposed_tool_is_not_exposed(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    assert sample_config.tools["demo.shout"].status == "proposed"
    defn = sample_config.agents["demo.assistant"]
    ids = [ts.id for ts in tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)]
    assert ids == ["demo.word_count", "demo.add"]


def test_write_tool_is_checkpointed(sample_config: RuntimeConfig, fake_engine: FakeEngine) -> None:
    sample_config.tools["demo.shout"] = ToolEntry(
        id="demo.shout", kind="python", target="agent_runtime.demo.tools:shout",
        effects="write", status="enabled",
    )
    defn = sample_config.agents["demo.assistant"]
    tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    assert fake_engine.checkpointed == ["shout"]


async def test_approval_always_defers_python_tool_calls(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    """WP13: a call to an ``approval: always`` tool waits for a decision; ``policy`` does not."""
    defn = sample_config.agents["demo.assistant"]
    sample_config.tools["demo.word_count"].approval = "always"
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    agent = Agent(TestModel(), name="t.approval", toolsets=toolsets)
    async with agent:
        result = await agent.run("count", output_type=[str, DeferredToolRequests])
    assert isinstance(result.output, DeferredToolRequests)
    assert [call.tool_name for call in result.output.approvals] == ["word_count"]
    assert "word_count" not in _tool_returns(result)  # it did not run

    sample_config.tools["demo.word_count"].approval = "policy"  # treated as never
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    agent = Agent(TestModel(), name="t.policy", toolsets=toolsets)
    async with agent:
        result = await agent.run("count", output_type=[str, DeferredToolRequests])
    assert isinstance(result.output, str)
    assert set(_tool_returns(result)) == {"word_count", "add"}


def test_approval_always_wraps_mcp_tools(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    sample_config.tools["demo.add"].approval = "always"
    defn = sample_config.agents["demo.assistant"]
    _, add = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    assert isinstance(add, ApprovalRequiredToolset)
    assert add.wrapped.id == "demo.add"  # the stable id DBOS step names derive from


def test_requires_approval() -> None:
    entry = ToolEntry(id="t", kind="python", target="m:f", effects="read")
    assert entry.approval == "policy"
    assert not tools.requires_approval(entry)
    assert tools.requires_approval(entry.model_copy(update={"approval": "always"}))
    assert not tools.requires_approval(entry.model_copy(update={"approval": "never"}))


async def test_stdio_mcp_tool_starts_when_sys_stderr_has_no_file_descriptor(
    sample_config: RuntimeConfig, fake_engine: FakeEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A host may swap sys.stderr for an object with no file descriptor (Typer's CliRunner
    does, for every invoke, while an in-process worker runs). The stdio server still starts."""
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    defn = sample_config.agents["demo.assistant"]
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    agent = Agent(TestModel(), name="t.stderr", toolsets=toolsets)
    async with agent:
        result = await agent.run("add")
    assert isinstance(_tool_returns(result)["add"], int)


def test_stdio_mcp_tool_with_credential_ref_is_a_config_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FAKE_MCP_KEY", "fake")
    entry = ToolEntry(
        id="t.keyed", kind="mcp", transport="stdio", target="python -m agent_runtime.demo.mcp_add",
        credential_ref="env://FAKE_MCP_KEY", effects="read", status="enabled",
    )
    with pytest.raises(ConfigError, match=r"stdio MCP tool 't.keyed': credential_ref applies"):
        tools._KINDS["mcp"](entry, lambda fn: fn)


@pytest.mark.parametrize(
    ("transport", "path", "expected"),
    [
        ("sse", "/events", SSETransport),
        ("http", "/sse", StreamableHttpTransport),
        ("streamable-http", "/sse", StreamableHttpTransport),
    ],
)
def test_mcp_transport_is_the_one_the_entry_names(
    monkeypatch: pytest.MonkeyPatch, transport: str, path: str, expected: type
) -> None:
    """Not the one the URL's path suggests. A credential_ref is sent as a bearer token."""
    monkeypatch.setenv("FAKE_MCP_URL", f"http://127.0.0.1:9{path}")
    monkeypatch.setenv("FAKE_MCP_KEY", "fake")
    entry = ToolEntry(
        id="t.remote", kind="mcp", transport=transport, endpoint_env="FAKE_MCP_URL",
        credential_ref="env://FAKE_MCP_KEY", effects="read", status="enabled",
    )
    toolset = tools._KINDS["mcp"](entry, lambda fn: fn)
    built = toolset.client.transport  # type: ignore[attr-defined]
    assert type(built) is expected
    assert built.url == f"http://127.0.0.1:9{path}"
    assert built.auth is not None


def test_an_mcp_server_may_take_its_timeout_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(tools, "MCPToolset", lambda client, **kw: seen.update(kw))
    entry = config.load("config").tools["demo.add"].model_copy(update={"timeout_seconds": 60})
    tools._mcp(entry, lambda fn: fn)
    assert seen["init_timeout"] == seen["read_timeout"] == 60
