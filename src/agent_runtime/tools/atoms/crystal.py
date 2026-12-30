"""A crystal: building it, its cells, and its elastic constants from the stresses of strained cells.

Stresses and strains are written as six numbers, xx yy zz yz xz xy, shear strains twice their tensor
value; a pull is positive. Axes: a along x, b in the x-y plane, for the conventional cell.
"""

from __future__ import annotations

import warnings
from collections.abc import Callable
from typing import Any

import numpy as np
import spglib
from ase import Atoms
from ase.data import atomic_masses, atomic_numbers, covalent_radii
from ase.formula import Formula
from ase.spacegroup import crystal as place

warnings.filterwarnings("ignore", category=DeprecationWarning)

PAIRS = ((0, 0), (1, 1), (2, 2), (1, 2), (0, 2), (0, 1))
STRAIN = 0.005
A3_TO_CM3 = 1e-24
AMU = 1.66053907e-24
CLOSE = 0.6  # of the sum of two covalent radii: atoms nearer than this are a mistake
NOISE = 0.02  # Å: what an optimizer may leave of a symmetry


def build(spec: dict[str, Any]) -> Atoms:
    """The smallest cell of a described crystal. Raises ValueError with what to change."""
    names = [atom["element"] for atom in spec["atoms"]]
    for name in names:
        if name not in atomic_numbers or not atomic_numbers[name]:
            raise ValueError(f"{name!r} is not a chemical element")
    try:
        atoms = place(
            names, [atom["at"] for atom in spec["atoms"]], spacegroup=spec["space_group"],
            setting=spec["origin"], cellpar=spec["cell"], onduplicates="error",
        )
    except Exception as error:
        raise ValueError(
            f"no crystal of space group {spec['space_group']} (origin {spec['origin']}) can be "
            f"made from this: {str(error)[:200]}"
        ) from None
    atoms = Atoms(atoms.get_chemical_symbols(), cell=atoms.cell, pbc=True,
                  scaled_positions=atoms.get_scaled_positions())  # fmt: skip
    if not atoms.get_volume() > 0:
        raise ValueError("these angles do not make a cell")
    nearest, pair = _nearest(atoms)
    if nearest < CLOSE:
        raise ValueError(
            f"{pair[0]} and {pair[1]} atoms are only {pair[2]:.2f} Å apart: check the positions, "
            "the cell and the origin of the space group"
        )
    try:
        wanted = Formula(spec["formula"]).reduce()[0].count()
    except Exception:
        raise ValueError(f"{spec['formula']!r} is not a chemical formula") from None
    if atoms.symbols.formula.reduce()[0].count() != wanted:
        raise ValueError(
            f"these positions make {_formula(atoms, spec)}, not {spec['formula']}: a position "
            "that is not exactly on its special site gives too many atoms. Check "
            "the positions and the origin"
        )
    found = symmetry(atoms)
    if _family(found.number) < _family(spec["space_group"]):
        raise ValueError(
            f"this cell has the lower symmetry of {found.international} ({found.number}), not "
            f"that of space group {spec['space_group']}: check a, b, c and the angles"
        )
    return primitive(atoms)


def _formula(atoms: Atoms, spec: dict[str, Any]) -> str:
    """With the elements in the order of the one who asked: SiO2 and not O2Si."""
    counts = atoms.symbols.formula.reduce()[0].count()
    order = sorted(counts, key=lambda e: spec["formula"].find(e) % 1000)
    return "".join(f"{e}{counts[e] if counts[e] > 1 else ''}" for e in order)


def _family(number: int) -> int:
    """Triclinic, monoclinic, orthorhombic, tetragonal, trigonal, hexagonal, cubic: 0 to 6."""
    return sum(number > last for last in (2, 15, 74, 142, 167, 194))


def _nearest(atoms: Atoms) -> tuple[float, tuple[str, str, float]]:
    from ase.neighborlist import neighbor_list

    radii = covalent_radii[atoms.numbers]
    first, second, far = neighbor_list("ijd", atoms, 2 * CLOSE * float(radii.max()) + 0.1)
    if not len(far):
        return np.inf, ("", "", np.inf)
    part = far / (radii[first] + radii[second])
    i = int(part.argmin())
    names = atoms.get_chemical_symbols()
    return float(part[i]), (names[first[i]], names[second[i]], float(far[i]))


