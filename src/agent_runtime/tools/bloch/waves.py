"""The waves of a crystal for one wave vector.

An elastic solid moves by u, an ideal fluid is told by its pressure p. For one frequency w:

    solid   div s(u) + w^2 r u = 0              K_s u - w^2 M_s u =       C p
    fluid   div(grad p / r) + w^2 p / B = 0     K_f p - w^2 M_f p = w^2 C* u
    where they meet, s n = -p n and grad p n = r w^2 u n, which makes the matrix C

r is the density and B the bulk modulus. The sides of the cell are periodic with a phase shift:
u(x + R) = exp(i k R) u(x) for a lattice step R and wave vector k, and p alike. It is put into the
equations exactly, by a matrix P that writes every node through those left after the shift; each
matrix A becomes P* A P. A crystal is periodic along x, along x and y, or along all three axes. The
other sides are surfaces: free for a solid, a rigid wall for a fluid. There k has no part.

No mode is left out unseen. With D(s) = [K_s - s M_s, -C; -C*, K_f / s - M_f], which is Hermitian
and falls as s grows, the number of negative pivots of D(s) is the number of modes with w^2 < s
(Sylvester's law). It has to agree with the number the eigenvalue solver found.
"""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as sla
from scipy.sparse.csgraph import connected_components

from .mesh import Mesh, make, settle

PRESSURE = 3  # the unknowns at a node: ux, uy, uz, p
STILL = 1e-3  # a wave vector shorter than this, over the size of the cell, is taken for 0
ZERO = 5e-6  # modes slower than this part of the slowest wave are no waves; see Family.solve


def lame(m: dict) -> tuple[float, float]:
    e, nu = m["E_GPa"] * 1e9, m["nu"]
    return e * nu / ((1 + nu) * (1 - 2 * nu)), e / (2 * (1 + nu))


def speeds(m: dict) -> list[float]:
    """In m/s: of pressure and shear waves in a solid, of sound in a fluid."""
    if m["kind"] == "fluid":
        return [m["speed"]]
    lam, mu = lame(m)
    return [((lam + 2 * mu) / m["density"]) ** 0.5, (mu / m["density"]) ** 0.5]


# -- shapes and integration points -----------------------------------------------------------


def _triangle_rule() -> list[tuple]:  # exact for degree 4
    out = []
    for a, w in ((0.445948490915965, 0.223381589678011), (0.091576213509771, 0.109951743655322)):
        out += [((x, y), w / 2) for x, y in ((a, a), (1 - 2 * a, a), (a, 1 - 2 * a))]
    return out


def _tetrahedron_rule() -> list[tuple]:  # exact for degree 5
    out = []
    for a, w in ((0.3108859192633, 0.1126879257180), (0.0927352503109, 0.0734930431164)):
        b = 1 - 3 * a
        out += [(p, w / 6) for p in ((a, a, a), (b, a, a), (a, b, a), (a, a, b))]
    a, w = 0.0455037041256497, 0.0425460207770815
    b = 0.5 - a
    points = ((a, a, b), (a, b, a), (b, a, a), (b, b, a), (b, a, b), (a, b, b))
    return out + [(p, w / 6) for p in points]


RULE = {1: [((0.5 + s, ), w / 2) for s, w in ((-0.15**0.5, 5 / 9), (0, 8 / 9), (0.15**0.5, 5 / 9))],
        2: _triangle_rule(), 3: _tetrahedron_rule()}  # fmt: skip
# The nodes in the middle of an edge follow the corners, in the order gmsh has.
MIDDLES = {1: [(0, 1)], 2: [(0, 1), (1, 2), (2, 0)],
           3: [(0, 1), (1, 2), (2, 0), (3, 0), (2, 3), (1, 3)]}  # fmt: skip
FACES = {2: [[0, 1, 3], [1, 2, 4], [2, 0, 5]],
         3: [[0, 1, 2, 4, 5, 6], [0, 1, 3, 4, 9, 7],
             [0, 2, 3, 6, 8, 7], [1, 2, 3, 5, 8, 9]]}  # fmt: skip


