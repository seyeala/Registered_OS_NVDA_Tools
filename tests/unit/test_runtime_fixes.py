"""WP18: fixes from the first live multi-role run (ADR-0011).

(a) model request timeout and retries from the provider profile; (b) one checkpoint step per
tool entry, wrapped once per engine; (c) the tool-call trace; (d) ``new_tokens_limit``;
(e) a tool entry's ``max_retries``.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import Agent, ModelRetry, RunContext, RunUsage
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.usage import RequestUsage

from agent_runtime import models, patterns, tools
from agent_runtime.config import BUDGET_KEYS, TaskLimits, budget_errors, new_tokens
from agent_runtime.contracts import ModeDef, ProviderProfile, RuntimeConfig, ToolEntry
from tests import fake_nim
from tests.conftest import FakeEngine

# -- (a) timeout and retries ------------------------------------------------------------------


def _profile(**extra: Any) -> ProviderProfile:
    return ProviderProfile.model_validate(
        {
            "id": "slow",
            "adapter": "openai-compatible",
            "base_url_env": "SLOW_BASE_URL",
            "access_class": "local",
            "models": [{"id": "test/slow-model", "capabilities": ["chat"]}],
            **extra,
        }
    )


def test_profile_defaults_replace_the_client_library_ones(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without settings, a request may take 300 s per attempt, not the OpenAI client's 600 s."""
    monkeypatch.setenv("SLOW_BASE_URL", "http://127.0.0.1:9/v1")
    sample_config.providers["slow"] = _profile()
    model = models.build("slow/chat", sample_config)
    assert model.settings == {"timeout": 300, "max_retries": 2}


