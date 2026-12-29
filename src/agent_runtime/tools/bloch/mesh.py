"""One cell of a crystal as quadratic triangles or tetrahedra."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

COARSE = {2: 1 / 14, 3: 1 / 6}  # the first size of an element, over ``span``


def span(case: dict) -> float:
    """The shortest side of the cell in mm. One with free surfaces may be thinner: the quadratic
    elements bend, so few are enough across a plate."""
    ties = len(case["periodic"])
    return min(c * (1 if i < ties else 5) for i, c in enumerate(case["cell_mm"]))


@dataclass
class Mesh:
    nodes: np.ndarray  # in m, by 2 or 3
    cells: np.ndarray  # 6 nodes for each triangle, 10 for each tetrahedron
    inside: np.ndarray  # for each cell, whether it is in the inclusion


def is_inside(case: dict, points: np.ndarray) -> np.ndarray:
    """Whether points (in mm) are in the inclusion, which is in the middle of the cell."""
    off = np.abs(points - np.array(case["cell_mm"]) / 2) / (np.array(case["size_mm"]) / 2)
    if case["shape"] in ("circle", "sphere"):
        return (off**2).sum(1) < 1
    if case["shape"] == "cylinder":
        return ((off[:, :2] ** 2).sum(1) < 1) & (off[:, 2] < 1)
    return (off < 1).all(1)


def make(case: dict, h: float, curved: bool = True) -> Mesh:
    """``h`` is the size of an element over the cell's first side; in a small inclusion, and
    between an inclusion and a side of the cell near it, elements are smaller."""
    import gmsh

    dim = len(case["cell_mm"])
    scale = case["cell_mm"][0]
    cell = [c / scale for c in case["cell_mm"]]
    size = [s / scale for s in case["size_mm"]]
    middle = [c / 2 for c in cell] + [0] * (3 - dim)
    low = [m - s / 2 for m, s in zip(middle, size, strict=False)]
    gmsh.initialize(interruptible=False)
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        occ, mesh, model = gmsh.model.occ, gmsh.model.mesh, gmsh.model
        if dim == 2:
            box = occ.addRectangle(0, 0, 0, *cell)
            if case["shape"] == "circle":
                rod = occ.addDisk(*middle, size[0] / 2, size[0] / 2)
            else:
                rod = occ.addRectangle(*low, 0, *size)
        else:
            box = occ.addBox(0, 0, 0, *cell)
            if case["shape"] == "sphere":
                rod = occ.addSphere(*middle, size[0] / 2)
            elif case["shape"] == "cylinder":
                rod = occ.addCylinder(*middle[:2], low[2], 0, 0, size[2], size[0] / 2)
            else:
                rod = occ.addBox(*low, *size)
        _, parts = occ.fragment([(dim, box)], [(dim, rod)])
        occ.synchronize()
        rods = {tag for _, tag in parts[1]}

        def side(axis: int, at: float) -> list[int]:
            a, b = [-1e-5] * 3, [*(c + 1e-5 for c in cell), 1e-5][:3]
            a[axis], b[axis] = at - 1e-5, at + 1e-5
            tags = [t for _, t in model.getEntitiesInBoundingBox(*a, *b, dim - 1)]
            others = [i for i in range(dim) if i != axis]

            def key(t: int) -> list[float]:
                centre = occ.getCenterOfMass(dim - 1, t)
                extent = occ.getMass(dim - 1, t)  # a disc in a square has the square's centre
                return [round(centre[i], 5) for i in others] + [round(extent, 5)]

            return sorted(tags, key=key)

        sides: list[int] = []
        for axis in range(dim):
            move = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
            move[4 * axis + 3] = cell[axis]
            far, near = side(axis, cell[axis]), side(axis, 0)
            if axis < len(case["periodic"]):  # the others are free surfaces
                mesh.setPeriodic(dim - 1, far, near, move)
            sides += far + near
        _sizes(gmsh, dim, h, span(case) / scale, cell, size, sides)
        gmsh.option.setNumber("Mesh.SecondOrderLinear", 0 if curved else 1)
        try:
            mesh.generate(dim)
        except Exception as error:  # gmsh has no class of its own
            raise RuntimeError(f"no mesh of this size: {error}") from None
        mesh.setOrder(2)
        tags, xyz, _ = mesh.getNodes()
        place = np.zeros(int(tags.max()) + 1, int)
        place[tags.astype(int)] = np.arange(len(tags))
        cells, inside = [], []
        for _, body in model.getEntities(dim):
            found = place[mesh.getElements(dim, body)[2][0].astype(int)]
            cells.append(found.reshape(-1, 6 if dim == 2 else 10))
            inside.append(np.full(len(cells[-1]), body in rods))
    finally:
        gmsh.finalize()
    used, renamed = np.unique(np.vstack(cells), return_inverse=True)
    nodes = xyz.reshape(-1, 3)[used, :dim] * scale / 1e3
    return Mesh(nodes, renamed.reshape(-1, cells[0].shape[1]), np.concatenate(inside))


def _sizes(
    gmsh, dim: int, h: float, least: float, cell: list, size: list, sides: list[int]
) -> None:
    for name in ("ExtendFromBoundary", "FromPoints", "FromCurvature"):
        gmsh.option.setNumber(f"Mesh.MeshSize{name}", 0)
    field = gmsh.model.mesh.field
    rim = [t for _, t in gmsh.model.getEntities(dim - 1) if t not in set(sides)]
    for i, some in enumerate((rim, sides), 1):
        field.add("Distance", i)
        field.setNumbers(i, "CurvesList" if dim == 2 else "SurfacesList", some)
        field.setNumber(i, "Sampling", 200 if dim == 2 else 40)
    finer = h / (COARSE[dim] * least)  # all limits shrink with the mesh
    across = 3 if dim == 2 else 2  # elements across a small inclusion
    small = min(s for s, c in zip(size, cell, strict=True) if s < c)
    limits = [f"{small / across * finer}+0.4*F1"]
    if all(s < c for s, c in zip(size, cell, strict=True)):  # else it touches a side
        limits.append(f"(F1+F2)*{(0.45 if dim == 2 else 0.9) * finer}")
    text = f"{h}"
    for limit in limits:
        text = f"min({text},{limit})"
    field.add("MathEval", 3)
    field.setString(3, "F", text)
    field.setAsBackgroundMesh(3)
