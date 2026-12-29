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

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import ModelRetry, ToolFailed

from agent_runtime.tools import media

__all__ = ["Fluid", "Part", "Solid", "UnitCell", "phononic_bands"]

PYTHON_ENV = "AGENT_RT_PHONONIC_PYTHON"
SOLVER = Path(__file__).with_name("bloch") / "__main__.py"
MAX_SECONDS = 1800
EMPTY = "empty"
AXES = {"1D": "x", "2D": "xy", "3D": "xyz"}
BANDS = {"2D": 20, "3D": 12}  # if not asked for, by the model
# For each shape: the model it is for, and the numbers in size_mm.
SHAPES = {
    "circle": (2, 1), "rectangle": (2, 2),
    "sphere": (3, 1), "cylinder": (3, 2), "box": (3, 3),
}  # fmt: skip

Length = Annotated[float, Field(ge=1e-6, le=1e6)]
Place = Annotated[float, Field(ge=-1e6, le=1e6)]
Density = Annotated[float, Field(ge=0.01, le=30000, description="In kg/m3")]


class Solid(BaseModel):
    """A metal, polymer, rubber, rock."""

    model_config = ConfigDict(extra="forbid")

    E_GPa: float = Field(ge=1e-6, le=2000, description="Young's modulus in GPa")
    nu: float = Field(ge=0, le=0.49, description="Poisson ratio")
    density: Density


class Fluid(BaseModel):
    """A liquid or gas."""

    model_config = ConfigDict(extra="forbid")

    speed: float = Field(ge=10, le=10000, description="Speed of sound in m/s")
    density: Density


class Part(BaseModel):
    """A body in the unit cell."""

    model_config = ConfigDict(extra="forbid")

    shape: Literal["circle", "rectangle", "polygon", "sphere", "cylinder", "box"] = Field(
        description="circle, rectangle or polygon in a flat cell; sphere, cylinder, box or polygon "
        "(with a height along z) in a 3D cell"
    )
    material: str = Field(description='A name from ``materials``, or "empty" for a hole')
    size_mm: list[Length] = Field(
        default=[],
        max_length=3,
        description="circle, sphere [diameter]; rectangle [x, y]; box [x, y, z]; cylinder "
        "[diameter, length]; polygon [] in a flat cell, [height] in a 3D one",
    )
    at_mm: list[Place] | None = Field(
        default=None,
        min_length=2,
        max_length=3,
        description="Where its middle is, from a corner of the cell. Default: the cell's middle",
    )
    axis: Literal["x", "y", "z"] = Field(default="z", description="Along which a cylinder lies")
    turn_deg: float = Field(
        default=0, ge=-360, le=360, description="A turn about z, for a rectangle, box or polygon"
    )
    points_mm: list[Annotated[list[Place], Field(min_length=2, max_length=2)]] = Field(
        default=[],
        max_length=100,
        description="The corners [x, y] of a polygon in order, as seen from at_mm",
    )


class UnitCell(BaseModel):
    """What repeats: a rectangle or box of the background material, with parts laid over it."""

    model_config = ConfigDict(extra="forbid")

    size_mm: list[Length] = Field(
        min_length=2,
        max_length=3,
        description="[x, y] for something long along z, as rods or layers (a 2D model); [x, y, z] "
        "for anything with a real thickness or height (a 3D model, slower). Along an axis that "
        "repeats it is the period, along another the width or thickness of the part",
    )
    background: str = Field(description='A name from ``materials``, or "empty"')
    parts: list[Part] = Field(
        default=[],
        max_length=40,
        description="Where parts overlap the later one counts. One that crosses a side that "
        "repeats comes back in on the other side; one that crosses a free side is cut off there",
    )