def test_a_request_past_timeout_fails_within_it_after_max_retries(
    sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    with fake_nim.running() as fake:
        monkeypatch.setenv("SLOW_BASE_URL", fake.base_url + "/v1")
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.setenv(name, "127.0.0.1,localhost")
        # Every reply comes too late: 30 s, against a 0.5 s timeout.
        fake.replies.extend(fake_nim.Reply(body={}, delay=30) for _ in range(5))
        sample_config.providers["slow"] = _profile(timeout_s=0.5, max_retries=1)
        agent = Agent(models.build("slow/chat", sample_config))
        started = time.monotonic()
        try:
            with pytest.raises(Exception, match="(?i)time"):
                agent.run_sync("hello")
        finally:
            fake.release.set()  # let the server threads answer and end
        elapsed = time.monotonic() - started
    assert len(fake.requests) == 2  # the first attempt and max_retries=1 retry
    assert elapsed < 10


def test_profile_rejects_a_non_positive_timeout() -> None:
    with pytest.raises(ValueError, match="timeout_s"):
        _profile(timeout_s=0)


# -- (b) one step per entry, wrapped once ----------------------------------------------------


def _entry(entry_id: str, **extra: Any) -> ToolEntry:
    return ToolEntry.model_validate(
        {
            "id": entry_id,
            "kind": "python",
            "target": "agent_runtime.demo.tools:word_count",
            "effects": "write",
            "approval": "never",
            "status": "enabled",
            **extra,
        }
    )


def _config_with(sample_config: RuntimeConfig, *entries: ToolEntry) -> RuntimeConfig:
    for entry in entries:
        sample_config.tools[entry.id] = entry
    return sample_config


def _tool_function(toolset: Any) -> Any:
    (tool,) = toolset.tools.values()
    return tool.function


def test_agents_sharing_a_tool_checkpoint_it_once(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    cfg = _config_with(sample_config, _entry("t.count"))
    first = cfg.agents["demo.assistant"].model_copy(update={"tools": ["t.count"]})
    second = cfg.agents["demo.scribe"].model_copy(update={"tools": ["t.count"]})
    (a,) = tools.build_toolsets(first, cfg, fake_engine.checkpoint)
    (b,) = tools.build_toolsets(second, cfg, fake_engine.checkpoint)
    assert fake_engine.checkpointed == ["word_count"]
    assert _tool_function(a) is _tool_function(b)


def test_two_entries_on_one_function_get_two_step_names(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    cfg = _config_with(sample_config, _entry("t.one"), _entry("t.two"))
    defn = cfg.agents["demo.assistant"].model_copy(update={"tools": ["t.one", "t.two"]})
    one, two = tools.build_toolsets(defn, cfg, fake_engine.checkpoint)
    assert _tool_function(one).__qualname__ == "python[t.one]"
    assert _tool_function(two).__qualname__ == "python[t.two]"
    assert _tool_function(one).__name__ == "word_count"  # the name the model sees


def test_each_engine_wraps_its_own_copy(sample_config: RuntimeConfig) -> None:
    cfg = _config_with(sample_config, _entry("t.count"))
    defn = cfg.agents["demo.assistant"].model_copy(update={"tools": ["t.count"]})
    first, second = FakeEngine(), FakeEngine()
    tools.build_toolsets(defn, cfg, first.checkpoint)
    tools.build_toolsets(defn, cfg, second.checkpoint)
    assert first.checkpointed == second.checkpointed == ["word_count"]


# -- (c) the trace ----------------------------------------------------------------------------


def _calls_then_answers(tool_name: str, args: dict[str, Any]) -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart(tool_name, args)])
        return ModelResponse(parts=[TextPart("done")])

    return FunctionModel(respond)


def test_read_tool_calls_are_traced(
    sample_config: RuntimeConfig,
    fake_engine: FakeEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    trace = tmp_path / "trace.jsonl"
    monkeypatch.setenv(tools.TRACE_ENV, str(trace))
    defn = sample_config.agents["demo.assistant"].model_copy(update={"tools": ["demo.word_count"]})
    toolsets = tools.build_toolsets(defn, sample_config, fake_engine.checkpoint)
    assert fake_engine.checkpointed == []  # a read tool is not checkpointed
    agent = Agent(
        _calls_then_answers("word_count", {"text": "one two three"}),
        name="trace-test",
        toolsets=toolsets,
    )
    assert agent.run_sync("count").output == "done"
    (line,) = trace.read_text().splitlines()
    record = json.loads(line)
    assert record["tool"] == "demo.word_count"
    assert record["effects"] == "read"
    assert record["agent"] == "trace-test"
    assert record["args"] == {"text": "one two three"}
    assert record["result_chars"] == 1  # "3"
    assert record["error"] is None
    assert record["tool_call_id"]


def odd_result(text: str) -> Any:
    """Returns a value JSON cannot encode: a dict with a tuple key."""
    return {(1, 2): text}


def failing(text: str) -> str:
    raise ValueError("original error")


def _traced_entry(name: str, **extra: Any) -> ToolEntry:
    return _entry(name, target=f"tests.unit.test_runtime_fixes:{name}", effects="read", **extra)


def test_trace_never_changes_the_call_outcome(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A result the trace cannot encode still returns, and a tool's own error is the one
    raised; both calls are traced."""
    trace = tmp_path / "trace.jsonl"
    monkeypatch.setenv(tools.TRACE_ENV, str(trace))
    from tests.unit.test_runtime_fixes import failing as fail_fn
    from tests.unit.test_runtime_fixes import odd_result as odd_fn

    assert tools.traced(odd_fn, _traced_entry("odd_result"))("x") == {(1, 2): "x"}
    with pytest.raises(ValueError, match="original error"):
        tools.traced(fail_fn, _traced_entry("failing"))("x")
    odd, failed = (json.loads(line) for line in trace.read_text().splitlines())
    assert odd["error"] is None and odd["args"] == {"text": "x"}
    assert failed["error"] == "ValueError('original error')"
    assert failed["result_chars"] is None


def test_trace_leaves_out_run_context_subclasses() -> None:
    class DurableContext(RunContext[None]):
        pass

    def tool(ctx: RunContext[None], n: int) -> int:
        return n

    ctx = DurableContext(deps=None, model=None, usage=RunUsage())  # type: ignore[arg-type]
    assert tools._call_args(tool, (ctx, 1), {}) == {"n": 1}


def test_no_trace_without_the_env_var(
    sample_config: RuntimeConfig,
    fake_engine: FakeEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(tools.TRACE_ENV, raising=False)
    monkeypatch.chdir(tmp_path)
    defn = sample_config.agents["demo.assistant"].model_copy(update={"tools": ["demo.word_count"]})
    agent = Agent(
        _calls_then_answers("word_count", {"text": "a b"}),
        toolsets=tools.build_toolsets(defn, sample_config, fake_engine.checkpoint),
    )
    agent.run_sync("count")
    assert list(tmp_path.iterdir()) == []


def test_an_unwritable_trace_does_not_fail_the_call(
    sample_config: RuntimeConfig,
    fake_engine: FakeEngine,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(tools.TRACE_ENV, str(tmp_path / "missing-dir" / "trace.jsonl"))
    defn = sample_config.agents["demo.assistant"].model_copy(update={"tools": ["demo.word_count"]})
    agent = Agent(
        _calls_then_answers("word_count", {"text": "a b"}),
        toolsets=tools.build_toolsets(defn, sample_config, fake_engine.checkpoint),
    )
    assert agent.run_sync("count").output == "done"


# -- (d) new_tokens_limit ---------------------------------------------------------------------


def test_new_tokens_limit_is_a_budget_key() -> None:
    assert "new_tokens_limit" in BUDGET_KEYS
    mode = ModeDef(id="m", pattern="single", budgets={"new_tokens_limit": 1000})
    assert budget_errors(mode) == []


def test_new_tokens_leave_out_cache_reads() -> None:
    usage = RunUsage(input_tokens=1000, cache_read_tokens=900, output_tokens=50)
    assert new_tokens(usage) == 150


def _cache_heavy(turns: int) -> FunctionModel:
    """A model whose every request reads 9,000 of its 10,000 input tokens from cache."""

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        usage = RequestUsage(input_tokens=10_000, cache_read_tokens=9_000, output_tokens=100)
        if len(messages) < 2 * turns:
            return ModelResponse(parts=[ToolCallPart("noop", {})], usage=usage)
        return ModelResponse(parts=[TextPart("done")], usage=usage)

    return FunctionModel(respond)


def _noop_agent(turns: int) -> Agent[None, str]:
    agent = Agent(_cache_heavy(turns), name="cache-heavy")

    @agent.tool_plain
    def noop() -> str:
        return "ok"

    return agent


async def test_cache_heavy_task_stops_on_new_tokens_not_total() -> None:
    """Eleven requests (ten tool calls, then the answer): 111,100 tokens, 12,100 of them new."""
    roomy = TaskLimits(total_tokens_limit=200_000, new_tokens_limit=20_000)
    with patterns.task_usage(roomy) as usage:
        assert await patterns.run_agent(_noop_agent(10), "go") == "done"
    assert usage.total_tokens == 111_100
    assert new_tokens(usage) == 12_100
    # The same task, within the same total_tokens_limit, stops on new_tokens_limit.
    tight = TaskLimits(total_tokens_limit=200_000, new_tokens_limit=5_000)
    with pytest.raises(UsageLimitExceeded, match="new_tokens_limit of 5000"):
        with patterns.task_usage(tight):
            await patterns.run_agent(_noop_agent(10), "go")


def test_new_tokens_are_checked_before_a_request() -> None:
    limits = TaskLimits(new_tokens_limit=100)
    spent = RunUsage(input_tokens=1000, cache_read_tokens=850, output_tokens=60)
    with pytest.raises(UsageLimitExceeded, match="next request would exceed the new_tokens"):
        limits.check_before_request(spent)
    limits._check_token_limits(RunUsage(input_tokens=100, cache_read_tokens=50))  # 50: fine
    with pytest.raises(UsageLimitExceeded, match="Exceeded the new_tokens_limit"):
        limits._check_token_limits(spent)  # the provisional (streamed) check


def test_mode_budgets_build_task_limits(sample_config: RuntimeConfig) -> None:
    from agent_runtime import modes
    from agent_runtime.contracts import ResolvedRun

    mode = ModeDef(id="m", pattern="single", budgets={"new_tokens_limit": 7, "request_limit": 3})
    run = ResolvedRun(
        agent=sample_config.agents["demo.assistant"], mode=mode, params={}, input="x"
    )
    limits = modes.usage_limits(run)
    assert isinstance(limits, TaskLimits)
    assert limits.new_tokens_limit == 7
    assert limits.request_limit == 3
    assert limits.has_token_limits()


# -- (e) tool retries ---------------------------------------------------------------------------


_failures = {"left": 0}


def flaky(text: str) -> str:
    """Fails with ModelRetry until ``_failures['left']`` runs out."""
    if _failures["left"] > 0:
        _failures["left"] -= 1
        raise ModelRetry("try again")
    return text


def _retrying_model() -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        last = messages[-1].parts[-1]
        # pydantic_ai returns a retry as a tool-return part with outcome "retried".
        if getattr(last, "outcome", None) == "success":
            return ModelResponse(parts=[TextPart("done")])
        return ModelResponse(parts=[ToolCallPart("flaky", {"text": "x"})])

    return FunctionModel(respond)


def _flaky_agent(sample_config: RuntimeConfig, fake_engine: FakeEngine, **extra: Any) -> Agent:
    entry = _entry("t.flaky", target="tests.unit.test_runtime_fixes:flaky", effects="read", **extra)
    cfg = _config_with(sample_config, entry)
    defn = cfg.agents["demo.assistant"].model_copy(update={"tools": ["t.flaky"]})
    toolsets = tools.build_toolsets(defn, cfg, fake_engine.checkpoint)
    return Agent(_retrying_model(), toolsets=toolsets)


def test_tool_max_retries_allows_more_retries(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    _failures["left"] = 3
    agent = _flaky_agent(sample_config, fake_engine, max_retries=3)
    assert agent.run_sync("go").output == "done"


def test_default_tool_retries_end_the_run(
    sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    _failures["left"] = 3
    agent = _flaky_agent(sample_config, fake_engine)
    with pytest.raises(UnexpectedModelBehavior, match="max retries"):
        agent.run_sync("go")
