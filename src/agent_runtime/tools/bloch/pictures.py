"""The files of a solved crystal: report.json, modes.npz, bands.png and modes.png."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .crystal import corners
from .mesh import is_inside
from .waves import Cell

COLORS, INK, SOFT = ("#2a78d6", "#eb6834"), "#222222", "#666666"


def write(case: dict, solved: dict, out: Path) -> None:
    cell, on, path = solved["cell"], solved["on"], solved["path"]
    (out / "report.json").write_text(
        json.dumps({"case": case, **solved["report"]}, indent=1, ensure_ascii=False), "utf-8"
    )
    np.savez(
        out / "modes.npz", nodes_m=cell.nodes, elements=cell.cells, in_inclusion=cell.inside,
        k_per_m=path, frequency_hz=np.array([w["frequency"] for w in on]),
        family=np.array([w["family"] for w in on]), modes_at=np.array(solved["kept"]),
        modes_ux_uy_uz_p=np.array([on[i]["modes"] for i in solved["kept"]]),
    )  # fmt: skip
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    grey = dict.fromkeys(("axes.labelcolor", "xtick.color", "ytick.color"), SOFT)
    plt.rcParams.update({**grey, "text.color": INK, "axes.edgecolor": "#cccccc", "font.size": 11})
    _bands(plt, case, solved, out)
    _modes(plt, case, solved, out)


def _bands(plt, case: dict, solved: dict, out: Path) -> None:
    on, path, places, cell = solved["on"], solved["path"], solved["places"], solved["cell"]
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
    for i, one in enumerate(cell.families):
        n = int((family == i).sum(1).min())
        rows = [f[m == i][:n] for f, m in zip(khz, family, strict=True)]
        for j, line in enumerate(np.array(rows).T):
            label = f"motion {one.name}" if j == 0 else None
            ax.plot(s, line, color=COLORS[i], lw=1.8, label=label)
    for i in places:
        ax.axvline(s[i], color="#dddddd", lw=0.8, zorder=0)
    ax.set_xticks([s[i] for i in places], [name for name, _ in corners(case)], fontsize=13)
    ax.set(xlim=(0, s[-1]), ylim=(0, top), ylabel="frequency (kHz)", xlabel="wave vector")
    ax.spines[["top", "right"]].set_visible(False)
    if len(cell.families) > 1:
        ax.legend(loc="lower left", bbox_to_anchor=(0, 1), ncol=2, frameon=False)
    fig.savefig(out / "bands.png", dpi=130)


def _modes(plt, case: dict, solved: dict, out: Path) -> None:
    """The first modes at each corner of the zone: how far each point moves, on the moved shape."""
    on, cell, first = solved["on"], solved["cell"], {}
    for (name, _), i in zip(corners(case), solved["places"], strict=True):
        first.setdefault(name, i)
    wide, solid = min(case["bands"], 8), cell.dim == 3
    fig, axes = plt.subplots(
        len(first), wide, squeeze=False, layout="constrained",
        figsize=(1.75 * wide, 2.05 * len(first)), subplot_kw={"projection": "3d"} if solid else {},
    )  # fmt: skip
    draw = _Cube(case, cell) if solid else _Flat(case, cell)
    for (name, i), row in zip(first.items(), axes, strict=True):
        for j, ax in enumerate(row):
            hz = on[i]["frequency"][j]
            parts = cell.movement(on[i]["modes"][j].astype(complex), (2 * np.pi * hz) ** 2)
            if hz == 0:  # only the solid's part is known, and it moves as one with the fluid
                whole = parts[0][np.abs(parts[0]).sum(1).argmax()]
                whole = whole if whole.any() else np.eye(3)[0]
                parts = tuple(np.broadcast_to(whole, p.shape) for p in parts)
            every = np.concatenate(parts)
            turn = np.exp(-1j * np.angle(every.ravel()[np.abs(every).argmax()]))
            most = np.linalg.norm(every, axis=1).max() or 1
            draw(ax, *(p * turn / most for p in parts))
            color = COLORS[on[i]["family"][j]] if len(cell.families) > 1 else INK
            ax.set_title(f"{hz / 1e3:.4g} kHz", fontsize=9, color=color)
        if solid:
            row[0].text2D(-0.02, 0.5, name, transform=row[0].transAxes, fontsize=14)
        else:
            row[0].set_ylabel(name, rotation=0, labelpad=12, fontsize=14, color=INK)
    said = "How far each point moves (darker: more)"
    if solid:
        said += ". The front corner is cut away to show the inclusion"
    if len(cell.families) > 1:
        said += ". Blue number: motion in the plane; orange: along the rods"
    fig.suptitle(said, fontsize=10, color=SOFT)
    fig.savefig(out / "modes.png", dpi=130)


class _Flat:
    def __init__(self, case: dict, cell: Cell) -> None:
        self.mm, self.push, self.parts = cell.nodes * 1e3, 0.08 * min(case["cell_mm"]), []
        for which in (~cell.is_fluid, cell.is_fluid):
            t = cell.cells[which]
            pieces = ([0, 3, 5], [3, 1, 4], [5, 4, 2], [3, 4, 5])
            self.parts.append(np.vstack([t[:, p] for p in pieces]))

    def __call__(self, ax, *moves: np.ndarray) -> None:
        for t, move in zip(self.parts, moves, strict=True):
            if len(t):
                moved = self.mm + self.push * move.real[:, :2]
                far = np.minimum(np.linalg.norm(move, axis=1), 1)
                ax.tricontourf(*moved.T, t, far, levels=np.linspace(0, 1.001, 17), cmap="Blues")
        ax.set(aspect="equal", xticks=[], yticks=[])
        ax.spines[:].set_visible(False)


class _Cube:
    """The sides of the cell that are seen, with the front corner cut out to its middle."""

    def __init__(self, case: dict, cell: Cell, n: int = 26) -> None:
        from scipy.spatial import Delaunay, cKDTree

        self.box = np.array(case["cell_mm"], float)
        edges = np.linspace(0, 1, n + 1)
        a, b = (x.ravel() for x in np.meshgrid(edges[:-1], edges[:-1], indexing="ij"))
        step = 1 / n
        quads = []
        # Seen from (+x, -y, +z): in a mirrored y, the cut corner has all of x, y, z over 1/2.
        for axis in range(3):
            for at, cut in ((1.0, False), (0.5, True)):
                one = np.zeros((len(a), 4, 3))
                others = [i for i in range(3) if i != axis]
                for c, (da, db) in enumerate(((0, 0), (step, 0), (step, step), (0, step))):
                    one[:, c, axis], one[:, c, others[0]] = at, a + da
                    one[:, c, others[1]] = b + db
                middle = one.mean(1)[:, others]
                quads.append(one[(middle > 0.5).all(1) == cut])
        q = np.concatenate(quads)
        q[:, :, 1] = 1 - q[:, :, 1]
        centre = np.clip(q.mean(1), 1e-6, 1 - 1e-6) * self.box
        inside = is_inside(case, centre).astype(int)
        kinds = np.array([m["kind"] for m in cell.media])[inside]
        there = kinds != "void"
        self.quads, self.fluid = q[there] * self.box, (kinds == "fluid")[there]
        self.weights = []
        for which in (~cell.is_fluid, cell.is_fluid):
            nodes = np.unique(cell.cells[which])
            if not len(nodes):
                self.weights.append(None)
                continue
            own = cell.nodes[nodes] / cell.steps
            net = Delaunay(own)
            at = np.clip(self.quads.reshape(-1, 3) / self.box, 1e-7, 1 - 1e-7)
            found = net.find_simplex(at, tol=1e-6)
            turn = net.transform[found]
            part = np.einsum("nij,nj->ni", turn[:, :3], at - turn[:, 3])
            weight, near = np.c_[part, 1 - part.sum(1)], net.simplices[found]
            lost = (found < 0) | ~np.isfinite(weight).all(1)  # just outside: as the nearest node
            near[lost], weight[lost] = cKDTree(own).query(at[lost])[1][:, None], 0.25
            self.weights.append((nodes[near], weight))

    def __call__(self, ax, *moves: np.ndarray) -> None:
        from matplotlib import colormaps
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection

        values = np.zeros((*self.quads.shape,), complex)
        for on, held, move in zip((~self.fluid, self.fluid), self.weights, moves, strict=True):
            if held is not None:
                nodes, weight = held
                got = np.einsum("ni,nic->nc", weight, move[nodes])
                values[on] = got.reshape(values.shape)[on]
        far = np.minimum(np.linalg.norm(values, axis=2).mean(1), 1)
        moved = self.quads + 0.08 * self.box.min() * values.real
        faces = colormaps["Blues"](0.08 + 0.92 * far)
        ax.add_collection3d(Poly3DCollection(moved, facecolors=faces, edgecolors=faces, lw=0.2))
        ax.set(xlim=(0, self.box[0]), ylim=(0, self.box[1]), zlim=(0, self.box[2]))
        ax.set_box_aspect(tuple(self.box), zoom=1.05)  # it changes an array
        ax.view_init(24, -38)
        ax.set_axis_off()