def phononic_bands(
    crystal: Literal["1D", "2D", "3D"],
    unit_cell: UnitCell,
    materials: dict[str, Solid | Fluid],
    bands: Annotated[int, Field(ge=4, le=60)] | None = None,
) -> dict[str, Any]:
    """The band structure, mode shapes and band gaps of a phononic crystal (PnC). Give its type, its
    unit cell and its materials; everything else is done here: the periodic sides with their phase
    shift, the wave vectors, the mesh, the count of modes and the checks.

    Examples of cells, a is the period, in mm:

    - long rods, square: 2D, size [a, a], one circle
    - long rods, hexagonal: 2D, size [a, 1.7320508 a], a circle in the middle and one at [0, 0]
    - plate with holes or posts: 2D, size [a, a, thickness], a cylinder [diameter, thickness]
    - pillars on a plate: 2D, size [a, a, plate + pillar], background "empty", a box for the plate
      and a cylinder on it
    - coated rod or ball: the coat first, then the core over it
    - layered plate: 1D, size [a, thickness], one rectangle [layer, thickness]
    - bar or beam: 1D, size [a, width, height]
    - balls in a block, cubic: 3D, size [a, a, a], one sphere; body-centred: one more at [0, 0, 0]

    Any cell that repeats will do. One that holds n smallest cells has the same gaps, and n times as
    many bands, folded.

    The result says what was assumed (``assumed``) and what each number means (``how_to_read``).
    Files in the media folder: bands.png, modes.png (motion from blue, the least, to red, the most),
    report.json, modes.npz. Not covered: damping, flow, piezoelectric materials.

    Args:
        crystal: The type of PnC, by the axes it repeats along: 1D x, 2D x and y, 3D x, y and z. The
            sides across the other axes are free surfaces, for a fluid rigid walls.
        unit_cell: What repeats.
        materials: The properties of each material, by name. Look them up, do not guess, and tell
            the user which you took.
        bands: How many of the lowest bands. Default 20 for a flat cell (a minute), 12 for a 3D one
            (some minutes). Ask for more if ``complete_below_khz`` is too low.
    """
    try:
        case = _case(crystal, unit_cell, materials)
    except ValueError as error:
        raise ModelRetry(str(error)) from None
    model = f"{len(unit_cell.size_mm)}D"
    case["bands"] = bands or BANDS[model]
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
    axes = {"1D": "x", "2D": "x and y", "3D": "x, y and z"}[crystal]
    files = [f"phononic/{key[:12]}/{name}" for name in names]
    return {
        "kind": f"a {crystal} phononic crystal, as it repeats along {axes}, solved with a {model} "
        "model",
        "assumed": _assumed(case),
        **report,
        "how_to_read": HOW_TO_READ,
        "files": files,
    }


def _case(crystal: str, cell: UnitCell, materials: dict[str, Solid | Fluid]) -> dict[str, Any]:
    """The call as the solver takes it. Raises ValueError with what to change."""
    size, dim, ties = cell.size_mm, len(cell.size_mm), len(AXES[crystal])
    if ties > dim:
        raise ValueError("a 3D crystal needs a unit cell with x, y and z in size_mm")
    most = 10 if dim == 2 else 4
    if max(size[:ties]) > most * min(size[:ties]) or max(size) > 10 * min(size):
        raise ValueError(f"the cell is too long: one period may be {most} times another, and one "
                         "side 10 times another at most")  # fmt: skip

    def medium(name: str) -> dict[str, Any]:
        if name == EMPTY:
            return {"kind": "void"}
        if name not in materials:
            raise ValueError(f"{name!r} is not in materials, which has {', '.join(materials)}")
        one = materials[name]
        return {"kind": one.__class__.__name__.lower(), "name": name, **one.model_dump()}

    parts = []
    for i, part in enumerate(cell.parts, 1):
        try:
            parts.append({**_shape(part, size, ties), "material": medium(part.material)})
        except ValueError as error:
            raise ValueError(f"part {i}: {error}") from None
    return {
        "cell_mm": size,
        "periodic": AXES[crystal],
        "background": medium(cell.background),
        "parts": parts,
    }


def _shape(part: Part, cell: list[float], ties: int) -> dict[str, Any]:
    """Its extent along x, y (and z) before a turn, its middle, and what else tells its shape."""
    dim, shape, size = len(cell), part.shape, list(part.size_mm)
    need, count = SHAPES.get(shape, (dim, dim - 2))
    if need != dim:
        raise ValueError(f"a {shape} is for a unit cell with {need} numbers in size_mm")
    if len(size) != count:
        raise ValueError(f"a {shape} has {count} numbers in size_mm here")
    if bool(part.points_mm) != (shape == "polygon"):
        raise ValueError("points_mm is for a polygon, and a polygon needs it")
    if part.turn_deg and shape not in ("rectangle", "box", "polygon"):
        raise ValueError(f"turn_deg is not for a {shape}")
    if shape in ("circle", "sphere"):
        size *= dim
    elif shape == "cylinder":
        size = [size[1] if axis == part.axis else size[0] for axis in "xyz"]
    elif shape == "polygon":
        x, y = zip(*part.points_mm, strict=True)
        _simple(part.points_mm)
        # As far from at_mm on both sides, which need not be the middle.
        size = [2 * max(map(abs, x)), 2 * max(map(abs, y)), *size]
    at = part.at_mm or [c / 2 for c in cell]
    if len(at) != dim:
        raise ValueError(f"at_mm has {dim} numbers here")
    at = [a % c if i < ties else a for i, (a, c) in enumerate(zip(at, cell, strict=True))]
    extent = size
    if shape == "polygon":
        extent = [max(x) - min(x), max(y) - min(y), *size[2:]]
    for i, axis in enumerate("xyz"[:ties]):
        if extent[i] > cell[i] * (1 + 1e-9):
            raise ValueError(f"it is longer than the cell along {axis}")
        along = shape == "cylinder" and axis == part.axis
        if shape in ("circle", "sphere", "cylinder") and not along and extent[i] >= cell[i]:
            raise ValueError("it just touches its copy in the next cell: make it smaller")
    if min(extent) < (0.02 if dim == 2 else 0.05) * max(cell[:ties]):
        raise ValueError("it is too thin for the cell")
    return {"shape": shape, "size_mm": size, "at_mm": at, "axis": part.axis,
            "turn_deg": part.turn_deg, "points_mm": part.points_mm}  # fmt: skip


