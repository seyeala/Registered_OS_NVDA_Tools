"""ADR-0012, WP28: pattern ``plan_cover_verify`` and its coverage check, on scripted models."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai.exceptions import UsageLimitExceeded
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo
from pydantic_ai.usage import RunUsage, UsageLimits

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
from agent_runtime.patterns.plan_cover_verify import Lookup, NotVerified, ballot, gaps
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


async def test_a_reason_outlasts_a_rejection_about_something_else(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.plan.append(("rate", "convert to USD if needed"))
    script.turns = [[P1], [P2], "5 USD", "NOT NEEDED P2: already in USD\n5 USD, at length", "5 USD"]
    script.verdicts = ["REVISE: too long", "APPROVE"]
    assert await run(cfg) == "5 USD"
    assert "(reason given: already in USD)" in script.asked["reviewer"][1]  # it decides again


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
        ({"vote": "sometimes"}, "vote must be one of"),
        ({"vote_min_calls": -1}, "vote_min_calls must be a whole number"),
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


# -- the vote -----------------------------------------------------------------------------------


def answers(*given: str) -> list[Turn]:
    """The worker's turns for one clean run per answer: two calls each."""
    return [turn for answer in given for turn in ([P1], [P2], answer)]


@pytest.mark.parametrize(
    "given,output,runs",
    [
        (["ANSWER: 1,249.50", "Sum.\n**ANSWER:** $1249.5"], "ANSWER: 1,249.50", 2),
        (["7", "8", "8"], "8", 3),
        (["7", "8", "7"], "7", 3),
        # A long answer cannot be compared: it is returned after one run.
        (["The total is made up of three orders."], "The total is made up of three orders.", 1),
    ],
)
async def test_two_runs_that_agree_decide(
    cfg: RuntimeConfig, script: Script, given: list[str], output: str, runs: int
) -> None:
    script.turns = answers(*given)
    assert await run(cfg, vote="always") == output
    assert script.turns == []
    assert len(script.asked["planner"]) == len(script.asked["worker"]) == runs
    # No run sees another's answer or results.
    assert len(set(script.asked["planner"])) == len(set(script.asked["worker"])) == 1


