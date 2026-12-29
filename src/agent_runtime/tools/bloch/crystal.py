"""A whole band structure: the wave vectors, the gaps and the checks."""

from __future__ import annotations

import json
from concurrent.futures import ProcessPoolExecutor
from functools import lru_cache
from itertools import pairwise, permutations, product

import numpy as np

from .mesh import COARSE, owner, span
from .waves import Cell

# For 2D and 3D models: the change of a frequency a finer mesh may make, how much finer it is, the
# most nodes, the wave vectors on a line as long as the first side of the zone, and the grid inside.
GOAL, FINER, MAX_NODES = {2: 0.003, 3: 0.01}, {2: 0.65, 3: 0.75}, {2: 40000, 3: 6000}
LINE, GRID = {2: (20, 8, 40), 3: (6, 4, 10)}, {2: 8, 3: 4}
MORE = {1: 2.5, 2: 1.4, 3: 1}  # for a 3D model that is periodic along fewer axes
MAX_MODE_BYTES = 150e6
MOST_GRID = 150  # wave vectors inside the zone; else the grid is made coarser


def symmetries(case: dict) -> list[np.ndarray]:
    """The turns and mirrors, as matrices for the periodic axes, that leave the crystal as it is, if
    need be with a shift; and each with k to -k, which never changes a frequency."""
    return [np.array(g) for g in _symmetries(json.dumps(case, sort_keys=True))]


@lru_cache(maxsize=4)
def _symmetries(text: str) -> list[list]:
    case = json.loads(text)
    cell, ties = np.array(case["cell_mm"], float), len(case["periodic"])
    dim, parts = len(cell), case["parts"]
    media = [json.dumps(m) for m in (case["background"], *(p["material"] for p in parts))]
    medium = np.array([media.index(m) for m in media])
    points = np.random.default_rng(0).uniform(-0.5, 0.5, (20000, dim)) * cell
    there = medium[owner(case, points + cell / 2)]
    middles = [np.array(p["at_mm"]) - cell / 2 for p in parts]

    def same(g: np.ndarray, shift: np.ndarray) -> bool:
        for some in (slice(200), slice(None)):  # most fail at once
            x = (points[some] @ g.T + shift) / cell + 0.5
            x[:, :ties] %= 1
            if not np.array_equal(medium[owner(case, x * cell)], there[some]):
                return False
        return True

    def kept(g: np.ndarray) -> bool:
        if not np.allclose(np.abs(g) @ cell, cell):
            return False
        shifts = [np.zeros(dim), *(m - g @ middles[0] for m in middles)]
        return any(same(g, s) for s in shifts if np.allclose(s[ties:], 0))

    out = {}
    for order in permutations(range(ties)):
        for signs in product((1, -1), repeat=dim):
            g = np.zeros((dim, dim))
            g[[*order, *range(ties, dim)], range(dim)] = signs
            key = tuple(map(tuple, g[:ties, :ties].astype(int).tolist()))
            if key not in out and kept(g):
                for sign in (1, -1):
                    out[tuple(tuple(sign * x for x in row) for row in key)] = True
    return [list(map(list, key)) for key in out]


def _alike(case: dict, a: tuple, b: tuple) -> bool:
    """Whether waves along two directions have the same frequencies."""
    return any(np.array_equal(g @ a, b) for g in symmetries(case))


def corners(case: dict) -> list[tuple[str, np.ndarray]]:
    """The way between the corners of the zone, which has the edges of all its symmetric parts."""
    edge = np.pi * 1e3 / np.array(case["cell_mm"])
    ties, more = len(case["periodic"]), (0,) * (len(edge) - len(case["periodic"]))
    if ties == 1:
        return [("Γ", 0 * edge), ("X", edge * (1, *more))]
    x, y, z = np.eye(3, dtype=int)[:, :ties]
    if ties == 2:
        names = ["Γ", "X", "M", "Γ"] if _alike(case, x, y) else ["Γ", "X", "M", "Y", "Γ"]
        if not _alike(case, (1, 1), (1, -1)):  # the two diagonals differ
            names.append("M'")
        at = {"Γ": (0, 0), "X": (1, 0), "M": (1, 1), "Y": (0, 1), "M'": (1, -1)}
        at = {name: (*place, *more) for name, place in at.items()}
    elif _alike(case, x, y) and _alike(case, y, z):
        names = ["Γ", "X", "M", "Γ", "R", "X"]
        at = {"Γ": (0, 0, 0), "X": (1, 0, 0), "M": (1, 1, 0), "R": (1, 1, 1)}
    else:
        names = ["Γ", "X", "S", "Y", "Γ", "Z", "U", "R", "T", "Z"]
        at = {"Γ": (0, 0, 0), "X": (1, 0, 0), "S": (1, 1, 0), "Y": (0, 1, 0), "Z": (0, 0, 1),
              "U": (1, 0, 1), "R": (1, 1, 1), "T": (0, 1, 1)}  # fmt: skip
        if _alike(case, x, y):  # X and Y are the same, and so are U and T
            names = ["Γ", "X", "S", "Γ", "Z", "U", "R", "Z"]
    return [(name, edge * at[name]) for name in names]


