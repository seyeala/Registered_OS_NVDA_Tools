"""WP19: context management, observation masking and notes (ADR-0011 layer 6).

Done when: a 40-turn ``FunctionModel`` run with 10 KB tool results keeps every request under a
fixed size with masking on, and grows without it. (Recovery after SIGKILL replaying the same
masked history is tested in tests/lifecycle/test_kill_resume.py.)
"""

from __future__ import annotations

import dataclasses
import json

import pytest
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import agents, models, modes, patterns
from agent_runtime.agents import context
from agent_runtime.contracts import (
    ConfigError,
    ContextSettings,
    ModeDef,
    ResolvedRun,
    RuntimeConfig,
    TaskRequest,
    ToolEntry,
)
from tests.conftest import FakeEngine

TURNS = 40
RESULT_CHARS = 10_000


def read_page(page: int) -> str:
    """Return one 10 KB page of a document."""
    return f"page {page}: " + "x" * RESULT_CHARS


def _request_chars(messages: list[ModelMessage]) -> int:
    total = 0
    for message in messages:
        for part in message.parts:
            content = getattr(part, "content", None)
            if content is None:
                content = getattr(part, "args", None)
            total += len(content if isinstance(content, str) else json.dumps(content or ""))
    return total


class Recorder:
    """A model that reads one page per turn for ``TURNS`` turns, recording every request."""

    def __init__(self) -> None:
        self.sizes: list[int] = []
        self.infos: list[AgentInfo] = []
        self.requests: list[list[ModelMessage]] = []

    def __call__(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.sizes.append(_request_chars(messages))
        self.infos.append(info)
        self.requests.append(messages)
        turn = sum(isinstance(m, ModelResponse) for m in messages)
        if turn < TURNS:
            return ModelResponse(parts=[ToolCallPart("read_page", {"page": turn})])
        return ModelResponse(parts=[TextPart(f"read {turn} pages")])


@pytest.fixture
def reader_config(sample_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch) -> RuntimeConfig:
    """``demo.assistant`` with one read tool and a ``Recorder`` as its model."""
    sample_config.tools["t.read_page"] = ToolEntry(
        id="t.read_page",
        kind="python",
        target="tests.unit.test_context:read_page",
        effects="read",
        approval="never",
        status="enabled",
    )
    assistant = sample_config.agents["demo.assistant"]
    sample_config.agents["demo.assistant"] = assistant.model_copy(
        update={"tools": ["t.read_page"], "model_profile": "recorder/chat"}
    )
    sample_config.providers["recorder"] = sample_config.providers["test"].model_copy(
        update={"id": "recorder", "adapter": "recorder"}
    )
    return sample_config


async def _run(
    cfg: RuntimeConfig, monkeypatch: pytest.MonkeyPatch, settings: ContextSettings
) -> tuple[str, Recorder]:
    recorder = Recorder()
    monkeypatch.setitem(models._ADAPTERS, "recorder", lambda p, e: FunctionModel(recorder))
    built = agents.build(cfg.agents["demo.assistant"], cfg, FakeEngine())
    mode = ModeDef(id="m", pattern="single", context=settings, budgets={"request_limit": 100})
    run = ResolvedRun(agent=cfg.agents["demo.assistant"], mode=mode, params={}, input="read")
    output, _ = await patterns.execute(
        run, lambda _id: built, usage_limits=modes.usage_limits(run)
    )
    return output, recorder


async def test_masking_bounds_every_request(
    reader_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    output, masked = await _run(reader_config, monkeypatch, ContextSettings(mask_after=3))
    assert output == f"read {TURNS} pages"
    assert len(masked.sizes) == TURNS + 1
    # At most three full results, plus one short placeholder per older call.
    bound = 3 * (RESULT_CHARS + 100) + TURNS * 250
    assert max(masked.sizes) < bound, masked.sizes

    output, unmasked = await _run(reader_config, monkeypatch, ContextSettings())
    assert output == f"read {TURNS} pages"
    assert unmasked.sizes[-1] > TURNS * RESULT_CHARS  # every result is re-sent
    assert unmasked.sizes == sorted(unmasked.sizes)
    assert max(unmasked.sizes) > 9 * max(masked.sizes), (unmasked.sizes[-1], masked.sizes)


async def test_masked_history_keeps_calls_and_newest_results(
    reader_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, recorder = await _run(reader_config, monkeypatch, ContextSettings(mask_after=2))
    last = recorder.requests[-1]
    returns = [p for m in last for p in m.parts if isinstance(p, ToolReturnPart)]
    calls = [p for m in last for p in m.parts if isinstance(p, ToolCallPart)]
    assert len(returns) == len(calls) == TURNS  # every call still has its result part
    assert {r.tool_call_id for r in returns} == {c.tool_call_id for c in calls}
    full = [r for r in returns if not r.content.startswith(context.MASK_PREFIX)]
    assert [r.content[:7] for r in full] == ["page 38", "page 39"]
    first = returns[0].content
    assert first.startswith(context.MASK_PREFIX)
    assert 'read_page({"page": 0})' in first
    assert f"returned {len(read_page(0))} characters" in first


def _history(results: int) -> list[ModelMessage]:
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("go")])]
    for i in range(results):
        call = ToolCallPart("t", {"q": "a" * 500, "i": i}, tool_call_id=f"c{i}")
        messages.append(ModelResponse(parts=[TextPart(f"step {i}"), call]))
        messages.append(
            ModelRequest(parts=[ToolReturnPart("t", f"result {i}", tool_call_id=f"c{i}")])
        )
    return messages