def shapes(dim: int, at: tuple) -> tuple[np.ndarray, np.ndarray]:
    """The quadratic functions of a line, triangle or tetrahedron at a point, and their slopes."""
    z = np.array([1 - sum(at), *at])
    dz = np.vstack([-np.ones(dim), np.eye(dim)])
    values = [z[i] * (2 * z[i] - 1) for i in range(dim + 1)]
    slopes = [(4 * z[i] - 1) * dz[i] for i in range(dim + 1)]
    for i, j in MIDDLES[dim]:
        values.append(4 * z[i] * z[j])
        slopes.append(4 * (z[i] * dz[j] + z[j] * dz[i]))
    return np.array(values), np.array(slopes)


# -- the cell --------------------------------------------------------------------------------


class Cell:
    """One cell of the crystal: its matrices, and its waves for a wave vector."""

    def __init__(self, case: dict, h: float) -> None:
        case, self.moved = settle(case)
        self.case = case  # as it was solved
        self.media = [case["background"], *(p["material"] for p in case["parts"])]
        self.names = ["the background", *(f"part {i + 1}" for i in range(len(case["parts"])))]
        self.steps = np.array(case["cell_mm"]) / 1e3
        self.dim, self.ties = len(self.steps), len(case["periodic"])
        for curved in (True, False):
            mesh = make(case, h, curved)
            self._take(mesh)
            if self.good:
                break
        else:
            raise RuntimeError("the mesh has elements that are turned inside out")
        self._scalars()
        self._partners()
        self._hangs_together()
        self.slowest = min(s for m in self._real() for s in speeds(m))
        self.low = -((0.3 * self.slowest / self.steps.max()) ** 2)  # a shift below every w^2
        self.none = (ZERO * self.slowest / self.steps.max() * 2 * np.pi) ** 2  # a w^2 as good as 0
        self.families = self._families()
        k = np.zeros(self.dim)
        k[: self.ties] = np.array([0.55, 0.4, 0.45])[: self.ties] * np.pi / self.steps[: self.ties]
        for family in self.families:
            family.count_loose(k)

    def _real(self) -> list[dict]:
        return [m for m in self.media if m["kind"] != "void"]

    def _take(self, mesh: Mesh) -> None:
        """The mesh without what is empty, and the slopes of the functions at every point."""
        of = np.array([i for i, _ in mesh.pieces] + [0])  # the last is for -1, the background
        inside, kinds = of[mesh.piece], np.array([m["kind"] for m in self.media])
        keep = kinds[inside] != "void"
        if not keep.any():
            raise ValueError("the cell is empty")
        if (kinds[inside] == "fluid").any() and not keep.all():
            corner = mesh.cells[:, : mesh.nodes.shape[1] + 1]
            wet = np.isin(corner, corner[kinds[inside] == "fluid"]).sum(1) >= corner.shape[1] - 1
            if (wet & ~keep).any():
                raise ValueError("a fluid can not be next to an empty place: take air, a fluid")
        used, cells = np.unique(mesh.cells[keep], return_inverse=True)
        self.nodes, self.cells = mesh.nodes[used], cells.reshape(-1, mesh.cells.shape[1])
        self.inside, self.piece, self.pieces = inside[keep], mesh.piece[keep], mesh.pieces
        dim = self.nodes.shape[1]
        self.points, self.good = [], True
        for at, weight in RULE[dim]:
            n, d = shapes(dim, at)
            jac = np.einsum("eni,nj->eij", self.nodes[self.cells], d)
            det = np.linalg.det(jac)
            self.good &= bool((det > 0).all() or (det < 0).all())
            if not self.good:
                return
            slope = np.einsum("nj,eji->eni", d, np.linalg.inv(jac))
            self.points.append((n, slope, weight * np.abs(det)))
        self.is_fluid = np.array([m["kind"] == "fluid" for m in self.media])[self.inside]

    def _of(self, what, fill: float = 0.0) -> np.ndarray:
        """A number of the medium, for each element."""
        return np.array([what(m) if m["kind"] != "void" else fill for m in self.media])[self.inside]

    def _matrix(self, parts: np.ndarray, which: np.ndarray) -> sp.csr_matrix:
        cells, count = self.cells[which], len(self.nodes)
        wide = cells.shape[1]
        rows, columns = np.repeat(cells, wide, 1).ravel(), np.tile(cells, (1, wide)).ravel()
        return sp.csr_matrix((parts.ravel(), (rows, columns)), (count, count))

    def _scalars(self) -> None:
        """Matrices with a number for each pair of nodes, of which those for u and p are made."""
        dim = self.dim
        dots = sum(v[:, None, None] * np.einsum("eni,emi->enm", g, g) for _, g, v in self.points)
        ones = sum(v[:, None, None] * np.outer(n, n) for n, _, v in self.points)
        solid, fluid = np.flatnonzero(~self.is_fluid), np.flatnonzero(self.is_fluid)
        rho = self._of(lambda m: m["density"])
        self.motion, self.flow = [], []  # for each medium: mass, and grad p grad q / r
        for medium in range(len(self.media)):
            a, b = solid[self.inside[solid] == medium], fluid[self.inside[fluid] == medium]
            self.motion.append(self._matrix(rho[a, None, None] * ones[a], a))
            self.flow.append(self._matrix(dots[b] / rho[b, None, None], b))
        self.bodies = []  # for each copy of a solid part: its number, its steps, its mass
        for n, (i, step) in enumerate(self.pieces):
            a = solid[self.piece[solid] == n]
            if len(a):
                self.bodies.append((i, step, self._matrix(rho[a, None, None] * ones[a], a)))
        lam = self._of(lambda m: lame(m)[0] if m["kind"] == "solid" else 0)[solid]
        mu = self._of(lambda m: lame(m)[1] if m["kind"] == "solid" else 0)[solid]
        self.shear = self._matrix(mu[:, None, None] * dots[solid], solid)
        self.stiff = {}
        for i in range(dim):
            for j in range(dim):
                part = sum(
                    v[solid, None, None] * np.einsum("en,em->enm", g[solid, :, i], g[solid, :, j])
                    for _, g, v in self.points
                )
                both = lam[:, None, None] * part + mu[:, None, None] * part.transpose(0, 2, 1)
                self.stiff[i, j] = self._matrix(both, solid)
        bulk = self._of(lambda m: m["density"] * m["speed"] ** 2 if m["kind"] == "fluid" else 1)
        self.squeeze = self._matrix(ones[fluid] / bulk[fluid, None, None], fluid)
        self.meet = self._where_they_meet() if len(solid) and len(fluid) else None

    def _where_they_meet(self) -> list[sp.csr_matrix]:
        """C for each direction: minus the integral of N_u n N_p, with n out of the solid."""
        faces = np.array(FACES[self.dim])
        every = self.cells[:, faces].reshape(-1, faces.shape[1])
        owner = np.repeat(np.arange(len(self.cells)), len(faces))
        _, name = np.unique(np.sort(every[:, : self.dim], 1), axis=0, return_inverse=True)
        fluid = self.is_fluid[owner]
        wet = np.isin(name, name[fluid]) & ~fluid
        face, centre = every[wet], self.nodes[self.cells[owner[wet]][:, : self.dim + 1]].mean(1)
        x = self.nodes[face]
        parts = np.zeros((self.dim, len(face), face.shape[1], face.shape[1]))
        for at, weight in RULE[self.dim - 1]:
            n, d = shapes(self.dim - 1, at)
            along = np.einsum("eni,nj->eij", x, d)
            if self.dim == 2:
                normal = np.stack([along[:, 1, 0], -along[:, 0, 0]], 1)
            else:
                normal = np.cross(along[:, :, 0], along[:, :, 1])
            out = np.einsum("ei,ei->e", normal, np.einsum("eni,n->ei", x, n) - centre)
            normal *= np.sign(out)[:, None]
            parts -= weight * np.einsum("ei,n,m->ienm", normal, n, n)
        wide, count = face.shape[1], len(self.nodes)
        rows, columns = np.repeat(face, wide, 1).ravel(), np.tile(face, (1, wide)).ravel()
        return [sp.csr_matrix((p.ravel(), (rows, columns)), (count, count)) for p in parts]

    def _partners(self) -> None:
        """A node on a far side is one on the near side, a step further."""
        at = self.nodes / self.steps
        self.shift = (at > 1 - 1e-7).astype(int)
        self.shift[:, self.ties :] = 0
        base = np.round(at - self.shift, 6) + 0.0
        first = {tuple(p): i for i, p in enumerate(base) if not self.shift[i].any()}
        self.own = np.array([first[tuple(p)] for p in base])  # no partner is a KeyError

    def _bodies(self, which: np.ndarray) -> list[tuple[np.ndarray, int]]:
        """The bodies some elements make in the whole crystal: which elements are of each, and along
        how many ways it reaches from cell to cell without end."""
        cells, count = self.cells[which], len(self.nodes)
        rows = np.repeat(cells[:, 0], cells.shape[1])
        links = sp.csr_matrix((np.ones(len(rows)), (rows, cells.ravel())), (count, count))
        _, lump = connected_components(links, directed=False)
        used = np.unique(cells)
        # A way from lump to lump over a side is a step in the lattice. A way round to the start
        # that has steps in it leads to another cell.
        steps = self.shift[used].tolist()
        ways = {
            (a, b, tuple(step))
            for a, b, step in zip(lump[used], lump[self.own[used]], steps, strict=True)
            if any(step)
        }
        left, out = set(lump[used].tolist()), []
        while left:
            place, more = {min(left): np.zeros(self.dim)}, True
            while more:
                more = False
                for a, b, step in ways:  # a node of a is one of b, a step further
                    if (a in place) != (b in place):
                        if a in place:
                            place[b] = place[a] - step
                        else:
                            place[a] = place[b] + step
                        more = True
            loops = [place[b] + step - place[a] for a, b, step in ways if a in place]
            of = np.isin(lump[cells[:, 0]], list(place))
            out.append((which[of], int(np.linalg.matrix_rank([*loops, np.zeros(self.dim)]))))
            left -= set(place)
        return out

    def _hangs_together(self) -> None:
        """What is in the cell must be one body that reaches from cell to cell along every periodic
        axis; else it falls apart and stops no wave, for none can pass."""
        first, *others = self._bodies(np.arange(len(self.cells)))
        if others:
            raise ValueError("some of the cell hangs in empty space, joined to nothing")
        if first[1] < self.ties:
            raise ValueError("nothing joins the cell to the next one along a periodic direction")

    def _families(self) -> list[Family]:
        """Waves that do not mix. In a 2D model, motion along z goes its own way, through solids
        only. In those that do not reach the next cell nothing travels, and they are left out."""
        solid = not self.is_fluid.all()
        if not solid:
            return [Family(self, "sound", [])]
        if self.dim == 3:
            return [Family(self, "all directions", [0, 1, 2])]
        out = [Family(self, "in the plane", [0, 1])]
        far = [some for some, ways in self._bodies(np.flatnonzero(~self.is_fluid)) if ways]
        if far:
            out.append(Family(self, "along z", [2], np.concatenate(far)))
        return out

    # -- waves -----------------------------------------------------------------------------

    def waves(self, k: np.ndarray, count: int) -> dict:
        """The ``count`` lowest of all families: frequencies in Hz, the family's number, the modes
        (ux, uy, uz, p at all nodes), what ``describe`` says of them, and the largest residual."""
        k = np.asarray(k, float)
        still = not np.any(np.abs(k * self.steps) > STILL)
        if still:  # right at 0 waves and mere shifts are alike
            k = np.where(np.arange(self.dim) < self.ties, STILL, 0) / self.steps
        found = [f.solve(k, count) for f in self.families]
        squares = np.concatenate([s for s, _, _ in found])
        order = np.argsort(squares, kind="stable")[:count]
        modes = np.concatenate([m for _, m, _ in found])[order]
        squares = np.where(squares > self.none, squares, 0)[order]
        frequency = np.sqrt(squares) / (2 * np.pi)
        if still:  # the waves that would stand still at k = 0
            fastest = max(s for m in self._real() for s in speeds(m))
            frequency[frequency < 1.5 * fastest * np.linalg.norm(k) / (2 * np.pi)] = 0
        said = [self.describe(m, s, k) for m, s in zip(modes, squares, strict=True)]
        return {
            "frequency": frequency,
            "square": squares,
            "family": np.repeat(np.arange(len(found)), count)[order],
            "said": np.array(said),
            "plot": [self.look(m, s) for m, s in zip(modes, squares, strict=True)],
            "modes": modes.astype(np.complex64),
            "residual": max(r for _, _, r in found),
        }

    def describe(self, mode: np.ndarray, square: float, k: np.ndarray) -> np.ndarray:
        """For the background and each part, in parts of 1: the motion energy that is in it; and of
        a solid part's own energy, what is a shift of the whole, and what a turn about its middle. A
        part that crosses a side is put together again, with the phase of each of its pieces."""
        u, p = mode[:, :3], mode[:, PRESSURE]
        out = np.zeros((len(self.media), 3))
        for i, (mass, flow) in enumerate(zip(self.motion, self.flow, strict=True)):
            moved = sum(np.vdot(u[:, j], mass @ u[:, j]).real for j in range(3))
            out[i, 0] = moved + (np.vdot(p, flow @ p).real / square**2 if square else 0)
        for i in {i for i, _, _ in self.bodies}:
            own = [(step * self.steps, mass) for j, step, mass in self.bodies if j == i]
            weigh = [(np.asarray(m.sum(1)).ravel(), self.nodes - r) for r, m in own]
            middle = sum(w @ x for w, x in weigh) / sum(w.sum() for w, _ in weigh)
            pull, square_of = 0, 0
            for (r, mass), (_, at) in zip(own, weigh, strict=True):
                x = np.zeros((len(at), 3))
                x[:, : self.dim] = at - middle
                turns = np.eye(3)[[2] if self.dim == 2 else [0, 1, 2]]
                rigid = [np.tile(axis, (len(x), 1)) for axis in np.eye(3)]
                rigid = np.array([*rigid, *(np.cross(axis, x) for axis in turns)])
                heavy = np.array([mass @ one for one in rigid])
                pull = pull + np.exp(-1j * k @ r) * np.einsum("anc,nc->a", heavy, u)
                square_of = square_of + np.einsum("anc,bnc->ab", heavy, rigid)
            if out[i, 0] > 0:
                shift, turn = (
                    (pull[w].conj() @ np.linalg.pinv(square_of[w, w]) @ pull[w]).real / out[i, 0]
                    for w in (slice(3), slice(3, None))
                )
                out[i, 1:] = shift, turn
        out[:, 0] /= out[:, 0].sum()
        return out

    def look(self, mode: np.ndarray, square: float) -> dict:
        """What a picture of a mode shows, in numbers: the parts of its motion energy along x, y
        and z, the least motion over the most, and where the most is, if not everywhere."""
        along = np.array([sum(np.vdot(u, m @ u).real for m in self.motion) for u in mode[:, :3].T])
        cells = self.cells[self.is_fluid]
        if len(cells) and square:
            rho = self._of(lambda m: m["density"])[self.is_fluid]
            for _, slope, volume in self.points:
                pull = np.einsum("eni,en->ei", slope[self.is_fluid], mode[cells, PRESSURE])
                part = (np.abs(pull) ** 2 * (volume[self.is_fluid] / rho)[:, None]).sum(0)
                along[: self.dim] += part / square
        far = np.maximum(*(np.linalg.norm(u, axis=1) for u in self.movement(mode, square)))
        most = int(far.argmax())
        inside = sorted({int(i) for i in self.inside[(self.cells == most).any(1)]})
        evenly = far.min() > 0.98 * far.max()
        return {
            "along": along / along.sum(),
            "least": float(far.min() / far.max()),
            "at_mm": None if evenly else self._as_given(self.nodes[most] * 1e3),
            "in": "all of it" if evenly else " on ".join(self.names[i] for i in reversed(inside)),
        }  # fmt: skip

    def _as_given(self, at: np.ndarray) -> list[float]:
        """A place (in mm) in the cell as it was asked for."""
        out = at - self.moved
        out = np.where(self.moved != 0, out % (self.steps * 1e3), out)
        return [round(float(x), 3) for x in out]

    def movement(self, mode: np.ndarray, square: float) -> tuple[np.ndarray, np.ndarray]:
        """How the nodes of the solid and those of the fluid move, for pictures. At a wall both have
        a value, since an ideal fluid slides."""
        solid, fluid = mode[:, :3], np.zeros((len(mode), 3), complex)
        cells = self.cells[self.is_fluid]
        if len(cells) and square > 0:
            total = np.zeros(len(mode))
            rho = self._of(lambda m: m["density"])[self.is_fluid]
            for _, slope, volume in self.points:
                v = volume[self.is_fluid]
                pull = np.einsum("eni,en->ei", slope[self.is_fluid], mode[cells, PRESSURE])
                for column in cells.T:
                    np.add.at(total, column, v)
                    np.add.at(fluid[:, : self.dim], column, pull * (v / rho)[:, None])
            fluid /= (np.maximum(total, 1e-300) * square)[:, None]
        return solid, fluid


