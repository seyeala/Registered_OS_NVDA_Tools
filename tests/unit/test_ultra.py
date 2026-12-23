"""ADR-0012, WP28: pattern ``plan_cover_verify`` and its coverage check, on scripted models."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo

from agent_runtime import agents, modes, patterns
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    ContextSettings,
    ModeDef,
    ModelEntry,
    MoreRule,
    RuntimeConfig,
    TaskRequest,
    ToolEntry,
)
from agent_runtime.patterns.plan_cover_verify import Lookup, NotVerified, gaps
from agent_runtime.patterns.tool_calls import Call
from tests import scripted_models
from tests.conftest import FakeEngine

MORE = MoreRule(field="next_page", argument="page")
LIST = "list_orders"
Turn = list[tuple[str, dict[str, Any]]] | str


def list_orders(customer: str, page: int = 1) -> dict[str, Any]:
    """List a customer's orders."""
    return {"orders": [f"{customer}-{page}"], "next_page": 2 if page == 1 else None}


def rate(currency: str) -> str:
    """The rate of a currency."""
    return "1.1"


def _last(messages: list[ModelMessage]) -> str:
    return scripted_models.last_prompt(messages)


class Script:
    """Scripted planner, worker and reviewer, with what each was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.plan: list[tuple[str, str]] = [(LIST, "get the orders")]
        self.turns: list[Turn] = []  # the worker's turns, over all its runs
        self.verdicts: list[str] = []
        self.asked: dict[str, list[str]] = {"planner": [], "worker": [], "reviewer": []}
        for name in ("ultra_planner", "ultra_worker", "ultra_reviewer"):
            monkeypatch.setitem(
                scripted_models.SCRIPTS, name, getattr(self, name.removeprefix("ultra_"))
            )

    def planner(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.asked["planner"].append(_last(messages))
        lookups = [{"tool": tool, "purpose": purpose} for tool, purpose in self.plan]
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, {"lookups": lookups})])

    def worker(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            self.asked["worker"].append(_last(messages))
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            return ModelResponse(parts=[TextPart(turn)])
        return ModelResponse(parts=[ToolCallPart(tool, args) for tool, args in turn])

    def reviewer(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self.asked["reviewer"].append(_last(messages))
        return ModelResponse(parts=[TextPart(self.verdicts.pop(0))])


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Script:
    return Script(monkeypatch)


@pytest.fixture
def cfg(sample_config: RuntimeConfig, script: Script) -> RuntimeConfig:
    cfg = scripted_models.scripted_config(sample_config)
    provider = cfg.providers["scripted"]
    names = ("ultra_planner", "ultra_worker", "ultra_reviewer")
    provider.models += [ModelEntry(id=n, capabilities=[n]) for n in names]

    def tool(tool_id: str, more: MoreRule | None = None) -> ToolEntry:
        return ToolEntry(
            id=tool_id, kind="python", target=f"{__name__}:{tool_id}", effects="read",
            approval="never", max_retries=3, more=more, status="enabled",
        )

    cfg.tools = {LIST: tool(LIST, MORE), "rate": tool("rate")}
    for agent_id, name, tools in (
        ("demo.lookup_planner", "ultra_planner", []),
        ("demo.assistant", "ultra_worker", [LIST, "rate"]),
        ("demo.reviewer", "ultra_reviewer", []),
    ):
        cfg.agents[agent_id] = AgentDef(
            id=agent_id, instructions="x", model_profile=f"scripted/{name}", tools=tools
        )
    return cfg


async def run(cfg: RuntimeConfig, **overrides: Any) -> str:
    request = TaskRequest(agent="demo.assistant", input="Task T", mode="ultra", overrides=overrides)
    resolved = modes.resolve(request, cfg)
    patterns.check(resolved)
    return (await patterns.execute(resolved, patterns.agent_factory(cfg, FakeEngine())))[0]


P1, P2 = (LIST, {"customer": "A"}), (LIST, {"customer": "A", "page": 2})


async def test_a_clean_run_calls_no_reviewer(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = [[P1], [P2], "done"]
    assert await run(cfg) == "done"
    assert script.asked["reviewer"] == []
    assert "- list_orders(customer, page (optional)): List a customer's orders." in (
        script.asked["planner"][0]
    )
    assert "P1. list_orders: get the orders" in script.asked["worker"][0]


async def test_a_skipped_page_is_caught_and_filled(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = [[P1], "815", [P2], "1249"]
    script.verdicts = ["APPROVE"]
    assert await run(cfg) == "1249"
    fill = script.asked["worker"][1]
    assert "C1: list not finished" in fill and "again with the next page=2" in fill
    assert '"orders":["A-1"]' in fill  # it gets the results it has
    assert "A-2" in script.asked["reviewer"][0]


async def test_a_gap_never_filled_fails_the_task(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = [[P1], "815", "815", "815"]
    with pytest.raises(NotVerified, match="not verified after 2 more attempts:\n- list not fin"):
        await run(cfg)
    assert script.asked["reviewer"] == []


async def test_a_lookup_declared_not_needed_goes_to_the_reviewer(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.plan.append(("rate", "convert to USD"))
    first: list[Turn] = [[P1], [P2], "5 USD", "**NOT NEEDED P2:** already in USD\n5 USD"]
    script.turns, script.verdicts = list(first), ["APPROVE"]
    assert await run(cfg) == "5 USD"
    assert "These lookups were not made" in script.asked["reviewer"][0]
    assert "(reason given: already in USD)" in script.asked["reviewer"][0]

    # A rejected excuse sends the work back; without a reviewer an excuse counts for nothing.
    script.turns, script.verdicts = [*first, [("rate", {"currency": "EUR"})], "6 USD"], [
        "REVISE: it is in EUR",
        "APPROVE",
    ]
    assert await run(cfg) == "6 USD"
    script.turns = [*first, "NOT NEEDED P2: no"]
    with pytest.raises(NotVerified, match="planned lookup not made: rate, to convert to USD"):
        await run(cfg, review="never")


async def test_a_standing_rejection_fails_the_task(cfg: RuntimeConfig, script: Script) -> None:
    script.turns, script.verdicts = [[P1], [P2], "a", "b"], ["REVISE: wrong", "REVISE: still"]
    with pytest.raises(NotVerified, match="the reviewer rejected the result: still"):
        await run(cfg, review="always", max_fills=1)
    assert "A reviewer rejected the previous result:\nwrong" in script.asked["worker"][1]


async def test_no_tools_means_no_planner(cfg: RuntimeConfig, script: Script) -> None:
    cfg.agents["demo.assistant"].tools = []
    script.turns = ["hi"]
    assert await run(cfg) == "hi"
    assert script.asked["planner"] == [] and script.asked["worker"] == ["Task T"]


@pytest.mark.parametrize(
    "change,message",
    [
        ({"review": "sometimes"}, "review must be one of"),
        ({"max_fills": -1}, "max_fills must be a whole number"),
        ({"max_fills": True}, "max_fills must be a whole number"),
    ],
)
async def test_bad_settings_are_refused(cfg: RuntimeConfig, change: dict, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        await run(cfg, **change)


async def test_masked_results_are_refused(cfg: RuntimeConfig) -> None:
    mode: ModeDef = cfg.modes["ultra@1"]
    cfg.modes["ultra@1"] = mode.model_copy(update={"context": ContextSettings(mask_after=1)})
    with pytest.raises(ConfigError, match="cannot run with context.mask_after"):
        await run(cfg)


# -- the coverage check alone -------------------------------------------------------------------


def tool(name: str = LIST, effects: str = "read", field: str | None = "next") -> dict[str, Any]:
    more = {"field": field, "argument": "page"} if field else None
    return {"name": name, "effects": effects, "more": more}


def call(args: dict[str, Any], content: Any = "", **kwargs: Any) -> Call:
    fields = {"tool": LIST, "turn": 0, "outcome": "success", **kwargs}
    return Call(args=args, args_text=str(args), content=content, text=str(content), **fields)


def plan(n: int, name: str = LIST) -> list[Lookup]:
    return [Lookup(tool=name, purpose=str(i)) for i in range(n)]


@pytest.mark.parametrize(
    "calls,field,missing",
    [
        ([call({"c": "A"}, {"next": 2})], "next", ["C1"]),
        ([call({"c": "A"}, '{"next": 2}'), call({"c": "A", "page": "2"}, "{}")], "next", []),
        # The next page of another list does not count.
        ([call({"c": "A"}, {"next": 2}), call({"c": "B", "page": 2}, {})], "next", ["C1"]),
        # A cursor names its list by itself.
        ([call({"c": "A"}, {"next": "x9"}), call({"page": "x9"}, {})], "next", []),
        ([call({}, {"a": {"next": 2}})], "a.next", ["C1"]),
        # "Has more" without saying what: any later page will do.
        ([call({}, {"next": True})], "next", ["C1"]),
        ([call({}, {"next": True}), call({"page": 2}, {"next": False})], "next", []),
        ([call({}, {"next": True}), call({"page": 2}, {"next": True})], "next", ["C2"]),
        ([call({}, {"next": 2}), call({"page": 2}, "", outcome="failed", turn=1)], "next",
         ["C1", "C2"]),
        ([call({}, {"next": None}), call({}, "plain text"), call({}, [1])], "next", []),
    ],
)
def test_unfinished_lists(calls: list[Call], field: str, missing: list[str]) -> None:
    assert list(gaps([], [tool(field=field)], calls)) == missing


def test_planned_lookups_are_counted_per_list() -> None:
    pages = [call({"c": "A"}, {"next": 2}), call({"c": "A", "page": 2}, {})]
    assert list(gaps(plan(2), [tool()], pages)) == ["P2"]
    assert list(gaps(plan(2), [tool()], [*pages, call({"c": "B"}, {})])) == []
    assert list(gaps(plan(1), [tool()], [call({}, "", outcome="failed")])) == ["P1", "C1"]
    assert list(gaps(plan(1), [tool()], [call({}, "", outcome="denied")])) == []


def test_failed_calls() -> None:
    failed = call({"c": "A"}, "error", outcome="failed", turn=1)
    assert list(gaps([], [tool()], [failed])) == ["C1"]
    assert list(gaps([], [tool()], [failed, call({"c": "B"}, turn=1)])) == ["C1"]
    assert list(gaps([], [tool()], [failed, call({"c": "a"}, turn=3)])) == []  # corrected
    # A failed write is never asked for again: it may have taken effect.
    assert gaps(plan(1), [tool(effects="write", field=None)], [failed]) == {}


async def test_a_failed_write_is_reviewed_not_repeated(cfg: RuntimeConfig, script: Script) -> None:
    cfg.tools["rate"].effects = "write"
    script.plan, script.verdicts = [("rate", "x")], ["APPROVE"]
    script.turns = [[("rate", {})], "gave up"]  # an invalid call, not corrected
    assert await run(cfg) == "gave up"
    assert len(script.asked["worker"]) == len(script.asked["reviewer"]) == 1


# -- the tool list ------------------------------------------------------------------------------


async def test_tool_catalog(sample_config: RuntimeConfig) -> None:
    sample_config.tools["demo.add"].more = {"add": MoreRule(field="next", argument="b")}
    agents.build_all(sample_config, FakeEngine())
    found = {t["name"]: t for t in await agents.tool_catalog("demo.assistant")}
    assert list(found) == ["word_count", "add"]  # not notes, nor a tool that is not enabled
    assert found["add"]["more"] == {"field": "next", "argument": "b"}  # an MCP server's tool
    assert found["word_count"]["effects"] == "read" and found["word_count"]["more"] is None
    scribe = await agents.tool_catalog("demo.scribe")  # a tool that needs approval
    assert [(t["name"], t["effects"]) for t in scribe] == [("save_note", "write")]


@pytest.mark.parametrize(
    "tool_id,more,message",
    [
        ("demo.word_count", MORE, "more.argument 'page' is no argument of 'word_count'"),
        ("demo.add", {"ghost": MORE}, r"more names unknown tools \['ghost'\]"),
        ("demo.add", MORE, None),  # one rule for a server skips tools that do not page
    ],
)
async def test_wrong_more_is_reported(
    sample_config: RuntimeConfig, tool_id: str, more: Any, message: str | None
) -> None:
    sample_config.tools[tool_id].more = more
    agents.build_all(sample_config, FakeEngine())
    if message is None:
        assert all(t["more"] is None for t in await agents.tool_catalog("demo.assistant"))
        return
    with pytest.raises(ConfigError, match=message):
        await agents.tool_catalog("demo.assistant")
