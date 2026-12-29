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

EPOXY = {"name": "epoxy", "E_GPa": 4.35, "nu": 0.368, "density": 1180}
STEEL = {"name": "steel", "E_GPa": 210, "nu": 0.3, "density": 7800}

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
(pathlib.Path(out) / "bands.png").write_text(pathlib.Path(script).name)
"""


def crystal(**more: Any) -> phononic.Crystal:
    plain = {"width_mm": 10, "shape": "circle", "size_mm": [8, 8]}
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
    picture, report = made["files"]
    assert (home / "media" / picture).read_text() == "phononic_solver.py"
    case = json.loads((home / "media" / report).read_text())["case"]
    assert case["height_mm"] == 10 and case["inclusion"]["density"] == 7800
    assert phononic.phononic_bands(crystal()) == made  # solved once
    assert phononic.phononic_bands(crystal(), 30)["files"] != made["files"]
    assert (home / "asked").read_text() == "xx"
    assert len(list((home / "media/phononic").iterdir())) == 2  # nothing half done stays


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
        {"height_mm": 200},
        {"size_mm": [0.1, 0.1]},
        {"matrix": {**EPOXY, "nu": 0.5}},
    ],
)
def test_a_crystal_that_cannot_be_is_refused(more: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        crystal(**more)


def test_layers_are_a_crystal() -> None:
    assert crystal(shape="rectangle", size_mm=[5, 10]).size_mm == (5, 10)


def test_it_is_registered_and_off() -> None:
    entry = config.load("config").tools["phononic.bands"]
    assert entry.status == "tested" and callable(tools._import_target(entry.target or ""))
