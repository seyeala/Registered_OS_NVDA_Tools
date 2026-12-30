"""Crystals from first principles and from a trained model, on the worker's machine (ADR-0021).

Python tools (``kind: python``) that ask the job service of the package ``atoms`` next to them.
``find_crystal`` looks measured crystals up, ``dft_material`` calculates one crystal with Quantum
ESPRESSO, ``relax_atoms`` many at once with NVIDIA ALCHEMI, and ``atoms_result`` waits for either.
``$AGENT_RT_ATOMS`` is the service's command, which may run elsewhere than the worker, as in WSL;
results go to ``$AGENT_RT_MEDIA_ROOT``.
"""

from __future__ import annotations

import base64
import json
import subprocess
import time
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_ai import ModelRetry, ToolFailed

from agent_runtime.tools import media

__all__ = ["Atom", "Crystal", "atoms_result", "dft_material", "find_crystal", "relax_atoms"]

SERVICE_ENV = "AGENT_RT_ATOMS"
ANSWER_SECONDS = 120
MAX_WAIT = 3 * 3600
Number = Annotated[float, Field(ge=-1000, le=1000)]


class Atom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    element: str = Field(pattern=r"^[A-Z][a-z]?$", description="Its symbol, such as Si")
    at: list[Number] = Field(
        min_length=3, max_length=3, description="Its place in parts of a, b and c, such as "
        "[0.25, 0.25, 0.25]. Write a third with 6 digits or more: 0.333333",
    )  # fmt: skip


class Crystal(BaseModel):
    """A crystal as tables give it: space group, cell, and one atom of each kind of site."""

    model_config = ConfigDict(extra="forbid")

    formula: str = Field(max_length=60, description="Such as SiO2, to check the positions with")
    space_group: int = Field(ge=1, le=230, description="Its number; 1 if you list every atom")
    a: float = Field(gt=0.5, le=100, description="In Å, of the conventional cell")
    b: float | None = Field(default=None, gt=0.5, le=100, description="In Å, if it is not a")
    c: float | None = Field(default=None, gt=0.5, le=100, description="In Å, if it is not a")
    angles: list[Annotated[float, Field(gt=10, lt=170)]] = Field(
        default=[], max_length=3,
        description="alpha, beta, gamma in degrees. Leave out: 90, and gamma 120 for the space "
        "groups 143 to 194",
    )  # fmt: skip
    atoms: list[Atom] = Field(
        min_length=1, max_length=400, description="One for each site; symmetry makes the others"
    )
    origin: Literal[1, 2] = Field(
        default=1, description="Which origin of the space group, where tables list two choices"
    )


def find_crystal(
    formula: Annotated[str, Field(max_length=60, pattern=r"^[A-Za-z0-9()]+$")],
    space_group: Annotated[int, Field(ge=1, le=230)] | None = None,
) -> dict[str, Any]:
    """Look measured crystals up in the Crystallography Open Database: space group, cell and the
    places of the atoms, each ``crystal`` in the form that dft_material and relax_atoms take. Use it
    before them unless you are sure of a simple crystal. The most measured forms come first, as
    measured near room temperature and without pressure as far as the database says.

    Args:
        formula: Such as TiO2 or BaTiO3.
        space_group: The number, if you want one form only.
    """
    return _ask("find", {"formula": formula, "space_group": space_group})