async def test_no_agreement_fails_the_task(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = answers("7", "8", "9")
    with pytest.raises(NotVerified, match="not sure: no two of 3 runs agree:\n- run 1: 7\n"):
        await run(cfg, vote="always")


@pytest.mark.parametrize("least,runs", [(2, 2), (3, 1)])
async def test_auto_votes_by_the_first_runs_calls(
    cfg: RuntimeConfig, script: Script, least: int, runs: int
) -> None:
    script.turns = answers(*["7"] * runs)
    assert await run(cfg, vote="auto", vote_min_calls=least) == "7"
    assert len(script.asked["worker"]) == runs


async def test_voting_is_off_by_default(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = answers("7")
    assert await run(cfg, vote_min_calls=0) == "7"
    assert len(script.asked["worker"]) == 1


@pytest.mark.parametrize("effects", ["write", "execute"])
@pytest.mark.parametrize("where", ["demo.assistant", "demo.reviewer"])
async def test_a_task_that_can_change_things_runs_once(
    cfg: RuntimeConfig, script: Script, effects: Any, where: str
) -> None:
    cfg.tools["act"] = cfg.tools["rate"].model_copy(update={"id": "act", "effects": effects})
    cfg.agents["demo.assistant"].tools = [LIST, "act"]
    if where == "demo.reviewer":  # only the reviewer has it; the executor role is narrowed
        cfg.agents["demo.reviewer"].tools = ["act"]
        reader = cfg.agents["demo.assistant"].model_copy(
            update={"id": "demo.reader", "tools": [LIST]}
        )
        cfg.agents["demo.reader"] = reader
        cfg.modes["ultra@1"].roles["executor"] = {"agent": "demo.reader"}
    script.turns = answers("7")
    assert await run(cfg, vote="always") == "7"
    assert len(script.asked["worker"]) == 1


async def test_a_run_not_verified_has_no_vote(cfg: RuntimeConfig, script: Script) -> None:
    unfinished: list[Turn] = [[P1], "5"]  # page 2 is never read
    script.turns = [*unfinished, *answers("7", "7")]
    assert await run(cfg, vote="always", max_fills=0) == "7"

    script.turns = [*unfinished, *unfinished, *answers("7")]
    with pytest.raises(NotVerified, match="no two of 2 runs agree") as failed:
        await run(cfg, vote="always", max_fills=0)
    assert "list not finished" in str(failed.value)
    assert len(script.turns) == 3  # one run left cannot make two that agree

    # Below the limit of auto the first run's failure is the task's, as without a vote.
    script.turns = list(unfinished)
    with pytest.raises(NotVerified, match="^result not verified after 0 more attempts"):
        await run(cfg, vote="auto", max_fills=0)


async def test_each_run_has_the_modes_budgets(cfg: RuntimeConfig, script: Script) -> None:
    request = TaskRequest(
        agent="demo.assistant", input="T", mode="ultra", overrides={"vote": "always"}
    )
    resolved, usage = modes.resolve(request, cfg), RunUsage()
    factory = patterns.agent_factory(cfg, FakeEngine())
    script.turns = answers("7", "7")
    output, totals = await patterns.execute(
        resolved, factory, usage_limits=UsageLimits(request_limit=4), usage=usage
    )
    assert output == "7" and totals["requests"] == 8  # planner 1 and worker 3, twice
    script.turns = answers("7", "7")
    with pytest.raises(UsageLimitExceeded):
        await patterns.execute(resolved, factory, usage_limits=UsageLimits(request_limit=3))


@pytest.mark.parametrize(
    "one,other,same",
    [
        ("ANSWER: 37.00", "so 37 kg\n\nFinal answer: 37", True),
        ("ANSWER: 1,204", "ANSWER: 1204", True),
        ("ANSWER: 3,14", "ANSWER: 314", False),  # no thousands comma
        ("ANSWER: 007", "ANSWER: 7", False),  # an id
        ("ANSWER: 1,8,9,34", "ANSWER: 1, 8, 9, 34", True),
        ("ANSWER: 1,8,9,34", "ANSWER: 1, 8, 9", False),
        ("ANSWER: ann,bob", "ANSWER: Ann, Bob", True),
        ("ANSWER: 1,204, 1,300", "ANSWER: 1204, 1300", True),
        ("ANSWER: -5", "ANSWER: 5", False),
        ("ANSWER: US$5.10", "$5.1", True),
        ("ANSWER: 5 EUR", "ANSWER: 5 USD", False),
        ("W-5652", "ANSWER: w-5652.", True),
        ("37.0 kg", "37 kg", True),
        ('{"b": 1.0, "a": "x"}', '{"a": "x", "b": 1}', True),
        ('{"a": 1}', '{"a": 2}', False),
        ("ANSWER: infinity", "ANSWER: nan", False),
    ],
)
def test_ballots(one: str, other: str, same: bool) -> None:
    assert ballot(one) is not None and ballot(other) is not None
    assert (ballot(one) == ballot(other)) is same


@pytest.mark.parametrize(
    "answer",
    [
        "",
        " \n",
        "ANSWER:",
        "**ANSWER:** ",
        "ANSWER: 7\nbut I am not sure",
        "two\nlines",
        "one two three four five six",
        "ANSWER: " + "x" * 201,
        '["' + "x" * 200 + '"]',
    ],
)
def test_answers_that_cannot_be_compared(answer: str) -> None:
    assert ballot(answer) is None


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
    # A tool that keeps failing is out of order: neither its calls nor the plan's are asked for.
    down = [call({"c": str(n)}, "error", outcome="failed", turn=n) for n in (1, 2, 3)]
    assert list(gaps(plan(1), [tool()], down[:2])) == ["P1", "C1", "C2"]
    assert list(gaps(plan(1), [tool()], down)) == []
    same_turn = [call({"c": str(n)}, "error", outcome="failed", turn=1) for n in (1, 2, 3)]
    assert len(gaps([], [tool()], same_turn)) == 3
    failed_later = call({"c": "y"}, "error", outcome="failed", turn=4)
    works_again = [*down[:2], call({"c": "x"}, turn=3), failed_later]
    assert list(gaps([], [tool()], works_again)) == ["C4"]
    # A failed write is never asked for again: it may have taken effect.
    assert gaps(plan(1), [tool(effects="write", field=None)], [failed]) == {}


async def test_a_failed_write_is_reviewed_not_repeated(cfg: RuntimeConfig, script: Script) -> None:
    cfg.tools["rate"].effects = "write"
    script.plan, script.verdicts = [("rate", "x")], ["APPROVE"]
    script.turns = [[("rate", {})], "gave up"]  # an invalid call, not corrected
    assert await run(cfg) == "gave up"
    assert len(script.asked["worker"]) == len(script.asked["reviewer"]) == 1


async def test_a_tool_out_of_order_is_reviewed(cfg: RuntimeConfig, script: Script) -> None:
    script.plan, script.verdicts = [("rate", "x")], ["APPROVE"]
    script.turns = [[("rate", {})], [("rate", {})], [("rate", {})], "found it elsewhere"]
    cfg.tools["rate"].max_retries = 5
    assert await run(cfg) == "found it elsewhere"
    assert (len(script.asked["worker"]), len(script.asked["reviewer"])) == (1, 1)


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