def _standard(atoms: Atoms, smallest: bool, near: float) -> Atoms:
    found = spglib.standardize_cell(
        (atoms.cell[:], atoms.get_scaled_positions(), atoms.numbers),
        to_primitive=smallest, no_idealize=False, symprec=near,
    )
    if found is None:
        return atoms.copy()
    cell, spots, numbers = found
    return Atoms(numbers, cell=cell, scaled_positions=spots, pbc=True)


def primitive(atoms: Atoms, near: float = 1e-3) -> Atoms:
    return _standard(atoms, True, near)


def conventional(atoms: Atoms, near: float = 1e-3) -> Atoms:
    return _standard(atoms, False, near)


def symmetry(atoms: Atoms, near: float = 1e-3) -> Any:
    found = spglib.get_symmetry_dataset(
        (atoms.cell[:], atoms.get_scaled_positions(), atoms.numbers), symprec=near
    )
    if found is None:
        raise RuntimeError("the symmetry of the crystal was not found")
    return found


def settled(atoms: Atoms, start: Atoms) -> Atoms:
    """The crystal in the symmetry it began with, if no more than an optimizer's rest is missing.

    Forces keep the symmetry, so a small departure is noise; a large one is left as it is.
    """
    number = symmetry(start).number
    if symmetry(atoms).number == number or symmetry(atoms, NOISE).number != number:
        return atoms
    return primitive(atoms, NOISE)


def density(atoms: Atoms) -> float:
    """In kg/m3."""
    mass = sum(atomic_masses[n] for n in atoms.numbers) * AMU
    return float(mass / (atoms.get_volume() * A3_TO_CM3) * 1000)


def told(atoms: Atoms, spec: dict[str, Any]) -> dict[str, Any]:
    """What an agent should know of a crystal."""
    whole, found = conventional(atoms), symmetry(atoms)
    numbers = whole.cell.cellpar()
    return {
        "formula": _formula(atoms, spec),
        "space_group": f"{found.international} ({found.number})",
        "cell": {k: round(float(v), 4) for k, v in
                 zip(("a_A", "b_A", "c_A", "alpha", "beta", "gamma"), numbers, strict=True)},
        "atoms_in_this_cell": len(whole),
        "atoms_in_smallest_cell": len(primitive(atoms)),
        "density_kg_m3": round(density(atoms), 1),
        "atoms": [
            {"element": e, "at": [round(float(x) % 1, 5) % 1 for x in spot]}
            for e, spot in zip(whole.get_chemical_symbols(), whole.get_scaled_positions(),
                               strict=True)
        ][:40],
    }  # fmt: skip


# -- elastic constants ----------------------------------------------------------------------


def six(tensor: np.ndarray) -> np.ndarray:
    return np.array([(tensor[i, j] + tensor[j, i]) / 2 for i, j in PAIRS])


def strained(atoms: Atoms, strain: np.ndarray) -> Atoms:
    change = np.eye(3)
    for value, (i, j) in zip(strain, PAIRS, strict=True):
        change[i, j] += value if i == j else value / 2
        if i != j:
            change[j, i] += value / 2
    out = atoms.copy()
    out.set_cell(atoms.cell[:] @ change, scale_atoms=True)
    return out


def _turn(r: np.ndarray) -> np.ndarray:
    """How six stresses change when the crystal is turned by r."""
    k = np.empty((6, 6))
    for row, (i, j) in enumerate(PAIRS):
        for col, (p, q) in enumerate(PAIRS):
            k[row, col] = r[i, p] * r[j, q] + (r[i, q] * r[j, p] if p != q else 0)
    return k


