"""Phononic bands on the worker's machine (ADR-0020).

A Python tool (``kind: python``) that runs the package ``bloch`` next to it with an outside Python,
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

__all__ = ["Crystal", "Fluid", "Solid", "Void", "phononic_bands"]

PYTHON_ENV = "AGENT_RT_PHONONIC_PYTHON"
SOLVER = Path(__file__).with_name("bloch") / "__main__.py"
MAX_SECONDS = 1800
SHAPES = {"2D": ("circle", "rectangle"), "3D": ("sphere", "cylinder", "box")}
ROUND = {"circle": 2, "sphere": 3, "cylinder": 2}  # how many of the extents are the diameter

Length = Annotated[float, Field(ge=1e-6, le=1e6)]
Density = Annotated[float, Field(ge=0.01, le=30000, description="In kg/m3")]


class Solid(BaseModel):
    """A linear elastic solid. It carries pressure and shear waves."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["solid"]
    name: str = Field(max_length=60)
    E_GPa: float = Field(ge=1e-6, le=2000, description="Young's modulus in GPa")
    nu: float = Field(ge=0, le=0.49, description="Poisson ratio")
    density: Density


class Fluid(BaseModel):
    """A liquid or gas at rest, without friction. It carries sound."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["fluid"]
    name: str = Field(max_length=60)
    speed: float = Field(ge=10, le=10000, description="Speed of sound in m/s")
    density: Density


class Void(BaseModel):
    """Nothing: a hole in a solid."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["void"]


class Crystal(BaseModel):
    """A cell with an inclusion in its middle, that repeats along one, two or three axes."""

    model_config = ConfigDict(extra="forbid")

    periodic: Literal["x", "xy", "xyz"] = Field(
        description="The axes along which the cell repeats, with periodic sides and a phase shift: "
        "x is a 1D phononic crystal, xy a 2D one, xyz a 3D one (3D model only). The sides across "
        "the other axes are surfaces: free for a solid, a rigid wall for a fluid"
    )
    model: Literal["2D", "3D"] = Field(
        description="2D: all runs along z without end, in plane strain. 3D: the cell has a size in "
        "z as well; much slower. Examples: a wide layered plate is x in 2D, a bar x in 3D, "
        "long rods xy in 2D, a plate with holes or posts xy in 3D with its thickness along z"
    )
    cell_mm: list[Length] = Field(
        min_length=2, max_length=3, description="The cell along x, y, and in 3D z: the period "
        "along a periodic axis, else the width or thickness"
    )
    shape: Literal["circle", "rectangle", "sphere", "cylinder", "box"] = Field(
        description="The inclusion: circle or rectangle in 2D; sphere, cylinder (its axis along z) "
        "or box in 3D"
    )
    size_mm: list[Length] = Field(
        min_length=2,
        max_length=3,
        description="The extent of the inclusion along x, y, and in 3D z. A diameter is given for "
        "each axis it lies on: circle [d, d], sphere [d, d, d], cylinder [d, d, height]. An extent "
        "as large as the cell joins it to the next one: a rectangle or box can so be a layer",
    )
    matrix: Annotated[Solid | Fluid, Field(discriminator="kind")] = Field(
        description="What is around the inclusion"
    )
    inclusion: Annotated[Solid | Fluid | Void, Field(discriminator="kind")] = Field(
        description="What the inclusion is made of. A void needs a solid around it"
    )

    @model_validator(mode="after")
    def _fits(self) -> Crystal:
        dim = int(self.model[0])
        if len(self.periodic) > dim:
            raise ValueError("a crystal that is periodic along x, y and z needs a 3D model")
        cell, size = self.cell_mm, self.size_mm
        shapes = SHAPES[self.model]
        if self.shape not in shapes:
            raise ValueError(f"a {self.model} shape is one of {', '.join(shapes)}")
        if len(cell) != dim or len(size) != dim:
            raise ValueError(f"a {self.model} crystal has {dim} numbers in cell_mm and size_mm")
        ties, most = len(self.periodic), 10 if dim == 2 else 4
        if max(cell[:ties]) > most * min(cell[:ties]) or max(cell) > 10 * min(cell):
            raise ValueError(f"the cell is too long: one period may be {most} times the other, "
                             "and one side 10 times another at most")  # fmt: skip
        across = ROUND.get(self.shape, 1)
        if len(set(size[:across])) != 1:
            raise ValueError(f"give the diameter of a {self.shape} {across} times in size_mm")
        free = [c - s for c, s in zip(cell, size, strict=True)]
        least = 0.02 if dim == 2 else 0.05
        joined = [i for i, f in enumerate(free) if f == 0]
        if any(i < across for i in joined if self.shape in ROUND) or len(joined) == dim:
            raise ValueError("the inclusion must not touch the next one here")
        if any(f < least * min(cell) for i, f in enumerate(free) if i not in joined):
            raise ValueError(f"leave {least:.0%} of the cell free between inclusions")
        small = min(s for s, f in zip(size, free, strict=True) if f)
        if small < (0.02 if dim == 2 else 0.1) * max(cell):
            raise ValueError("the inclusion is too small for the cell")
        if self.inclusion.kind == "void":
            if self.matrix.kind != "solid":
                raise ValueError("a void needs a solid around it; for a bubble take air, a fluid")
            if len(joined) == dim - 1:
                raise ValueError("a void right across leaves the solid in pieces")
        return self


