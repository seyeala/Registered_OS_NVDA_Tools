"""The files of a solved crystal: report.json, modes.npz, bands.png and modes.png."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .crystal import corners
from .mesh import level, owner, pieces
from .waves import FACES, Cell

HEAT = "turbo"  # from blue, the least, over green and yellow to red, the most
COLORS, INK, SOFT = ("#2a78d6", "#eb6834"), "#222222", "#666666"


def write(case: dict, solved: dict, out: Path) -> None:
    cell, on, path = solved["cell"], solved["on"], solved["path"]
    (out / "report.json").write_text(
        json.dumps({"case": case, **solved["report"]}, indent=1, ensure_ascii=False), "utf-8"
    )
    np.savez(
        out / "modes.npz", nodes_m=cell.nodes, elements=cell.cells, part=cell.inside,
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
        figsize=(1.75 * wide + 0.8, 2.25 * len(first) + 0.3),
        subplot_kw={"projection": "3d"} if solid else {},
    )  # fmt: skip
    draw = _Cube(cell.case, cell) if solid else _Flat(cell.case, cell)
    for (name, i), row in zip(first.items(), axes, strict=True):
        for j, ax in enumerate(row):
            hz = on[i]["frequency"][j]
            parts = cell.movement(on[i]["modes"][j].astype(complex), on[i]["square"][j])
            every = np.concatenate(parts)
            turn = np.exp(-1j * np.angle(every.ravel()[np.abs(every).argmax()]))
            most = np.linalg.norm(every, axis=1).max() or 1
            least = on[i]["plot"][j]["least"]
            draw(ax, least, *(p * turn / most for p in parts))
            color = COLORS[on[i]["family"][j]] if len(cell.families) > 1 else INK
            ax.set_title(f"{hz / 1e3:.4g} kHz\n", fontsize=9, color=color)
            ax.annotate(f"min {least:.2g}, max 1", (0.5, 1), (0, 5), "axes fraction",
                        "offset points", fontsize=7.5, color=SOFT, ha="center")  # fmt: skip
        if solid:
            row[0].text2D(0.0, 0.92, name, transform=row[0].transAxes, fontsize=14)
        else:
            row[0].set_ylabel(name, rotation=0, labelpad=12, fontsize=14, color=INK)
    heat = plt.cm.ScalarMappable(cmap=_heat())
    bar = fig.colorbar(heat, ax=axes, shrink=0.8, aspect=30, pad=0.02)
    bar.set_ticks([0, 1], labels=["min", "max"])
    bar.outline.set_visible(False)
    said = "How far each point moves, for each mode from its minimum to its maximum"
    if solid:
        said += ". The front corner is cut away to show the inside"
    if len(cell.families) > 1:
        said += ". Blue number: motion in the plane; orange: along z"
    fig.suptitle(said, fontsize=10, color=SOFT)
    fig.savefig(out / "modes.png", dpi=130)


def _heat():
    from matplotlib import colormaps
    from matplotlib.colors import ListedColormap

    return ListedColormap(colormaps[HEAT](np.linspace(0.08, 0.95, 256)))  # its ends are near black


def _spread(far: np.ndarray, least: float) -> np.ndarray:
    """From 0 at the least motion of a mode to 1 at the most. All is most if all moves alike."""
    return np.ones_like(far) if least > 0.98 else np.clip((far - least) / (1 - least), 0, 1)


class _Flat:
    def __init__(self, case: dict, cell: Cell) -> None:
        self.mm, self.push, self.parts = cell.nodes * 1e3, 0.08 * min(case["cell_mm"]), []
        for which in (~cell.is_fluid, cell.is_fluid):
            t = cell.cells[which]
            pieces = ([0, 3, 5], [3, 1, 4], [5, 4, 2], [3, 4, 5])
            self.parts.append(np.vstack([t[:, p] for p in pieces]))
        # The outline of the parts: edges between two of them, or of one next to a void.
        edges = cell.cells[:, np.array(FACES[2])].reshape(-1, 3)
        part = np.repeat(cell.inside, 3)
        _, name, times = np.unique(
            np.sort(edges[:, :2], 1), axis=0, return_inverse=True, return_counts=True
        )
        least, most = np.full(len(times), len(cell.media)), np.zeros(len(times), int)
        np.minimum.at(least, name, part)
        np.maximum.at(most, name, part)
        both = (least != most)[name] & (part == least[name])
        at = self.mm[edges[:, 2]] / case["cell_mm"]
        alone = (times[name] == 1) & (np.abs(at - 0.5).max(1) < 0.5 - 1e-6)
        rim = both | alone
        self.rim, self.rim_fluid = edges[rim], np.repeat(cell.is_fluid, 3)[rim]

    def __call__(self, ax, least: float, *moves: np.ndarray) -> None:
        from matplotlib.collections import LineCollection

        for t, move in zip(self.parts, moves, strict=True):
            if len(t):
                moved = self.mm + self.push * move.real[:, :2]
                far = np.minimum(np.linalg.norm(move, axis=1), 1)
                ax.tripcolor(*moved.T, t, _spread(far, least), cmap=_heat(), vmin=0, vmax=1,
                             shading="gouraud", rasterized=True)  # fmt: skip
        if len(self.rim):
            on = np.where(self.rim_fluid[:, None, None], moves[1][self.rim], moves[0][self.rim])
            lines = self.mm[self.rim] + self.push * on.real[:, :, :2]
            ax.add_collection(LineCollection(lines[:, [0, 2, 1]], colors=INK, lw=0.7))
        ax.set(aspect="equal", xticks=[], yticks=[])
        ax.spines[:].set_visible(False)


class _Cube:
    """The sides of the cell that are seen, with the front corner cut out to its middle."""

    def __init__(self, case: dict, cell: Cell, n: int = 26) -> None:
        from scipy.spatial import Delaunay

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
        inside = owner(case, centre)
        kinds = np.array([m["kind"] for m in cell.media])[inside]
        there = kinds != "void"
        self.quads, self.fluid = q[there] * self.box, (kinds == "fluid")[there]
        bare = self._bare(cell)
        self.quads = np.concatenate([self.quads, bare])
        self.fluid = np.r_[self.fluid, np.zeros(len(bare), bool)]
        self.nets = []
        for which in (~cell.is_fluid, cell.is_fluid):
            nodes = np.unique(cell.cells[which])
            own = cell.nodes[nodes] / cell.steps
            self.nets.append((nodes, own, Delaunay(own)) if len(nodes) else None)
        self.weights = [self._held(net, self.quads.reshape(-1, 3)) for net in self.nets]
        # The outline of the parts, which moves with the background.
        self.rims = _outline(case)
        kind = case["background"]["kind"]
        self.rim_fluid = kind == "fluid" or (kind == "void" and self.nets[0] is None)
        net = self.nets[self.rim_fluid]
        self.rim_held = [self._held(net, rim * self.box) for rim in self.rims]

    def _bare(self, cell: Cell) -> np.ndarray:
        """The surfaces next to empty places, where the corner is not cut away."""
        faces = cell.cells[:, np.array(FACES[3])].reshape(-1, 6)
        _, name, times = np.unique(
            np.sort(faces[:, :3], 1), axis=0, return_inverse=True, return_counts=True
        )
        faces = faces[times[name] == 1]
        small = faces[:, [[0, 3, 5, 5], [3, 1, 4, 4], [5, 4, 2, 2], [3, 4, 5, 5]]].reshape(-1, 4)
        quads = cell.nodes[small] * 1e3
        part = quads.mean(1) / self.box
        on_side = (np.abs(quads / self.box - part[:, None]).max(1) < 1e-9) & (
            np.abs(part - 0.5) > 0.5 - 1e-6
        )
        cut = (part[:, 0] > 0.5) & (part[:, 1] < 0.5) & (part[:, 2] > 0.5)
        return quads[~on_side.any(1) & ~cut]

    def _held(self, net: tuple | None, points: np.ndarray) -> tuple | None:
        """Nodes and weights that give a value at points in mm."""
        from scipy.spatial import cKDTree

        if net is None:
            return None
        nodes, own, mesh = net
        at = np.clip(points / self.box, 1e-7, 1 - 1e-7)
        found = mesh.find_simplex(at, tol=1e-6)
        turn = mesh.transform[found]
        part = np.einsum("nij,nj->ni", turn[:, :3], at - turn[:, 3])
        weight, near = np.c_[part, 1 - part.sum(1)], mesh.simplices[found]
        lost = (found < 0) | ~np.isfinite(weight).all(1)  # just outside: as the nearest node
        near[lost], weight[lost] = cKDTree(own).query(at[lost])[1][:, None], 0.25
        return nodes[near], weight

    def __call__(self, ax, least: float, *moves: np.ndarray) -> None:
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection

        values = np.zeros((*self.quads.shape,), complex)
        for on, held, move in zip((~self.fluid, self.fluid), self.weights, moves, strict=True):
            if held is not None:
                nodes, weight = held
                got = np.einsum("ni,nic->nc", weight, move[nodes])
                values[on] = got.reshape(values.shape)[on]
        far = np.minimum(np.linalg.norm(values, axis=2).mean(1), 1)
        moved = self.quads + 0.08 * self.box.min() * values.real
        faces = _heat()(_spread(far, least))
        ax.add_collection3d(Poly3DCollection(moved, facecolors=faces, edgecolors=faces, lw=0.2))
        toward = np.array([0.012, -0.012, 0.012]) * self.box.min()  # just in front of the faces
        for rim, (nodes, weight) in zip(self.rims, self.rim_held, strict=True):
            move = np.einsum("ni,nic->nc", weight, moves[self.rim_fluid][nodes]).real
            line = rim * self.box + 0.08 * self.box.min() * move + toward
            ax.plot(*line.T, color=INK, lw=0.8, zorder=10)
        ax.set(xlim=(0, self.box[0]), ylim=(0, self.box[1]), zlim=(0, self.box[2]))
        ax.set_box_aspect(tuple(self.box), zoom=1.05)  # it changes an array
        ax.view_init(24, -38)
        ax.set_axis_off()


def _outline(case: dict, n: int = 160) -> list[np.ndarray]:
    """Where the parts end on the faces that ``_Cube`` shows, as lines in parts of the cell: on the
    three cuts, and on the outer sides that a part reaches."""
    from contourpy import contour_generator

    box, out = np.array(case["cell_mm"], float), []
    at = np.linspace(1e-6, 1 - 1e-6, n + 1)
    a, b = np.meshgrid(at, at, indexing="ij")
    for axis in range(3):
        others = [i for i in range(3) if i != axis]
        for place, cut in ((0.5, True), (1 - 1e-6, False)):
            points = np.zeros((a.size, 3))
            points[:, axis], points[:, others] = place, np.c_[a.ravel(), b.ravel()]
            hidden = (points[:, others] >= 0.5).all(1) != cut
            points[:, 1] = 1 - points[:, 1]  # as in _Cube
            there = owner(case, points * box)
            for i, part in enumerate(case["parts"], 1):
                far = np.min(
                    [level(part, (points - step) * box) for j, step in pieces(case) if j == i], 0
                )
                far = np.where(hidden | (there > i), np.nan, far).reshape(a.shape)
                for line in contour_generator(at, at, np.ma.masked_invalid(far.T)).lines(1.0):
                    rim = np.full((len(line), 3), place)
                    rim[:, others] = line
                    rim[:, 1] = 1 - rim[:, 1]
                    out.append(rim)
    return out