def _free(atoms: Atoms) -> np.ndarray:
    """All 6x6 matrices of constants that the crystal's symmetry allows, as a basis."""
    cell = atoms.cell[:].T
    turns = [_turn(cell @ r @ np.linalg.inv(cell)) for r in symmetry(atoms).rotations]
    rows = []
    for i in range(6):
        for j in range(i, 6):
            unit = np.zeros((6, 6))
            unit[i, j] = unit[j, i] = 1
            rows.append(np.mean([k @ unit @ k.T for k in turns], axis=0).ravel())
    _, size, basis = np.linalg.svd(np.array(rows))
    return basis[: int((size > 1e-6).sum())].reshape(-1, 6, 6)


def strains_needed(atoms: Atoms) -> list[int]:
    """The fewest of the six strains whose stresses give all constants."""
    basis = _free(atoms)
    chosen: list[int] = []

    def rank(which: list[int]) -> int:
        return int(np.linalg.matrix_rank(basis[:, :, which].reshape(len(basis), -1), tol=1e-6))

    while rank(chosen) < len(basis):
        chosen.append(max(range(6), key=lambda i: (rank([*chosen, i]), -i)))
    return chosen


Stresses = Callable[[list[Atoms]], list[np.ndarray]]


def elastic(atoms: Atoms, stresses: Stresses) -> dict[str, Any]:
    """Elastic constants of a relaxed crystal. ``stresses`` lets the atoms of strained cells
    settle and gives their six stresses in GPa."""
    whole = conventional(atoms)
    small = primitive(atoms)
    which = strains_needed(small)
    cells = [
        strained(small, sign * STRAIN * np.eye(6)[i]) for i in which for sign in (1, -1)
    ]
    found = stresses(cells)
    columns = np.array(
        [(found[2 * n] - found[2 * n + 1]) / (2 * STRAIN) for n in range(len(which))]
    )
    basis = _free(small)
    table = np.array([b[:, which].T.ravel() for b in basis]).T
    shares, *_ = np.linalg.lstsq(table, columns.ravel(), rcond=None)
    c = np.tensordot(shares, basis, 1)
    c = (c + c.T) / 2
    off = float(np.abs(table @ shares - columns.ravel()).max() / np.abs(c).max())
    stiff = np.linalg.eigvalsh(c)
    out: dict[str, Any] = {
        "constants_GPa": {
            f"C{i + 1}{j + 1}": round(float(c[i, j]), 2)
            for i in range(6) for j in range(i, 6) if abs(c[i, j]) > 1e-3 * np.abs(c).max()
        },
        "axes": "x along a, z across a and b, of the cell given here "
        f"(angles {', '.join(f'{x:g}' for x in np.round(whole.cell.cellpar()[3:], 2))})",
        "stable": bool(stiff[0] > 0),
        "misfit_with_symmetry": round(off, 4),
    }
    if stiff[0] <= 0:
        return out
    return out | {"many_small_grains": polycrystal(c, density(atoms))}


def polycrystal(c: np.ndarray, weight: float) -> dict[str, Any]:
    """The constants of a solid of many small grains lying every way (Voigt, Reuss, Hill)."""
    s = np.linalg.inv(c)
    bulk = [(c[:3, :3].sum()) / 9, 1 / s[:3, :3].sum()]
    shear = [
        (np.trace(c[:3, :3]) - (c[0, 1] + c[0, 2] + c[1, 2]) + 3 * np.trace(c[3:, 3:])) / 15,
        15 / (4 * np.trace(s[:3, :3]) - 4 * (s[0, 1] + s[0, 2] + s[1, 2])
              + 3 * np.trace(s[3:, 3:])),
    ]  # fmt: skip
    k, g = float(np.mean(bulk)), float(np.mean(shear))
    young, nu = 9 * k * g / (3 * k + g), (3 * k - 2 * g) / (2 * (3 * k + g))
    return {
        "E_GPa": round(young, 2),
        "nu": round(nu, 4),
        "density": round(weight, 1),
        "bulk_GPa": round(k, 2),
        "shear_GPa": round(g, 2),
        "shear_lowest_highest_GPa": [round(float(shear[1]), 2), round(float(shear[0]), 2)],
        "speed_pressure_wave_m_s": round(float(np.sqrt((k + 4 * g / 3) * 1e9 / weight))),
        "speed_shear_wave_m_s": round(float(np.sqrt(g * 1e9 / weight))),
    }