def phononic_bands(
    crystal: Crystal, bands: Annotated[int, Field(ge=4, le=60)] = 20
) -> dict[str, Any]:
    """All sound and vibration waves of a phononic crystal, up to a number of bands: the
    frequencies and mode shapes for each wave vector, from finite elements with periodic sides and
    a phase shift, and the gaps, where no wave passes along any periodic direction.

    You choose the kind of crystal and the model. Decide in this order, from the real part:

    1. ``periodic``: along which axes does the pattern repeat, many times over? One: x. Two: xy.
       Three: xyz. An axis along which the part has its real, finite size is not periodic.
    2. ``model``: 2D if nothing changes along z over a length much larger than the cell, and the
       waves of interest run across z. 3D if the part has a finite thickness along z, or the
       inclusion ends (a ball, a short post), or it is a bar with four free sides.

       - layers or strips across a wide plate: x, 2D; cell [period, plate thickness], rectangle
         [layer, plate thickness]
       - layers without end, waves in all directions of the plane: xy, 2D; rectangle as high as the
         cell
       - bar or beam with a pattern along it: x, 3D; cell [period, width, height]
       - long rods or long holes: xy, 2D
       - plate with holes or posts: xy, 3D; cell [period, period, plate thickness]; cylinder as high
         as the plate for one that goes right through
       - balls, short rods or boxes in a block: xyz, 3D
    3. The materials: ``solid`` if it resists shear (metal, polymer, rubber, rock), ``fluid`` for
       liquids and gases. A hole in a solid is a ``void``, also with air in it, as air hardly moves
       a solid; take air as a fluid only if the sound in the air is asked for. Look values up, do
       not guess them, and tell the user which you took.
    4. ``bands``: a 2D model takes up to a minute, so 20 are fine. A 3D one takes some minutes: 8 to
       12 first. If ``complete_below_khz`` is under the frequency asked for, ask for more.

    The result says which kind was solved, what was assumed, what each number means and how sure it
    is: read ``kind``, ``assumed``, ``how_to_read`` and ``checks``, and tell the user about any
    assumption that does not fit the real part. Files in the media folder: bands.png, modes.png
    (motion from blue, the least, to red, the most), report.json and modes.npz. Not covered:
    damping, flow, hexagonal cells, several inclusions in a cell.

    Args:
        crystal: Along which axes it is periodic, the model, the cell and what it is made of.
        bands: How many of the lowest frequencies to find for each wave vector.
    """
    case = {**crystal.model_dump(), "bands": bands}
    code = hashlib.sha256(
        b"".join(p.read_bytes() for p in sorted(SOLVER.parent.glob("*.py")))
    ).hexdigest()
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
    axes = " and ".join(crystal.periodic) if len(crystal.periodic) < 3 else "x, y and z"
    kind = f"a {len(crystal.periodic)}D phononic crystal, as it repeats along {axes}"
    files = [f"phononic/{key[:12]}/{name}" for name in names]
    return {
        "kind": f"{kind}, solved with a {crystal.model} model",
        "assumed": _assumed(crystal),
        **report,
        "how_to_read": HOW_TO_READ,
        "files": files,
    }


HOW_TO_READ = {
    "kind": "a crystal is 1D, 2D or 3D by the number of axes it repeats along, whatever the model",
    "wave_vector": "the place in the zone, named by its corners, which at_corners explains",
    "gaps_for_all_waves": "ranges in kHz without any wave, over the path and a grid of the zone, "
    "with the modes at both edges",
    "gaps_for_motion": "gaps for one kind of motion alone; waves of the other kind may pass there",
    "complete_below_khz": "all waves up to here are found; nothing is known above",
    "bands": "the lowest and highest frequency of each band over all wave vectors",
    "at_corners": "the modes at the corners of the zone: Γ is k = 0 (all cells move alike), X is "
    "half a wave in a cell along x, M along x and y, R along x, y and z",
    "k_over_edge": "the wave vector along x, y, z over the edge of the zone, pi / cell",
    "along_xyz": "parts of the motion energy along x, y and z. Along the wave vector: a pressure "
    "or stretching wave; across it: a shear, bending or twisting one",
    "energy_in_inclusion": "part of the motion energy in the inclusion; the rest is in the matrix",
    "inclusion_shifts, inclusion_turns": "parts of the inclusion's own energy: moving as a whole, "
    "turning about its middle; what is left of 1 is changing shape",
    "least_over_most": "the least displacement over the most: 1 means all moves alike, 0 that some "
    "point stands still",
    "most_in, most_at_mm": "where the displacement is largest, from a corner of the cell",
    "change_with_a_finer_mesh": "the largest relative change of a frequency when the mesh is made "
    "finer: the error of the numbers, without that of the material values",
}


def _assumed(crystal: Crystal) -> list[str]:
    """What the model takes for granted, in words an agent can hold against the real part."""
    kinds = {crystal.matrix.kind, crystal.inclusion.kind}
    out = [f"the pattern repeats without end along {', '.join(crystal.periodic)}"]
    if crystal.model == "2D":
        out.append("nothing changes along z, and the part is long along z (plane strain); waves "
                   "that run along z are left out")  # fmt: skip
    for axis, length in zip("xyz", crystal.cell_mm, strict=False):
        if axis not in crystal.periodic:
            sides = {"solid": "free surfaces", "fluid": "rigid walls"}
            at = " and ".join(sides[k] for k in ("solid", "fluid") if k in kinds)
            out.append(f"the part is {length:g} mm along {axis}, with {at} at its two sides, and "
                       "nothing around it")  # fmt: skip
    if kinds == {"solid"}:
        out.append("the two solids are bonded")
    if "solid" in kinds:
        out.append("solids are linear elastic, the same in all directions, without damping")
    if "fluid" in kinds:
        out.append("fluids are at rest, without friction")
    if "void" in kinds:
        out.append("the holes are empty")
    return out