def inner(case: dict) -> list[np.ndarray]:
    """A grid over the zone, with one wave vector of all that are alike by symmetry."""
    edge = np.pi * 1e3 / np.array(case["cell_mm"])
    dim, ties = len(edge), len(case["periodic"])
    if ties == 1:
        return []  # the way from Γ to X is all there is
    every = np.array(symmetries(case))
    for n in range(GRID[dim], 0, -1):
        grid = np.array(list(product(range(n, -n, -1), repeat=ties)))
        first = {}
        for at in grid:
            same = every @ at
            same = np.where(same == -n, n, same)  # one side of the zone is the other
            first[max(map(tuple, same.tolist()))] = True
        if len(first) <= MOST_GRID:
            break
    return [edge * (*at, *[0] * (dim - ties)) / n for at in first]


def gaps(bands: np.ndarray) -> list[dict]:
    """Ranges with no wave for any k in ``bands`` (k by band), 0.2 percent wide or more."""
    top, bottom = bands.max(0)[:-1], bands.min(0)[1:]
    return [
        {"from_khz": khz(a), "to_khz": khz(b), "above_band": i + 1}
        for i, (a, b) in enumerate(zip(top, bottom, strict=True))
        if b - a > 0.002 * b
    ]


def khz(hz: float) -> float:
    return float(f"{hz / 1e3:.6g}")


_cell: Cell


def _start(cell: Cell) -> None:
    global _cell
    _cell = cell


def _one(job: tuple[np.ndarray, int, bool]) -> dict:
    k, count, keep = job
    found = _cell.waves(k, count)
    if not keep:
        del found["modes"]
    return found


def _wave(cell: Cell, found: dict, band: int) -> dict:
    """One mode in numbers, for a reader who cannot see the pictures."""
    said, look = found["said"][band], found["plot"][band]
    out = {
        "khz": khz(found["frequency"][band]),
        "motion": cell.families[found["family"][band]].name,
        "along_xyz": [round(float(x), 2) for x in look["along"]],
        "least_over_most": round(look["least"], 2),
        "most_in": look["in"],
        "most_at_mm": look["at_mm"],
    }
    if len(said) > 1:
        out["energy_in_parts"] = [round(float(x), 2) for x in said[1:, 0]]
        solid = [i for i, m in enumerate(cell.media) if i and m["kind"] == "solid"]
        if solid:  # of the solid part that moves most
            one = max(solid, key=lambda i: said[i, 0])
            shifts, turns = (round(float(x), 2) for x in said[one, 1:])
            out |= {"liveliest_part": one, "it_shifts": shifts, "it_turns": turns}
    return out


def _table(rows: list[dict]) -> dict:
    """Rows of the same keys, with these said once."""
    return {"columns": list(rows[0]), "rows": [list(row.values()) for row in rows]}


def where(marks: list[tuple[str, np.ndarray]], k: np.ndarray) -> str:
    """A wave vector in words: a corner of the zone, a part of the way between two, or neither."""
    for name, mark in marks:
        if np.allclose(k, mark, atol=1e-6 * np.pi, rtol=1e-6):
            return name
    for (a, start), (b, end) in pairwise(marks):
        way = end - start
        part = float((k - start) @ way / (way @ way))
        if 0 < part < 1 and np.allclose(k, start + part * way, rtol=1e-6):
            return f"between {a} and {b}, {part:.0%} of the way"
    return "inside the zone, not on a line between corners"


def _with_edges(
    marks: list, cell: Cell, found: list[dict], at: np.ndarray, which: np.ndarray
) -> list[dict]:
    """The gaps between some bands, given by their numbers at each k. To each gap, the mode right
    below it and the one right above it, and where they are."""
    bands = np.array([f["frequency"][some] for f, some in zip(found, which, strict=True)])
    rows = gaps(bands)
    out = []
    for row in rows:
        n = row["above_band"]
        low, high = int(bands[:, n - 1].argmax()), int(bands[:, n].argmin())
        sides = {
            side: {
                "wave_vector": where(marks, at[i]),
                "k_over_edge": [round(float(x), 3) for x in at[i] * cell.steps / np.pi],
                **_wave(cell, found[i], int(which[i, band])),
            }
            for side, i, band in (("mode_below", low, n - 1), ("mode_above", high, n))
        }
        out.append({**row, **sides})
    return out


