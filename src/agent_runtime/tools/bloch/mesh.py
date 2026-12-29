"""One cell of a crystal as quadratic triangles or tetrahedra.

A cell is a rectangle or box full of the background, with parts laid over it in their order: where
two overlap, the later one is there. A part that crosses a periodic side comes back in on the other
side, and one that crosses a free side is cut off there.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from itertools import combinations, product

import numpy as np

COARSE = {2: 1 / 14, 3: 1 / 6}  # the first size of an element, over ``span``
EDGE = 1e-9  # a part of the cell this thin is nothing


def span(case: dict) -> float:
    """The shortest side of the cell in mm. One with free surfaces may be thinner: the quadratic
    elements bend, so few are enough across a plate."""
    ties = len(case["periodic"])
    return min(c * (1 if i < ties else 5) for i, c in enumerate(case["cell_mm"]))


@dataclass
class Mesh:
    nodes: np.ndarray  # in m, by 2 or 3
    cells: np.ndarray  # 6 nodes for each triangle, 10 for each tetrahedron
    piece: np.ndarray  # for each cell, its place in ``pieces``, or -1 in the background
    pieces: list[tuple[int, np.ndarray]] = field(default_factory=list)  # as ``pieces`` gives them


# -- where the parts are ---------------------------------------------------------------------


def _local(part: dict, points: np.ndarray) -> np.ndarray:
    """Points (in mm) as seen from the part: from its middle, before its turn about z."""
    x = points - np.array(part["at_mm"], float)
    turn = np.deg2rad(part["turn_deg"])
    if turn:
        c, s = np.cos(turn), np.sin(turn)
        x = np.column_stack([c * x[:, 0] + s * x[:, 1], c * x[:, 1] - s * x[:, 0], x[:, 2:]])
    return x


def _polygon(corners: np.ndarray, x: np.ndarray) -> np.ndarray:
    """1 on the edge of a polygon, less inside, more outside, by the distance to it."""
    a, b = corners, np.roll(corners, -1, 0)
    way, off = b - a, x[:, None] - a
    at = np.clip((off * way).sum(2) / (way**2).sum(1), 0, 1)
    far = np.linalg.norm(off - at[..., None] * way, axis=2).min(1)
    over = (a[:, 1] > x[:, 1:2]) != (b[:, 1] > x[:, 1:2])
    rise = np.where(way[:, 1] == 0, 1, way[:, 1])
    left = x[:, :1] < a[:, 0] + (x[:, 1:2] - a[:, 1]) * way[:, 0] / rise
    inside = (over & left).sum(1) % 2 == 1
    return 1 + np.where(inside, -far, far) / np.ptp(corners, 0).max()


def level(part: dict, points: np.ndarray) -> np.ndarray:
    """Under 1 inside the part, 1 on its surface, over 1 outside; without its periodic copies."""
    x, half = _local(part, points), np.array(part["size_mm"]) / 2
    off = np.abs(x) / half
    if part["shape"] in ("circle", "sphere"):
        return np.sqrt((off**2).sum(1))
    if part["shape"] == "cylinder":
        axis = "xyz".index(part["axis"])
        round_ = np.sqrt((np.delete(off, axis, 1) ** 2).sum(1))
        return np.maximum(round_, off[:, axis])
    if part["shape"] == "polygon":
        flat = _polygon(np.array(part["points_mm"], float), x[:, :2])
        return np.maximum(flat, off[:, 2]) if x.shape[1] == 3 else flat
    return off.max(1)


def reach(part: dict) -> tuple[np.ndarray, np.ndarray]:
    """The lowest and the highest x, y, z of the part."""
    at, half = np.array(part["at_mm"], float), np.array(part["size_mm"]) / 2
    low, high = -half, half.copy()
    turn = np.deg2rad(part["turn_deg"])
    if part["shape"] == "polygon" or (turn and part["shape"] in ("rectangle", "box")):
        if part["shape"] == "polygon":
            flat = np.array(part["points_mm"], float)
        else:
            flat = half[:2] * np.array([(-1, -1), (1, -1), (1, 1), (-1, 1)])
        c, s = np.cos(turn), np.sin(turn)
        flat = flat @ np.array([[c, s], [-s, c]])
        low[:2], high[:2] = flat.min(0), flat.max(0)
    return at + low, at + high


def pieces(case: dict) -> list[tuple[int, np.ndarray]]:
    """The number of a part, from 1, and the steps it is moved by, for all copies in the cell."""
    cell, ties, out = np.array(case["cell_mm"], float), len(case["periodic"]), []
    for i, part in enumerate(case["parts"], 1):
        low, high = reach(part)
        ways = [
            range(int(np.floor(-high[a] / cell[a])), int(np.ceil(1 - low[a] / cell[a])) + 1)
            if a < ties
            else (0,)
            for a in range(len(cell))
        ]
        found = []
        for step in product(*ways):
            a, b = low / cell + step, high / cell + step
            if (np.minimum(b, 1) - np.maximum(a, 0) > EDGE).all():
                found.append((i, np.array(step, float)))
        if not found:
            raise ValueError(f"part {i} is outside the cell")
        out += found
    return out


def owner(case: dict, points: np.ndarray) -> np.ndarray:
    """For points in the cell (in mm), the number of the part that is there, or 0."""
    out = np.zeros(len(points), int)
    for i, step in pieces(case):
        out[level(case["parts"][i - 1], points - step * case["cell_mm"]) < 1] = i
    return out


def settle(case: dict) -> tuple[dict, np.ndarray]:
    """A crystal may be cut into cells anywhere. If a side of the cell only grazes a part, which no
    mesh can follow, the same crystal with the sides elsewhere, and how far (in mm) it was moved."""
    cell, moved = np.array(case["cell_mm"], float), np.zeros(len(case["cell_mm"]))
    for axis in range(len(case["periodic"])):
        ends = []
        for part in case["parts"]:
            low, high = (e[axis] / cell[axis] for e in reach(part))
            flat = part["shape"] in ("rectangle", "box") and not part["turn_deg"] % 90
            flat |= part["shape"] == "cylinder" and part["axis"] == "xyz"[axis]
            if not flat or high - low < 1 - EDGE:  # else a layer: it has no end
                ends += [(low, flat), (high, flat)]

        def room(at: float, ends: list = ends) -> float:
            """How far the sides are from the nearest end. A flat end may lie right in a side."""
            off = [(abs((e - at + 0.5) % 1 - 0.5), flat) for e, flat in ends]
            return min((d for d, flat in off if not (flat and d < EDGE)), default=1)

        if room(0) < 0.02:
            at = max(np.arange(1, 50) / 50 - 0.003, key=room)
            moved[axis] = -at * cell[axis]
    ties = len(case["periodic"])
    parts = []
    for part in case["parts"]:
        at = np.array(part["at_mm"], float) + moved
        at[:ties] %= cell[:ties]
        parts.append({**part, "at_mm": at.tolist()})
    return ({**case, "parts": parts} if moved.any() else case), moved


# -- the mesh --------------------------------------------------------------------------------


def _draw(occ, part: dict, move: np.ndarray, scale: float) -> int:
    """The part as a body, its middle moved by ``move`` (in mm)."""
    size = [s / scale for s in part["size_mm"]]
    dim, shape = len(size), part["shape"]
    if shape == "circle":
        body = occ.addDisk(0, 0, 0, size[0] / 2, size[0] / 2)
    elif shape == "rectangle":
        body = occ.addRectangle(-size[0] / 2, -size[1] / 2, 0, *size)
    elif shape == "sphere":
        body = occ.addSphere(0, 0, 0, size[0] / 2)
    elif shape == "cylinder":
        axis = "xyz".index(part["axis"])
        way = np.eye(3)[axis] * size[axis]
        body = occ.addCylinder(*(-way / 2), *way, size[(axis + 1) % 3] / 2)
    elif shape == "box":
        body = occ.addBox(*(-s / 2 for s in size), *size)
    else:
        low = -size[2] / 2 if dim == 3 else 0
        dots = [occ.addPoint(x / scale, y / scale, low) for x, y in part["points_mm"]]
        lines = [occ.addLine(a, b) for a, b in zip(dots, [*dots[1:], dots[0]], strict=True)]
        body = occ.addPlaneSurface([occ.addCurveLoop(lines)])
        if dim == 3:
            body = next(t for d, t in occ.extrude([(2, body)], 0, 0, size[2]) if d == 3)
    if part["turn_deg"]:
        occ.rotate([(dim, body)], 0, 0, 0, 0, 0, 1, float(np.deg2rad(part["turn_deg"])))
    to = (np.array(part["at_mm"]) + move) / scale
    occ.translate([(dim, body)], *to, *[0] * (3 - dim))
    return body


def make(case: dict, h: float, curved: bool = True) -> Mesh:
    """``h`` is the size of an element over the cell's first side; in a small part, and in a narrow
    space between parts or to a side of the cell, elements are smaller."""
    import gmsh

    dim = len(case["cell_mm"])
    scale = case["cell_mm"][0]
    cell = [c / scale for c in case["cell_mm"]]
    held = pieces(case)
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ, mesh, model = gmsh.model.occ, gmsh.model.mesh, gmsh.model
        whole = occ.addRectangle(0, 0, 0, *cell) if dim == 2 else occ.addBox(0, 0, 0, *cell)
        whose, bodies = {}, [[] for _ in held]
        try:
            tools, of = [], []
            for n, (i, step) in enumerate(held):
                part, move = case["parts"][i - 1], step * case["cell_mm"]
                body = [(dim, _draw(occ, part, move, scale))]
                low, high = (e + move for e in reach(part))
                over = high > (1 + EDGE) * np.array(cell) * scale
                if (low < -EDGE * scale).any() or over.any():
                    body, _ = occ.intersect(body, [(dim, whole)], removeTool=False)
                tools += [b for b in body if b[0] == dim]
                of += [n] * (len(tools) - len(of))
            if tools:
                _, found = occ.fragment([(dim, whole)], tools)
                for n, some in zip(of, found[1:], strict=True):
                    bodies[n] += [t for _, t in some]
                    whose.update(dict.fromkeys((t for _, t in some), n))  # the later part wins
            occ.synchronize()
            sides = _tie(gmsh, dim, cell, len(case["periodic"]))
            _sizes(gmsh, case, h, cell, held, bodies, sides)
            gmsh.option.setNumber("Mesh.SecondOrderLinear", 0 if curved else 1)
            mesh.generate(dim)
            mesh.setOrder(2)
        except Exception as error:  # gmsh has no class of its own
            raise RuntimeError(
                "no mesh for this cell. Parts that only just touch, or almost, are a common cause: "
                f"leave some space or let them overlap ({error})"
            ) from None
        tags, xyz, _ = mesh.getNodes()
        place = np.zeros(int(tags.max()) + 1, int)
        place[tags.astype(int)] = np.arange(len(tags))
        cells, piece = [], []
        for _, body in model.getEntities(dim):
            found = place[mesh.getElements(dim, body)[2][0].astype(int)]
            cells.append(found.reshape(-1, 6 if dim == 2 else 10))
            piece.append(np.full(len(cells[-1]), whose.get(body, -1)))
    finally:
        gmsh.finalize()
    used, renamed = np.unique(np.vstack(cells), return_inverse=True)
    nodes = xyz.reshape(-1, 3)[used, :dim] * scale / 1e3
    return Mesh(nodes, renamed.reshape(-1, cells[0].shape[1]), np.concatenate(piece), held)


def _tie(gmsh, dim: int, cell: list, ties: int) -> list[int]:
    """Give both sides across each periodic axis the same mesh. Returns what lies on a side."""
    occ, model = gmsh.model.occ, gmsh.model
    sides: list[int] = []

    def side(axis: int, at: float) -> tuple[list[int], np.ndarray]:
        a, b = [-1e-5] * 3, [*(c + 1e-5 for c in cell), 1e-5][:3]
        a[axis], b[axis] = at - 1e-5, at + 1e-5
        tags = [t for _, t in model.getEntitiesInBoundingBox(*a, *b, dim - 1)]
        others = [i for i in range(dim) if i != axis]
        # Its size too: a disc in a square has the square's centre.
        keys = [
            [*(occ.getCenterOfMass(dim - 1, t)[i] for i in others), occ.getMass(dim - 1, t)]
            for t in tags
        ]
        return tags, np.array(keys)

    for axis in range(dim):
        (far, there), (near, here) = side(axis, cell[axis]), side(axis, 0)
        if axis < ties:  # the others are free surfaces
            off = np.linalg.norm(there[:, None] - here, axis=2)
            pick = off.argmin(1)
            if len(far) != len(near) or len(set(pick)) != len(near) or off.min(1).max() > 1e-5:
                raise RuntimeError("two opposite sides do not match")
            move = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
            move[4 * axis + 3] = cell[axis]
            model.mesh.setPeriodic(dim - 1, far, [near[i] for i in pick], move)
        sides += far + near
    return sides


def _thin(part: dict, cell: np.ndarray) -> float:
    """The shortest way through a part, in mm. An extent as long as the cell does not count."""
    size = np.array(part["size_mm"], float)
    if part["shape"] == "polygon":
        dots = np.array(part["points_mm"], float)
        after = np.roll(dots, -1, 0)
        area = abs((dots[:, 0] * after[:, 1] - dots[:, 1] * after[:, 0]).sum()) / 2
        size[:2] = np.minimum(size[:2], 4 * area / np.linalg.norm(after - dots, axis=1).sum())
    some = size[size < cell * (1 - EDGE)]
    return float(some.min()) if len(some) else float(size.min())


def _sizes(
    gmsh, case: dict, h: float, cell: list, held: list, bodies: list, sides: list[int]
) -> None:
    dim, scale, box = len(cell), case["cell_mm"][0], np.array(case["cell_mm"], float)
    for name in ("ExtendFromBoundary", "FromPoints", "FromCurvature"):
        gmsh.option.setNumber(f"Mesh.MeshSize{name}", 0)
    fields, terms = gmsh.model.mesh.field, []
    finer = h / (COARSE[dim] * span(case) / scale)  # all limits shrink with the mesh
    slope, across = (0.45, 3) if dim == 2 else (0.9, 2)  # elements across what is narrow

    def distance(some: list[int]) -> int:
        tag = fields.add("Distance")
        fields.setNumbers(tag, "CurvesList" if dim == 2 else "SurfacesList", some)
        fields.setNumber(tag, "Sampling", 200 if dim == 2 else 40)
        return tag

    def limit(text: str) -> None:
        tag = fields.add("MathEval")
        # Where two surfaces meet the space between them is nothing: there it ends.
        fields.setString(tag, "F", f"max({h / (12 if dim == 2 else 4)},{text})")
        terms.append(tag)

    limit(f"{h}")
    edge = distance(sides)
    rims, near = [], []
    for (i, _), some in zip(held, bodies, strict=True):
        around = gmsh.model.getBoundary([(dim, t) for t in some], True, False)
        rim = {t for _, t in around}
        inner = sorted(rim - set(sides))
        rims.append(rim)
        near.append(distance(inner) if inner else None)
        if inner:
            limit(f"{_thin(case['parts'][i - 1], box) / scale / across * finer}+0.4*F{near[-1]}")
            if len(inner) == len(rim):  # else it touches a side
                limit(f"(F{near[-1]}+F{edge})*{slope * finer}")
    reaches = [[(e + step * box) / scale for e in reach(case["parts"][i - 1])] for i, step in held]
    for a, b in combinations(range(len(held)), 2):
        apart = np.maximum(reaches[a][0] - reaches[b][1], reaches[b][0] - reaches[a][1]).max()
        if near[a] and near[b] and not rims[a] & rims[b] and apart * slope * finer < h:
            limit(f"(F{near[a]}+F{near[b]})*{slope * finer}")
    least = fields.add("Min")
    fields.setNumbers(least, "FieldsList", terms)
    fields.setAsBackgroundMesh(least)