def _simple(dots: list[list[float]]) -> None:
    """Raises if a polygon is flat or crosses itself."""

    def side(a: list[float], b: list[float], c: list[float]) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    n = len(dots)
    area = sum(side([0, 0], a, b) for a, b in zip(dots, [*dots[1:], dots[0]], strict=True))
    if n < 3 or abs(area) < 1e-9 * max(abs(x) for dot in dots for x in dot) ** 2:
        raise ValueError("a polygon needs three corners or more, not in one line")
    lines = [(dots[i], dots[(i + 1) % n]) for i in range(n)]
    for i in range(n):
        for j in range(i + 1, n):
            (a, b), (c, d) = lines[i], lines[j]
            if a == b or c == d:
                raise ValueError("two corners of the polygon are the same")
            crossed = side(a, b, c) * side(a, b, d) <= 0 and side(c, d, a) * side(c, d, b) <= 0
            if crossed and (j - i) % n not in (1, n - 1):
                raise ValueError("the polygon crosses itself: give its corners in order")


HOW_TO_READ = {
    "kind": "a crystal is 1D, 2D or 3D by the number of axes it repeats along, whatever the model",
    "wave_vector": "the place in the zone, named by its corners, which at_corners explains",
    "gaps_for_all_waves": "ranges in kHz without any wave, over the path and a grid of the zone, "
    "with the modes at both edges",
    "gaps_for_motion": "gaps for one kind of motion alone, with the modes at both edges; waves of "
    "the other kind may pass there. above_band counts only the bands of this kind",
    "complete_below_khz": "all waves up to here are found; nothing is known above",
    "bands": "the lowest and highest frequency of each band over all wave vectors",
    "at_corners": "the modes at the corners of the zone: Γ is k = 0 (all cells move alike), X is "
    "half a wave in a cell along x, Y along y, Z along z, M or S along x and y (M' with y turned "
    "round), U along x and z, T along y and z, R along all three",
    "k_over_edge": "the wave vector along x, y, z over the edge of the zone, pi / cell",
    "along_xyz": "parts of the motion energy along x, y and z. Along the wave vector: a pressure "
    "or stretching wave; across it: a shear, bending or twisting one",
    "energy_in_parts": "the share of the motion energy in each part, in the order given; the rest "
    "is in the background",
    "liveliest_part, it_shifts, it_turns": "the solid part with the most of it, by its number from "
    "1, and the shares of its own energy: moving as a whole, turning about its middle; what is "
    "left of 1 is changing shape",
    "least_over_most": "the least displacement over the most: 1 means all moves alike, 0 that some "
    "point stands still",
    "most_in, most_at_mm": "where the displacement is largest, from a corner of the cell; "
    "``part 2 on part 1`` is where they meet",
    "change_with_a_finer_mesh": "the largest relative change of a frequency when the mesh is made "
    "finer: the error of the numbers, without that of the material values",
}


def _assumed(case: dict[str, Any]) -> list[str]:
    """What the model takes for granted, in words an agent can hold against the real part."""
    cell, periodic = case["cell_mm"], case["periodic"]
    kinds = {m["kind"] for m in (case["background"], *(p["material"] for p in case["parts"]))}
    out = [f"the pattern repeats without end along {', '.join(periodic)}"]
    if len(cell) == 2:
        out.append("nothing changes along z, and the part is long along z (plane strain); waves "
                   "that run along z are left out")  # fmt: skip
    for axis, length in zip("xyz", cell, strict=False):
        if axis not in periodic:
            sides = {"solid": "free surfaces", "fluid": "rigid walls"}
            at = " and ".join(sides[k] for k in ("solid", "fluid") if k in kinds)
            out.append(f"the cell is {length:g} mm along {axis}, with {at} at its two sides, and "
                       "nothing around it")  # fmt: skip
    if "solid" in kinds:
        out.append("solids are linear elastic, the same in all directions, without damping, and "
                   "bonded where they meet")  # fmt: skip
    if "fluid" in kinds:
        out.append("fluids are at rest, without friction")
    if "void" in kinds:
        out.append("empty places have nothing in them, not even air")
    return out