def dft_material(
    crystal: Crystal,
    want: list[Literal["elastic", "bands", "phonons"]] = ["elastic"],  # noqa: B006
) -> dict[str, Any]:
    """Properties of a crystal from first principles (density functional theory, Quantum ESPRESSO).
    Give the crystal and what you want to know; the settings, their checks and the relaxation are
    done here. Returns a job id at once; get the numbers with atoms_result.

    Always found: the relaxed cell, density, energy, whether it conducts, and for Fe, Co, Ni the
    magnetic moment. On top, if wanted:

    - elastic: all elastic constants, and Young's modulus, Poisson ratio and density of a solid of
      many small grains, which can go as they are into phononic_bands
    - bands: the electron bands, the band gap, a picture
    - phonons: the vibrations of the atoms, whether the crystal is stable, a picture

    Examples of crystals: silicon: Si, 227, a 5.43, Si [0, 0, 0]. Copper: Cu, 225, a 3.61,
    Cu [0, 0, 0]. Iron: Fe, 229, a 2.87, Fe [0, 0, 0]. Salt: NaCl, 225, a 5.64, Na [0, 0, 0],
    Cl [0.5, 0.5, 0.5]. Titanium: Ti, 194, a 2.95, c 4.68, Ti [0.333333, 0.666667, 0.25].

    For crystals of up to 40 atoms in the smallest cell (12 for phonons); two atoms take minutes,
    ten an hour or more, and phonons are the slowest: five atoms take one to two hours. They wait
    for each other, so ask for phonons only if they are needed. Not for glass, polymers or alloys
    without order. To try many crystals, or big ones, use relax_atoms first.

    Args:
        crystal: The crystal. Look its cell and positions up with find_crystal, do not guess.
        want: What to find on top of the relaxed crystal. An empty list for nothing more.
    """
    return _submit({"kind": "dft", "crystal": _spec(crystal), "want": sorted(set(want))})


def relax_atoms(
    crystals: Annotated[list[Crystal], Field(min_length=1, max_length=100)],
    elastic: bool = False,
) -> dict[str, Any]:
    """Relax crystals, many at once, with a model trained on first-principles data (MACE-MPA-0,
    NVIDIA ALCHEMI): their cells, densities, energies and, if wanted, elastic constants. Seconds
    where dft_material takes minutes to hours, but an estimate: elastic constants can be 10 to
    30 % off, sometimes more. Returns a job id at once; get the numbers with atoms_result.

    Args:
        crystals: Each as for dft_material, of up to 400 atoms in the smallest cell.
        elastic: Also find the elastic constants of each.
    """
    return _submit(
        {"kind": "relax", "crystals": [_spec(one) for one in crystals], "elastic": elastic}
    )


def atoms_result(
    job_id: Annotated[str, Field(pattern=r"^job_[0-9a-f]{12}$")],
    wait_seconds: Annotated[int, Field(ge=0, le=MAX_WAIT)] = 3600,
) -> dict[str, Any]:
    """The state of a job of dft_material or relax_atoms and, once it is completed, what it found,
    what was assumed (``assumed``) and what the numbers mean (``how_to_read``). Pictures and
    crystals (.cif) go to the media folder. It returns as soon as the job ends, so give a long
    wait_seconds rather than ask often. A job that is queued waits for the jobs_before_it; it is not
    stuck, so keep waiting.

    Args:
        job_id: As the other tool gave it.
        wait_seconds: How long to wait for the job to end, 10800 at most.
    """
    end = time.monotonic() + wait_seconds
    while True:
        left = end - time.monotonic()
        found = _ask("status", {"job_id": job_id, "wait": max(0, min(left, 50))})
        if found["state"] in ("completed", "failed") or left <= 50:
            break
    out = {"job_id": job_id, **{k: v for k, v in found.items() if k not in ("report", "files")}}
    if found["state"] in ("queued", "running"):
        out["note"] = "It has not failed and has no result yet: call atoms_result again to wait."
    if found["state"] != "completed":
        return out
    folder = media._root() / "atoms" / job_id
    folder.mkdir(parents=True, exist_ok=True)
    names = []
    for name, data in {
        **found["files"],
        "report.json": base64.b64encode(json.dumps(found["report"], indent=1).encode()).decode(),
    }.items():
        full = media._inside(f"atoms/{job_id}/{name}")
        if not full.exists():
            full.write_bytes(base64.b64decode(data))
        names.append(f"atoms/{job_id}/{name}")
    first = "crystals" not in found["report"]
    return {
        **out,
        **found["report"],
        "assumed": ASSUMED["dft" if first else "relax"],
        "how_to_read": HOW_TO_READ,
        "files": sorted(names),
    }


