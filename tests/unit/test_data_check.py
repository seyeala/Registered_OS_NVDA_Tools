"""ADR-0015: the data check of pattern ``plan_cover_verify``, on scripted models."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest
from pydantic_ai.exceptions import ModelHTTPError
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
    Collected,
    DataNeed,
    Readings,
    Row,
    Table,
    block,
    collect,
    parse,
    points,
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
        self.data: Any = PLAN_DATA
        self.second: Any = None  # when asked about the table by itself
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
        data = self.data
        if "rows_to_copy" in info.output_tools[0].parameters_json_schema["properties"]:
            args, data = {"rows_to_copy": 4}, self.second
        if data is not None:
            args["data"] = data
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
    assert GOOD in compute and "Points: 10 for a win" in compute
    assert "Rows: 4; sum of place: 16." in compute and "P1. page: each race" in compute
    assert "not confirmed" not in compute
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
        ["Monza"], "1 | 2\n2 | 12", "42",
    ]
    script.reads = ["1 | 1\n2 | 2", "3 | 1\nNEW | Spa | Hill | 12"]
    assert await run(cfg) == "42"
    settle, compute = script.asked["worker"][1:]
    assert "1. | Monza | Alesi | the table says 3; a second reading of page(" in settle
    assert "2. | Spa | Hill | is not in the table; a second reading" in settle
    assert "The table has 3 rows; about 4 were expected" in settle
    assert "| Monza | Hill | the table says" not in settle  # both readings agree
    assert "| Monza | Alesi | 2 |" in compute and "| Spa | Hill | 12 |" in compute
    assert "| Monza | Alesi | 3 |" not in compute


async def test_a_difference_left_open_goes_to_the_reviewer(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.turns = [["Monza", "Spa"], GOOD, "I cannot tell.", "42"]
    script.reads = ["1 | 1\n2 | 5", "3 | 12\n4 | 1"]
    script.verdicts = ["APPROVE"]
    assert await run(cfg) == "42"
    for prompt in (script.asked["worker"][2], script.asked["reviewer"][0]):
        assert "These rows are not confirmed" in prompt
        assert "| Monza | Alesi | the table says 2; a second reading of page(" in prompt


async def test_without_a_table_the_task_goes_on(cfg: RuntimeConfig, script: Script) -> None:
    script.turns = [["Monza", "Spa"], "The answer is 41", "42"]
    assert await run(cfg) == "42"
    again = script.asked["worker"][1]
    assert PAGES["Spa"] in again and "The answer is 41" in again
    assert "make those calls again" in again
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
        "monza | hill | 1\nMonza | Alesi | 2\nMonza | Alesi | 3\n```\nBoth raced.\n**ANSWER:** 7",
    )
    assert list(table.rows) == [("monza", "hill"), ("monza", "alesi")]
    assert table.conflicts == {("monza", "alesi"): [("3",)]}  # the same value twice is no conflict
    assert table.notes == "Here it is:\nBoth raced."


def test_values_agree_whatever_their_form() -> None:
    table = parse(NEED, "Monza | Hill | 1,200.50\nMonza | Alesi | **DNF**")
    seen = Readings(
        found={("monza", "hill"): [(("1200.5",), "p")], ("monza", "alesi"): [(("dnf",), "p")]}
    )
    assert points(table, seen) == []


def test_one_agreeing_reading_settles_a_row() -> None:
    table = parse(NEED, "Monza | Hill | 1")
    both = {("monza", "hill"): [(("7",), "a"), (("1",), "b")]}
    assert points(table, Readings(found=both)) == []
    differ = points(table, Readings(found={k: v[:1] for k, v in both.items()}))
    assert [p.kind for p in differ] == ["differ"] and "says 7" in differ[0].text
    assert "was not found by a second reading" in points(table, Readings())[0].text
    assert "was not read a second time" in points(table, Readings(stopped=True))[0].text
    extra = {("spa", "hill"): (Row(("Spa", "Hill"), ("12",)), "a")}
    assert "is not in the table" in points(table, Readings(found=both, extra=extra))[0].text


def _call(text: str, tool: str = "page", outcome: str = "success") -> Call:
    return Call(tool, {}, "{}", 0, outcome, text, text)


async def test_the_reader_gets_the_useful_results_only() -> None:
    table = parse(NEED, GOOD)
    asked: list[str] = []

    async def read(prompt: str) -> str:
        asked.append(prompt)
        return "1 | 1\n2 | 2\n3 | 12\n4 | 1" if "all of it:" in prompt else "NONE"

    calls = [
        _call("nothing of use"), _call("Monza Hill"), _call("all of it: Monza Spa Hill Alesi"),
        _call("Monza Spa Hill Alesi", tool="python"), _call("Monza Spa", outcome="failed"),
    ]
    found = await readings("T", NEED, table, calls, {"page"}, read)
    assert len(asked) == 1 and len(found.found) == 4  # best first, then every row is read


async def test_overview_pages_do_not_end_the_reading() -> None:
    """They name every row and state none, so they are read first."""
    table, asked = parse(NEED, GOOD), []

    async def read(prompt: str) -> str:
        asked.append(prompt)
        return "1 | 1\n2 | 2\n3 | 12\n4 | 1" if "the results" in prompt else "NONE"

    calls = [_call(f"Monza Spa Hill Alesi {n}") for n in range(9)] + [_call("the results: Monza")]
    found = await readings("T", NEED, table, calls, {"page"}, read)
    assert len(asked) == 10 and len(found.found) == 4 and not found.stopped


async def test_reading_ends_when_the_reader_fails_or_the_budget_does() -> None:
    table, asked = parse(NEED, GOOD), []

    async def read(prompt: str) -> None:
        asked.append(prompt)

    calls = [_call(f"Monza Hill {n}") for n in range(9)]
    assert (await readings("T", NEED, table, calls, {"page"}, read)).stopped
    assert len(asked) == 3
    assert (await readings("T", NEED, table, calls, {"page"}, read, lambda: False)).stopped
    assert len(asked) == 3


@pytest.mark.parametrize(
    "text", ["Mika Häkkinen", "Mika\u00a0Hakkinen", "HAKKINEN, Mika", "/Mika_Hakkinen_1998"]
)
async def test_pages_are_found_however_they_write_a_name(text: str) -> None:
    need = NEED.model_copy(update={"keys": ["driver"]})

    async def read(prompt: str) -> str:
        return "1 | 7"

    calls = [Call("page", {}, "{}", 0, "success", {"text": text}, f'{{"text":"a\\n{text}\\nb"}}')]
    table = parse(need, "Mika Hakkinen | 7")
    assert (await readings("T", need, table, calls, {"page"}, read)).found


async def test_a_long_result_is_read_in_parts() -> None:
    table, seen = parse(NEED, GOOD), []

    async def read(prompt: str) -> str:
        seen.append(prompt)
        return f"{len(seen)} | {len(seen)}"

    text = "\n".join(f"Monza Hill Spa Alesi {n}" for n in range(3000))
    await readings("T", NEED, table, [_call(text)], {"page"}, read)
    assert len(seen) == 3 and all(len(prompt) < 34_000 for prompt in seen)
    assert all(any(f" {n}\n" in prompt + "\n" for prompt in seen) for n in range(0, 3000, 100))


@pytest.mark.parametrize("head", ["2", "2.", "[2]", "#2", "- 2", "**2**", "2)"])
async def test_a_reader_may_mark_its_lines(head: str) -> None:
    async def read(prompt: str) -> str:
        return f"{head} | 9\n1\u00b2 | 3\n7 | 7\n|\n- NEW | Imola | Hill | 4\n3 | Spa | Alesi | 5"

    found = await readings("T", NEED, parse(NEED, GOOD), [_call("Monza Spa Hill Alesi")],
                           {"page"}, read)
    # A repeated name counts for more than a number that contradicts it.
    assert {key: seen[0][0] for key, seen in found.found.items()} == {
        ("monza", "alesi"): ("9",), ("spa", "alesi"): ("5",),
    }
    assert list(found.extra) == [("imola", "hill")]


async def settle(answer: str, need: DataNeed = NEED) -> tuple[Collected, str]:
    """Collect ``GOOD`` with a reader that differs on row 2 (Monza, Alesi)."""
    replies, asked = [GOOD, answer], []

    async def work(prompt: str) -> str:
        asked.append(prompt)
        return replies.pop(0)

    async def read(prompt: str) -> str:
        return "1 | 1\n2 | 3\n3 | 12\n4 | 1"

    calls = [_call("Monza Spa Hill Alesi")]
    done = await collect("T", "P", need, work, read, lambda: calls, {"page"})
    return done, asked[-1]


def values(table: Table | None) -> dict[tuple[str, ...], str]:
    assert table is not None
    return {key: row.values[0] for key, row in table.rows.items()}


BEFORE = values(parse(NEED, GOOD))


@pytest.mark.parametrize(
    "answer",
    ["1 | 3", "1. | 3", "- 1 | 3", "[1] | 3", "| 1 | 3 |", "1 | Monza | Alesi | 3",
     "| Monza | Alesi | 3 |", "- | Monza | Alesi | 3 |"],
)
async def test_a_point_is_settled_by_number_or_name(answer: str) -> None:
    done, _ = await settle(answer)
    assert values(done.table) == BEFORE | {("monza", "alesi"): "3"} and done.open == []


async def test_only_listed_rows_can_change() -> None:
    whole = GOOD.replace("Alesi | 2", "Alesi | 3").replace("Hill | 12", "Hill | 11")
    done, _ = await settle(whole + "\nREMOVE | Spa | Hill\n| Spa | D. Hill | 12 |")
    assert values(done.table) == BEFORE | {("monza", "alesi"): "3"}


@pytest.mark.parametrize(
    ("answer", "left"),
    [
        ("Nothing to change.", "the table says 2; a second reading"),
        ("1 | 2\n1 | 3", "the table says 2; a second reading"),  # it contradicts itself
        ("1 | 3\n1 | REMOVE", "the table says 2; a second reading"),
        ("1 | 8", "looked up again it was 8"),  # neither reading
    ],
)
async def test_what_is_not_settled_stays_open(answer: str, left: str) -> None:
    done, _ = await settle(answer)
    assert len(done.open) == 1 and left in done.open[0]
    assert done.table is not None and len(done.table.rows) == 4


async def test_rows_can_be_removed_and_missing_ones_added() -> None:
    need = NEED.model_copy(update={"rows": 5})
    done, asked = await settle("1 | REMOVE\nNEW | Hill | Monza | 1\nNEW | Imola | Hill | 3", need)
    assert "The table has 4 rows; about 5 were expected" in asked
    assert "Rows the worker left out on purpose" in asked
    # The second NEW line is a row the table has, with its name turned around.
    assert list(values(done.table)) == [*(k for k in BEFORE if k != ("monza", "alesi")),
                                        ("imola", "hill")]
    assert "found late and read only once" in done.open[0]


async def test_a_table_never_read_again_is_said_to_be_unconfirmed(
    cfg: RuntimeConfig, script: Script
) -> None:
    script.turns = [["Monza", "Spa"], GOOD, "42"]
    script.reads = ["NONE", "NONE"]
    script.verdicts = ["APPROVE"]
    assert await run(cfg) == "42"  # and nothing is looked up a second time for it
    assert script.asked["reviewer"][0].count("was not found by a second reading") == 4


async def test_a_table_in_another_form_is_asked_for_again(
    cfg: RuntimeConfig, script: Script
) -> None:
    odd = GOOD.replace("| ", "").replace(" |", ";")
    script.turns = [["Monza", "Spa"], odd, GOOD, "42"]
    script.reads = ["1 | 1\n2 | 2", "3 | 12\n4 | 1"]
    assert await run(cfg) == "42"
    assert odd in script.asked["worker"][1] and "changing no value" in script.asked["worker"][1]
    assert GOOD in script.asked["worker"][2]


@pytest.mark.parametrize(
    "data",
    [{"keys": [], "values": [], "rows": 0}, {}, "none", {**PLAN_DATA, "rows": None}],
)
async def test_an_invalid_table_description_counts_as_none(
    cfg: RuntimeConfig, script: Script, data: Any
) -> None:
    script.data = data
    script.turns = [["Monza"], "42"]
    assert await run(cfg) == "42"
    assert len(script.asked["planner"]) == 2  # it is asked once more, not until it is valid


@pytest.mark.parametrize("first", [None, "none"])
async def test_a_table_the_plan_left_out_is_asked_for_again(
    cfg: RuntimeConfig, script: Script, first: Any
) -> None:
    script.data, script.second = first, PLAN_DATA
    script.turns = [["Monza", "Spa"], GOOD, "42"]
    script.reads = ["1 | 1\n2 | 2", "3 | 12\n4 | 1"]
    assert await run(cfg) == "42"
    assert "First count in rows_to_copy" in script.asked["planner"][1]
    assert len(script.asked["reader"]) == 2


async def test_a_failed_second_question_does_not_lose_the_plan(
    cfg: RuntimeConfig, script: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    script.data = None
    script.turns = [["Monza"], "42"]

    def planner(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if "rows_to_copy" in info.output_tools[0].parameters_json_schema["properties"]:
            raise ModelHTTPError(400, "planner")
        return script.planner(messages, info)

    monkeypatch.setitem(scripted_models.SCRIPTS, "data_planner", planner)
    assert await run(cfg) == "42"


async def test_a_failing_reader_does_not_lose_the_answer(
    cfg: RuntimeConfig, script: Script, monkeypatch: pytest.MonkeyPatch
) -> None:
    script.data = {**PLAN_DATA, "rows": "about 4"}
    script.turns = [["Monza", "Spa"], GOOD, "42"]
    script.verdicts = ["APPROVE"]

    def broken(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        raise ModelHTTPError(400, "reader")

    monkeypatch.setitem(scripted_models.SCRIPTS, "data_reader", broken)
    assert await run(cfg) == "42"
    assert "was not read a second time" in script.asked["worker"][1]


async def test_a_cancelled_task_is_not_a_failed_reading() -> None:
    class ActivityError(Exception):
        pass

    class CancelledError(Exception):
        pass

    class Broken:
        name, model, model_settings = "reader", None, None

        def __init__(self, cause: Exception) -> None:
            self.cause = cause

        async def run(self, *args: Any, **kwargs: Any) -> None:
            raise ActivityError from self.cause

    assert await patterns.try_agent(Broken(ValueError()), "x", role="reader") is None
    with pytest.raises(ActivityError):
        await patterns.try_agent(Broken(CancelledError()), "x", role="reader")


async def test_reading_leaves_budget_for_the_answer(cfg: RuntimeConfig, script: Script) -> None:
    cfg.modes["ultra@1"].budgets = {"request_limit": 18}
    script.turns = [["Monza", "Spa"], GOOD, "42"]
    script.reads = ["1 | 1\n2 | 2"]  # request 4; after it 14 are left, fewer than the reserve
    script.verdicts = ["APPROVE"]
    settings = {"data_check": "auto", "data_min_rows": 4}
    request = TaskRequest(agent="demo.assistant", input="T", mode="ultra", overrides=settings)
    resolved = modes.resolve(request, cfg)
    limits = modes.usage_limits(resolved)
    factory = patterns.agent_factory(cfg, FakeEngine())
    assert (await patterns.execute(resolved, factory, usage_limits=limits))[0] == "42"
    assert "was not read a second time" in script.asked["worker"][1]


def test_keys_and_headers() -> None:
    need = NEED.model_copy(update={"keys": ["section"]})
    assert len(parse(need, "3.1 | 5\n3.10 | 5").rows) == 2
    table = parse(NEED, "Race | Driver | Finish\nGrand Prix | Who | Pos\n---|---|---\n" + GOOD)
    assert values(table) == BEFORE


def test_the_block_says_what_is_open() -> None:
    text = block(NEED, Collected(parse(NEED, GOOD), GOOD, [f"row {n}" for n in range(50)]))
    assert "- row 39\n- and 10 more rows" in text and "row 40" not in text
    named = block(NEED, Collected(parse(NEED, "Monza | Hill | DNF"), ""))
    assert "sum of" not in named


async def test_a_large_table_is_compared_quickly() -> None:
    """It runs in workflow code, where an engine expects a quick answer."""
    rows = "\n".join(f"race{n} | driver{n} | team{n} | {n}" for n in range(250))
    need = NEED.model_copy(update={"keys": ["race", "driver", "team"]})
    text = " ".join(f"race{n} word{n}" for n in range(800))[:12_000]

    async def read(prompt: str) -> str:
        return "NONE"

    calls = [_call(f"{n} {text}") for n in range(90)]
    start = time.perf_counter()
    await readings("T", need, parse(need, rows), calls, {"page"}, read)
    assert time.perf_counter() - start < 2


def _open(text: str, **args: Any) -> Call:
    content = {"url": args["url"], "text": text}
    return Call("page", args, str(args), 0, "success", content, json.dumps(content))


async def _prompts(calls: list[Call], notes: str = "", answer: str = "NONE") -> list[str]:
    asked: list[str] = []

    async def read(prompt: str) -> str:
        asked.append(prompt)
        return answer

    await readings("T", NEED, parse(NEED, f"{GOOD}\n{notes}"), calls, {"page"}, read)
    return asked


async def test_the_named_sources_are_read_first_and_few_others() -> None:
    names = "Monza Spa Hill Alesi "
    calls = [_open(names * 3 + str(n), url="u.org/list", part=2 * n) for n in range(1, 12)]
    calls += [_open("Monza Hill: here", url="u.org/race", part=7)]
    asked = await _prompts(calls, "SOURCE: https://u.org/race, part 7")
    assert "Monza Hill: here" in asked[0] and len(asked) == 7
    assert len(await _prompts(calls)) == 12  # it named none, so any may be one


async def test_parts_of_one_page_are_read_together() -> None:
    calls = [
        _open("or | 12 |\n| Spa | Alesi | 1 |\n", url="u", part=3),
        _open("| Race | Driver | Place |\n|---|---|---|\n| Spa | Hill ", url="u"),
        _open("elsewhere Monza Hill", url="u", part=9),
        _open("juni", url="u", part=2),
    ]
    first, second = await _prompts(calls)
    assert "| Spa | Hill junior | 12 |\n| Spa | Alesi | 1 |" in first
    assert "elsewhere" in second and "elsewhere" not in first


async def test_a_cut_table_keeps_its_header() -> None:
    top = "| Race | Hill | Alesi |\n|---|---|---|\n"
    rows = "".join(f"| Monza {n} | {n} | 2 |\n" for n in range(3000))
    asked = await _prompts([_open("Spa\n" + top + rows + "\nafter the table", url="u")])
    assert len(asked) > 1 and all(prompt.count(top) == 1 for prompt in asked)
    assert all(sum(f"| {n} | 2 |\n" in prompt for prompt in asked) >= 1 for n in range(3000))


async def test_a_plan_sent_as_text_is_read(cfg: RuntimeConfig, script: Script) -> None:
    def planner(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        script._ask("planner", messages)
        lookups = json.dumps([{"tool": "page", "purpose": "each race"}])
        args = {"lookups": lookups, "data": json.dumps(PLAN_DATA)}
        return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])

    scripted_models.SCRIPTS["data_planner"] = planner  # the fixture restores it
    script.turns = [["Monza", "Spa"], GOOD, "42"]
    script.reads = ["1 | 1\n2 | 2", "3 | 12\n4 | 1"]
    assert await run(cfg) == "42"
    assert len(script.asked["planner"]) == 1 and len(script.asked["reader"]) == 2