class Family:
    """The unknowns of waves that mix, their matrices, and their modes."""

    def __init__(
        self, cell: Cell, name: str, moves: list[int], some: np.ndarray | None = None
    ) -> None:
        """``some``: the solid elements that move, if not all."""
        self.cell, self.name = cell, name
        some = ~cell.is_fluid if some is None else some
        solid = np.unique(cell.cells[some]) if moves else np.empty(0, int)
        fluid = np.unique(cell.cells[cell.is_fluid]) if moves != [2] else np.empty(0, int)
        self.node = np.concatenate([np.tile(solid, len(moves)), fluid])
        self.kind = np.concatenate([np.repeat(moves, len(solid)), np.full(len(fluid), PRESSURE)])
        self.kind = self.kind.astype(int)
        place = np.full((4, len(cell.nodes)), -1)
        place[self.kind, self.node] = np.arange(len(self.node))
        self.free, self.column = np.unique(
            place[self.kind, cell.own[self.node]], return_inverse=True
        )
        mass = sum(cell.motion)
        on = [np.flatnonzero(self.kind == i) for i in range(4)]

        def big(blocks: dict) -> sp.csr_matrix:
            """A matrix of all unknowns out of one for each pair of kinds."""
            rows, columns, values = [], [], []
            for (i, j), block in blocks.items():
                part = block[self.node[on[i]]][:, self.node[on[j]]].tocoo()
                rows.append(on[i][part.row])
                columns.append(on[j][part.col])
                values.append(part.data)
            size = (len(self.node),) * 2
            if not rows:
                return sp.csr_matrix(size)
            places = (np.concatenate(rows), np.concatenate(columns))
            return sp.csr_matrix((np.concatenate(values), places), size)

        if moves == [2]:
            stiff = {(2, 2): cell.shear}
        else:
            stiff = {(i, j): cell.stiff[i, j] + (cell.shear if i == j else 0 * cell.shear)
                     for i in moves for j in moves}  # fmt: skip
        self.k_solid, self.m_solid = big(stiff), big({(i, i): mass for i in moves})
        self.scale, self.mixed = 1.0, bool(len(solid) and len(fluid))
        flow = big({(3, 3): sum(cell.flow)}) if len(fluid) else big({})
        squeeze = big({(3, 3): cell.squeeze}) if len(fluid) else big({})
        meet = big({})
        if self.mixed:  # p is counted in units that make both halves alike in size
            a, b = self.k_solid.diagonal(), flow.diagonal()
            self.scale = float(np.sqrt(a[a > 0].mean() / b[b > 0].mean()))
            meet = big({(i, 3): cell.meet[i] for i in moves}) * self.scale
        self.k_fluid, self.m_fluid = flow * self.scale**2, squeeze * self.scale**2
        self.c, self.loose = meet, 0

    def count_loose(self, k: np.ndarray) -> None:
        """Some solutions with w = 0 are no waves: a solid that floats in a fluid may lie anywhere,
        and a fluid shut into a solid may be under any pressure. They are
        counted at a k where all waves are far from 0, and ``solve`` leaves as many out at every k.
        Those left are waves: a long rod in a fluid that slides has w = 0 only if k is across it."""
        if self.mixed:
            ask = 8
            while True:
                squares = self._modes(self._parts(k)[1], ask)[0]
                self.loose = int((squares < self.cell.none).sum())
                if self.loose < ask:
                    break
                ask *= 2

    def _parts(self, k: np.ndarray) -> tuple[sp.csr_matrix, list]:
        """P, and all matrices with the phase shift put in."""
        cell = self.cell
        turn = np.exp(1j * (cell.shift @ (k * cell.steps)))[self.node]
        size = (len(self.node), len(self.free))
        p = sp.csr_matrix((turn, (np.arange(len(turn)), self.column)), size)
        every = (self.k_solid, self.m_solid, self.k_fluid, self.m_fluid, self.c)
        return p, [(p.conj().T @ a @ p).tocsc() for a in every]

    def solve(self, k: np.ndarray, count: int) -> tuple[np.ndarray, np.ndarray, float]:
        """The lowest w^2 with their modes, and the largest residual. Raises if one is missing."""
        cell = self.cell
        p, parts = self._parts(k)
        more = 6
        while True:
            ask = count + self.loose + more
            if ask > len(self.free) - 2:
                raise RuntimeError("the mesh is too coarse for so many bands")
            squares, v, left = self._modes(parts, ask)
            # Count at a place where the frequencies leave room.
            need = self.loose + count
            room = np.diff(squares[need - 1 :]) > 1e-5 * np.abs(squares[need:])
            room &= squares[need:] > cell.none  # below it all is rounding
            for at in need + np.flatnonzero(room):
                found = self._below(parts, (squares[at - 1] + squares[at]) / 2)
                if found is not None:
                    break
            else:
                found, at = -1, 0
            if found == at:
                break
            if more > 60:
                raise RuntimeError(f"the count of modes does not agree at k = {k}")
            more *= 3
        pick = slice(self.loose, need)
        full = p @ v[:, pick]
        modes = np.zeros((count, len(cell.nodes), 4), complex)
        modes[:, self.node, self.kind] = full.T
        modes[:, :, PRESSURE] *= self.scale
        return squares[pick], modes, float(left[pick].max())

    def _modes(self, parts: list, ask: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        k_solid, m_solid, k_fluid, m_fluid, c = parts
        low = self.cell.low
        a, b = k_solid + k_fluid - c, m_solid + m_fluid + c.conj().T
        first = np.random.default_rng(1).normal(size=a.shape[0]) + 0j
        # Below every w^2, and with the fluid's rows over ``low``, a - low b is Hermitian and needs
        # no pivoting.
        rows = np.where(self.kind[self.free] == PRESSURE, 1 / low, 1) if self.mixed else 1.0
        lu = _factor(self._d(parts, low))

        def inverse(x: np.ndarray) -> np.ndarray:
            return lu.solve(rows * x.ravel())

        if self.mixed:
            step = sla.LinearOperator(a.shape, lambda x: inverse(b @ x), dtype=complex)
            values, v = sla.eigs(step, ask, which="LM", v0=first, tol=1e-10)
            squares = (low + 1 / values).real
        else:
            step = sla.LinearOperator(a.shape, inverse, dtype=complex)
            squares, v = sla.eigsh(a, ask, b, sigma=low, which="LM", v0=first, OPinv=step,
                                    tol=1e-10)  # fmt: skip
        order = np.argsort(squares)
        squares, v = squares[order], v[:, order]
        weight = b @ v
        left = np.linalg.norm(a @ v - weight * squares, axis=0)
        return squares, v, left / (np.linalg.norm(weight, axis=0) * (np.abs(squares) - low))

    def _d(self, parts: list, at: float) -> sp.csc_matrix:
        k_solid, m_solid, k_fluid, m_fluid, c = parts
        if self.mixed:
            return (k_solid - at * m_solid - c - c.conj().T + k_fluid / at - m_fluid).tocsc()
        return (k_solid + k_fluid - at * (m_solid + m_fluid)).tocsc()

    def _below(self, parts: list, at: float) -> int | None:
        """How many modes have w^2 < ``at``: the negative pivots of D. None if they say nothing."""
        d = self._d(parts, at)
        lu = _factor(d)
        x = np.random.default_rng(0).normal(size=d.shape[0]) + 0j
        exact = np.linalg.norm(lu.solve(d @ x) - x) < 1e-4 * np.linalg.norm(x)
        if not exact or not np.array_equal(lu.perm_r, lu.perm_c):
            return None
        return int((lu.U.diagonal().real < 0).sum())


def _factor(a: sp.csc_matrix) -> sla.SuperLU:
    """With the same order for rows and columns, so that the pivots keep the signs of ``a``."""
    return sla.splu(a, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0,
                    options={"SymmetricMode": True})  # fmt: skip
