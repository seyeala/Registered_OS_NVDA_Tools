"""Phononic bands of a 2D crystal of two materials, by finite elements (ADR-0020).

Run by ``phononic.py`` with an outside Python that has numpy, scipy, gmsh and matplotlib; nothing
here is imported by the runtime. ``python phononic_solver.py CASE.json OUT_FOLDER``

The equation is that of linear elastic waves of one frequency w, K u = w^2 M u, on one cell of the
crystal with quadratic triangles, plane strain and waves that run across the rods. The cell's edges
are periodic with a phase shift: u(x + R) = exp(i k R) u(x) for a lattice step R and wave vector k.
That is put into the equations exactly, by a complex matrix P that writes every node through the
nodes left after the shift: P* K P v = w^2 P* M P v, one Hermitian eigenproblem for each k.

Two families do not mix: motion in the plane (ux, uy) and motion along the rods (uz). For each k the
lowest frequencies of both are found with their modes, and counted a second way: by Sylvester's law
the number of negative pivots of P* (K - s M) P is the number of modes below s, so a mode that the
eigenvalue solver left out does not stay unseen.
"""

from __future__ import annotations

import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

if __name__ in ("__main__", "__mp_main__"):  # one thread for each process
    for _name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ[_name] = "1"

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla

IN_PLANE, ALONG = 0, 1
FAMILIES = ("in the plane", "along the rods")
COARSE = 1 / 14  # the first size of an element, over the cell's shorter side
MESH_GOAL = 0.003  # a finer mesh may change a frequency by this part
MAX_NODES = 40000
MAX_MODE_BYTES = 150e6  # of the modes that are kept; those of the zone's corners always are


def lame(m: dict) -> tuple[float, float]:
    e, nu = m["E_GPa"] * 1e9, m["nu"]
    return e * nu / ((1 + nu) * (1 - 2 * nu)), e / (2 * (1 + nu))


def speeds(m: dict) -> tuple[float, float]:
    """Of pressure and shear waves, in m/s."""
    lam, mu = lame(m)
    return ((lam + 2 * mu) / m["density"]) ** 0.5, (mu / m["density"]) ** 0.5


# -- the mesh --------------------------------------------------------------------------------


