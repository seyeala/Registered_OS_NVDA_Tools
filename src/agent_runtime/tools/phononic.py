"""Phononic bands on the worker's machine (ADR-0020).

A Python tool (``kind: python``) that runs ``phononic_solver.py`` with an outside Python,
``$AGENT_RT_PHONONIC_PYTHON``, one that has numpy, scipy, gmsh and matplotlib. Results go to
``$AGENT_RT_MEDIA_ROOT``.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_ai import ToolFailed

from agent_runtime.tools import media

__all__ = ["Crystal", "Material", "phononic_bands"]

PYTHON_ENV = "AGENT_RT_PHONONIC_PYTHON"
SOLVER = Path(__file__).with_name("phononic_solver.py")
MAX_SECONDS = 1200

Length = Annotated[float, Field(ge=1e-6, le=1e6)]


class Material(BaseModel):
    """A linear elastic material."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(max_length=60)
    E_GPa: float = Field(ge=1e-6, le=2000, description="Young's modulus in GPa")
    nu: float = Field(ge=0, le=0.49, description="Poisson ratio")
    density: float = Field(ge=1, le=30000, description="In kg/m3")


class Crystal(BaseModel):
    """A 2D crystal: a cell that repeats in x and y, with a rod in its middle that runs along z."""

    model_config = ConfigDict(extra="forbid")

    width_mm: Length = Field(description="The cell along x: the distance between rods")
    height_mm: Length | None = Field(default=None, description="The cell along y; null: as width")
    shape: Literal["circle", "rectangle"] = Field(description="The cross-section of the rod")
    size_mm: tuple[Length, Length] = Field(
        description="The rod's extent along x and y; for a circle its diameter, twice. For layers "
        "take a rectangle as high as the cell"
    )
    matrix: Material = Field(description="The material around the rod")
    inclusion: Material = Field(description="The material of the rod")

    @model_validator(mode="after")
    def _fits(self) -> Crystal:
        cell = (self.width_mm, self.height_mm or self.width_mm)
        if max(cell) > 10 * min(cell):
            raise ValueError("one side of the cell may be 10 times the other at most")
        if self.shape == "circle" and self.size_mm[0] != self.size_mm[1]:
            raise ValueError("give the diameter of a circle twice in size_mm")
        free = [c - s for c, s in zip(cell, self.size_mm, strict=True)]
        layers = self.shape == "rectangle" and sorted(f == 0 for f in free) == [False, True]
        if not layers and min(free) < 0.02 * min(cell) or max(free) < 0.02 * min(cell):
            raise ValueError("the rod must leave 2 percent of the cell free, so that none touch")
        if min(self.size_mm) < 0.02 * max(cell):
            raise ValueError("the rod must be 2 percent of the cell or more")
        return self


def phononic_bands(
    crystal: Crystal, bands: Annotated[int, Field(ge=4, le=60)] = 20
) -> dict[str, Any]:
    """All sound and vibration waves of a 2D crystal of two materials, up to a number of bands:
    the frequencies and mode shapes for each wave vector, from finite elements with periodic edges
    and a phase shift. Returns the gaps in kHz where no wave passes in any direction, with the
    modes at their edges, the modes at the corners of the zone, and files in the media folder:
    bands.png, modes.png, report.json with all numbers, and modes.npz with the modes. A mode is
    given in parts of 1: energy_in_rod is the part of its motion energy that is in the rod, the
    rest is in the matrix; of the rod's part, rod_shifts is the rod moving as a whole and
    rod_turns its turning about its axis; what is left of 1 is the rod changing shape. It says how
    sure the numbers are under checks. It takes from half a minute to some minutes. Not covered:
    damping, holes, fluids, 3D, and waves that run along the rods.

    Args:
        crystal: The cell and its two materials.
        bands: How many of the lowest frequencies to find for each wave vector.
    """
    case = {
        **crystal.model_dump(),
        "height_mm": crystal.height_mm or crystal.width_mm,
        "bands": bands,
    }
    code = hashlib.sha256(SOLVER.read_bytes()).hexdigest()
    key = hashlib.sha256(json.dumps([case, code], sort_keys=True).encode()).hexdigest()
    shelf = media._root() / "phononic"
    folder = shelf / key[:12]
    if not folder.is_dir():
        shelf.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".part-", dir=shelf) as part:
            out = Path(part) / "out"
            out.mkdir()
            data = Path(part) / "case.json"
            data.write_text(json.dumps(case), encoding="utf-8")
            argv = [*media._command(PYTHON_ENV), str(SOLVER), str(data), str(out)]
            done = media._run(argv, MAX_SECONDS)
            if done.returncode or not (out / "report.json").is_file():
                last = (done.stderr.strip().splitlines() or ["no message"])[-1]
                raise ToolFailed(f"the solver failed: {media._hidden(last, SOLVER.parent)[-500:]}")
            try:
                os.replace(out, folder)
            except OSError:  # a second call for the same case was faster
                if not folder.is_dir():
                    shutil.copytree(out, folder)
    report = json.loads((folder / "report.json").read_text(encoding="utf-8"))
    report.pop("case")
    names = sorted(p.name for p in folder.iterdir())
    return {**report, "files": [f"phononic/{key[:12]}/{name}" for name in names]}
