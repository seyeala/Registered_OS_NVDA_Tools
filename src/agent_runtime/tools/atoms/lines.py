"""What runs along lines through the zone: electron bands and the vibrations of the atoms."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import seekpath
from ase import Atoms

if TYPE_CHECKING:
    from dft import Espresso

GAP = 0.02  # eV: less is none
SPOTS = 0.03  # distance of wave vectors on the path in 1/Å
UNSTABLE = -0.3  # THz: less is not a rounding error


def path(atoms: Atoms, step: float) -> tuple[Atoms, np.ndarray, np.ndarray, list[Any]]:
    """The cell that the names of the corners are for, wave vectors, how far along, the corners."""
    found = seekpath.get_path((atoms.cell[:], atoms.get_scaled_positions(), atoms.numbers))
    cell = Atoms(found["primitive_types"], cell=found["primitive_lattice"], pbc=True,
                 scaled_positions=found["primitive_positions"])  # fmt: skip
    back = np.array(found["reciprocal_primitive_lattice"])
    corners = found["point_coords"]
    spots: list[np.ndarray] = []
    far: list[float] = []
    marks: list[Any] = []
    along, last = 0.0, None
    for one, two in found["path"]:
        a, b = np.array(corners[one]), np.array(corners[two])
        length = float(np.linalg.norm((b - a) @ back))
        count = max(4, round(length / step))
        if last != one:
            if last is not None:  # a jump: both corners at one place
                marks[-1][1] += "|" + _name(one)
            else:
                marks.append([along, _name(one)])
            spots.append(a)
            far.append(along)
        for i in range(1, count + 1):
            spots.append(a + (b - a) * i / count)
            far.append(along + length * i / count)
        along, last = along + length, two
        marks.append([along, _name(two)])
    return cell, np.array(spots), np.array(far), marks


def _name(corner: str) -> str:
    return "Γ" if corner == "GAMMA" else corner


def _picture(
    far: np.ndarray, rows: list[tuple[np.ndarray, str, str]], marks: list[Any], label: str,
    limits: tuple[float, float] | None, zero: bool, file: Path,
) -> None:
    figure, axes = plt.subplots(figsize=(7, 4.6), dpi=160)
    for values, color, name in rows:
        for i in range(values.shape[1]):
            axes.plot(far, values[:, i], color=color, lw=1.4, label=name if not i else None)
    for at, _ in marks:
        axes.axvline(at, color="#c9ccd1", lw=0.7, zorder=0)
    if zero:
        axes.axhline(0, color="#8a8f98", lw=0.8, ls="--", zorder=0)
    axes.set_xticks([m[0] for m in marks], [m[1] for m in marks])
    axes.set_xlim(far[0], far[-1])
    if limits:
        axes.set_ylim(*limits)
    axes.set_ylabel(label)
    axes.spines[["top", "right"]].set_visible(False)
    if len(rows) > 1:
        axes.legend(frameon=False, loc="upper right")
    figure.tight_layout()
    figure.savefig(file)
    plt.close(figure)


def bands(code: Espresso, atoms: Atoms, out: Path) -> dict[str, Any]:
    from dft import _edges

    cell, spots, far, marks = path(atoms, SPOTS)
    code.say("electron bands")
    here = code.work / "bands"
    base = code.pw(cell, "scf", folder=here)
    full = -(-base["electrons"] // 2)
    count = full + max(6, full // 2)
    mesh = code.pw(cell, "nscf", bands=count, folder=here)
    line = code.pw(cell, "bands", bands=count, spots=spots, folder=here)
    lows, highs = zip(*(_edges(line | {"fermi": base["fermi"]} if f is line else mesh)
                        for f in (mesh, line)), strict=True)  # fmt: skip
    low, high = max(lows), min(highs)
    metal = high - low < GAP or not all(h > lo for h, lo in zip(highs, lows, strict=True))
    zero = base["fermi"] if metal else low
    levels = line["levels"] - zero
    half = levels.shape[1] // 2
    rows = (
        [(levels[:, :half], "#2a62c9", "spin up"), (levels[:, half:], "#d1495b", "spin down")]
        if base["spin"] else [(levels, "#2a62c9", "")]
    )
    label = "Energy above the Fermi level (eV)" if metal else "Energy above the filled bands (eV)"
    _picture(far, rows, marks, label, (-12, 8), True, out / "bands.png")
    np.savez_compressed(out / "bands.npz", wave_vectors=spots, along=far, energies_eV=levels)
    if metal:
        return {"gap_eV": 0, "kind": "a metal: bands cross the Fermi level"}
    flat = line["levels"]
    top = np.unravel_index(np.where(flat <= low + 1e-6, flat, -np.inf).argmax(), flat.shape)[0]
    foot = np.unravel_index(np.where(flat >= high - 1e-6, flat, np.inf).argmin(), flat.shape)[0]
    # At each wave vector of the path, from the highest filled to the lowest empty level.
    direct = min(
        float(row[row > low + 1e-6].min() - row[row <= low + 1e-6].max()) for row in flat
    )
    return {
        "gap_eV": round(high - low, 3),
        "kind": "direct" if direct - (high - low) < 0.01 else "indirect",
        "smallest_direct_gap_eV": round(direct, 3),
        "highest_filled_at": _where(far[top], marks),
        "lowest_empty_at": _where(far[foot], marks),
    }


def _where(at: float, marks: list[Any]) -> str:
    for (a, one), (b, two) in zip(marks, marks[1:], strict=False):
        if a - 1e-9 <= at <= b + 1e-9:
            part = (at - a) / (b - a)
            left, right = one.split("|")[-1], two.split("|")[0]
            if part < 1e-6:
                return left
            return right if part > 1 - 1e-6 else f"{part:.2f} of the way from {left} to {right}"
    return "?"


def phonons(code: Espresso, atoms: Atoms, out: Path) -> dict[str, Any]:
    from dft import Q_STEP, QUIET, THZ, _alike

    cell, spots, far, marks = path(atoms, SPOTS)
    code.say("vibrations: the electrons at rest")
    here = code.work / "phonons"
    if code.fixed:
        code.mesh = max(code.mesh, QUIET)
    base = code.pw(cell, "scf", folder=here)
    mesh = code.divide(cell, Q_STEP)
    code.say(f"vibrations: {_alike(cell, mesh)} wave vectors")
    pools = code.pools(_alike(cell, code.divide(cell, code.mesh)))
    order = (
        "phonons\n&inputph\n prefix='x', outdir='./save', fildyn='dyn', tr2_ph=1e-14, "
        f"ldisp=.true., nq1={mesh[0]}, nq2={mesh[1]}, nq3={mesh[2]}"
        + (", epsil=.true." if code.fixed else "")
    )
    code.lasting("ph.x", order + "\n/\n", order + ", recover=.true.\n/\n", here, pools)
    code.program("q2r.x", "&input\n fildyn='dyn', zasr='crystal', flfrc='fc'\n/\n", here)
    code.program(
        "matdyn.x",
        "&input\n asr='crystal', flfrc='fc', flfrq='freq', flvec='modes', "
        "q_in_cryst_coord=.true.\n/\n"
        f"{len(spots)}\n" + "\n".join(" ".join(f"{x:.8f}" for x in q) for q in spots) + "\n",
        here,
    )
    found = _frequencies(here / "freq", len(spots), 3 * len(cell)) * THZ
    _picture(far, [(found, "#2a62c9", "")], marks, "Frequency (THz)", None, True,
             out / "phonons.png")  # fmt: skip
    np.savez_compressed(out / "phonons.npz", wave_vectors=spots, along=far, frequencies_THz=found)
    least, mode = np.unravel_index(found.argmin(), found.shape)
    moves = _motion((here / "modes").read_text(), len(spots), len(cell))
    names = cell.get_chemical_symbols()
    centre = int(np.abs(spots).sum(axis=1).argmin())
    at = {
        name: [round(float(x), 2) for x in np.sort(found[int(np.abs(far - x0).argmin())])][:30]
        for x0, name in marks if "|" not in name
    }
    answer: dict[str, Any] = {
        "highest_THz": round(float(found.max()), 2),
        "at_corners_THz": at,
        "modes_at_Γ": [
            {"THz": round(float(x), 2), "motion": _who(moves[centre][i], names)}
            for i, x in enumerate(found[centre])
        ][:30],
        "stable": bool(found.min() > UNSTABLE),
        "mesh_of_wave_vectors": "x".join(map(str, mesh)),
    }
    if not answer["stable"]:
        answer["lowest"] = {"THz": round(float(found.min()), 2),
                            "at": _where(far[least], marks),
                            "motion": _who(moves[least][mode], names)}  # fmt: skip
    if base["electrons"] % 2 == 0 and code.fixed:
        text = (here / "ph.x.out").read_text(errors="replace")
        if "Dielectric constant in cartesian axis" in text:
            block = text.split("Dielectric constant in cartesian axis")[-1].splitlines()[2:5]
            numbers = [[float(x) for x in row.strip(" ()\n").split()] for row in block]
            answer["dielectric_constant_at_light"] = [round(numbers[i][i], 2) for i in range(3)]
    return answer


def _motion(text: str, count: int, atoms: int) -> np.ndarray:
    """How far each atom moves, squared, in each mode of each wave vector."""
    rows = [x.strip(" ()").split() for x in text.splitlines() if x.lstrip().startswith("(")]
    parts = np.array(rows, float).reshape(count, 3 * atoms, atoms, 6)
    return (parts**2).sum(axis=3)


def _who(moves: np.ndarray, names: list[str]) -> dict[str, float]:
    """The part of each element in the motion, the biggest first."""
    parts = {e: sum(m for m, n in zip(moves, names, strict=True) if n == e) for e in set(names)}
    return {e: round(float(p / moves.sum()), 2)
            for e, p in sorted(parts.items(), key=lambda x: (-x[1], x[0]))}  # fmt: skip


def _frequencies(file: Path, count: int, modes: int) -> np.ndarray:
    words = file.read_text().split("/", 1)[1].split()
    # Before the modes of each wave vector stand its place and, in newer versions, one number more.
    return np.array(words, float).reshape(count, -1)[:, -modes:]
