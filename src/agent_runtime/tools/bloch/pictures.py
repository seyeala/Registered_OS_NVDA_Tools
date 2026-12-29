"""The files of a solved crystal: report.json, modes.npz, crystal.png, bands.png, modes.png."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from .crystal import corners
from .mesh import is_inside
from .waves import Cell

AXES = ("#2a78d6", "#1baf7a", "#eb6834")  # the sides across x, y and z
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
    _crystal(plt, case, solved, out)
    _bands(plt, case, solved, out)
    _modes(plt, case, solved, out)


def _box(low: np.ndarray, size: np.ndarray) -> list[np.ndarray]:
    """The six sides, in pairs along x, y and z: the near one and the far one."""
    out = []
    for axis in range(3):
        a, b = (i for i in range(3) if i != axis)
        for at in (0, 1):
            corner = np.zeros((4, 3))
            corner[:, axis], corner[[1, 2], a], corner[[2, 3], b] = at, 1, 1
            out.append(low + corner * size)
    return out


def _body(case: dict, size: np.ndarray, middle: np.ndarray) -> list[np.ndarray]:
    """The surface of the inclusion as flat pieces."""
    if case["shape"] in ("rectangle", "box"):
        return _box(middle - size / 2, size)
    turn = np.linspace(0, 2 * np.pi, 29)
    if case["shape"] == "sphere":
        up = np.linspace(0, np.pi, 15)
        rings = [np.c_[np.sin(v) * np.cos(turn), np.sin(v) * np.sin(turn), 0 * turn + np.cos(v)]
                 for v in up]  # fmt: skip
    else:
        rings = [np.c_[r * np.cos(turn), r * np.sin(turn), 0 * turn + z]
                 for r, z in ((0, -1), (1, -1), (1, 1), (0, 1))]  # fmt: skip
    rings = [middle + r * size / 2 for r in rings]
    return [
        np.array([a[i], a[i + 1], b[i + 1], b[i]])
        for a, b in zip(rings, rings[1:], strict=False)
        for i in range(len(turn) - 1)
    ]


def _crystal(plt, case: dict, solved: dict, out: Path) -> None:
    """The cell with the pairs of sides that are tied, the crystal it makes, and in 3D a wave that
    runs on through its cells. A 2D crystal is drawn as deep as it is wide."""
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    dim, cell = len(case["cell_mm"]), solved["cell"]
    deep = [min(case["cell_mm"])] * (3 - dim)
    box, size = np.array([*case["cell_mm"], *deep]), np.array([*case["size_mm"], *deep])
    fig = plt.figure(figsize=(5.2 * dim, 6.2), layout="constrained")
    fig.get_layout_engine().set(rect=(0, 0.13, 1, 0.84))  # the equations go below
    axes = [fig.add_subplot(1, dim, i + 1, projection="3d", computed_zorder=False)
            for i in range(dim)]  # fmt: skip
    light = np.array([0.35, -0.6, 0.72])
    void = case["inclusion"]["kind"] == "void"

    def inclusion(ax, at: np.ndarray, order: float) -> None:
        faces = np.array(_body(case, size, at + box / 2))
        normal = np.cross(faces[:, 2] - faces[:, 0], faces[:, 3] - faces[:, 1])
        normal /= np.maximum(np.linalg.norm(normal, axis=1), 1e-12)[:, None]
        away = np.sign(((faces.mean(1) - at - box / 2) * normal).sum(1))
        shade = 0.62 + 0.3 * np.clip((normal * away[:, None]) @ light, -1, 1)
        rgb = np.repeat(shade[:, None], 3, 1)
        ax.add_collection3d(Poly3DCollection(
            faces, facecolors=np.c_[rgb, np.full(len(rgb), 0.35 if void else 1.0)],
            edgecolors="none" if len(faces) > 6 else "#888888", lw=0.4, zorder=order))  # fmt: skip

    def frame(ax, at: np.ndarray, order: float) -> None:
        clear = {"facecolors": (0, 0, 0, 0), "edgecolors": "#999999", "lw": 0.7}
        ax.add_collection3d(Poly3DCollection(_box(at, box), **clear, zorder=order))

    def finish(ax, span: np.ndarray, title: str) -> None:
        ax.set(xlim=(0, span[0]), ylim=(0, span[1]), zlim=(0, span[2]))
        ax.set_box_aspect(tuple(span), zoom=0.92)
        ax.view_init(22, -56)
        ax.set_axis_off()
        ax.set_title(title, fontsize=12, color=INK)

    one, many = axes[:2]
    sides = _box(np.zeros(3), box)
    for axis in range(dim):
        # Seen from -y, +x and above: the far side along x and z is in front, and the near along y.
        front = sides[2 * axis + (axis != 1)], sides[2 * axis + (axis == 1)]
        for face, order, alpha in ((front[1], 1, 0.30), (front[0], 5, 0.16)):
            one.add_collection3d(Poly3DCollection(
                [face], facecolors=[(*_rgb(AXES[axis]), alpha)], edgecolors=AXES[axis], lw=1.4,
                zorder=order))  # fmt: skip
        start = np.array([0, 0, 0]) if axis != 1 else np.array([box[0], 0, 0])
        tip = 1.25 * box * np.eye(3)[axis]
        one.quiver(*start, *tip, color=AXES[axis], lw=2.4, arrow_length_ratio=0.1, zorder=8)
        name, step = "xyz"[axis], f"{case['cell_mm'][axis]:g} mm"
        one.text(*(start + 1.06 * tip), name, fontsize=14, color=INK, zorder=9)
        left, high = 0.17 / dim, 0.02 + 0.042 * (dim - 1 - axis)
        fig.text(left, high, "■", fontsize=11, color=AXES[axis])
        fig.text(left + 0.05 / dim, high, fontsize=11, color=INK,
                 s=f"u({name} + {step}) = exp(i k{name} · {step}) · u({name})")  # fmt: skip
    inclusion(one, np.zeros(3), 3)
    finish(one, box, "One cell: opposite sides are tied")

    count = np.array([2, 2, 2] if dim == 3 else [3, 3, 1])
    # From the back to the front, so that what is near covers what is far.
    places = sorted(np.ndindex(*count), key=lambda p: p[0] - 1.5 * p[1] + 0.6 * p[2])
    for i, place in enumerate(places):
        inclusion(many, box * place, 2 + 0.01 * i)
        frame(many, box * place, 1.99 + 0.01 * i)
    finish(many, box * count, "The cell repeats along " + ("x, y and z" if dim == 3 else "x and y"))
    if dim == 3:
        _running(axes[2], case, solved, cell, box, finish)
    fig.savefig(out / "crystal.png", dpi=130)


def _running(ax, case: dict, solved: dict, cell: Cell, box: np.ndarray, finish) -> None:
    """The first mode half way to R, with the phase shift from cell to cell along x, y and z."""
    from matplotlib import colormaps
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    names, kept = [name for name, _ in corners(case)], solved["kept"]
    end = solved["places"][names.index("R")]
    # A wave vector with a part along each axis, else that of R itself.
    path = solved["path"] * cell.steps / np.pi
    fit = [i for i in kept if (path[i] > 0.3).all()]
    i = min(fit, key=lambda j: np.abs(path[j] - 0.5).max()) if fit else end
    mode, hz = solved["on"][i]["modes"][0].astype(complex), solved["on"][i]["frequency"][0]
    draw = _Cube(case, cell, 14, whole=True)
    values = draw.values(*cell.movement(mode, (2 * np.pi * hz) ** 2))
    values /= np.linalg.norm(values, axis=2).max() or 1
    quads, moves = [], []
    for place in np.ndindex(2, 2, 2):
        # Only the outside of the block: the far side along x and z, the near one along y.
        seen = [draw.side == axis for axis in range(3) if place[axis] == (0 if axis == 1 else 1)]
        if seen:
            on = np.any(seen, axis=0)
            quads.append(draw.quads[on] + box * place)
            moves.append(values[on] * np.exp(1j * np.pi * path[i] @ np.array(place)))
    quads, moves = np.concatenate(quads), np.concatenate(moves).real
    far = np.minimum(np.linalg.norm(moves, axis=2).mean(1), 1)
    faces = colormaps["Blues"](0.08 + 0.92 * far)
    ax.add_collection3d(Poly3DCollection(quads + 0.12 * box.min() * moves, facecolors=faces,
                                         edgecolors=faces, lw=0.2))  # fmt: skip
    at = ", ".join(f"{p:.2g}" for p in path[i])
    ax.text2D(0.5, 0.02, f"wave vector: ({at}) of the way to the zone's edge\ndarker: moves more",
              transform=ax.transAxes, fontsize=11, color=SOFT, ha="center")  # fmt: skip
    finish(ax, 2 * box, f"A wave at {hz / 1e3:.4g} kHz over 2 x 2 x 2 cells")


def _rgb(color: str) -> tuple[float, ...]:
    return tuple(int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))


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
    """The sides of the cell that are seen, with the front corner cut out to its middle, or, if
    ``whole``, not cut."""

    def __init__(self, case: dict, cell: Cell, n: int = 26, whole: bool = False) -> None:
        from scipy.spatial import Delaunay, cKDTree

        self.box = np.array(case["cell_mm"], float)
        edges = np.linspace(0, 1, n + 1)
        a, b = (x.ravel() for x in np.meshgrid(edges[:-1], edges[:-1], indexing="ij"))
        step = 1 / n
        quads, side = [], []
        # Seen from (+x, -y, +z): in a mirrored y, the cut corner has all of x, y, z over 1/2.
        for axis in range(3):
            for at, cut in ((1.0, False), (0.5, True)):
                one = np.zeros((len(a), 4, 3))
                others = [i for i in range(3) if i != axis]
                for c, (da, db) in enumerate(((0, 0), (step, 0), (step, step), (0, step))):
                    one[:, c, axis], one[:, c, others[0]] = at, a + da
                    one[:, c, others[1]] = b + db
                middle = one.mean(1)[:, others]
                keep = (middle > 0.5).all(1) == cut if not whole else np.full(len(one), not cut)
                quads.append(one[keep])
                side.append(np.full(keep.sum(), axis))
        q = np.concatenate(quads)
        q[:, :, 1] = 1 - q[:, :, 1]
        centre = np.clip(q.mean(1), 1e-6, 1 - 1e-6) * self.box
        inside = is_inside(case, centre).astype(int)
        kinds = np.array([m["kind"] for m in cell.media])[inside]
        there = kinds != "void"
        self.quads, self.fluid = q[there] * self.box, (kinds == "fluid")[there]
        self.side = np.concatenate(side)[there]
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

    def values(self, *moves: np.ndarray) -> np.ndarray:
        """How the corners of the pieces move, out of how the nodes do."""
        values = np.zeros((*self.quads.shape,), complex)
        for on, held, move in zip((~self.fluid, self.fluid), self.weights, moves, strict=True):
            if held is not None:
                nodes, weight = held
                got = np.einsum("ni,nic->nc", weight, move[nodes])
                values[on] = got.reshape(values.shape)[on]
        return values

    def __call__(self, ax, *moves: np.ndarray) -> None:
        from matplotlib import colormaps
        from mpl_toolkits.mplot3d.art3d import Poly3DCollection

        values = self.values(*moves)
        far = np.minimum(np.linalg.norm(values, axis=2).mean(1), 1)
        moved = self.quads + 0.08 * self.box.min() * values.real
        faces = colormaps["Blues"](0.08 + 0.92 * far)
        ax.add_collection3d(Poly3DCollection(moved, facecolors=faces, edgecolors=faces, lw=0.2))
        ax.set(xlim=(0, self.box[0]), ylim=(0, self.box[1]), zlim=(0, self.box[2]))
        ax.set_box_aspect(tuple(self.box), zoom=1.05)  # it changes an array
        ax.view_init(24, -38)
        ax.set_axis_off()