def make_mesh(case: dict, h: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Nodes in m, triangles of six nodes, and for each whether it is in the inclusion.
    Opposite edges carry the same nodes. ``h`` is the size of an element over the cell's width;
    in a small rod, and between a rod and the edge near it, they are smaller."""
    import gmsh

    a, b = case["width_mm"], case["height_mm"]
    tall = b / a
    size = [s / a for s in case["size_mm"]]
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ, mesh = gmsh.model.occ, gmsh.model.mesh
        cell = occ.addRectangle(0, 0, 0, 1, tall)
        if case["shape"] == "circle":
            inside = occ.addDisk(0.5, tall / 2, 0, size[0] / 2, size[0] / 2)
        else:
            inside = occ.addRectangle(0.5 - size[0] / 2, tall / 2 - size[1] / 2, 0, *size)
        _, parts = occ.fragment([(2, cell)], [(2, inside)])
        occ.synchronize()
        rods = {tag for _, tag in parts[1]}

        def edge(axis: int, at: float) -> list[int]:
            low, high = [-1e-5, -1e-5, -1e-5], [1 + 1e-5, tall + 1e-5, 1e-5]
            low[axis], high[axis] = at - 1e-5, at + 1e-5
            tags = [t for _, t in gmsh.model.getEntitiesInBoundingBox(*low, *high, 1)]
            return sorted(tags, key=lambda t: occ.getCenterOfMass(1, t)[1 - axis])

        for axis, step in ((0, 1.0), (1, tall)):
            move = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
            move[4 * axis + 3] = step
            mesh.setPeriodic(1, edge(axis, step), edge(axis, 0), move)
        for name in ("ExtendFromBoundary", "FromPoints", "FromCurvature"):
            gmsh.option.setNumber(f"Mesh.MeshSize{name}", 0)
        edges = {*edge(0, 0), *edge(0, 1.0), *edge(1, 0), *edge(1, tall)}
        rim = [t for _, t in gmsh.model.getEntities(1) if t not in edges]
        field = mesh.field
        for i, lines in enumerate((rim, sorted(edges)), 1):
            field.add("Distance", i)
            field.setNumbers(i, "CurvesList", lines)
            field.setNumber(i, "Sampling", 200)
        scale = h / (COARSE * min(1, tall))  # both limits shrink with the mesh
        sizes = [f"{h}", f"{min(size) / 3 * scale}+0.4*F1"]
        if size[0] < 1 and size[1] < tall:
            sizes.append(f"(F1+F2)*{0.45 * scale}")
        field.add("MathEval", 3)
        text = sizes[0]
        for other in sizes[1:]:
            text = f"min({text},{other})"
        field.setString(3, "F", text)
        field.setAsBackgroundMesh(3)
        mesh.generate(2)
        mesh.setOrder(2)
        tags, xyz, _ = mesh.getNodes()
        place = np.zeros(int(tags.max()) + 1, int)
        place[tags.astype(int)] = np.arange(len(tags))
        triangles, material = [], []
        for _, surface in gmsh.model.getEntities(2):
            t = place[mesh.getElements(2, surface)[2][0].astype(int)].reshape(-1, 6)
            triangles.append(t)
            material.append(np.full(len(t), int(surface in rods)))
    finally:
        gmsh.finalize()
    used, t = np.unique(np.vstack(triangles), return_inverse=True)
    nodes = xyz.reshape(-1, 3)[used, :2] * a / 1e3
    return nodes, t.reshape(-1, 6), np.concatenate(material)


# -- the matrices ----------------------------------------------------------------------------

# Six points in a triangle, exact for polynomials of degree 4.
_A, _B = 0.445948490915965, 0.091576213509771
_WA, _WB = 0.223381589678011 / 2, 0.109951743655322 / 2
POINTS = [(p, p, w) for p, w in ((_A, _WA), (_B, _WB))]
POINTS += [(1 - 2 * p, p, w) for p, w in ((_A, _WA), (_B, _WB))]
POINTS += [(p, 1 - 2 * p, w) for p, w in ((_A, _WA), (_B, _WB))]


def _shapes(x: float, y: float) -> tuple[np.ndarray, np.ndarray]:
    z = 1 - x - y
    n = [z * (2 * z - 1), x * (2 * x - 1), y * (2 * y - 1), 4 * z * x, 4 * x * y, 4 * y * z]
    d = [
        [1 - 4 * z, 1 - 4 * z], [4 * x - 1, 0], [0, 4 * y - 1],
        [4 * (z - x), -4 * x], [4 * y, 4 * x], [-4 * y, 4 * (z - y)],
    ]  # fmt: skip
    return np.array(n), np.array(d, float)


def _assemble(parts: np.ndarray, places: np.ndarray, size: int) -> sp.csr_matrix:
    wide = places.shape[1]
    rows, columns = np.repeat(places, wide, 1).ravel(), np.tile(places, (1, wide)).ravel()
    return sp.csr_matrix((parts.ravel(), (rows, columns)), (size, size))


class Cell:
    """One cell of the crystal: its matrices, and its waves for a wave vector."""

    def __init__(self, case: dict, h: float) -> None:
        self.nodes, self.triangles, self.material = make_mesh(case, h)
        self.steps = np.array([case["width_mm"], case["height_mm"]]) / 1e3
        both = (case["matrix"], case["inclusion"])
        lam, mu = np.array([lame(m) for m in both])[self.material].T
        rho = np.array([m["density"] for m in both])[self.material]
        count, t = len(self.nodes), self.triangles
        plane, along, mass = np.zeros((len(t), 12, 12)), 0.0, 0.0
        for x, y, w in POINTS:
            n, d = _shapes(x, y)
            jac = np.einsum("eni,nj->eij", self.nodes[t], d)
            grad = np.einsum("nj,eji->eni", d, np.linalg.inv(jac))
            v = (w * np.abs(np.linalg.det(jac)))[:, None, None]
            dot = v * mu[:, None, None] * np.einsum("eni,emi->enm", grad, grad)
            along, mass = along + dot, mass + v * rho[:, None, None] * np.outer(n, n)
            for i in range(2):
                for j in range(2):
                    gi, gj = grad[:, :, i], grad[:, :, j]
                    plane[:, i::2, j::2] += v * (
                        lam[:, None, None] * np.einsum("en,em->enm", gi, gj)
                        + mu[:, None, None] * np.einsum("en,em->enm", gj, gi)
                    ) + (dot if i == j else 0)
        m = _assemble(mass, t, count)
        pairs = np.stack([2 * t, 2 * t + 1], 2).reshape(len(t), 12)
        self.stiff = (_assemble(plane, pairs, 2 * count), _assemble(along, t, count))
        self.mass = (sp.kron(m, sp.eye(2)).tocsr(), m)
        inner = self.material == 1
        rod = _assemble(mass[inner], t[inner], count)
        centre = self.nodes - self.steps / 2
        rigid = np.zeros((3, count, 3))  # the rod shifts along x or y, or turns
        rigid[0, :, 0] = rigid[1, :, 1] = 1
        rigid[2, :, 0], rigid[2, :, 1] = -centre[:, 1], centre[:, 0]
        self.mass_of_rod, self.rigid = rod, rigid
        # A node on the right or upper edge is one on the left or lower edge, a step further.
        at = self.nodes / self.steps
        self.shift = (at > 1 - 1e-7).astype(int)
        base = np.round(at - self.shift, 7) + 0.0
        first = {tuple(p): i for i, p in enumerate(base) if not self.shift[i].any()}
        own = np.array([first[tuple(p)] for p in base])  # a missing partner is a KeyError
        self.free, self.column = np.unique(own, return_inverse=True)
        slow = min(speeds(m)[1] for m in both)
        self.low = -((0.3 * slow / self.steps.max()) ** 2)  # a shift below every w^2

    def phase(self, k: np.ndarray, family: int) -> sp.csr_matrix:
        """P: every node through the free ones, with the phase shift exp(i k R)."""
        turn = np.exp(1j * (self.shift @ (k * self.steps)))
        shape = (len(self.nodes), len(self.free))
        p = sp.csr_matrix((turn, (np.arange(len(turn)), self.column)), shape)
        return sp.kron(p, sp.eye(2)).tocsr() if family == IN_PLANE else p

    def waves(self, k: np.ndarray, family: int, count: int) -> tuple[np.ndarray, np.ndarray, float]:
        """The ``count`` lowest frequencies in Hz, their modes at all nodes (three components),
        and the largest residual. Raises if a mode is missing."""
        p = self.phase(np.asarray(k, float), family)
        stiff = (p.conj().T @ self.stiff[family] @ p).tocsc()
        mass = (p.conj().T @ self.mass[family] @ p).tocsc()
        more = 6
        while True:
            ask = min(count + more, stiff.shape[0] - 2)
            values, v = sla.eigsh(stiff, ask, mass, sigma=self.low, which="LM")
            order = np.argsort(values)
            values, v = values[order], v[:, order]
            # Count at a place where the frequencies leave room.
            room = np.diff(values[count - 1 :]) > 1e-5 * np.abs(values[count:])
            if room.any():
                at = count + int(np.argmax(room))
                between = (values[at - 1] + values[at]) / 2
                if _below(stiff, mass, between) == at:
                    break
            if ask < count + more or more > 60:
                raise RuntimeError(f"the count of modes does not agree at k = {k}")
            more *= 3
        values, v = values[:count], v[:, :count]
        left = stiff @ v - (mass @ v) * values
        scale = np.linalg.norm(mass @ v, axis=0) * (np.abs(values) - self.low)
        full = p @ v
        modes = np.zeros((count, len(self.nodes), 3), complex)
        if family == IN_PLANE:
            modes[:, :, :2] = full.T.reshape(count, -1, 2)
        else:
            modes[:, :, 2] = full.T
        frequency = np.sqrt(np.maximum(values, 0)) / (2 * np.pi)
        return frequency, modes, float((np.linalg.norm(left, axis=0) / scale).max())

    def describe(self, modes: np.ndarray) -> np.ndarray:
        """For each mode, parts of 1: the motion energy that is in the rod; and of the rod's own
        energy, what is a shift of the whole rod, and what is a turn about its axis."""

        def product(a: np.ndarray, b: np.ndarray, mass: sp.csr_matrix) -> complex:
            return sum(np.vdot(a[:, i], mass @ b[:, i]) for i in range(3))

        rows = []
        along = np.zeros((len(self.nodes), 3))
        along[:, 2] = 1
        ways = [*self.rigid[:2], along, self.rigid[2]]
        weights = [product(w, w, self.mass_of_rod).real for w in ways]
        for mode in modes:
            rod = product(mode, mode, self.mass_of_rod).real
            part = [abs(product(w, mode, self.mass_of_rod)) ** 2 / size / max(rod, 1e-300)
                    for w, size in zip(ways, weights, strict=True)]  # fmt: skip
            whole = product(mode, mode, self.mass[ALONG]).real
            rows.append((rod / whole, sum(part[:3]), part[3]))
        return np.array(rows)

    def all_waves(self, k: np.ndarray, count: int) -> dict:
        """The ``count`` lowest of both families together."""
        found = [self.waves(k, family, count) for family in (IN_PLANE, ALONG)]
        frequency = np.concatenate([f for f, _, _ in found])
        order = np.argsort(frequency, kind="stable")[:count]
        modes = np.concatenate([m for _, m, _ in found])[order]
        return {
            "frequency": frequency[order],
            "family": np.repeat([IN_PLANE, ALONG], count)[order],
            "rod": self.describe(modes),
            "modes": modes.astype(np.complex64),
            "residual": max(r for _, _, r in found),
        }


def _below(stiff: sp.csc_matrix, mass: sp.csc_matrix, at: float) -> int:
    """How many eigenvalues are below ``at``: the negative pivots of K - at M."""
    lu = sla.splu(
        (stiff - at * mass).tocsc(), permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0,
        options={"SymmetricMode": True},
    )  # fmt: skip
    if not np.array_equal(lu.perm_r, lu.perm_c):
        return -1  # rows were exchanged, so the signs say nothing
    return int((lu.U.diagonal().real < 0).sum())


# -- a whole crystal -------------------------------------------------------------------------


def corners(case: dict) -> list[tuple[str, np.ndarray]]:
    x, y = np.pi / (case["width_mm"] / 1e3), np.pi / (case["height_mm"] / 1e3)
    points = {"Γ": (0, 0), "X": (x, 0), "M": (x, y), "Y": (0, y)}
    names = ("Γ", "X", "M", "Γ") if _square(case) else ("Γ", "X", "M", "Y", "Γ")
    return [(name, np.array(points[name], float)) for name in names]


def _square(case: dict) -> bool:
    return case["width_mm"] == case["height_mm"] and case["size_mm"][0] == case["size_mm"][1]


def gaps(bands: np.ndarray) -> list[dict]:
    """Ranges with no wave for any k in ``bands`` (k by band), 0.2 percent wide or more."""
    top, bottom = bands.max(0)[:-1], bands.min(0)[1:]
    return [
        {"from_khz": round(a / 1e3, 3), "to_khz": round(b / 1e3, 3), "above_band": i + 1}
        for i, (a, b) in enumerate(zip(top, bottom, strict=True))
        if b - a > 0.002 * b
    ]


_cell: Cell


def _start(cell: Cell) -> None:
    global _cell
    _cell = cell


def _one(job: tuple[np.ndarray, int, bool]) -> dict:
    k, count, keep = job
    found = _cell.all_waves(k, count)
    if not keep:
        del found["modes"]
    return found


def _wave(found: dict, band: int) -> dict:
    """One mode in numbers, for a reader who cannot see the pictures."""
    inside, shifts, turns = (round(float(x), 2) for x in found["rod"][band])
    return {
        "khz": round(float(found["frequency"][band]) / 1e3, 3),
        "motion": FAMILIES[found["family"][band]],
        "energy_in_rod": inside,
        "rod_shifts": shifts,
        "rod_turns": turns,
    }


def _with_edges(found: list[dict], at: np.ndarray, case: dict, rows: list[dict]) -> list[dict]:
    """To each gap, the mode right below it and the one right above it, and where they are."""
    bands = np.array([f["frequency"] for f in found])
    edge = np.pi * 1e3 / np.array([case["width_mm"], case["height_mm"]])
    out = []
    for row in rows:
        n = row["above_band"]
        low, high = int(bands[:, n - 1].argmax()), int(bands[:, n].argmin())
        sides = {
            side: {"k_over_edge": [round(float(x), 3) for x in at[i] / edge], **_wave(found[i], b)}
            for side, i, b in (("mode_below", low, n - 1), ("mode_above", high, n))
        }
        out.append({**row, **sides})
    return out


def solve(case: dict, workers: int = 4) -> dict:
    count, marks = case["bands"], corners(case)
    # Refine until a finer mesh no longer changes the frequencies at two corners of the zone.
    probe = [marks[1][1], marks[2][1]]
    h = COARSE * min(1, case["height_mm"] / case["width_mm"])
    cell = Cell(case, h)
    old = np.array([cell.all_waves(k, count)["frequency"] for k in probe])
    while True:
        finer = Cell(case, h * 0.65)
        new = np.array([finer.all_waves(k, count)["frequency"] for k in probe])
        change = float((np.abs(new - old) / new).max())
        if change <= MESH_GOAL or len(finer.nodes) > MAX_NODES:
            break
        cell, old, h = finer, new, h * 0.65
    path, places = [], [0]
    for (_, a), (_, b) in zip(marks, marks[1:], strict=False):
        length = np.linalg.norm(b - a) * case["width_mm"] / 1e3 / np.pi
        steps = int(np.clip(round(20 * length), 8, 40))
        path += [a + (b - a) * i / steps for i in range(steps)]
        places.append(len(path))
    path = np.array([*path, marks[-1][1]])
    # The shapes are symmetric, so a quarter of the zone (an eighth for a square) holds them all.
    grid = [
        marks[2][1] * (i / 8, j / 8) for i in range(9) for j in range(9)
        if not _square(case) or j <= i
    ]  # fmt: skip
    # The corners' modes are kept, and as many of the others as fit, evenly along the path.
    one = count * len(cell.nodes) * 24
    every = max(1, int(np.ceil(len(path) * one / MAX_MODE_BYTES)))
    kept = [i for i in range(len(path)) if i % every == 0 or i in places]
    jobs = [(k, count, i in kept) for i, k in enumerate(path)] + [(k, count, False) for k in grid]
    with ProcessPoolExecutor(workers, initializer=_start, initargs=(cell,)) as pool:
        found = list(pool.map(_one, jobs, chunksize=2))
    on, everywhere = found[: len(path)], np.array([f["frequency"] for f in found])
    family = np.array([f["family"] for f in found])
    single = {}
    for i, name in enumerate(FAMILIES):
        n = int((family == i).sum(1).min())
        rows = [f[m == i][:n] for f, m in zip(everywhere, family, strict=True)]
        single[name] = gaps(np.array(rows)) if n > 1 else []
    report = {
        "waves_solved": int(everywhere.size),
        "wave_vectors": {"solved": len(found), "on_the_path": len(path), "modes_saved": len(kept)},
        "gaps_for_all_waves": _with_edges(
            found, np.array([*path, *grid]), case, gaps(everywhere)
        ),
        "gaps_for_motion": single,
        "complete_below_khz": round(float(everywhere[:, -1].min()) / 1e3, 3),
        "at_corners": {
            name: [
                _wave(on[i], band) for band in range(count)
            ]
            for (name, _), i in list(zip(marks, places, strict=True))[:-1]
        },
        "checks": {
            "modes_missing": 0,  # else Cell.waves had raised
            "largest_residual": float(f"{max(f['residual'] for f in found):.1e}"),
            "change_with_a_finer_mesh": float(f"{change:.1e}"),
            "mesh_nodes": len(cell.nodes),
        },
    }
    if change > MESH_GOAL:
        report["warnings"] = ["the upper frequencies still change with the mesh: ask fewer bands"]
    return {"report": report, "cell": cell, "path": path, "places": places, "on": on,
            "kept": kept}  # fmt: skip


# -- files -----------------------------------------------------------------------------------


def write(case: dict, solved: dict, out: Path) -> None:
    cell, on, path = solved["cell"], solved["on"], solved["path"]
    (out / "report.json").write_text(
        json.dumps({"case": case, **solved["report"]}, indent=1, ensure_ascii=False), "utf-8"
    )
    np.savez(
        out / "modes.npz", nodes_m=cell.nodes, triangles=cell.triangles, material=cell.material,
        k_per_m=path, frequency_hz=np.array([w["frequency"] for w in on]),
        family=np.array([w["family"] for w in on]), modes_at=np.array(solved["kept"]),
        modes=np.array([on[i]["modes"] for i in solved["kept"]]),
    )  # fmt: skip
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ink, soft, colors = "#222222", "#666666", ("#2a78d6", "#eb6834")
    grey = dict.fromkeys(("axes.labelcolor", "xtick.color", "ytick.color"), soft)
    plt.rcParams.update({**grey, "text.color": ink, "axes.edgecolor": "#cccccc", "font.size": 11})
    marks, places = corners(case), solved["places"]
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    fig, ax = plt.subplots(figsize=(8, 6.4), layout="constrained")
    khz = np.array([w["frequency"] for w in on]) / 1e3
    top = khz[:, -1].min()
    for gap in solved["report"]["gaps_for_all_waves"]:
        a, b = gap["from_khz"], gap["to_khz"]
        ax.axhspan(a, b, color="#e9e9e7", lw=0)
        if b - a > 0.05 * top:
            ax.text(s[-1] / 2, (a + b) / 2, f"no waves: {a:.4g} to {b:.4g} kHz", ha="center",
                    va="center", weight="bold")  # fmt: skip
    family = np.array([w["family"] for w in on])
    for i, name in enumerate(FAMILIES):
        n = int((family == i).sum(1).min())
        rows = [f[m == i][:n] for f, m in zip(khz, family, strict=True)]
        for j, line in enumerate(np.array(rows).T):
            ax.plot(s, line, color=colors[i], lw=1.8, label=f"motion {name}" if j == 0 else None)
    for i in places:
        ax.axvline(s[i], color="#dddddd", lw=0.8, zorder=0)
    ax.set_xticks([s[i] for i in places], [name for name, _ in marks], fontsize=13)
    ax.set(xlim=(0, s[-1]), ylim=(0, top), ylabel="frequency (kHz)", xlabel="wave vector")
    ax.spines[["top", "right"]].set_visible(False)
    ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncol=2, frameon=False)
    fig.savefig(out / "bands.png", dpi=130)

    # The first modes at each corner of the zone: how far each point moves, on the moved shape.
    shown, wide = list(zip(marks, places, strict=True))[:-1], min(case["bands"], 8)
    fig, axes = plt.subplots(len(shown), wide, squeeze=False, layout="constrained",
                             figsize=(1.75 * wide, 2.05 * len(shown)))  # fmt: skip
    mm, t = cell.nodes * 1e3, cell.triangles
    small = np.vstack([t[:, [0, 3, 5]], t[:, [3, 1, 4]], t[:, [5, 4, 2]], t[:, [3, 4, 5]]])
    for (name, _), i, row in zip(*zip(*shown, strict=True), axes, strict=True):
        for j, ax in enumerate(row):
            mode = on[i]["modes"][j]
            mode = mode * np.exp(-1j * np.angle(mode.ravel()[np.abs(mode).argmax()]))
            far = np.linalg.norm(mode, axis=1)
            moved = mm + 0.08 * case["width_mm"] * mode.real[:, :2] / far.max()
            ax.tricontourf(*moved.T, small, far / far.max(), levels=np.linspace(0, 1.001, 17),
                           cmap="Blues")  # fmt: skip
            ax.set(aspect="equal", xticks=[], yticks=[])
            ax.spines[:].set_visible(False)
            ax.set_title(f"{round(on[i]['frequency'][j] / 1e3, 3):.4g} kHz", fontsize=9,
                         color=colors[on[i]["family"][j]])  # fmt: skip
        row[0].set_ylabel(name, rotation=0, labelpad=12, fontsize=14, color=ink)
    fig.suptitle("How far each point moves (darker: more). Blue number: motion in the plane; "
                 "orange: along the rods", fontsize=10, color=soft)  # fmt: skip
    fig.savefig(out / "modes.png", dpi=130)


if __name__ == "__main__":
    job = json.loads(Path(sys.argv[1]).read_text("utf-8"))
    write(job, solve(job, min(4, os.cpu_count() or 1)), Path(sys.argv[2]))
