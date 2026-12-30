"""Density functional theory with Quantum ESPRESSO: one crystal, from its cell to its properties.

Functional PBEsol, and PBE for magnets, whose cells PBEsol makes much too small. Pseudopotentials
and cutoffs of the SSSP library. The wave vector mesh and the
cutoff are made finer until stresses, and how they change with a strain, stand still.
"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import traceback
import xml.etree.ElementTree as Tree
from collections.abc import Callable
from pathlib import Path
from typing import Any

import crystal as kit
import numpy as np
from ase import Atoms
from ase.data import atomic_masses

BOHR = 0.529177210903
HARTREE = 27.211386245988
RYDBERG = HARTREE / 2
GPA = 29421.02648438959  # one hartree / bohr3
THZ = 1 / 33.35640951981521  # one 1/cm
MESHES = (0.25, 0.18, 0.13, 0.095, 0.07)  # distance of wave vectors in 1/Å, coarse to fine
SOFT, STIFF = 1.0, 1.25  # parts of the library's cutoff
MAGNETIC = {"Fe", "Co", "Ni"}
SMEARING = 0.02  # Ry
STILL = {"stress_GPa": 0.3, "constant_GPa": 3.0, "constant_part": 0.03}
Q_STEP = 0.5  # distance of the wave vectors of phonons in 1/Å
QUIET = 0.25  # and of those of the electrons then, in an insulator, which needs fewer


# Each element has a cutoff of its own in the library, and energies compare only at the same one:
# that of the most demanding elements.
ALIKE = (90.0, 1080.0)  # Ry, of the waves and of the charge
# Empty bands settle slowly: more room for the usual solver, then a slower one that never gives up.
ROOM = ", diago_david_ndim=4"
SLOW = ", diagonalization='cg'"


class Failed(RuntimeError):
    """What went wrong, in words for the one who asked."""


def library(home: Path, functional: str = "PBEsol") -> dict[str, dict[str, Any]]:
    return json.loads((home / "pseudo" / f"SSSP_1.3.0_{functional}_efficiency.json").read_text())


class Espresso:
    """Runs the programs in one folder and reads what they found."""

    def __init__(self, home: Path, work: Path, deadline: float, say: Callable[[str], None]):
        self.home, self.work, self.deadline, self.say = home, work, deadline, say
        self.use("PBEsol")
        self.cores = int(os.environ.get("ATOMS_CORES", "0")) or max(1, (os.cpu_count() or 2) // 2)
        self.runs = 0
        self.mesh, self.cutoff = MESHES[0], SOFT
        self.fixed = self.spin = False
        self.crystal: Atoms | None = None  # strained cells get its mesh, or their symmetry is lost

    def use(self, functional: str) -> None:
        self.functional = functional
        self.shelf = library(self.home, functional)

    # -- one run -----------------------------------------------------------------------------

    def program(self, name: str, text: str, folder: Path, pools: int = 1) -> str:
        (folder / f"{name}.in").write_text(text)
        argv = [name]
        env = {**os.environ, "OMP_NUM_THREADS": "1"}
        if name in ("pw.x", "ph.x"):
            argv = ["mpirun", "-np", str(self.cores), "--bind-to", "none", name]
            argv += ["-nk", str(pools)]
            if os.geteuid() == 0:
                env |= dict.fromkeys(
                    ("OMPI_ALLOW_RUN_AS_ROOT", "OMPI_ALLOW_RUN_AS_ROOT_CONFIRM"), "1"
                )
        argv += ["-in", f"{name}.in"]
        crash = folder / "CRASH"
        crash.unlink(missing_ok=True)  # of an earlier run in this folder
        left = self.deadline - time.time()
        if left < 5:
            raise Failed("it ran out of time")
        # MPI names its shared memory by a short hash: in one folder for all, two runs can take the
        # same name, and then one crashes and the other waits for ever.
        shared = Path("/dev/shm")
        with (
            tempfile.TemporaryDirectory(
                prefix="atoms-", dir=shared if shared.is_dir() else None, ignore_cleanup_errors=True
            ) as own,
            open(folder / f"{name}.out", "w") as out,
        ):
            env["OMPI_MCA_btl_sm_backing_directory"] = own
            try:
                done = subprocess.run(
                    argv, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE,
                    cwd=folder, env=env, timeout=left, text=True, errors="replace",
                )  # fmt: skip
            except subprocess.TimeoutExpired:
                raise Failed("it ran out of time") from None
        answer = (folder / f"{name}.out").read_text(errors="replace")
        if done.returncode or "JOB DONE" not in answer:
            told = crash.read_text(errors="replace") if crash.exists() else ""
            why = _why(answer) or _why(told) or done.stderr.strip()[-300:]
            raise Failed(f"{name} stopped: {why}")
        return answer

    def lasting(self, name: str, text: str, resume: str, folder: Path, pools: int) -> str:
        """A program that can go on where it was when it crashed: hours are not lost."""
        try:
            return self.program(name, text, folder, pools)
        except Failed as error:
            if "signal" not in str(error):  # it stopped for a reason of its own
                raise
            (folder / f"{name}.out").replace(folder / f"{name}.first")
            return self.program(name, resume, folder, pools)

    def pw(self, atoms: Atoms, kind: str, *, spots: np.ndarray | None = None,
           bands: int | None = None, folder: Path | None = None,
           alike: bool = False) -> dict[str, Any]:  # fmt: skip
        """One run of pw.x. ``spots``: wave vectors for the bands, else a mesh. ``alike``: with the
        cutoff that all crystals share, for an energy to compare."""
        self.runs += 1
        here = folder or self.work / f"run-{self.runs}"
        here.mkdir(exist_ok=True)
        kinds = sorted(set(atoms.get_chemical_symbols()))
        wave = self.cutoff * max(self.shelf[k]["cutoff_wfc"] for k in kinds)
        charge = self.cutoff * max(self.shelf[k]["cutoff_rho"] for k in kinds)
        if alike:
            wave, charge = max(wave, ALIKE[0]), max(charge, ALIKE[1])
        cards = [
            f"&control\n calculation='{kind}', prefix='x', outdir='./save', "
            f"pseudo_dir='{self.home / 'pseudo' / self.functional.lower()}', "
            "tstress=.true., tprnfor=.true., etot_conv_thr=1e-6, forc_conv_thr=2e-4, "
            "nstep=100, disk_io='low'\n/",
            f"&system\n ibrav=0, nat={len(atoms)}, ntyp={len(kinds)}, ecutwfc={wave:g}, "
            f"ecutrho={charge:g}"
            + (", occupations='fixed'" if self.fixed else
               f", occupations='smearing', smearing='cold', degauss={SMEARING}")
            + (f", nbnd={bands}" if bands else "")
            + (", nspin=2" + "".join(f", starting_magnetization({i})=0.5"
                                     for i, k in enumerate(kinds, 1) if k in MAGNETIC)
               if self.spin else "")
            + "\n/",
            f"&electrons\n conv_thr={1e-10 * len(atoms):g}, electron_maxstep=200, "
            f"mixing_beta={0.3 if self.spin else 0.5}"
            + (ROOM if bands else "") + "\n/",
        ]  # fmt: skip
        if kind in ("relax", "vc-relax"):
            cards.append("&ions\n/")
        if kind == "vc-relax":
            cards.append("&cell\n press_conv_thr=0.1\n/")
        cards.append("ATOMIC_SPECIES\n" + "\n".join(
            f"{k} {atomic_masses[atoms.numbers[atoms.get_chemical_symbols().index(k)]]:.5f} "
            f"{self.shelf[k]['filename']}" for k in kinds))  # fmt: skip
        cards.append("CELL_PARAMETERS angstrom\n" + _rows(atoms.cell[:]))
        places = zip(atoms.get_chemical_symbols(), atoms.get_scaled_positions(), strict=True)
        cards.append("ATOMIC_POSITIONS crystal\n"
                     + "\n".join(f"{e} {_row(x)}" for e, x in places))  # fmt: skip
        if spots is None:
            mesh = self.divide(atoms if folder or not self.crystal else self.crystal, self.mesh)
            cards.append(f"K_POINTS automatic\n{mesh[0]} {mesh[1]} {mesh[2]} 0 0 0")
            points = _alike(atoms, mesh)
        else:
            cards.append(f"K_POINTS crystal\n{len(spots)}\n" + "\n".join(
                _row(k) + " 1" for k in spots))  # fmt: skip
            points = len(spots)
        text = "\n".join(cards) + "\n"
        try:
            self.program("pw.x", text, here, self.pools(points))
        except Failed as error:
            if not bands or "not converged" not in str(error):
                raise
            self.program("pw.x", text.replace(ROOM, SLOW), here, self.pools(points))
        found = _read(here / "save" / "x.save" / "data-file-schema.xml")
        found |= {"folder": here}
        if folder is None and kind != "scf":
            shutil.rmtree(here / "save", ignore_errors=True)
        return found

    def pools(self, points: int) -> int:
        """Groups of cores that share the wave vectors: as many as get one or more each."""
        points *= 2 if self.spin else 1
        return max(n for n in range(1, self.cores + 1) if self.cores % n == 0 and n <= points)

    @staticmethod
    def divide(atoms: Atoms, step: float) -> list[int]:
        lengths = np.linalg.norm(2 * np.pi * np.linalg.inv(atoms.cell[:]).T, axis=1)
        return [max(1, math.ceil(x / step - 0.05)) for x in lengths]

    # -- settings ----------------------------------------------------------------------------

    def settle(self, atoms: Atoms) -> dict[str, Any]:
        """Chooses the mesh, the cutoff, and whether it is a magnet or an insulator."""
        self.spin = bool(MAGNETIC & set(atoms.get_chemical_symbols()))
        self.use("PBE" if self.spin else "PBEsol")
        self.crystal = atoms
        push = kit.strained(atoms, np.array([0.01, 0, 0, 0.01, 0, 0]))

        def look() -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
            rest = self.pw(atoms, "scf")
            return rest["stress"], (self.pw(push, "scf")["stress"] - rest["stress"]) / 0.01, rest

        def apart(a: Any, b: Any) -> dict[str, float]:
            return {"stress_GPa": round(float(np.abs(a[0] - b[0]).max()), 3),
                    "constant_GPa": round(float(np.abs(a[1] - b[1]).max()), 2)}  # fmt: skip

        def still(gap: dict[str, float], one: Any) -> bool:
            most = max(STILL["constant_GPa"], STILL["constant_part"] * np.abs(one[1]).max())
            return bool(gap["stress_GPa"] <= STILL["stress_GPa"] and gap["constant_GPa"] <= most)

        self.say("choosing the mesh of wave vectors")
        before = look()
        if self.spin and abs(before[2]["magnet"]) < 0.02:
            self.spin = False
            self.use("PBEsol")
            before = look()
        tried: dict[str, Any] = {}
        for step in MESHES[1:]:
            coarse = self.mesh
            self.mesh = step
            if self.divide(atoms, step) == self.divide(atoms, coarse):
                continue
            now = look()
            tried = apart(before, now)
            if still(tried, now):
                self.mesh = coarse  # the finer one changed little: this one will do
                break
            before = now
        mesh_change, mesh_ok = tried, bool(tried) and still(tried, before)
        self.say("checking the cutoff")
        self.cutoff = STIFF
        now = look()
        cutoff_change = apart(before, now)
        if still(cutoff_change, now):
            self.cutoff = SOFT  # the library's own is enough
            now = before
        rest = now[2]
        if not self.spin and rest["electrons"] % 2 == 0:
            low, high = _edges(rest)
            self.fixed = high - low > 0.3
        return {
            "functional": self.functional,
            "wave_vectors": "x".join(map(str, self.divide(atoms, self.mesh))),
            "cutoff_Ry": self.cutoff * max(
                self.shelf[k]["cutoff_wfc"] for k in set(atoms.get_chemical_symbols())
            ),
            "change_with_a_finer_mesh": mesh_change,
            "change_with_a_higher_cutoff": cutoff_change,
            "settled": mesh_ok and still(cutoff_change, now),
        }

    # -- steps -------------------------------------------------------------------------------

    def relax(self, atoms: Atoms) -> tuple[Atoms, dict[str, Any]]:
        for turn in range(1, 6):
            self.say(f"letting the cell and the atoms settle, round {turn}")
            moved = self.pw(atoms, "vc-relax")["atoms"]
            atoms = kit.primitive(moved)
            rest = self.pw(atoms, "scf")
            force = float(np.abs(rest["forces"]).max())
            if np.abs(rest["stress"]).max() < 0.05 and force < 0.01:
                return atoms, rest
        raise Failed("the cell did not come to rest")

    def stresses(self, cells: list[Atoms]) -> list[np.ndarray]:
        out = []
        for i, cell in enumerate(cells, 1):
            self.say(f"strained cell {i} of {len(cells)}")
            out.append(self.pw(cell, "relax" if len(cell) > 1 else "scf")["stress"])
        return out


def _why(text: str) -> str:
    """The message in the box of a failed run."""
    parts = text.split("%" * 20)
    lines = [x.strip(" %\n\0") for x in parts if x.strip(" %\n\0")]
    boxed = next((x for x in lines if "Error in routine" in x or ": error #" in x), "")
    if boxed:
        return " ".join(boxed.split())[:300]
    if "convergence NOT achieved" in text:
        return "the electrons did not converge"
    return ""


def _row(numbers: Any) -> str:
    return " ".join(f"{x:.10f}" for x in numbers)


def _rows(table: Any) -> str:
    return "\n".join(_row(r) for r in table)


def _alike(atoms: Atoms, mesh: list[int]) -> int:
    import spglib

    where, _ = spglib.get_ir_reciprocal_mesh(
        mesh, (atoms.cell[:], atoms.get_scaled_positions(), atoms.numbers)
    )
    return len(np.unique(where))


def _read(path: Path) -> dict[str, Any]:
    out = Tree.parse(path).getroot().find("output")
    if out is None:
        raise Failed("pw.x wrote no results")

    def numbers(name: str, shape: tuple[int, ...]) -> np.ndarray | None:
        node = out.find(name)
        return None if node is None else np.array(node.text.split(), float).reshape(shape)

    def value(name: str, other: float = 0.0) -> float:
        node = out.find(name)
        return other if node is None else float(node.text)

    cell = np.array([out.find(f"atomic_structure/cell/a{i}").text.split() for i in (1, 2, 3)],
                    float) * BOHR  # fmt: skip
    spots = out.findall("atomic_structure/atomic_positions/atom")
    atoms = Atoms([a.get("name") for a in spots], cell=cell, pbc=True,
                  positions=np.array([a.text.split() for a in spots], float) * BOHR)  # fmt: skip
    shape = out.find("band_structure")
    levels = [k.find("eigenvalues").text.split() for k in shape.findall("ks_energies")]
    stress = numbers("stress", (3, 3))
    forces = numbers("forces", (-1, 3))
    return {
        "atoms": atoms,
        "energy_eV": value("total_energy/etot") * HARTREE,
        "electrons": round(value("band_structure/nelec")),
        "fermi": value("band_structure/fermi_energy",
                       value("band_structure/highestOccupiedLevel")) * HARTREE,
        "spin": shape.find("lsda").text.strip() == "true",
        "levels": np.array(levels, float) * HARTREE,
        "magnet": value("magnetization/total"),
        "forces": np.zeros((1, 3)) if forces is None else forces * HARTREE / BOHR,
        # The program counts a push as positive.
        "stress": None if stress is None else -kit.six(stress) * GPA,
    }  # fmt: skip


def _edges(found: dict[str, Any]) -> tuple[float, float]:
    """The highest filled and the lowest empty level."""
    levels, fermi = found["levels"], found["fermi"]
    if not found["spin"]:
        full = found["electrons"] // 2
        if found["electrons"] % 2 or levels.shape[1] <= full:
            return fermi, fermi
        return float(levels[:, full - 1].max()), float(levels[:, full].min())
    crossed = (levels.min(0) < fermi) & (levels.max(0) > fermi)
    if crossed.any():
        return fermi, fermi
    return float(levels[levels <= fermi].max()), float(levels[levels > fermi].min())


# -- the job ------------------------------------------------------------------------------------


def solve(case: dict[str, Any], home: Path, work: Path, out: Path, deadline: float,
          say: Callable[[str], None]) -> dict[str, Any]:  # fmt: skip
    import lines  # it needs this module

    start = kit.build(case["crystal"])
    code = Espresso(home, work, deadline, say)
    settings = code.settle(start)
    atoms, rest = code.relax(start)
    say("the energy, with the cutoff that all crystals share")
    energy = code.pw(atoms, "scf", alike=True)["energy_eV"]
    before, after = start.get_volume(), atoms.get_volume()
    report: dict[str, Any] = {
        "crystal": kit.told(atoms, case["crystal"]),
        "energy_eV_per_atom": round(energy / len(atoms), 6),
        "volume_change_from_given": round(after / before - 1, 4),
        "settings": settings,
    }
    if (was := kit.symmetry(start).number) != (now := kit.symmetry(atoms).number):
        report["warning"] = f"the symmetry changed from space group {was} to {now}"
    if rest["spin"]:
        report["magnetic_moment_per_atom"] = round(rest["magnet"] / len(atoms), 3)
    low, high = _edges(rest) if not code.fixed else (0.0, 1.0)
    report["conducts"] = "yes, a metal" if not code.fixed and high - low < 0.01 else "no"
    kit.conventional(atoms).write(out / "crystal.cif")
    steps = {
        "elastic": lambda: kit.elastic(atoms, code.stresses),
        "bands": lambda: lines.bands(code, atoms, out),
        "phonons": lambda: lines.phonons(code, atoms, out),
    }
    for name, step in steps.items():
        if name in case["want"]:
            try:
                report[name] = step()
            except Exception as error:  # what was found before is not lost with it
                traceback.print_exc()
                report[name] = {"failed": str(error).replace(str(home), "~")[:400]}
    report["runs"] = code.runs
    return report
