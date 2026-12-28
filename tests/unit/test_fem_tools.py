"""ADR-0019: the FEM tools, against a stand-in for the FEA service."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic_ai import ToolFailed

from agent_runtime import config, tools
from agent_runtime.tools import fem

CTX: Any = SimpleNamespace(run_id="run-1", tool_call_id="call-1")
JOB = "job_" + "a" * 32
HEAT = {"id": "heat", "version": "1.0.0"}
WALL = {"equation": HEAT, "name": "wall", "geometry": {"type": "rect", "size": [40, 10]}}

# Answers as the real service does, and writes down what it was asked.
SERVICE = """
import json, pathlib, sys
home = pathlib.Path(__file__).parent
args = sys.argv[1:]
seen = {"args": args}
if "--case" in args:
    seen["case"] = json.loads(pathlib.Path(args[args.index("--case") + 1]).read_text())
with open(home / "asked.jsonl", "a") as f:
    f.write(json.dumps(seen) + "\\n")
state = (home / "state").read_text() if (home / "state").exists() else "completed"
job = {"id": "job_" + "a" * 32, "state": state, "kind": "run", "error": None}
row = {"title": "Heat", "engine": "warp", "state": "verified"}
if args[:2] == ["equation", "list"]:
    out = {"equations": [{"equation": "heat@1.0.0", "source": "built-in", **row},
                         {"equation": "mine@1.0.0", "source": "custom", **row}]}
elif args[:2] == ["equation", "show"]:
    name = args[3].split("@")[0]
    out = {"state": "verified", "source": "custom" if name == "mine" else "built-in",
           "folder": str(home), "receipt": {}, "contract": {
               "schema": "fea-equation/1", "id": name, "version": "1.0.0",
               "not_covered": ["Radiation"], "loads": ["force"], "tests": [
                   {"name": "wall", "case": {"loads": []}, "expect": []}]}}
elif args[:2] == ["input", "list"]:
    out = {"inputs": [{"input": "steel@1.0.0", "title": "Steel", "evidence": "assumed",
                       "applies_to": ["heat"]},
                      {"input": "gel@1.0.0", "title": "Gel", "evidence": "assumed",
                       "applies_to": ["film"]}]}
elif args[:2] == ["job", "status"]:
    out = {"job": job}
elif args[:2] == ["job", "logs"]:
    out = {"lines": ["FAILED not_balanced in " + str(home / "media" / "x")]}
elif args[:2] == ["job", "result"]:
    out = {"artifacts": [{"file": str(home / "store" / n)} for n in ("report.json", "viewer.html")],
           "result": {"details": {"warnings": []}}}
elif state == "refused":
    out = {"ok": False, "error": {"code": "contract_invalid", "message": "case.mesh: missing"}}
else:
    out = {"job_id": job["id"], "state": "queued"}
print(json.dumps({"ok": True, **out}))
"""


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "media").mkdir()
    (tmp_path / "store").mkdir()
    (tmp_path / "store/viewer.html").write_text("view")
    report = {
        "equation": {"name": "heat@1.0.0", "not_covered": ["Radiation"]},
        "output_units": {"max_change": "K"},
        "steps": [{"factor": i / 40, "outputs": {"max_change": i}} for i in range(1, 41)],
        "mesh": {"nodes": 9},
    }
    (tmp_path / "store/report.json").write_text(json.dumps(report))
    (tmp_path / "service.py").write_text(SERVICE)
    monkeypatch.setenv("AGENT_RT_MEDIA_ROOT", str(tmp_path / "media"))
    command = json.dumps([sys.executable, str(tmp_path / "service.py")])
    monkeypatch.setenv("AGENT_RT_FEA", command)
    return tmp_path


def asked(home: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in (home / "asked.jsonl").read_text().splitlines()]


def test_the_services_own_equations_are_offered(home: Path) -> None:
    (row,) = fem.fem_equations()["equations"]
    assert row["equation"] == "heat@1.0.0" and "source" not in row
    heat = fem.fem_equations("heat")
    assert heat["not_covered"] == ["Radiation"] and "tests" not in heat
    assert [m["input"] for m in heat["materials"]] == ["steel@1.0.0"]
    assert heat["example"]["schema"] == fem.CASE and heat["example"]["equation"] == HEAT
    assert heat["load_forms"] == [fem.LOADS["force"]]  # not the one the equation does not take
    assert str(home) not in json.dumps(heat)


@pytest.mark.parametrize(
    "named", [{"id": "mine", "version": "1.0.0"}, {"id": "heat"}, "heat", None]
)
def test_no_other_equation_is_solved(home: Path, named: Any) -> None:
    with pytest.raises(ToolFailed, match="equation"):
        fem.fem_solve(CTX, {**WALL, "equation": named})
    with pytest.raises(ToolFailed, match="not one of the equations"):
        fem.fem_equations("mine")
    assert not [a for a in asked(home) if a["args"][0] == "run"]


def test_a_case_becomes_a_job_and_its_numbers(home: Path) -> None:
    made = fem.fem_solve(CTX, WALL)
    assert made == fem.fem_solve(CTX, WALL) == {"job_id": JOB, "state": "queued"}
    first, again = [a for a in asked(home) if a["args"][0] == "run"]
    assert first["case"] == {"schema": fem.CASE, **WALL}
    assert first["args"][-2] == "--key" and first["args"][-1] == again["args"][-1]
    done = fem.fem_result(JOB, 0)
    assert done["files"] == [f"fem/{JOB[:16]}/report.json", f"fem/{JOB[:16]}/viewer.html"]
    assert (home / "media" / done["files"][1]).read_text() == "view"
    assert done["units"] == {"max_change": "K"} and done["not_covered"] == ["Radiation"]
    assert len(done["steps"]) == 30 and done["steps_left_out"] == 10
    assert done["steps"][-1] == {"factor": 1.0, "outputs": {"max_change": 40}}


def test_a_step_file_comes_from_the_media_folder(home: Path) -> None:
    (home / "media/part.step").write_text("solid")
    step = {**WALL, "geometry": {"type": "step", "file": "part.step"}}
    fem.fem_solve(CTX, step)
    assert asked(home)[-1]["case"]["geometry"]["file"] == str(home / "media/part.step")
    for bad in ("../service.py", str(home / "store/report.json"), "none.step"):
        with pytest.raises(ToolFailed):
            fem.fem_solve(CTX, {**WALL, "geometry": {"type": "step", "file": bad}})


def test_what_is_wrong_is_said(home: Path) -> None:
    (home / "state").write_text("failed")
    failed = fem.fem_result(JOB, 0)
    assert failed["state"] == "failed" and "not_balanced" in failed["log"]
    assert str(home) not in failed["log"]
    (home / "state").write_text("refused")
    with pytest.raises(ToolFailed, match="FEA service: contract_invalid: case.mesh: missing"):
        fem.fem_solve(CTX, WALL)


def test_without_the_service_the_tool_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("AGENT_RT_FEA", raising=False)
    with pytest.raises(ToolFailed, match="AGENT_RT_FEA is not set"):
        fem.fem_equations()


def test_they_are_registered_and_off() -> None:
    entries = {t.id: t for t in config.load("config").tools.values() if t.id.startswith("fem.")}
    assert set(entries) == {"fem.equations", "fem.solve", "fem.result"}
    for entry in entries.values():
        assert entry.status == "tested" and callable(tools._import_target(entry.target or ""))
