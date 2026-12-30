"""Crystals at rest by a trained model, MACE-MPA-0, with NVIDIA ALCHEMI's batched optimizers."""

from __future__ import annotations

import warnings
from collections.abc import Callable
from pathlib import Path
from typing import Any

import crystal as kit
import numpy as np
from ase import Atoms

warnings.filterwarnings("ignore")

EV_A3 = 160.21766208  # in GPa
FORCE = 1e-3  # eV/Å: atoms at rest
STRESS = 1e-4  # eV/Å3: a cell at rest, 0.02 GPa
STEPS = 1500
AT_ONCE = 4000  # atoms on the GPU together
MODEL = "mace-mpa-0-medium.model"


class Model:
    def __init__(self, home: Path):
        import torch
        from nvalchemi.models.mace import MACEWrapper

        self.torch, self.real = torch, torch.float64
        self.device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        net = torch.load(home / "models" / MODEL, weights_only=False, map_location=self.device)
        self.model = MACEWrapper(net.to(self.device, self.real).eval())
        self.known = {int(z) for z in net.atomic_numbers}
        self.model.model_config.active_outputs = {"energy", "forces", "stress"}

    def settle(self, crystals: list[Atoms], cell: bool) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        some: list[Atoms] = []
        for i, atoms in enumerate(crystals):
            some.append(atoms)
            if i + 1 == len(crystals) or sum(map(len, some)) + len(crystals[i + 1]) > AT_ONCE:
                out += self._batch(some, cell)
                some = []
        return out

    def _batch(self, crystals: list[Atoms], cell: bool) -> list[dict[str, Any]]:
        from nvalchemi.data import AtomicData, Batch
        from nvalchemi.dynamics.base import ConvergenceHook, DynamicsStage
        from nvalchemi.dynamics.optimizers import FIRE2, FIRE2VariableCell
        from nvalchemi.hooks import NeighborListHook

        turned, back = [], []
        for atoms in crystals:
            # The optimizer moves only the lower triangle of a cell: given another way round, it
            # stops at a wrong place without a word.
            low, turn = atoms.cell.standard_form()
            one = atoms.copy()
            one.set_cell(low, scale_atoms=True)
            turned.append(one)
            back.append(np.asarray(turn))
        batch = Batch.from_data_list(
            [AtomicData.from_atoms(a, dtype=self.real) for a in turned]
        ).to(self.device)
        rest = [{"key": "forces", "threshold": FORCE, "reduce_op": "norm", "reduce_dims": -1}]
        if cell:
            rest.append(
                {"key": "stress", "threshold": STRESS, "reduce_op": "norm", "reduce_dims": [-2, -1]}
            )
        near = NeighborListHook(
            self.model.model_config.neighbor_config, stage=DynamicsStage.BEFORE_COMPUTE,
            max_neighbors=self._room(turned),
        )
        engine = (FIRE2VariableCell if cell else FIRE2)(
            self.model, dt=0.1, tmax=0.5, delaystep=5, n_steps=STEPS, hooks=[near],
            convergence_hook=ConvergenceHook(criteria=rest),
        )
        batch = engine.run(batch)
        out = []
        for data, atoms, turn in zip(batch.to_data_list(), turned, back, strict=True):
            box = data.cell.reshape(3, 3).cpu().numpy() @ turn
            forces = data.forces.detach().cpu().numpy() @ turn
            stress = turn.T @ data.stress.detach().reshape(3, 3).cpu().numpy() @ turn * EV_A3
            made = Atoms(atoms.numbers, cell=box, pbc=True,
                         positions=data.positions.detach().cpu().numpy() @ turn)  # fmt: skip
            most = float(np.linalg.norm(forces, axis=1).max())
            still = most <= FORCE and (not cell or np.linalg.norm(stress) <= STRESS * EV_A3)
            out.append({"atoms": made, "energy_eV": float(data.energy), "force": most,
                        "stress": kit.six(stress), "still": bool(still)})  # fmt: skip
        return out

    def _room(self, crystals: list[Atoms]) -> int:
        """Neighbours to make room for, also when a cell shrinks on its way."""
        reach = self.model.model_config.neighbor_config.cutoff
        thick = max(len(a) / a.get_volume() for a in crystals)
        return int(4 / 3 * np.pi * reach**3 * thick * 1.8) + 32

    def stresses(self, cells: list[Atoms]) -> list[np.ndarray]:
        found = self.settle(cells, cell=False)
        if not all(one["still"] for one in found):
            raise RuntimeError("the atoms of a strained cell did not come to rest")
        return [one["stress"] for one in found]


def solve(case: dict[str, Any], home: Path, work: Path, out: Path, deadline: float,
          say: Callable[[str], None]) -> dict[str, Any]:  # fmt: skip
    crystals = [kit.build(spec) for spec in case["crystals"]]
    say("loading the model")
    model = Model(home)
    strange = {atom.symbol for one in crystals for atom in one if atom.number not in model.known}
    if strange:
        raise ValueError(f"the model does not know {', '.join(sorted(strange))}")
    say(f"letting {len(crystals)} crystals settle")
    rows: list[dict[str, Any]] = []
    every = zip(case["crystals"], crystals, model.settle(crystals, cell=True), strict=True)
    for i, (spec, start, found) in enumerate(every, 1):
        atoms = kit.settled(found["atoms"], start)
        row: dict[str, Any] = {
            "crystal": kit.told(atoms, spec),
            "energy_eV_per_atom": round(found["energy_eV"] / len(found["atoms"]), 6),
            "volume_change_from_given": round(atoms.get_volume() / start.get_volume() - 1, 4),
            "came_to_rest": found["still"],
        }
        if (was := kit.symmetry(start).number) != (now := kit.symmetry(atoms).number):
            row["warning"] = f"the symmetry changed from space group {was} to {now}"
        kit.conventional(atoms).write(out / f"crystal-{i}.cif")
        if case["elastic"] and found["still"]:
            say(f"elastic constants of crystal {i} of {len(crystals)}")
            try:
                row["elastic"] = kit.elastic(kit.primitive(atoms), model.stresses)
            except RuntimeError as error:
                row["elastic"] = {"failed": str(error)}
        rows.append(row)
    return {"crystals": rows, "ran_on": "GPU" if model.device.type == "cuda" else "CPU"}
