"""ADR-0020: the tool for phononic bands, against a stand-in for the solver."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_ai import ToolFailed

from agent_runtime import config, tools
from agent_runtime.tools import phononic

EPOXY = {"kind": "solid", "name": "epoxy", "E_GPa": 4.35, "nu": 0.368, "density": 1180}
STEEL = {"kind": "solid", "name": "steel", "E_GPa": 210, "nu": 0.3, "density": 7800}
WATER = {"kind": "fluid", "name": "water", "speed": 1480, "density": 1000}
VOID = {"kind": "void"}
BALLS = {"periodic": "xyz", "model": "3D", "cell_mm": [10, 10, 10], "shape": "sphere"}
BALLS["size_mm"] = [8, 8, 8]

STAND_IN = """
import json, pathlib, sys
script, case, out = sys.argv[1:]
home = pathlib.Path(__file__).parent
with open(home / "asked", "a") as f:
    f.write("x")
case = json.loads(pathlib.Path(case).read_text())
if case["bands"] == 13:
    sys.exit("RuntimeError: no luck in " + str(home / "media"))
report = {"case": case, "gaps_for_all_waves": [{"from_khz": 1}]}
(pathlib.Path(out) / "report.json").write_text(json.dumps(report))
(pathlib.Path(out) / "bands.png").write_text(pathlib.Path(script).parent.name)
"""


def crystal(**more: Any) -> phononic.Crystal:
    plain = {"periodic": "xy", "model": "2D", "cell_mm": [10, 10], "shape": "circle"}
    plain["size_mm"] = [8, 8]
    return phononic.Crystal(**{**plain, "matrix": EPOXY, "inclusion": STEEL, **more})


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "media").mkdir()
    (tmp_path / "solve.py").write_text(STAND_IN)
    monkeypatch.setenv("AGENT_RT_MEDIA_ROOT", str(tmp_path / "media"))
    monkeypatch.setenv(
        "AGENT_RT_PHONONIC_PYTHON", json.dumps([sys.executable, str(tmp_path / "solve.py")])
    )
    return tmp_path


def test_a_crystal_becomes_a_report_and_files(home: Path) -> None:
    made = phononic.phononic_bands(crystal())
    assert made["gaps_for_all_waves"] == [{"from_khz": 1}] and "case" not in made
    said = "a 2D phononic crystal, as it repeats along x and y, solved with a 2D model"
    assert made["kind"] == said
    assert any("plane strain" in line for line in made["assumed"])
    picture, report = made["files"]
    assert (home / "media" / picture).read_text() == "bloch"
    case = json.loads((home / "media" / report).read_text())["case"]
    assert case["cell_mm"] == [10, 10] and case["inclusion"]["density"] == 7800
    assert phononic.phononic_bands(crystal()) == made  # solved once
    assert phononic.phononic_bands(crystal(), 30)["files"] != made["files"]
    assert (home / "asked").read_text() == "xx"
    assert len(list((home / "media/phononic").iterdir())) == 2  # nothing half done stays


def test_the_agent_is_told_what_was_assumed(home: Path) -> None:
    plate = {**BALLS, "periodic": "xy", "cell_mm": [10, 10, 9]}
    said = phononic.phononic_bands(crystal(**plate))["assumed"]
    assert any("9 mm along z, with free surfaces" in line for line in said)
    assert not any("plane strain" in line for line in said)
    said = phononic._assumed(crystal(periodic="x", matrix=WATER))
    assert any("free surfaces and rigid walls" in s for s in said) and "bonded" not in str(said)
    assert "the holes are empty" in phononic._assumed(crystal(inclusion=VOID))


def test_a_failure_is_said_and_leaves_nothing(home: Path) -> None:
    with pytest.raises(ToolFailed, match="no luck") as failed:
        phononic.phononic_bands(crystal(), 13)
    assert str(home) not in str(failed.value)
    assert not list((home / "media/phononic").iterdir())


@pytest.mark.parametrize(
    "more",
    [
        {"size_mm": [10, 10]},  # rods that touch
        {"size_mm": [8, 6]},  # not a circle
        {"shape": "rectangle", "size_mm": [10, 10]},  # no matrix left
        {"shape": "rectangle", "size_mm": [12, 5]},
        {"cell_mm": [10, 200]},
        {"size_mm": [0.1, 0.1]},
        {"matrix": {**EPOXY, "nu": 0.5}},
        {"matrix": VOID},
        {"matrix": WATER, "inclusion": VOID},
        {"shape": "rectangle", "size_mm": [5, 10], "inclusion": VOID},  # loose plates
        {"periodic": "xyz", "model": "3D"},
        {"shape": "sphere"},
        {"periodic": "xyz"},  # needs a 3D model
        {"periodic": "x", "shape": "rectangle", "size_mm": [5, 10], "inclusion": VOID},
        {**BALLS, "periodic": "xy", "cell_mm": [10, 10, 0.5], "size_mm": [8, 8, 0.4]},
        {**BALLS, "cell_mm": [10, 10]},
        {**BALLS, "size_mm": [8, 8, 6]},
        {**BALLS, "size_mm": [10, 10, 10]},
        {**BALLS, "shape": "cylinder", "size_mm": [10, 10, 5]},
        {**BALLS, "shape": "box", "size_mm": [10, 10, 5], "inclusion": VOID},
        {**BALLS, "cell_mm": [10, 10, 50]},
    ],
)
def test_a_crystal_that_cannot_be_is_refused(more: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        crystal(**more)


@pytest.mark.parametrize(
    "more",
    [
        {"shape": "rectangle", "size_mm": [5, 10]},  # layers
        {"matrix": WATER},
        {"inclusion": WATER},
        {"inclusion": VOID},
        {"matrix": WATER, "inclusion": {**WATER, "name": "air", "speed": 343, "density": 1.2}},
        {"periodic": "x"},  # a strip
        {"periodic": "x", "cell_mm": [10, 2], "shape": "rectangle", "size_mm": [5, 2]},
        {**BALLS, "periodic": "x"},  # a bar
        {**BALLS, "periodic": "xy"},  # a plate, and one with holes right through
        {**BALLS, "periodic": "xy", "cell_mm": [10, 10, 2], "shape": "cylinder",
         "size_mm": [8, 8, 2], "inclusion": VOID},
        BALLS,
        {**BALLS, "matrix": WATER},
        {**BALLS, "shape": "cylinder", "size_mm": [8, 8, 5], "cell_mm": [10, 10, 20]},
        {**BALLS, "shape": "cylinder", "size_mm": [8, 8, 10], "inclusion": VOID},  # long holes
        {**BALLS, "shape": "box", "size_mm": [10, 10, 5], "inclusion": WATER},
    ],
)
def test_the_types_of_crystal(more: dict[str, Any]) -> None:
    assert crystal(**more).model_dump()["cell_mm"]


def test_it_is_registered_and_off() -> None:
    entry = config.load("config").tools["phononic.bands"]
    assert entry.status == "tested" and callable(tools._import_target(entry.target or ""))