def test_mask_is_idempotent_and_keeps_model_turns() -> None:
    history = _history(5)
    once = context.mask(history, 2)
    assert context.mask(once, 2) == once
    responses = [m for m in history if isinstance(m, ModelResponse)]
    assert [m for m in once if isinstance(m, ModelResponse)] == responses
    contents = [p.content for m in once for p in m.parts if isinstance(p, ToolReturnPart)]
    assert [c.startswith(context.MASK_PREFIX) for c in contents] == [True, True, True, False, False]
    assert "..." in contents[0]  # long arguments are cut
    assert len(contents[0]) < 400


def test_mask_leaves_short_histories_alone() -> None:
    history = _history(2)
    assert context.mask(history, 2) is history


async def test_outside_a_task_nothing_is_masked() -> None:
    assert context.current() is None
    history = _history(5)
    assert await context._process(history) is history
    with context.use(ContextSettings()):  # a task whose mode leaves masking off
        assert await context._process(history) is history


def test_only_successful_plain_results_are_masked() -> None:
    history = _history(4)
    request = history[2]
    assert isinstance(request, ModelRequest)
    (part,) = request.parts
    denied = dataclasses.replace(part, content="The user denied this call.", outcome="denied")
    history[2] = dataclasses.replace(request, parts=[denied])
    masked = context.mask(history, 1)
    contents = [p.content for m in masked for p in m.parts if isinstance(p, ToolReturnPart)]
    assert contents[0] == "The user denied this call."
    assert all(c.startswith(context.MASK_PREFIX) for c in contents[1:3])
    assert contents[3] == "result 3"


def test_superseded_notes_are_masked_but_the_latest_is_kept() -> None:
    messages: list[ModelMessage] = [ModelRequest(parts=[UserPromptPart("go")])]
    for i, text in enumerate(["first " * 100, "second " * 100, "third"]):
        call = ToolCallPart(context.NOTES_TOOL, {"text": text}, tool_call_id=f"n{i}")
        messages.append(ModelResponse(parts=[call]))
        messages.append(
            ModelRequest(parts=[ToolReturnPart(context.NOTES_TOOL, "ok", tool_call_id=f"n{i}")])
        )
    for _ in range(3):  # later turns push every notes call past the cutoff
        messages.append(ModelResponse(parts=[ToolCallPart("t", {}, tool_call_id=f"t{_}")]))
        messages.append(ModelRequest(parts=[ToolReturnPart("t", "r", tool_call_id=f"t{_}")]))
    masked = context.mask(messages, 1)
    texts = [
        p.args["text"]
        for m in masked
        if isinstance(m, ModelResponse)
        for p in m.parts
        if isinstance(p, ToolCallPart) and p.tool_name == context.NOTES_TOOL
    ]
    assert texts[0].startswith(context.MASK_PREFIX)
    assert texts[1].startswith(context.MASK_PREFIX)
    assert texts[2] == "third"
    assert context.notes_text(masked) == "third"
    assert context.mask(masked, 1) == masked


async def test_notes_are_offered_and_shown_only_when_enabled(
    reader_config: RuntimeConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    def notes_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        seen.append(info)
        turn = sum(isinstance(m, ModelResponse) for m in messages)
        if turn == 0:
            return ModelResponse(parts=[ToolCallPart("update_notes", {"text": "found A"})])
        if turn == 1:
            return ModelResponse(parts=[ToolCallPart("read_page", {"page": 1})])
        return ModelResponse(parts=[TextPart("done")])

    for enabled in (True, False):
        seen: list[AgentInfo] = []
        monkeypatch.setitem(models._ADAPTERS, "recorder", lambda p, e: FunctionModel(notes_model))
        built = agents.build(reader_config.agents["demo.assistant"], reader_config, FakeEngine())
        mode = ModeDef(id="m", pattern="single", context=ContextSettings(notes=enabled))
        run = ResolvedRun(
            agent=reader_config.agents["demo.assistant"], mode=mode, params={}, input="go"
        )
        await patterns.execute(run, lambda _id, agent=built: agent)
        tools = {t.name for t in seen[0].function_tools}
        if enabled:
            assert tools == {"read_page", "update_notes"}
            assert "no notes yet" in (seen[0].instructions or "")
            assert "found A" in (seen[1].instructions or "")
            assert "found A" in (seen[2].instructions or "")
        else:
            assert tools == {"read_page"}
            assert "notes" not in (seen[0].instructions or "").lower()


def test_notes_text_is_the_latest_call() -> None:
    messages: list[ModelMessage] = [
        ModelResponse(parts=[ToolCallPart("update_notes", {"text": "old"})]),
        ModelResponse(parts=[ToolCallPart("update_notes", '{"text": broken')]),
        ModelResponse(parts=[ToolCallPart("update_notes", {"text": "new"})]),
        ModelResponse(parts=[TextPart("thinking")]),
    ]
    assert context.notes_text(messages) == "new"
    assert context.notes_text(messages[:2]) == "old"  # invalid arguments are skipped
    assert context.notes_text([]) is None


def test_context_settings_can_be_overridden(sample_config: RuntimeConfig) -> None:
    mode = sample_config.mode("standard").model_copy(
        update={"overridable": ["context.mask_after"]}
    )
    sample_config.modes["standard@1"] = mode
    request = TaskRequest(
        agent="demo.assistant", input="x", overrides={"context.mask_after": 4}
    )
    run = modes.resolve(request, sample_config)
    assert run.mode.context.mask_after == 4
    assert run.params == {}
    bad = request.model_copy(update={"overrides": {"context.mask_after": 0}})
    with pytest.raises(ConfigError, match="mask_after"):
        modes.resolve(bad, sample_config)


def test_modes_without_context_keep_the_default(sample_config: RuntimeConfig) -> None:
    for mode in sample_config.modes.values():
        assert mode.context == ContextSettings()
