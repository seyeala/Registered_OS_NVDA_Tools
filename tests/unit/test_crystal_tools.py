"""ADR-0021: the agents' tools for crystals, against a stand-in for the service."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import ModelRetry, Tool, ToolFailed

from agent_runtime import config, tools
from agent_runtime.tools import crystals

STAND_IN = """
import base64, json, pathlib, sys
home = pathlib.Path(__file__).parent
question = json.load(sys.stdin)
with open(home / "asked.jsonl", "a") as f:
    f.write(json.dumps([sys.argv[1], question]) + "\\n")
state = (home / "state").read_text() if (home / "state").exists() else "completed"
if state == "broken":
    sys.exit("no")
if state == "refused":
    out = {"ok": False, "error": "these positions make SiO, not SiO2"}
elif sys.argv[1] == "submit":
    out = {"ok": True, "job_id": "job_" + "a" * 12, "state": "queued"}
else:
    out = {"ok": True, "state": state, "minutes": 2}
    if state == "failed":
        out["error"] = "the electrons did not converge"
    if state == "completed":
        out |= {"report": {"runs": 3}, "files": {"b.png": base64.b64encode(b"picture").decode()}}
print(json.dumps(out))
"""
SILICON = {"formula": "Si", "space_group": 227, "a": 5.43,
           "atoms": [{"element": "Si", "at": [0, 0, 0]}]}  # fmt: skip
JOB = "job_" + "a" * 12


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "media").mkdir()
    (tmp_path / "service.py").write_text(STAND_IN)
    monkeypatch.setenv("AGENT_RT_MEDIA_ROOT", str(tmp_path / "media"))
    command = [sys.executable, str(tmp_path / "service.py")]
    monkeypatch.setenv("AGENT_RT_ATOMS", json.dumps(command))
    return tmp_path


def call(tool: Any, **args: Any) -> dict[str, Any]:
    """As an agent's call is checked and made."""
    given = Tool(tool).function_schema.validator.validate_python(args)
    made: dict[str, Any] = tool(**given)
    return made


def asked(home: Path) -> list[Any]:
    return [json.loads(line) for line in (home / "asked.jsonl").read_text().splitlines()]


def test_a_crystal_goes_to_the_service_whole(home: Path) -> None:
    assert call(crystals.dft_material, crystal=SILICON) == {"job_id": JOB, "state": "queued"}
    titanium = {**SILICON, "space_group": 194, "a": 2.95, "c": 4.68}
    call(crystals.relax_atoms, crystals=[SILICON, titanium], elastic=True)
    (first, one), (second, many) = asked(home)
    assert first == second == "submit"
    assert one["kind"] == "dft" and one["want"] == ["elastic"]
    assert one["crystal"]["cell"] == [5.43, 5.43, 5.43, 90, 90, 90]
    assert many["kind"] == "relax" and many["elastic"] is True
    assert many["crystals"][1]["cell"] == [2.95, 2.95, 4.68, 90, 90, 120]


def test_a_result_brings_its_files_and_what_it_means(home: Path) -> None:
    made = call(crystals.atoms_result, job_id=JOB)
    assert made["state"] == "completed" and made["runs"] == 3
    assert made["files"] == [f"atoms/{JOB}/b.png", f"atoms/{JOB}/report.json"]
    assert (home / "media" / made["files"][0]).read_bytes() == b"picture"
    assert any("band gaps come out too small" in line for line in made["assumed"])
    assert call(crystals.atoms_result, job_id=JOB) == made


def test_a_job_that_runs_or_failed_says_so(home: Path) -> None:
    (home / "state").write_text("running")
    made = call(crystals.atoms_result, job_id=JOB, wait_seconds=0)
    assert made["state"] == "running" and "has not failed" in made["note"]
    (home / "state").write_text("failed")
    made = call(crystals.atoms_result, job_id=JOB)
    assert "note" not in made
    assert made["error"] == "the electrons did not converge" and "files" not in made


def test_what_the_service_refuses_goes_back_to_the_agent(home: Path) -> None:
    (home / "state").write_text("refused")
    with pytest.raises(ModelRetry, match="make SiO, not SiO2"):
        call(crystals.dft_material, crystal=SILICON)
    with pytest.raises(ModelRetry, match="angles has three"):
        call(crystals.dft_material, crystal={**SILICON, "angles": [90]})
    (home / "state").write_text("broken")
    with pytest.raises(ToolFailed, match="no answer"):
        call(crystals.dft_material, crystal=SILICON)


@pytest.mark.parametrize("name", ["crystal.find", "dft.material", "atoms.relax", "atoms.result"])
def test_they_are_registered_and_off(name: str) -> None:
    entry = config.load("config").tools[name]
    assert entry.status == "tested" and callable(tools._import_target(entry.target or ""))
