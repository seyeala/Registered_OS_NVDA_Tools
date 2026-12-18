"""WP20: agent-computer interface tools (tool kind ``aci``, ADR-0011 layer 3)."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import Agent, ToolFailed
from pydantic_ai.messages import (
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel

from agent_runtime import tools
from agent_runtime.contracts import AciSettings, AgentDef, ConfigError, RuntimeConfig, ToolEntry
from agent_runtime.tools import aci
from tests.conftest import FakeEngine

ROOT_ENV = "ACI_TEST_ROOT"


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    workspace = tmp_path / "ws"
    workspace.mkdir()
    monkeypatch.setenv(ROOT_ENV, str(workspace))
    return workspace


def _entry(op: str, **settings: Any) -> ToolEntry:
    return ToolEntry(
        id=f"ws.{op}",
        kind="aci",
        target=op,
        effects="read" if op in ("read", "search") else "write",
        approval="never",
        status="enabled",
        aci=AciSettings(root_env=ROOT_ENV, **settings),
    )


async def _run(
    config: RuntimeConfig,
    engine: FakeEngine,
    entries: list[ToolEntry],
    calls: list[tuple[str, dict[str, Any]]],
) -> list[ToolReturnPart]:
    """Run an agent that makes ``calls`` one per turn; return the tool results in order."""
    for entry in entries:
        config.tools[entry.id] = entry
    defn = AgentDef(id="t.aci", instructions="", model_profile="x/chat",
                    tools=[e.id for e in entries])
    pending = list(calls)

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if pending:
            name, args = pending.pop(0)
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(parts=[TextPart("done")])

    agent = Agent(FunctionModel(respond), name="t.aci",
                  toolsets=tools.build_toolsets(defn, config, engine.checkpoint))
    result = await agent.run("go")
    return [
        part
        for msg in result.all_messages()
        for part in msg.parts
        if isinstance(part, ToolReturnPart)
    ]


def _big_json() -> str:
    """About 60 KB of JSON in a layout json.dumps would not produce (so a rewrite shows)."""
    records = [
        {"id": i, "name": f"item-{i}", "tags": ["a", "b"], "price": i * 1.5, "ok": i % 2 == 0}
        for i in range(600)
    ]
    body = json.dumps({"meta": {"version": 1, "owner": "x"}, "records": records}, indent=3)
    return body.replace('": ', '" :  ').replace("\n", "\r\n") + "\r\n"


async def test_edit_json_changes_one_field_of_a_60kb_file(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    """Done when (1/3): one field of a 60 KB JSON file is edited without rewriting the file."""
    original = _big_json()
    assert len(original.encode()) > 60_000
    target = root / "data.json"
    target.write_bytes(original.encode())

    [ret] = await _run(sample_config, fake_engine, [_entry("edit_json")],
                       [("ws_edit_json", {"path": "data.json", "pointer": "/records/417/price",
                                          "value": 99.25})])
    assert ret.outcome == "success", ret.content
    assert "/records/417/price set" in ret.content

    edited = target.read_bytes().decode()
    old_value = json.dumps(417 * 1.5)
    start = original.index('"id" :  417,')
    at = original.index(old_value, start)
    assert edited == original[:at] + "99.25" + original[at + len(old_value):]
    data = json.loads(edited)
    assert data["records"][417]["price"] == 99.25
    assert fake_engine.checkpointed == ["ws_edit_json"]  # the edit is checkpointed


def test_json_set_adds_keys_and_items_in_the_file_layout() -> None:
    text = '{\n  "a": {"x": 1},\n  "list": [\n    1,\n    2\n  ],\n  "empty": {}\n}\n'
    new, what = aci.json_set(text, "/b", True)
    assert new == text.replace('"empty": {}\n', '"empty": {},\n  "b": true\n')
    assert "added" in what
    new, _ = aci.json_set(text, "/list/-", 3)
    assert json.loads(new)["list"] == [1, 2, 3]
    assert new.startswith('{\n  "a": {"x": 1},\n  "list": [\n    1,\n    2,\n    3\n  ]')
    new, _ = aci.json_set(text, "/list/2", 3)  # index == length appends too
    assert json.loads(new)["list"] == [1, 2, 3]
    new, _ = aci.json_set(text, "/empty/k", "v")
    assert '"empty": {"k": "v"}' in new
    new, _ = aci.json_set(text, "/a/x", {"deep": [1]})
    assert '"a": {"x": {"deep": [1]}}' in new
    new, _ = aci.json_set('{"a/b": {"~c": 0}}', "/a~1b/~0c", 5)
    assert json.loads(new) == {"a/b": {"~c": 5}}
    new, _ = aci.json_set('{"k": 1, "k": 2}', "/k", 3)  # the last of repeated keys counts
    assert new == '{"k": 1, "k": 3}'
    new, _ = aci.json_set('\ufeff[1]', "", {"r": 1})
    assert new == '\ufeff{"r": 1}'


@pytest.mark.parametrize(
    "text,pointer,message",
    [
        ('{"a": 1}', "a", "must be empty or start with '/'"),
        ('{"a": 1}', "/a/b", "not an object or array"),
        ('{"a": {}}', "/x/y", "nothing at '/x'"),
        ('[1, 2]', "/5", "past the end"),
        ('[1, 2]', "/01", "not an array index"),
        ('{"a": 1}', "/~2", "'~' must be followed by 0 or 1"),
        ('{"a": 1,}', "/a", "not valid JSON"),
    ],
)
def test_json_set_refuses_bad_pointers(text: str, pointer: str, message: str) -> None:
    with pytest.raises(ToolFailed, match=message.replace("(", r"\(")):
        aci.json_set(text, pointer, 0)


async def test_paths_outside_the_root_are_refused(
    root: Path, tmp_path: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    """Done when (2/3): a path outside the root is refused, and nothing outside is touched."""
    outside = tmp_path / "secret.txt"
    outside.write_text("keep\n")
    (root / "link.txt").symlink_to(outside)
    (root / aci.JOURNAL_DIR).mkdir()
    (root / aci.JOURNAL_DIR / "x.json").write_text("{}")
    entries = [_entry("read"), _entry("edit_range")]
    edit = {"start": 1, "end": 1, "text": "changed"}
    returns = await _run(sample_config, fake_engine, entries, [
        ("ws_read", {"path": "../secret.txt"}),
        ("ws_read", {"path": str(outside)}),
        ("ws_edit_range", {"path": "../secret.txt", **edit}),
        ("ws_edit_range", {"path": "link.txt", **edit}),
        ("ws_read", {"path": f"{aci.JOURNAL_DIR}/x.json"}),
    ])
    assert [r.outcome for r in returns] == ["failed"] * 5
    assert all("outside the root" in r.model_response_str() for r in returns[:4])
    assert "not available" in returns[4].model_response_str()
    assert outside.read_text() == "keep\n"


async def test_a_failing_check_is_returned_with_the_edit(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    """Done when (3/3): the output of a failing check comes back with the edit."""
    (root / "conf.json").write_text('{"port": 80}\n')
    script = (
        "import json, sys; d = json.load(open(sys.argv[1])); "
        "sys.exit(0) if isinstance(d['port'], int) else sys.exit(f'port must be an int: {d}')"
    )
    entry = _entry("edit_json", check=[sys.executable, "-c", script, "{path}"])
    returns = await _run(sample_config, fake_engine, [entry], [
        ("ws_edit_json", {"path": "conf.json", "pointer": "/port", "value": "eighty"}),
        ("ws_edit_json", {"path": "conf.json", "pointer": "/port", "value": 8080}),
    ])
    failing, passing = (r.content for r in returns)
    assert failing.startswith("edited conf.json: /port set")
    assert "FAILED (exit 1)" in failing
    assert "port must be an int: {'port': 'eighty'}" in failing
    assert "passed" in passing
    assert (root / "conf.json").read_text() == '{"port": 8080}\n'  # the check undoes nothing


async def test_a_check_that_cannot_start_or_times_out_is_reported(root: Path) -> None:
    missing = await aci._check(root, "f", ["no-such-command-aci-test"], 5)
    assert "could not start" in missing
    slow = await aci._check(root, "f", [sys.executable, "-c", "import time; time.sleep(5)"], 0.2)
    assert slow.endswith("timed out after 0.2 s")


async def test_read_shows_numbered_lines_in_pages(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    (root / "f.txt").write_text("".join(f"line {i}\n" for i in range(1, 13)))
    (root / "long.txt").write_text("x" * 600 + "\n")
    returns = await _run(sample_config, fake_engine, [_entry("read", max_lines=5)], [
        ("ws_read", {"path": "f.txt", "start": 9}),
        ("ws_read", {"path": "f.txt", "start": 2, "count": 2}),
        ("ws_read", {"path": "f.txt", "start": 13}),
        ("ws_read", {"path": "long.txt"}),
    ])
    assert returns[0].content == (
        "f.txt: lines 9-12 of 12\n 9| line 9\n10| line 10\n11| line 11\n12| line 12"
    )
    assert returns[1].content == (
        "f.txt: lines 2-3 of 12 (read on with start=4)\n2| line 2\n3| line 3"
    )
    assert returns[2].outcome == "failed"
    assert returns[3].content.endswith("x" * 500 + "...[100 more characters]")
    assert fake_engine.checkpointed == []  # reads are not checkpointed


async def test_search_finds_text_and_patterns_with_context(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    (root / "src").mkdir()
    (root / "src" / "a.py").write_text("one\ntwo = 2\nthree\nfour = 4\nfive\n")
    (root / "src" / "b.bin").write_bytes(b"two\0")
    (root / ".git").mkdir()
    (root / ".git" / "c").write_text("two\n")
    returns = await _run(sample_config, fake_engine, [_entry("search", max_matches=1)], [
        ("ws_search", {"path": ".", "pattern": " = "}),
        ("ws_search", {"path": "src/a.py", "pattern": r"^t\w+$", "regex": True, "context": 1}),
        ("ws_search", {"path": ".", "pattern": "("}),
        ("ws_search", {"path": ".", "pattern": "(", "regex": True}),
    ])
    assert returns[0].content == "src/a.py:2: two = 2\n[stopped after 1 matches; narrow the search]"
    assert returns[1].content == "src/a.py-2- two = 2\nsrc/a.py:3: three\nsrc/a.py-4- four = 4"
    assert returns[2].content == "no matches for '('"
    assert returns[3].outcome == "failed"


async def test_edit_range_replaces_inserts_and_deletes_lines(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    target = root / "f.txt"
    target.write_bytes(b"a\r\nb\r\nc\r\nd")  # CRLF, no line break at the end
    returns = await _run(sample_config, fake_engine, [_entry("edit_range")], [
        ("ws_edit_range", {"path": "f.txt", "start": 2, "end": 3, "text": "B\nC1\nC2"}),
        ("ws_edit_range", {"path": "f.txt", "start": 1, "end": 0, "text": "top"}),
        ("ws_edit_range", {"path": "f.txt", "start": 7, "end": 6, "text": "end"}),
        ("ws_edit_range", {"path": "f.txt", "start": 3, "end": 3, "text": ""}),
        ("ws_edit_range", {"path": "f.txt", "start": 9, "end": 9, "text": "x"}),
    ])
    assert [r.outcome for r in returns] == ["success"] * 4 + ["failed"]
    assert target.read_bytes() == b"top\r\na\r\nC1\r\nC2\r\nd\r\nend"
    assert returns[0].content == (
        "edited f.txt: lines 2-3 replaced by 3 lines (now 5 lines)\n"
        "1| a\n2| B\n3| C1\n4| C2\n5| d"
    )


def test_an_edit_that_runs_again_is_not_applied_twice(root: Path) -> None:
    """A step that runs again after a crash (same run and tool call) does not repeat the edit;
    one whose file changed in between is refused."""
    target = root / "f.txt"
    target.write_text("a\nb\n")

    def insert(old: str, rel: str) -> tuple[str, str]:
        return "x\n" + old, f"inserted into {rel}"

    full = target.resolve()
    key = "k1"
    assert aci._apply(root.resolve(), full, "f.txt", key, insert) == "inserted into f.txt"
    assert aci._apply(root.resolve(), full, "f.txt", key, insert) == "inserted into f.txt"
    assert target.read_text() == "x\na\nb\n"
    # A crash after the journal was written but before the file was: the edit is applied.
    record = root / aci.JOURNAL_DIR / "k2.json"
    record.write_text(json.dumps({"path": "f.txt", "before": aci._digest(target.read_bytes()),
                                  "after": "unknown", "result": "r"}))
    aci._apply(root.resolve(), full, "f.txt", "k2", insert)
    assert target.read_text() == "x\nx\na\nb\n"
    # The file changed since the first attempt: refused, not applied on top.
    target.write_text("other\n")
    with pytest.raises(ToolFailed, match="changed since this edit was first tried"):
        aci._apply(root.resolve(), full, "f.txt", key, insert)
    assert target.read_text() == "other\n"
    # Without a key (no run id), each call applies.
    aci._apply(root.resolve(), full, "f.txt", None, insert)
    aci._apply(root.resolve(), full, "f.txt", None, insert)
    assert target.read_text() == "x\nx\nother\n"


async def test_tool_errors_are_model_facing(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    (root / "bin").write_bytes(b"\xff\xfe")
    returns = await _run(sample_config, fake_engine, [_entry("read")], [
        ("ws_read", {"path": "missing.txt"}),
        ("ws_read", {"path": "bin"}),
    ])
    assert ["not a file" in returns[0].model_response_str(),
            "not UTF-8" in returns[1].model_response_str()] == [True, True]
    monkeypatch.delenv(ROOT_ENV)
    [unset] = await _run(sample_config, fake_engine, [_entry("read")],
                         [("ws_read", {"path": "x"})])
    assert unset.outcome == "failed"
    assert f"${ROOT_ENV}" in unset.model_response_str()


@pytest.mark.parametrize(
    "changes,message",
    [
        ({"target": "delete"}, "target must be one of"),
        ({"aci": None}, "needs aci settings"),
        ({"effects": "read"}, "edit_json has effects 'write'"),
    ],
)
def test_bad_entries_are_refused_when_loaded(
    changes: dict[str, Any], message: str, fake_engine: FakeEngine
) -> None:
    entry = _entry("edit_json").model_copy(update=changes)
    with pytest.raises(ConfigError, match=message):
        tools._KINDS["aci"](entry, fake_engine.checkpoint)


async def test_parallel_edits_of_one_file_in_one_turn_both_apply(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    """Two edits of one file in one model response run concurrently; neither is lost."""
    target = root / "f.txt"
    target.write_text("a\nb\nc\nd\n")
    entry = _entry("edit_range")
    sample_config.tools[entry.id] = entry
    defn = AgentDef(id="t.aci", instructions="", model_profile="x/chat", tools=[entry.id])
    first = True

    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal first
        if not first:
            return ModelResponse(parts=[TextPart("done")])
        first = False
        return ModelResponse(parts=[
            ToolCallPart("ws_edit_range", {"path": "f.txt", "start": n, "end": n, "text": t})
            for n, t in [(1, "A"), (4, "D"), (2, "B"), (3, "C")]
        ])

    agent = Agent(FunctionModel(respond), name="t.aci",
                  toolsets=tools.build_toolsets(defn, sample_config, fake_engine.checkpoint))
    await agent.run("go")
    assert target.read_text() == "A\nB\nC\nD\n"


@pytest.mark.parametrize("value", [float("inf"), float("-inf"), float("nan")])
def test_json_set_refuses_values_that_are_not_json(value: float) -> None:
    with pytest.raises(ToolFailed, match="not valid JSON"):
        aci.json_set('{"a": 1}', "/a", value)


def test_json_set_spaces_a_new_member_like_its_neighbours() -> None:
    assert aci.json_set('{"a": 1, "b": 2}', "/c", 3)[0] == '{"a": 1, "b": 2, "c": 3}'
    assert aci.json_set('{"a":1,"b":2}', "/c", 3)[0] == '{"a":1,"b":2,"c":3}'
    assert aci.json_set('{"a": 1}', "/b", 2)[0] == '{"a": 1, "b": 2}'
    assert aci.json_set("[1]", "/-", 2)[0] == "[1, 2]"


def test_a_journal_that_is_a_link_or_a_file_turns_edits_off(root: Path, tmp_path: Path) -> None:
    (root / "f.txt").write_text("a\n")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (root / aci.JOURNAL_DIR).symlink_to(elsewhere)

    def change(old: str, rel: str) -> tuple[str, str]:
        return "b\n", "changed"

    full = (root / "f.txt").resolve()
    with pytest.raises(ToolFailed, match="not a directory; edits are off"):
        aci._apply(root.resolve(), full, "f.txt", "k", change)
    (root / aci.JOURNAL_DIR).unlink()
    (root / aci.JOURNAL_DIR).write_text("")
    with pytest.raises(ToolFailed, match="not a directory; edits are off"):
        aci._apply(root.resolve(), full, "f.txt", "k", change)
    assert list(elsewhere.iterdir()) == []
    assert (root / "f.txt").read_text() == "a\n"


async def test_edit_range_keeps_a_byte_order_mark(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    target = root / "f.txt"
    target.write_bytes("\ufeffa\nb\n".encode())
    [ret] = await _run(sample_config, fake_engine, [_entry("edit_range")], [
        ("ws_edit_range", {"path": "f.txt", "start": 1, "end": 1, "text": "A"}),
    ])
    assert ret.outcome == "success"
    assert target.read_bytes() == "\ufeffA\nb\n".encode()


async def test_search_separates_groups_like_grep(
    root: Path, sample_config: RuntimeConfig, fake_engine: FakeEngine
) -> None:
    (root / "x.txt").write_text("m\n")
    (root / "y.txt").write_text("m\nq\nq\nq\nm\n")
    returns = await _run(sample_config, fake_engine, [_entry("search")], [
        ("ws_search", {"path": ".", "pattern": "m"}),
        ("ws_search", {"path": ".", "pattern": "m", "context": 1}),
    ])
    assert returns[0].content == "x.txt:1: m\ny.txt:1: m\ny.txt:5: m"
    assert returns[1].content == (
        "x.txt:1: m\n--\ny.txt:1: m\ny.txt-2- q\n--\ny.txt-4- q\ny.txt:5: m"
    )
