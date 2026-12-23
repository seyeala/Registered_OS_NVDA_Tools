"""ADR-0014: which tasks are recorded in pairs, what is saved, and what the export makes of it."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

from agent_runtime import agents, api, modes, patterns
from agent_runtime.contracts import (
    ConfigError,
    ResolvedRun,
    RuntimeConfig,
    SkillDef,
    TaskRequest,
    ToolEntry,
)
from agent_runtime.patterns import pairs
from agent_runtime.patterns.plan_cover_verify import NotVerified
from tests.conftest import FakeEngine
from tests.unit.test_ultra import LIST, Script, cfg, script  # noqa: F401 - fixtures

ROOT = Path(__file__).resolve().parents[2]
SMALL = {"mode": "ultra", "overrides": {}}


def exporter() -> Any:
    spec = importlib.util.spec_from_file_location("export_pairs", ROOT / "scripts/export_pairs.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def resolved(config: RuntimeConfig, **changes: Any) -> ResolvedRun:
    fields = {"agent": "demo.assistant", "input": "Task T", **SMALL, **changes}
    return modes.resolve(TaskRequest(**fields), config)


# -- which tasks ---------------------------------------------------------------------------------


def test_ultra_is_paired_with_one_run_of_the_same_agent(sample_config: RuntimeConfig) -> None:
    run = resolved(sample_config)
    sides = modes.pair(run, sample_config, "t1")
    assert sides is not None
    mode, single = sides
    assert run.pair is None and mode.mode == run.mode
    assert (mode.pair.id, mode.pair.side) == ("t1", "mode")
    assert (single.pair.id, single.pair.side) == ("t1", "single")
    assert (single.mode.pattern, single.mode.id) == ("single", "ultra-single")
    assert single.mode.budgets == run.mode.budgets
    assert (single.agent, single.input) == (run.agent, run.input)


def test_the_single_run_keeps_the_executors_endpoint(sample_config: RuntimeConfig) -> None:
    executor = {"agent": "demo.assistant", "model_profile": "test/chat"}
    sample_config.modes["ultra@1"].roles["executor"] = executor
    sides = modes.pair(resolved(sample_config), sample_config, "t1")
    assert sides is not None and sides[1].mode.roles == {"executor": executor}


@pytest.mark.parametrize(
    "tool,paired",
    [
        ({"effects": "read"}, True),
        ({"effects": "write"}, False),
        ({"effects": "write", "status": "proposed"}, True),  # not loaded
        ({"effects": "read", "approval": "always"}, False),
        ({"effects": "execute"}, False),
        ({"effects": "execute", "kind": "python-sandbox"}, True),
    ],
)
def test_nothing_with_an_effect_is_done_twice(
    sample_config: RuntimeConfig, tool: dict[str, Any], paired: bool
) -> None:
    fields = {"id": "x", "kind": "python", "approval": "never", "status": "enabled", **tool}
    sample_config.tools["x"] = ToolEntry(**fields)
    sample_config.agents["demo.assistant"].tools = ["x"]
    assert (modes.pair(resolved(sample_config), sample_config, "t") is not None) is paired


def test_a_pair_can_be_turned_off(sample_config: RuntimeConfig) -> None:
    off = resolved(sample_config, overrides={"pair": False})
    assert modes.pair(off, sample_config, "t") is None
    assert modes.pair(resolved(sample_config, mode="standard"), sample_config, "t") is None
    assert modes.pair(resolved(sample_config, mode="pro"), sample_config, "t") is None
    with pytest.raises(ConfigError, match="pair must be true or false, got 'no'"):
        modes.pair(resolved(sample_config, overrides={"pair": "no"}), sample_config, "t")


class Recorder(FakeEngine):
    def __init__(self, refuse: str = "") -> None:
        super().__init__()
        self.refuse = refuse
        self.runs: dict[str, ResolvedRun] = {}
        self.cancelled: list[str] = []

    def submit(self, run: ResolvedRun, task_id: str) -> str:
        if self.refuse and task_id.endswith(self.refuse):
            raise RuntimeError("queue is full")
        self.runs[task_id] = run
        return task_id

    def status(self, task_id: str) -> Any:
        return task_id

    def cancel(self, task_id: str) -> None:
        if task_id not in self.runs:
            raise KeyError(task_id)
        self.cancelled.append(task_id)


def test_create_submits_both_and_returns_the_task(sample_config: RuntimeConfig) -> None:
    eng = Recorder()
    request = TaskRequest(agent="demo.assistant", input="go", mode="ultra")
    task_id = api.create(request, config=sample_config, engine=eng)
    assert list(eng.runs) == [task_id, f"{task_id}-single"]
    api.cancel(task_id, engine=eng)
    assert eng.cancelled == [task_id, f"{task_id}-single"]


def test_a_single_run_that_cannot_be_submitted_is_no_error(
    sample_config: RuntimeConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    eng = Recorder(refuse="-single")
    request = TaskRequest(agent="demo.assistant", input="go", mode="ultra")
    assert list(eng.runs) == [] and api.create(request, config=sample_config, engine=eng)
    assert len(eng.runs) == 1 and "queue is full" in capsys.readouterr().err
    api.cancel(next(iter(eng.runs)), engine=eng)
    with pytest.raises(KeyError):
        api.cancel("unknown", engine=eng)


# -- what is saved, and the export ---------------------------------------------------------------


async def record(config: RuntimeConfig, name: str, **overrides: Any) -> None:
    """Run both sides of a pair on the scripted models."""
    sides = modes.pair(resolved(config, overrides=overrides), config, name)
    assert sides is not None
    agent_for = agents.build_all(config, FakeEngine()).__getitem__
    for side in sides:
        try:
            await patterns.execute(side, agent_for)
        except NotVerified:
            pass


def load(folder: Path, name: str) -> dict[str, Any]:
    return json.loads((folder / name).read_text(encoding="utf-8"))


ORDERS = (LIST, {"customer": "A"})
REST = (LIST, {"customer": "A", "page": 2})


async def test_both_histories_are_saved(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS], "ANSWER: 1", [REST], "ANSWER: 2"]  # sent back for page 2
    script.verdicts = ["APPROVE"]
    script.turns += [[ORDERS], "ANSWER: 1"]  # the single run stops early
    await record(cfg, "p1")
    assert sorted(p.name for p in pairs_dir.iterdir()) == ["p1.mode.json", "p1.single.json"]
    mode, single = load(pairs_dir, "p1.mode.json"), load(pairs_dir, "p1.single.json")
    assert (mode["state"], mode["output"], single["output"]) == (
        "completed", "ANSWER: 2", "ANSWER: 1",
    )
    assert [run["agent"] for run in mode["runs"]] == [
        "demo.lookup_planner", "demo.assistant", "demo.assistant", "demo.reviewer",
    ]
    assert mode["usage"]["tool_calls"] == 2 and single["usage"]["tool_calls"] == 1
    assert [run["role"] for run in mode["runs"]] == [
        "planner", "executor", "executor", "reviewer",
    ]
    assert [tool["name"] for tool in single["tools"]] == [LIST, "rate"] and "tools" not in mode
    assert "A-2" in json.dumps(mode["runs"])  # full tool results

    tool = exporter()
    sft, preference, counts = tool.export(pairs_dir, {"Task T": "2"}, False)
    assert counts == {"example and preference": 1}
    (example,), (pair,) = sft, preference
    assert [m["role"] for m in example["messages"]] == [
        "system", "user", "assistant", "tool", "assistant", "tool", "assistant",
    ]
    system, user, first, result, second, rest, last = example["messages"]
    assert user["content"] == "Task T" and first["content"].startswith(f"Plan:\n1. {LIST}: get")
    assert first["tool_calls"][0]["id"] == result["tool_call_id"] == "call_1"
    assert second["tool_calls"][0]["id"] == rest["tool_call_id"] == "call_2"
    assert "A-1" in result["content"] and "A-2" in rest["content"]
    assert last == {"role": "assistant", "content": "ANSWER: 2"}
    assert pair["prompt"] == [system, user] and pair["chosen"][-1] == last
    assert pair["rejected"][-1]["content"] == "ANSWER: 1" and pair["label"] == "known"


async def test_who_is_right(cfg: RuntimeConfig, script: Script, pairs_dir: Path) -> None:  # noqa: F811
    done: list[Any] = [[ORDERS, REST], "ANSWER: 2"]
    script.turns = [*done, [ORDERS], "ANSWER: 1"]
    await record(cfg, "p1")
    tool = exporter()
    assert tool.export(pairs_dir, {}, False)[:2] == ([], [])  # nothing says who is right
    assert len(tool.export(pairs_dir, {}, True)[1]) == 1
    assert tool.export(pairs_dir, {"Task T": "1"}, True)[:2] == ([], [])  # ultra is wrong
    script.turns = [*done, *done, [ORDERS], "ANSWER: 1"]
    await record(cfg, "p2", vote="always")
    sft, preference, _ = tool.export(pairs_dir, {}, False)
    assert [(row["pair"], row["label"]) for row in sft] == [("p2", "vote")]
    assert len(preference) == 1
    assert len(sft[0]["messages"]) == 6  # one of the two runs, not both


async def test_equal_answers_give_no_preference(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS, REST], "So ANSWER:\nANSWER: **2.0**"]
    await record(cfg, "p1")
    sft, preference, counts = exporter().export(pairs_dir, {"Task T": "2"}, False)
    assert (len(sft), preference, counts) == (1, [], {"example only: both agree": 1})


async def test_a_failed_run_is_saved_and_never_a_good_example(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS], "ANSWER: 1", "ANSWER: 1", [ORDERS, REST], "ANSWER: 2"]
    await record(cfg, "p1", max_fills=1)
    mode = load(pairs_dir, "p1.mode.json")
    assert (mode["state"], mode["output"]) == ("failed", None)
    assert mode["error"].startswith("NotVerified: ") and len(mode["runs"]) == 3
    sft, preference, counts = exporter().export(pairs_dir, {"Task T": "2"}, True)
    assert (sft, preference) == ([], []) and counts == {"left out: the mode gave no answer": 1}


async def test_an_unfinished_pair_waits(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS, REST], "ANSWER: 2"]
    await record(cfg, "p1")
    (pairs_dir / "p1.single.json").unlink()
    counts = exporter().export(pairs_dir, {"Task T": "2"}, False)[2]
    assert counts == {"left out: the single run has not finished": 1}


async def test_a_task_without_a_pair_saves_nothing(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 2"]
    agent_for = agents.build_all(cfg, FakeEngine()).__getitem__
    await patterns.execute(resolved(cfg), agent_for)
    assert not pairs_dir.exists()


async def test_recording_never_fails_the_task(
    cfg: RuntimeConfig, script: Script, tmp_path: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    (tmp_path / "file").write_text("")
    monkeypatch.setenv(pairs.DIR_ENV, str(tmp_path / "file" / "below"))
    script.turns = [[ORDERS, REST], "ANSWER: 2"]
    sides = modes.pair(resolved(cfg), cfg, "p1")
    assert sides is not None
    output, _ = await patterns.execute(sides[0], agents.build_all(cfg, FakeEngine()).__getitem__)
    assert output == "ANSWER: 2" and "cannot save pair file" in capsys.readouterr().err


async def test_a_history_that_is_too_large_is_left_out(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pairs, "MAX_PACKED_CHARS", 100)
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS, REST], "ANSWER: 1"]
    await record(cfg, "p1")
    mode = load(pairs_dir, "p1.mode.json")
    assert mode["output"] == "ANSWER: 2" and mode["runs"] == []
    assert mode["runs_missing"].startswith("too large: ")
    counts = exporter().export(pairs_dir, {"Task T": "2"}, False)[2]
    assert counts == {"left out: history too large": 1}


async def test_the_command(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path, tmp_path: Path,  # noqa: F811
    capsys: pytest.CaptureFixture[str],
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS], "ANSWER: 1"]
    await record(cfg, "p1")
    answers = tmp_path / "answers.jsonl"
    answers.write_text(json.dumps({"input": "Task T", "answer": 2}) + "\n")
    tool, out = exporter(), tmp_path / "out"
    assert tool.main(["--answers", str(answers), "--out", str(out)]) == 0
    assert "preference.jsonl: 1" in capsys.readouterr().out
    row = json.loads((out / "preference.jsonl").read_text(encoding="utf-8"))
    assert set(row) == {"prompt", "chosen", "rejected", "tools", "pair", "label"}
    assert tool.main(["--pairs", str(tmp_path / "none"), "--out", str(out)]) == 1


def calls(chat: list[dict[str, Any]]) -> list[dict[str, Any]]:
    made = [call for m in chat for call in m.get("tool_calls", [])]
    return [json.loads(call["function"]["arguments"]) for call in made]


@pytest.mark.parametrize("draft", ["ANSWER: 2", "ANSWER: 12", "2"])
async def test_work_done_after_a_draft_is_kept(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path, draft: str  # noqa: F811
) -> None:
    script.turns = [[ORDERS], draft, [REST], "ANSWER: 2", [ORDERS], "ANSWER: 1"]
    script.verdicts = ["APPROVE"]
    await record(cfg, "p1")
    (pair,) = exporter().export(pairs_dir, {"Task T": "2"}, False)[1]
    assert calls(pair["chosen"]) == [ORDERS[1], REST[1]]


async def test_the_attempt_that_won_the_vote_is_exported(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    odd = (LIST, {"customer": "WRONG"})
    good: list[Any] = [[ORDERS, REST], "ANSWER: 7"]
    script.turns = [[ORDERS, REST, odd, (LIST, {"customer": "WRONG", "page": 2})], "ANSWER: 17"]
    script.turns += [*good, *good, [ORDERS], "ANSWER: 1"]
    await record(cfg, "p1", vote="always")
    # An attempt that was not verified had no vote, though its draft gave the same answer.
    script.turns += [[ORDERS], "ANSWER: 7", *good, *good, [ORDERS], "ANSWER: 1"]
    await record(cfg, "p2", vote="always", max_fills=0)
    sft, preference, _ = exporter().export(pairs_dir, {}, False)
    assert len(sft) == len(preference) == 2
    for row in sft:
        assert row["label"] == "vote" and calls(row["messages"]) == [ORDERS[1], REST[1]]


async def test_reviews_are_no_votes(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 9", [ORDERS, REST], "ANSWER: 8"]
    script.verdicts = ["APPROVE"]
    await record(cfg, "p1", review="always")
    assert load(pairs_dir, "p1.mode.json")["voted"] is False
    assert exporter().export(pairs_dir, {}, False)[:2] == ([], [])


@pytest.mark.parametrize("answers", [{}, {"Task T": "ANSWER: 2"}])
async def test_a_long_answer_is_never_called_wrong(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path, answers: dict[str, str]  # noqa: F811
) -> None:
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS, REST], "There are 2 orders in the list."]
    await record(cfg, "p1")
    sft, preference, counts = exporter().export(pairs_dir, answers, True)
    assert (len(sft), preference) == (1, [])
    assert counts == {"example only: the single run cannot be judged": 1}


def test_known_answers_of_every_kind() -> None:
    tool = exporter()
    for value, said in [
        ({"total": 7}, '{"total": 7}'),
        (1234, "So it is\nANSWER: 1,234"),
        ("7", "7"),
        ("one two three four five six", "ANSWER: One two three four five six."),
    ]:
        assert tool.same(tool.known_answer(value), said) is True, value
    assert tool.same(tool.known_answer(7), "ANSWER: 8") is False
    assert tool.same(tool.known_answer(7), "There are 7 of them in the list.") is None


async def test_an_executor_on_its_own_endpoint_and_with_a_skill(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path, tmp_path: Path  # noqa: F811
) -> None:
    cfg.modes["ultra@1"].roles["executor"] = {
        "agent": "demo.assistant", "model_profile": "scripted/ultra_worker",
    }
    skill = "counting"
    (tmp_path / "SKILL.md").write_text("---\nname: counting\ndescription: d\n---\nCount all.\n")
    cfg.skills[skill] = SkillDef(id=skill, description="d", path=str(tmp_path))
    cfg.agents["demo.assistant"].skills = [skill]
    read = ("read_skill", {"name": skill})
    script.turns = [[read], [ORDERS, REST], "ANSWER: 2", [ORDERS], "ANSWER: 1"]
    await record(cfg, "p1")
    sft, preference, counts = exporter().export(pairs_dir, {"Task T": "2"}, False)
    assert len(preference) == 1, counts
    assert "read_skill" in [tool["function"]["name"] for tool in sft[0]["tools"]]


async def test_a_call_with_broken_arguments_teaches_nothing(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path  # noqa: F811
) -> None:
    script.turns = [[(LIST, '{"customer": "A"')], [ORDERS, REST], "ANSWER: 2"]  # type: ignore[list-item]
    script.turns += [[ORDERS], "ANSWER: 1"]
    await record(cfg, "p1")
    sft, _, counts = exporter().export(pairs_dir, {"Task T": "2"}, False)
    assert sft == [] and counts == {"left out: a call whose arguments are no JSON object": 1}


async def test_a_step_that_fails_does_not_fail_the_task(
    cfg: RuntimeConfig, script: Script  # noqa: F811
) -> None:
    async def step(kind: str, spec: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if kind == "pair":
            raise RuntimeError("an older worker does not know this step")
        return await patterns.gate.run_step(kind, spec, payload)

    script.turns = [[ORDERS, REST], "ANSWER: 2"]
    sides = modes.pair(resolved(cfg), cfg, "p1")
    assert sides is not None
    agent_for = agents.build_all(cfg, FakeEngine()).__getitem__
    assert (await patterns.execute(sides[0], agent_for, step=step))[0] == "ANSWER: 2"


async def test_a_server_that_does_not_answer_loses_only_the_definitions(
    cfg: RuntimeConfig, script: Script, pairs_dir: Path, monkeypatch: pytest.MonkeyPatch  # noqa: F811
) -> None:
    async def hang(*args: Any) -> Any:
        await asyncio.sleep(60)

    monkeypatch.setattr(pairs, "TOOLS_SECONDS", 0.01)
    monkeypatch.setattr(pairs.agents, "offered_tools", hang)
    script.turns = [[ORDERS, REST], "ANSWER: 2", [ORDERS], "ANSWER: 1"]
    await record(cfg, "p1")
    assert load(pairs_dir, "p1.single.json")["tools_missing"].startswith("TimeoutError")
    counts = exporter().export(pairs_dir, {"Task T": "2"}, False)[2]
    assert counts == {"left out: the tools' definitions could not be read": 1}


def test_a_key_that_names_a_task_starts_no_second_single_run(sample_config: RuntimeConfig) -> None:
    class Known(Recorder):
        def status(self, task_id: str) -> Any:
            if task_id not in self.runs:
                raise KeyError(task_id)
            return task_id

    eng = Known()
    fields: dict[str, Any] = {"agent": "demo.assistant", "input": "go", "mode": "ultra"}
    off = TaskRequest(**fields, idempotency_key="k", overrides={"pair": False})
    task_id = api.create(off, config=sample_config, engine=eng)
    again = TaskRequest(**fields, idempotency_key="k")
    assert api.create(again, config=sample_config, engine=eng) == task_id
    assert list(eng.runs) == [task_id]
    new = api.create(TaskRequest(**fields, idempotency_key="n"), config=sample_config, engine=eng)
    assert list(eng.runs) == [task_id, new, f"{new}-single"]


def test_cancelling_never_fails_for_the_single_run(
    sample_config: RuntimeConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    class Lost(Recorder):
        def cancel(self, task_id: str) -> None:
            if task_id.endswith("-single"):
                raise RuntimeError("connection lost")
            super().cancel(task_id)

    eng = Lost()
    request = TaskRequest(agent="demo.assistant", input="go", mode="ultra")
    task_id = api.create(request, config=sample_config, engine=eng)
    assert api.cancel(task_id, engine=eng) == task_id
    assert eng.cancelled == [task_id] and "connection lost" in capsys.readouterr().err
