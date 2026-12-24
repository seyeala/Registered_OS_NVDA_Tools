"""ADR-0015: the data check of pattern ``plan_cover_verify``, on scripted models."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo

from agent_runtime import modes, patterns
from agent_runtime.contracts import (
    AgentDef,
    ConfigError,
    ModelEntry,
    RuntimeConfig,
    TaskRequest,
    ToolEntry,
)
from agent_runtime.patterns.data_check import (
    DataNeed,
    Readings,
    Row,
    doubts,
    parse,
    readings,
)
from agent_runtime.patterns.tool_calls import Call
from tests import scripted_models
from tests.conftest import FakeEngine

NEED = DataNeed(
    rows_mean="one driver in one race", keys=["race", "driver"], values=["place"],
    value_format="a whole number, 0 when not classified", rows=4,
)
PLAN_DATA = NEED.model_dump()
PAGES = {
    "Monza": "Monza results: 1 Hill, 2 Alesi",
    "Spa": "Spa results: 1 Alesi, 12 Hill",
}
GOOD = "| Monza | Hill | 1 |\n| Monza | Alesi | 2 |\n| Spa | Hill | 12 |\n| Spa | Alesi | 1 |"


def page(name: str) -> str:
    """One race's results."""
    return PAGES[name]


class Script:
    """Scripted planner, worker, reviewer and reader, with what each was asked."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.data: dict[str, Any] | None = PLAN_DATA
        self.turns: list[Any] = []
        self.reads: list[str] = []
        self.verdicts: list[str] = []
        self.asked: dict[str, list[str]] = {
            "planner": [], "worker": [], "reviewer": [], "reader": [],
        }
        for name in self.asked:
            monkeypatch.setitem(scripted_models.SCRIPTS, f"data_{name}", getattr(self, name))

    def _ask(self, role: str, messages: list[ModelMessage]) -> None:
        self.asked[role].append(scripted_models.last_prompt(messages))

    def planner(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self._ask("planner", messages)
        args: dict[str, Any] = {"lookups": [{"tool": "page", "purpose": "each race"}]}
        if self.data is not None:
            args["data"] = self.data
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    def worker(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            self._ask("worker", messages)
        turn = self.turns.pop(0)
        if isinstance(turn, str):
            return ModelResponse(parts=[TextPart(turn)])
        return ModelResponse(parts=[ToolCallPart("page", {"name": name}) for name in turn])

    def reader(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        assert not info.function_tools
        self._ask("reader", messages)
        return ModelResponse(parts=[TextPart(self.reads.pop(0))])

    def reviewer(self, messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        self._ask("reviewer", messages)
        return ModelResponse(parts=[TextPart(self.verdicts.pop(0))])


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Script:
    return Script(monkeypatch)


@pytest.fixture
def cfg(sample_config: RuntimeConfig, script: Script) -> RuntimeConfig:
    cfg = scripted_models.scripted_config(sample_config)
    names = [f"data_{role}" for role in script.asked]
    cfg.providers["scripted"].models += [ModelEntry(id=n, capabilities=[n]) for n in names]
    cfg.tools = {
        "page": ToolEntry(
            id="page", kind="python", target=f"{__name__}:page", effects="read",
            approval="never", max_retries=3, status="enabled",
        )
    }
    for agent_id, name, tools in (
        ("demo.lookup_planner", "data_planner", []), ("demo.assistant", "data_worker", ["page"]),
        ("demo.reviewer", "data_reviewer", []), ("demo.reader", "data_reader", []),
    ):
        cfg.agents[agent_id] = AgentDef(
            id=agent_id, instructions="x", model_profile=f"scripted/{name}", tools=tools
        )
    return cfg


async def run(cfg: RuntimeConfig, **overrides: Any) -> str:
    settings = {"data_check": "auto", "data_min_rows": 4, **overrides}
    request = TaskRequest(agent="demo.assistant", input="Task T", mode="ultra", overrides=settings)
    resolved = modes.resolve(request, cfg)
    patterns.check(resolved)
    return (await patterns.execute(resolved, patterns.agent_factory(cfg, FakeEngine())))[0]


async def test_a_right_table_costs_only_the_second_reading(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.turns = [["Monza", "Spa"], GOOD + "\nPoints: 10 for a win", "42"]
    script.reads = ["1 | 1\n2 | 2", "3 | 12\n4 | 1"]
    assert await run(cfg) == "42"
    collect, compute = script.asked["worker"]
    assert "do not compute it now" in collect and "| race | driver | place |" in collect
    assert GOOD in compute and "(4 rows;" in compute and "Points: 10 for a win" in compute
    # The reader sees the rows' names and one result at a time, never the first reading.
    first, second = script.asked["reader"]
    assert "1 | Monza | Hill\n" in first and "| 12 |" not in first + second
    assert (PAGES["Monza"] in first) != (PAGES["Monza"] in second)
    assert script.asked["reviewer"] == []


async def test_a_wrong_and_a_missing_row_are_looked_up_again(
    cfg: RuntimeConfig, script: Script
) -> None:
    wrong = "| Monza | Hill | 1 |\n| Monza | Alesi | 3 |\n| Spa | Alesi | 1 |"
    script.turns = [
        ["Monza", "Spa"], wrong,
        ["Monza"], "| Monza | Alesi | 2 |\n| Spa | Hill | 12 |", "42",
    ]
    script.reads = ["1 | 1\n2 | 2", "3 | 1\nNEW | Spa | Hill | 12"]
    assert await run(cfg) == "42"
    settle, compute = script.asked["worker"][1:]
    assert "| Monza | Alesi |: the table says 3, a second reading of page(" in settle
    assert "| Spa | Hill |: not in the table; a second reading" in settle
    assert "The table has 3 rows; about 4 were expected" in settle
    assert "| Monza | Hill |:" not in settle  # both readings agree
    assert "| Monza | Alesi | 2 |" in compute and "| Spa | Hill | 12 |" in compute
    assert "| Monza | Alesi | 3 |" not in compute


async def test_a_difference_left_open_goes_to_the_reviewer(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.turns = [["Monza", "Spa"], GOOD, "I cannot tell.", "42"]
    script.reads = ["1 | 1\n2 | 5", "3 | 12\n4 | 1"]
    script.verdicts = ["APPROVE"]
    assert await run(cfg) == "42"
    assert "two readings of this row differ, and it was not settled: | Monza | Alesi | 2 |" in (
        script.asked["reviewer"][0]
    )


async def test_without_a_table_the_task_goes_on(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = [["Monza", "Spa"], "The answer is 41", "42"]
    assert await run(cfg) == "42"
    again = script.asked["worker"][1]
    assert PAGES["Spa"] in again and "The answer is 41" in again
    assert script.asked["reader"] == []


@pytest.mark.parametrize(
    ("data", "overrides"),
    [
        (None, {}),  # the planner says none is needed
        ({**PLAN_DATA, "rows": 3}, {}),  # a short table
        (None, {"data_check": "never"}),
    ],
)
async def test_small_tasks_run_as_before(
    cfg: RuntimeConfig, script: Script, data: Any, overrides: dict[str, Any]
) -> None:
    script.data = data
    script.turns = [["Monza"], "42"]
    assert await run(cfg, **overrides) == "42"
    assert "P1. page: each race" in script.asked["worker"][0]
    offered = "also describe in data the table" in script.asked["planner"][0]
    assert offered == ("data_check" not in overrides)


async def test_an_agent_that_writes_has_no_data_check(cfg: RuntimeConfig, script: Script) -> None:
    cfg.tools["page"].effects = "write"
    script.data = None
    script.turns = [["Monza"], "42"]
    assert await run(cfg) == "42"
    assert "in data the table" not in script.asked["planner"][0]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"data_check": "always"}, "data_check must be one of"),
        ({"data_min_rows": 0}, "data_min_rows must be a whole number >= 1"),
    ],
)
async def test_bad_settings_are_refused(
    cfg: RuntimeConfig, change: dict[str, Any], message: str
) -> None:
    with pytest.raises(ConfigError, match=message):
        await run(cfg, **change)


async def test_the_check_needs_a_reader(cfg: RuntimeConfig) -> None:
    del cfg.modes["ultra@1"].roles["reader"]
    with pytest.raises(ConfigError, match="needs roles.reader.agent"):
        await run(cfg)


# -- the parts that are code ---------------------------------------------------------------------


def test_parse_reads_markdown_and_keeps_notes() -> None:
    table = parse(
        NEED,
        "Here it is:\n```\n| Race | Driver | Place |\n|---|:-:|---|\n| Monza | **Hill** | 1 |\n"
        "monza | hill | 1\nMonza | Alesi | 2\nMonza | Alesi | 3\n```\nBoth raced.",
    )
    assert list(table.rows) == [("monza", "hill"), ("monza", "alesi")]
    assert table.conflicts == [("monza", "alesi")]  # the same value twice is no conflict
    assert table.notes == "Here it is:\nBoth raced."


def test_values_agree_whatever_their_form() -> None:
    table = parse(NEED, "Monza | Hill | 1,200.50\nMonza | Alesi | **DNF**")
    seen = Readings(
        found={("monza", "hill"): [(("1200.5",), "p")], ("monza", "alesi"): [(("dnf",), "p")]}
    )
    assert doubts(NEED.model_copy(update={"rows": 2}), table, seen) == []


def test_one_agreeing_reading_settles_a_row() -> None:
    table = parse(NEED, "Monza | Hill | 1")
    need = NEED.model_copy(update={"rows": 1})
    both = {("monza", "hill"): [(("7",), "a"), (("1",), "b")]}
    assert doubts(need, table, Readings(found=both)) == []
    assert "says 7" in doubts(need, table, Readings(found={k: v[:1] for k, v in both.items()}))[0]
    assert "in none of the results" in doubts(need, table, Readings())[0]
    extra = {("spa", "hill"): (Row(("Spa", "Hill"), ("12",)), "a")}
    assert "not in the table" in doubts(need, table, Readings(found=both, extra=extra))[0]


def _call(text: str, tool: str = "page", outcome: str = "success") -> Call:
    return Call(tool, {}, "{}", 0, outcome, text, text)


async def test_the_reader_gets_the_useful_results_only() -> None:
    table = parse(NEED, GOOD)
    asked: list[str] = []

    async def read(prompt: str) -> str:
        asked.append(prompt)
        return "1 | 1\n2 | 2\n3 | 12\n4 | 1" if "all of it" in prompt else "NONE"

    calls = [
        _call("nothing of use"), _call("Monza Hill"), _call("all of it: Monza Spa Hill Alesi"),
        _call("Monza Spa Hill Alesi", tool="python"), _call("Monza Spa", outcome="failed"),
    ]
    found = await readings("T", NEED, table, calls, {"page"}, read)
    assert len(asked) == 1 and len(found.found) == 4  # best first, then every row is read


async def test_reading_stops_when_nothing_turns_up() -> None:
    table, asked = parse(NEED, GOOD), []

    async def read(prompt: str) -> str:
        asked.append(prompt)
        return "NONE"

    calls = [_call(f"Monza Hill {n}") for n in range(20)]
    assert (await readings("T", NEED, table, calls, {"page"}, read)).found == {}
    assert len(asked) == 4


async def test_a_long_result_is_read_in_parts() -> None:
    table, seen = parse(NEED, GOOD), []

    async def read(prompt: str) -> str:
        seen.append(prompt)
        return f"{len(seen)} | {len(seen)}"

    text = "\n".join(f"Monza Hill Spa Alesi {n}" for n in range(3000))
    await readings("T", NEED, table, [_call(text)], {"page"}, read)
    assert len(seen) == 3 and all(len(prompt) < 33_000 for prompt in seen)
    assert all(any(f" {n}\n" in prompt + "\n" for prompt in seen) for n in range(0, 3000, 100))


async def test_a_row_can_be_removed_and_odd_replies_are_ignored(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.data = {**PLAN_DATA, "rows": 4}
    script.turns = [
        ["Monza", "Spa"], GOOD + "\n| Imola | Hill | 3 |",
        "REMOVE | Imola | Hill\n| Monza | Hill | |", "42",
    ]
    script.reads = ["1 | 1\n2 | 2\n9 | 9\n|\nx | y", "3 | Spa | Hill | 12\n4 | 1"]
    assert await run(cfg) == "42"
    compute = script.asked["worker"][2]
    assert "Imola" not in compute and "| Monza | Hill | 1 |" in compute