def _spec(one: Crystal) -> dict[str, Any]:
    """The crystal as the service takes it."""
    if one.angles and len(one.angles) != 3:
        raise ModelRetry("angles has three numbers, alpha, beta and gamma, or none")
    # Nothing to do with a guess: these groups are always listed with these axes.
    usual = [90.0, 90.0, 120.0 if 143 <= one.space_group <= 194 else 90.0]
    cell = [one.a, one.b or one.a, one.c or one.a, *(one.angles or usual)]
    return {
        "formula": one.formula,
        "space_group": one.space_group,
        "origin": one.origin,
        "cell": cell,
        "atoms": [atom.model_dump() for atom in one.atoms],
    }


def _submit(case: dict[str, Any]) -> dict[str, Any]:
    found = _ask("submit", case)
    return {"job_id": found["job_id"], "state": found["state"]}


def _ask(order: str, question: dict[str, Any]) -> dict[str, Any]:
    argv = [*media._command(SERVICE_ENV), order]
    try:
        done = subprocess.run(
            argv, input=json.dumps(question), capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=ANSWER_SECONDS,
        )  # fmt: skip
        answer: dict[str, Any] = json.loads(done.stdout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ToolFailed(f"the atoms service cannot be asked ({type(error).__name__})") from error
    except ValueError as error:
        raise ToolFailed("the atoms service gave no answer that can be read") from error
    if not answer.pop("ok", False):
        raise ModelRetry(str(answer.get("error", "the atoms service refused")))
    return answer


ASSUMED = {
    "dft": [
        "a perfect crystal without end, defects or grains, at 0 K, without pressure",
        "the functional PBEsol, or PBE for magnets (settings.functional): cells usually within 1 % "
        "and elastic constants often within 10 % of measured ones, but some up to 25 % too high "
        "(copper, iron); "
        "band gaps come out too small, often by a third to a half",
        "strongly correlated electrons (many oxides of transition metals, and f metals) are not "
        "treated well, and magnetism only as all moments alike, for Fe, Co and Ni",
    ],
    "relax": [
        "a perfect crystal without end, defects or grains, at 0 K, without pressure",
        "a model trained on first-principles data (functional PBE, whose cells are often 1 to 2 % "
        "too long), not a calculation from first principles: check what matters with dft_material",
    ],
}
HOW_TO_READ = {
    "volume_change_from_given": "how much the relaxed cell is bigger than the one you gave, as a "
    "part of it. Far from 0 (over 0.05) often means a wrong cell or wrong positions",
    "settings.settled": "false: the numbers still changed with finer settings, by what the two "
    "lines above it say, in GPa, for the pressure in the cell and for elastic constants; take "
    "these as rough. Band gaps and energies hardly feel it",
    "elastic.constants_GPa": "C11 to C66 in Voigt's order (xx yy zz yz xz xy); the others are 0",
    "elastic.many_small_grains": "the same in all directions, by the mean of Voigt and Reuss, for "
    "ordinary metal or ceramic; E_GPa, nu and density go into phononic_bands. A single crystal is "
    "stiffer one way than another: see the constants",
    "stable": "false: the crystal would turn into another by itself, and its numbers mean little",
    "phonons.modes_at_Γ": "the vibrations in which all cells move alike; motion: the part of each "
    "element in it, by how far its atoms move, squared",
    "energy_eV_per_atom": "only differences mean something, between crystals with the same atoms "
    "in all, from one tool and with one settings.functional. So the energy of a reaction is a "
    "difference too: that of the products minus that of what they are made of",
    "bands.gap_eV": "between the highest filled and the lowest empty level",
}
