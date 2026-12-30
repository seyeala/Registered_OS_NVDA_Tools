"""Measured crystals from the Crystallography Open Database, told as the other tools take them."""

from __future__ import annotations

import io
import json
import time
import urllib.parse
import urllib.request
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException
from typing import Any

import crystal as kit
import numpy as np
from ase import Atoms
from ase.formula import Formula
from ase.geometry import get_distances
from ase.io import read

SITE = "https://www.crystallography.net/cod/"
SECONDS = 20
PAUSES = (1.0, 3.0, 0.0)  # seconds after each try
MOST = 8  # crystals in an answer
TRIES = 3  # entries of one crystal, if the first can not be used
ROOM = (250.0, 320.0)  # K
PRESSED = 1000.0  # kPa: more than this is not at rest
SAME = 0.05  # Å


def get(address: str) -> str:
    """The database now and then cuts an answer off; it is asked again."""
    ask = urllib.request.Request(SITE + address, headers={"User-Agent": "crystal-lookup/1.0"})
    for pause in PAUSES:
        try:
            with urllib.request.urlopen(ask, timeout=SECONDS) as answer:
                text: str = answer.read(20_000_000).decode("utf-8", "replace")
                if "?" in address:
                    json.loads(text or "[]")
                return text
        except (OSError, HTTPException, ValueError) as error:
            why = str(error)[:100]
            time.sleep(pause)
    raise ValueError(f"the crystal database does not answer now: {why}")


def find(question: dict[str, Any]) -> dict[str, Any]:
    wanted = question["formula"]
    try:
        counts = Formula(wanted).reduce()[0].count()
    except Exception:
        raise ValueError(f"{wanted!r} is not a chemical formula") from None
    rows = json.loads(get("result?" + urllib.parse.urlencode(
        {"formula": _hill(counts), "format": "json"})) or "[]")  # fmt: skip
    groups: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if not row.get("status") and _rests(row) and _number(row, "vol") and row.get("sgNumber"):
            groups[int(row["sgNumber"]), row.get("cellformula")].append(row)
    group = question.get("space_group")
    if group and any(number == group for number, _ in groups):
        groups = {key: some for key, some in groups.items() if key[0] == group}
    often = sorted(groups.values(), key=len, reverse=True)[:MOST]
    with ThreadPoolExecutor(4) as pool:
        found = [one for one in pool.map(lambda some: _one(some, wanted), often) if one]
    if not found:
        raise ValueError(f"the database has no crystal of {wanted} that can be used, with all "
                         "atoms known and each place full")  # fmt: skip
    out: dict[str, Any] = {"crystals": found}
    if group and all(one["crystal"]["space_group"] != group for one in found):
        out["note"] = f"none in space group {group}; these are the others of {wanted}"
    return out


def _hill(counts: dict[str, int]) -> str:
    first = [e for e in ("C", "H") if "C" in counts and e in counts]
    order = first + sorted(set(counts) - set(first))
    return " ".join(f"{e}{counts[e] if counts[e] > 1 else ''}" for e in order)


def _number(row: dict[str, Any], name: str) -> float:
    try:
        return float(row.get(name) or 0)
    except ValueError:
        return 0.0


def _rests(row: dict[str, Any]) -> bool:
    """Not pressed, heated or cooled, as far as the entry says."""
    warm = _number(row, "celltemp") or _number(row, "diffrtemp") or 293
    pressed = max(_number(row, "cellpressure"), _number(row, "diffrpressure"))
    return ROOM[0] <= warm <= ROOM[1] and pressed <= PRESSED


def _one(rows: list[dict[str, Any]], formula: str) -> dict[str, Any] | None:
    """The entry in the middle of those that measured the same crystal."""
    middle = float(np.median([_number(r, "vol") for r in rows]))
    near = sorted(rows, key=lambda r: abs(_number(r, "vol") - middle))
    for row in near[:TRIES]:
        try:
            told = describe(_read(get(f"{int(row['file'])}.cif")), formula)
        except Exception:  # an entry without a place, half full, or in a form of its own
            continue
        return {
            "crystal": told,
            "name": row.get("mineral") or row.get("chemname") or row.get("commonname") or "",
            "measurements_like_it": len(rows),
            "source": f"{SITE}{int(row['file'])}.html ({row.get('year') or 'no year'})",
        }
    return None


def _read(text: str) -> Atoms:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        atoms = read(io.StringIO(text), format="cif")
    full = atoms.info.get("occupancy") or {}
    if any(abs(sum(site.values()) - 1) > 1e-3 or len(site) > 1 for site in full.values()):
        raise ValueError("places that are not full")
    return Atoms(atoms.get_chemical_symbols(), cell=atoms.cell[:], pbc=True,
                 scaled_positions=atoms.get_scaled_positions())  # fmt: skip


def describe(atoms: Atoms, formula: str) -> dict[str, Any]:
    """A crystal as tables give it, checked by building it again."""
    whole = kit.conventional(atoms, SAME / 5)
    data = kit.symmetry(whole)
    lengths, angles = whole.cell.lengths(), whole.cell.angles()
    spots = whole.get_scaled_positions() % 1
    firsts = sorted(set(data.equivalent_atoms))
    names = whole.get_chemical_symbols()
    order = Formula(formula).count()
    sites = [
        {"element": names[i], "at": [round(float(x), 6) % 1 for x in spots[i]]}
        for i in sorted(firsts, key=lambda i: list(order).index(names[i]))
    ]
    for origin in (1, 2):
        spec = {
            "formula": formula, "space_group": int(data.number), "origin": origin,
            "cell": [round(float(x), 4) for x in (*lengths, *angles)], "atoms": sites,
        }  # fmt: skip
        try:
            made = kit.build(spec)
        except ValueError:
            continue
        if _alike(made, kit.primitive(whole)):
            return _call(spec)
    raise ValueError("it can not be told in this form")


def _alike(a: Atoms, b: Atoms) -> bool:
    if len(a) != len(b):
        return False
    return bool(np.allclose(_far(a), _far(b), atol=SAME))


def _far(atoms: Atoms) -> np.ndarray:
    """The distances between all atoms, by the elements at both ends."""
    _, far = get_distances(atoms.positions, cell=atoms.cell, pbc=True)
    keys = atoms.numbers[:, None] * 1000 + atoms.numbers[None, :]
    order = np.lexsort((far.ravel(), keys.ravel()))
    return np.r_[far.ravel()[order], atoms.get_volume() ** (1 / 3)]


def _call(spec: dict[str, Any]) -> dict[str, Any]:
    """The arguments that the agents' tools take, without what they fill in."""
    a, b, c, *angles = spec["cell"]
    out = {"formula": spec["formula"], "space_group": spec["space_group"], "a": a}
    if b != a:
        out["b"] = b
    if c != a:
        out["c"] = c
    if angles != [90, 90, 120 if 143 <= spec["space_group"] <= 194 else 90]:
        out["angles"] = angles
    out["atoms"] = spec["atoms"]
    if spec["origin"] == 2:
        out["origin"] = 2
    return out
