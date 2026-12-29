"""ADR-0020: the tool for phononic bands, against a stand-in for the solver."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from pydantic_ai import ModelRetry, Tool, ToolFailed

from agent_runtime import config, tools
from agent_runtime.tools import phononic

MATERIALS: dict[str, Any] = {
    "epoxy": {"E_GPa": 4.35, "nu": 0.368, "density": 1180},
    "steel": {"E_GPa": 210, "nu": 0.3, "density": 7800},
    "water": {"speed": 1480, "density": 1000},
}
ROD = {"shape": "circle", "size_mm": [8], "material": "steel"}
BALL = {"shape": "sphere", "size_mm": [8], "material": "steel"}
LAYER = {"shape": "rectangle", "size_mm": [5, 10], "material": "steel"}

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


def ask(
    crystal: str = "2D",
    size: tuple[float, ...] = (10, 10),
    *parts: dict[str, Any],
    background: str = "epoxy",
    bands: int | None = None,
) -> dict[str, Any]:
    """The call, checked as that of an agent is."""
    cell = {"size_mm": size, "background": background, "parts": parts or [ROD]}
    call = {"crystal": crystal, "unit_cell": cell, "materials": MATERIALS, "bands": bands}
    return Tool(phononic.phononic_bands).function_schema.validator.validate_python(call)


def run(*args: Any, **more: Any) -> dict[str, Any]:
    call = ask(*args, **more)
    return phononic.phononic_bands(**call)


def solved(*args: Any, **more: Any) -> dict[str, Any]:
    """The case that goes to the solver."""
    call = ask(*args, **more)
    return phononic._case(call["crystal"], call["unit_cell"], call["materials"])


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
    made = run()
    assert made["gaps_for_all_waves"] == [{"from_khz": 1}] and "case" not in made
    said = "a 2D phononic crystal, as it repeats along x and y, solved with a 2D model"
    assert made["kind"] == said
    assert any("plane strain" in line for line in made["assumed"])
    picture, report = made["files"]
    assert (home / "media" / picture).read_text() == "bloch"
    case = json.loads((home / "media" / report).read_text())["case"]
    assert case["cell_mm"] == [10, 10] and case["periodic"] == "xy" and case["bands"] == 20
    (rod,) = case["parts"]
    assert rod["material"] == {"kind": "solid", "name": "steel", **MATERIALS["steel"]}
    assert rod["size_mm"] == [8, 8] and rod["at_mm"] == [5, 5]
    assert run() == made  # solved once
    assert run(bands=30)["files"] != made["files"]
    assert (home / "asked").read_text() == "xx"
    assert len(list((home / "media/phononic").iterdir())) == 2  # nothing half done stays


def test_the_agent_is_told_what_was_assumed(home: Path) -> None:
    said = run("2D", (10, 10, 9), BALL)["assumed"]
    assert any("9 mm along z, with free surfaces" in line for line in said)
    assert not any("plane strain" in line for line in said)
    said = phononic._assumed(solved("1D", background="water"))
    assert any("free surfaces and rigid walls" in s for s in said)
    said = phononic._assumed(solved("2D", (10, 10), {**ROD, "material": "empty"}))
    assert any("not even air" in s for s in said)


def test_a_failure_is_said_and_leaves_nothing(home: Path) -> None:
    with pytest.raises(ToolFailed, match="no luck") as failed:
        run(bands=13)
    assert str(home) not in str(failed.value)
    assert not list((home / "media/phononic").iterdir())


def test_what_can_not_be_is_sent_back_with_what_to_change(home: Path) -> None:
    with pytest.raises(ModelRetry, match="part 1: 'gold' is not in materials"):
        run("2D", (10, 10), {**ROD, "material": "gold"})
    assert not (home / "asked").exists()


POLYGON = {"shape": "polygon", "material": "steel", "points_mm": [[0, 0], [4, 0], [0, 4]]}


@pytest.mark.parametrize(
    "crystal, size, part, said",
    [
        ("3D", (10, 10), ROD, "needs a unit cell with x, y and z"),
        ("2D", (10, 200), ROD, "too long"),
        ("3D", (10, 10, 50), BALL, "too long"),
        ("2D", (10, 10), {**ROD, "size_mm": [10]}, "just touches"),
        ("3D", (10, 10, 10), {**BALL, "size_mm": [10]}, "just touches"),
        ("2D", (10, 10), {**ROD, "size_mm": [8, 6]}, "a circle has 1 numbers"),
        ("2D", (10, 10), {**ROD, "size_mm": [0.1]}, "too thin"),
        ("2D", (10, 10), {**ROD, "at_mm": [1, 2, 3]}, "at_mm has 2"),
        ("2D", (10, 10), {**ROD, "turn_deg": 30}, "turn_deg is not"),
        ("2D", (10, 10), {**LAYER, "size_mm": [12, 5]}, "longer than the cell along x"),
        ("2D", (10, 10), BALL, "a sphere is for a unit cell with 3"),
        ("2D", (10, 10, 5), ROD, "a circle is for a unit cell with 2"),
        ("2D", (10, 10), {**ROD, "points_mm": [[0, 0]]}, "points_mm is for a polygon"),
        ("2D", (10, 10), {**POLYGON, "points_mm": []}, "a polygon needs it"),
        ("2D", (10, 10), {**POLYGON, "points_mm": [[0, 0], [1, 1], [2, 2]]}, "one line"),
        ("2D", (10, 10), {**POLYGON, "points_mm": [[0, 0], [4, 4], [4, 0], [0, 5]]}, "crosses"),
        ("2D", (10, 10, 5), POLYGON, "a polygon has 1 numbers"),
    ],
)
def test_a_cell_that_can_not_be_is_refused(
    crystal: str, size: tuple[float, ...], part: dict[str, Any], said: str
) -> None:
    with pytest.raises(ValueError, match=said):
        solved(crystal, size, part)


def test_the_types_of_crystal() -> None:
    assert solved("1D", (10, 4), {**LAYER, "size_mm": [5, 4]})["periodic"] == "x"
    assert solved("1D", (10, 10, 10), BALL)["periodic"] == "x"
    assert solved("3D", (10, 10, 10), BALL)["periodic"] == "xyz"
    rod = {"shape": "cylinder", "size_mm": [4, 10], "material": "empty", "axis": "y"}
    assert solved("3D", (10, 10, 10), rod)["parts"][0]["size_mm"] == [4, 10, 4]
    prism = {**POLYGON, "size_mm": [5]}
    assert solved("2D", (10, 10, 5), prism)["parts"][0]["size_mm"] == [8, 8, 5]


def test_a_hexagonal_cell_and_a_plate_with_pillars() -> None:
    two = solved("2D", (10, 17.320508), ROD, {**ROD, "at_mm": [0, 0]})
    assert [p["at_mm"] for p in two["parts"]] == [[5, 8.660254], [0, 0]]
    plate = {"shape": "box", "size_mm": [10, 10, 2], "at_mm": [5, 5, 1], "material": "epoxy"}
    pillar = {"shape": "cylinder", "size_mm": [5, 5], "at_mm": [5, 5, 4.5], "material": "steel"}
    made = solved("2D", (10, 10, 7), plate, pillar, background="empty")
    assert made["background"] == {"kind": "void"} and len(made["parts"]) == 2


def test_it_is_registered_and_off() -> None:
    entry = config.load("config").tools["phononic.bands"]
    assert entry.status == "tested" and callable(tools._import_target(entry.target or ""))