def _probe(job: tuple[Cell, np.ndarray, int]) -> np.ndarray:
    cell, k, count = job
    return cell.waves(k, count)["frequency"]


def fine_enough(case: dict, workers: int) -> tuple[Cell, float]:
    """A cell whose frequencies a finer mesh hardly changes, at two corners of the zone."""
    dim, count = len(case["cell_mm"]), case["bands"]
    marks = dict(corners(case))
    ties = len(case["periodic"])
    probe = [marks["X"], [marks["X"] / 2, marks.get("M"), marks.get("R")][ties - 1]]
    h = COARSE[dim] * span(case) / case["cell_mm"][0]
    cell, old = None, None
    with ProcessPoolExecutor(min(workers, 2)) as pool:
        while True:
            try:
                finer = Cell(case, h)
                new = np.array(list(pool.map(_probe, [(finer, k, count) for k in probe])))
            except RuntimeError:  # too coarse to work with
                if h < 0.02:
                    raise
                h *= FINER[dim]
                continue
            if cell is not None:
                change = float((np.abs(new - old) / new).max())
                if change <= GOAL[dim]:
                    return cell, change
                if len(finer.nodes) > MAX_NODES[dim]:
                    return finer, change
            cell, old, h = finer, new, h * FINER[dim]


def solve(case: dict, workers: int = 4) -> dict:
    count, marks, dim = case["bands"], corners(case), len(case["cell_mm"])
    cell, change = fine_enough(case, workers)
    path, places = [], [0]
    per, least, most = LINE[dim]
    if dim == 3:
        per, most = per * MORE[len(case["periodic"])], 20
    for (_, a), (_, b) in zip(marks, marks[1:], strict=False):
        length = np.linalg.norm(b - a) * cell.steps[0] / np.pi
        steps = int(np.clip(round(per * length), least, most))
        path += [a + (b - a) * i / steps for i in range(steps)]
        places.append(len(path))
    path = np.array([*path, marks[-1][1]])
    # The corners' modes are kept, and as many of the others as fit, evenly along the path.
    grid, one = inner(case), count * len(cell.nodes) * 32
    every = max(1, int(np.ceil(len(path) * one / MAX_MODE_BYTES)))
    kept = [i for i in range(len(path)) if i % every == 0 or i in places]
    jobs = [(k, count, i in kept) for i, k in enumerate(path)] + [(k, count, False) for k in grid]
    with ProcessPoolExecutor(workers, initializer=_start, initargs=(cell,)) as pool:
        found = list(pool.map(_one, jobs))
    on, everywhere = found[: len(path)], np.array([f["frequency"] for f in found])
    family = np.array([f["family"] for f in found])
    every, single = np.array([*path, *grid]), {}
    for i, f in enumerate(cell.families):
        n = int((family == i).sum(1).min())
        which = np.array([np.flatnonzero(m == i)[:n] for m in family])
        single[f.name] = _with_edges(marks, cell, found, every, which) if n > 1 else []
    corner = {}
    for (name, _), i in zip(marks, places, strict=True):
        corner.setdefault(name, [_wave(cell, on[i], band) for band in range(count)])
    report = {
        "waves_solved": int(everywhere.size),
        "wave_vectors": {"solved": len(found), "on_the_path": len(path), "modes_saved": len(kept)},
        "gaps_for_all_waves": _with_edges(
            marks, cell, found, every, np.tile(np.arange(count), (len(found), 1))
        ),
        **({"gaps_for_motion": single} if len(single) > 1 else {}),
        "complete_below_khz": khz(everywhere[:, -1].min()),
        "bands": _table(
            [
                {"band": i + 1, "from_khz": khz(low), "to_khz": khz(high)}
                for i, (low, high) in enumerate(
                    zip(everywhere.min(0), everywhere.max(0), strict=True)
                )
            ]
        ),
        "at_corners": {name: _table(rows) for name, rows in corner.items()},
        "checks": {
            "modes_missing": 0,  # else Cell.waves had raised
            "largest_residual": float(f"{max(f['residual'] for f in found):.1e}"),
            "change_with_a_finer_mesh": float(f"{change:.1e}"),
            "mesh_nodes": len(cell.nodes),
        },
    }  # fmt: skip
    if change > GOAL[dim]:
        report["warnings"] = ["the upper frequencies still change with the mesh: ask fewer bands"]
    return {"report": report, "cell": cell, "path": path, "places": places, "on": on,
            "kept": kept}  # fmt: skip
