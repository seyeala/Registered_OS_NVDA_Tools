"""ADR-0021: the solver side of the tools for crystals. Skipped without its packages."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("ase")
pytest.importorskip("spglib")

from agent_runtime.tools import crystals  # noqa: E402

PACKAGE = Path(crystals.__file__).with_name("atoms")
sys.path.insert(0, str(PACKAGE))  # it runs as a script, with an outside Python
import crystal as kit  # noqa: E402

THIRD = 1 / 3


def spec(formula: str, group: int, cell: list[float], *atoms: Any) -> dict[str, Any]:
    cell = [cell[0]] * 3 + [90] * 3 if len(cell) == 1 else cell
    sites = [{"element": e, "at": at} for e, at in atoms]
    return {"formula": formula, "space_group": group, "origin": 1, "cell": cell, "atoms": sites}


SILICON = spec("Si", 227, [5.43], ("Si", [0, 0, 0]))
TITANIUM = spec("Ti", 194, [2.95, 2.95, 4.68, 90, 90, 120], ("Ti", [THIRD, 2 * THIRD, 0.25]))
RUTILE = spec("TiO2", 136, [4.59, 4.59, 2.96, 90, 90, 90],
              ("Ti", [0, 0, 0]), ("O", [0.305, 0.305, 0]))  # fmt: skip
QUARTZ = spec("SiO2", 154, [4.91, 4.91, 5.405, 90, 90, 120],
              ("Si", [0.4697, 0, 2 * THIRD]), ("O", [0.4135, 0.2669, 0.7858]))  # fmt: skip


@pytest.mark.parametrize(
    "given, atoms, density, strains, constants",
    [(SILICON, 2, 2330, 2, 3), (TITANIUM, 2, 4507, 3, 5), (RUTILE, 6, 4253, 4, 6),
     (QUARTZ, 9, 2650, 3, 6)],
)  # fmt: skip
def test_a_crystal_and_its_elastic_constants(
    given: dict[str, Any], atoms: int, density: float, strains: int, constants: int
) -> None:
    made = kit.build(given)
    said = kit.told(made, given)
    assert len(made) == atoms and said["density_kg_m3"] == pytest.approx(density, rel=0.002)
    assert said["formula"] == given["formula"]
    assert len(kit.strains_needed(made)) == strains and len(kit._free(made)) == constants
    # Stiffness made up, with this symmetry, comes back as it was, from the fewest strains.
    basis = kit._free(made)
    shares = np.random.default_rng(1).normal(size=len(basis))
    plain = np.zeros((6, 6))
    plain[:3, :3], plain[3:, 3:] = 60, 50 * np.eye(3)
    stiff = np.tensordot(shares, basis, 1) * 10 + plain + np.diag([100] * 3 + [0] * 3)

    def stresses(cells: list[Any]) -> list[Any]:
        out = []
        for cell in cells:
            change = np.linalg.solve(made.cell[:], cell.cell[:]) - np.eye(3)
            strain = kit.six(change)
            strain[3:] *= 2
            out.append(stiff @ strain)
        return out

    found = kit.elastic(made, stresses)
    assert found["stable"] and found["misfit_with_symmetry"] < 1e-6
    for name, value in found["constants_GPa"].items():
        assert value == pytest.approx(stiff[int(name[1]) - 1, int(name[2]) - 1], abs=0.01)


def test_many_grains_of_one_that_is_alike_all_ways() -> None:
    young, nu = 200.0, 0.3
    k, g = young / 3 / (1 - 2 * nu), young / 2 / (1 + nu)
    c = np.zeros((6, 6))
    c[:3, :3] = k - 2 * g / 3
    c += np.diag([2 * g] * 3 + [g] * 3)
    found = kit.polycrystal(c, 7800)
    assert (found["E_GPa"], found["nu"], found["density"]) == (200, 0.3, 7800)
    assert found["shear_lowest_highest_GPa"] == [round(g, 2)] * 2
    assert found["speed_shear_wave_m_s"] == round((g * 1e9 / 7800) ** 0.5)


@pytest.mark.parametrize(
    "given, said",
    [
        ({**QUARTZ, "atoms": [{"element": "Si", "at": [0.4697, 0, 0]}, QUARTZ["atoms"][1]]},
         "make SiO, not SiO2"),
        (spec("Cu", 225, [3.6, 4, 5, 90, 90, 90], ("Cu", [0, 0, 0])), "lower symmetry"),
        (spec("SiC", 1, [5.0], ("Si", [0, 0, 0]), ("C", [0, 0, 0.02])), "only 0.10 Å apart"),
        (spec("Xx", 1, [5.0], ("Xx", [0, 0, 0])), "not a chemical element"),
        (spec("Cu", 1, [3, 3, 3, 150, 150, 150], ("Cu", [0, 0, 0])), "can be made from this"),
    ],
)  # fmt: skip
def test_a_crystal_that_can_not_be_is_refused(given: dict[str, Any], said: str) -> None:
    with pytest.raises(ValueError, match=said):
        kit.build(given)


def test_numbers_of_numpy_can_be_written_down() -> None:
    spec_ = importlib.util.spec_from_file_location("atoms_service", PACKAGE / "__main__.py")
    assert spec_ and spec_.loader
    service = importlib.util.module_from_spec(spec_)
    spec_.loader.exec_module(service)
    found = {"a": np.bool_(True), "b": np.float64(0.5), "c": np.arange(2)}
    assert json.dumps(found, default=service._plain) == '{"a": true, "b": 0.5, "c": [0, 1]}'


@pytest.mark.parametrize(
    ("formula", "moment", "functional"),
    [("Fe", 2.2, "PBE"), ("Fe", 0.0, "PBEsol"), ("Al", 0.0, "PBEsol")],
)
def test_magnets_get_the_functional_that_suits_them(
    formula: str, moment: float, functional: str, tmp_path: Path
) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    from ase.build import bulk
    from dft import Espresso

    (tmp_path / "pseudo").mkdir()
    for name in ("PBE", "PBEsol"):
        (tmp_path / "pseudo" / f"SSSP_1.3.0_{name}_efficiency.json").write_text(
            json.dumps({formula: {"cutoff_wfc": 30}})
        )
    code = Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    found = {"stress": np.zeros(6), "magnet": moment, "electrons": 3}
    code.pw = lambda *a, **k: found
    code.settle(bulk(formula))
    assert code.functional == functional


def test_noise_does_not_break_a_symmetry_and_a_real_change_shows() -> None:
    start = kit.build(spec("Al", 225, [4.05], ("Al", [0, 0, 0])))
    noise = kit.strained(start, np.array([4e-4, -4e-4, 2e-4, 3e-4, 0, 1e-4]))
    assert kit.symmetry(noise).number != 225
    assert kit.symmetry(kit.settled(noise, start)).number == 225
    changed = kit.strained(start, np.array([0, 0, 0.05, 0, 0, 0]))
    assert kit.symmetry(kit.settled(changed, start)).number == 139


def test_empty_bands_that_do_not_settle_get_the_slower_solver(tmp_path: Path) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import dft

    (tmp_path / "pseudo").mkdir()
    shelf = tmp_path / "pseudo" / "SSSP_1.3.0_PBEsol_efficiency.json"
    shelf.write_text(json.dumps({"Si": {"filename": "x", "cutoff_wfc": 30, "cutoff_rho": 240}}))
    code = dft.Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    asked = []

    def program(name: str, text: str, *_: Any) -> None:
        asked.append("diagonalization='cg'" in text)
        raise dft.Failed("too many bands are not converged" if len(asked) == 1 else "enough")

    code.program = program
    silicon = kit.build(SILICON)
    with pytest.raises(dft.Failed, match="enough"):
        code.pw(silicon, "nscf", bands=8)
    assert asked == [False, True]
    box = "%" * 78
    crash = f" {box}\n     task #  3\n     from c_bands : error #   1\n     too many\n {box}"
    assert "from c_bands : error # 1 too many" in dft._why(crash)


def test_a_strained_cell_keeps_the_mesh(tmp_path: Path) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import dft

    (tmp_path / "pseudo").mkdir()
    shelf = tmp_path / "pseudo" / "SSSP_1.3.0_PBEsol_efficiency.json"
    shelf.write_text(json.dumps({"Cu": {"filename": "x", "cutoff_wfc": 30, "cutoff_rho": 240}}))
    code = dft.Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    code.mesh, code.crystal = 0.07, kit.build(spec("Cu", 225, [3.61], ("Cu", [0, 0, 0])))
    pushed = kit.strained(code.crystal, np.array([0.01, 0, 0, 0.01, 0, 0]))
    assert code.divide(pushed, 0.07) != code.divide(code.crystal, 0.07)
    asked = []

    def program(name: str, text: str, *_: Any) -> None:
        asked.append(text.split("K_POINTS automatic\n")[1].split()[:3])
        raise dft.Failed("enough")

    code.program = program
    with pytest.raises(dft.Failed, match="enough"):
        code.pw(pushed, "scf")
    assert asked == [[str(n) for n in code.divide(code.crystal, 0.07)]]


def test_a_job_runs_once_and_a_broken_one_starts_anew(tmp_path: Path) -> None:
    """With a pw.x that finds nothing out."""
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    shelf = tmp_path / "pseudo"
    shelf.mkdir()
    entry = {"filename": "Si.upf", "cutoff_wfc": 30, "cutoff_rho": 240}
    (shelf / "SSSP_1.3.0_PBEsol_efficiency.json").write_text(json.dumps({"Si": entry}))
    fake = tmp_path / "bin" / "mpirun"
    fake.parent.mkdir()
    fake.write_text(f"#!/bin/sh\necho x >> {tmp_path}/ran\nsleep 1\n"
                    "echo '%%%%%%%%%%%%%%%%%%%%%%%% Error in routine scf (1): too hard "
                    "%%%%%%%%%%%%%%%%%%%%%%%%'\nexit 1\n")  # fmt: skip
    fake.chmod(0o755)
    env = {**os.environ, "ATOMS_HOME": str(tmp_path), "ATOMS_CORES": "1",
           "PATH": f"{fake.parent}:{os.environ['PATH']}"}  # fmt: skip

    def ask(order: str, question: dict[str, Any]) -> dict[str, Any]:
        done = subprocess.run([sys.executable, str(PACKAGE), order], input=json.dumps(question),
                              capture_output=True, text=True, env=env, check=True)  # fmt: skip
        answer: dict[str, Any] = json.loads(done.stdout)
        return answer

    case = {"kind": "dft", "crystal": SILICON, "want": []}
    first, again = ask("submit", case), ask("submit", case)
    assert first["ok"] and first["job_id"] == again["job_id"]
    ended = ask("status", {"job_id": first["job_id"], "wait": 30})
    assert ended["state"] == "failed" and "Error in routine scf (1): too hard" in ended["error"]
    assert (tmp_path / "ran").read_text() == "x\n"
    time.sleep(0.2)
    ask("submit", case)
    assert ask("status", {"job_id": first["job_id"], "wait": 30})["state"] == "failed"
    assert (tmp_path / "ran").read_text() == "x\nx\n"
    assert not ask("submit", {**case, "crystal": {**SILICON, "formula": "Ge"}})["ok"]
    gone = ask("status", {"job_id": "job_000000000000"})
    assert not gone["ok"] and "there is no job" in gone["error"]


def test_a_vibration_says_which_atoms_move() -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import lines

    row = " (  {:.6f}   0.000000     0.000000   0.000000     0.000000   0.000000   )\n"
    text = " q =       0.0000      0.0000      0.0000\n ***********\n"
    for mode in range(6):
        text += f"     freq ({mode + 1:5d}) =      -1.000000 [THz] =     -33.356410 [cm-1]\n"
        text += row.format(0.6) + row.format(0.8 if mode else 0.0)
    moves = lines._motion(text, 1, 2)
    assert lines._who(moves[0][0], ["Ti", "O"]) == {"Ti": 1.0, "O": 0.0}
    assert lines._who(moves[0][1], ["Ti", "O"]) == {"O": 0.64, "Ti": 0.36}


CRISTOBALITE = spec("SiO2", 92, [4.9717, 4.9717, 6.9223, 90, 90, 90],
                    ("Si", [0.3003, 0.3003, 0]), ("O", [0.2392, 0.1044, 0.1787]))  # fmt: skip


@pytest.mark.parametrize(
    "case",
    [
        SILICON,
        CRISTOBALITE,
        spec("CaF2", 225, [5.46], ("Ca", [0, 0, 0]), ("F", [0.25, 0.25, 0.25])),
        spec("Al2O3", 167, [4.76, 4.76, 12.99, 90, 90, 120], ("Al", [0, 0, 0.352]),
             ("O", [0.306, 0, 0.25])),
        spec("TiO2", 141, [3.785, 3.785, 9.514, 90, 90, 90], ("Ti", [0, 0, 0]),
             ("O", [0, 0, 0.208])),
        spec("ZrO2", 14, [5.15, 5.21, 5.31, 90, 99.2, 90], ("Zr", [0.275, 0.04, 0.208]),
             ("O", [0.07, 0.33, 0.345]), ("O", [0.45, 0.757, 0.479])),
    ],
    ids=lambda case: case["formula"],
)  # fmt: skip
def test_a_measured_crystal_is_told_as_the_tools_take_it(
    case: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import find

    atoms = kit.conventional(kit.build(case))
    atoms.rotate(20, "z", rotate_cell=True)
    atoms.write(tmp_path / "x.cif")
    row = {"file": "7", "sgNumber": str(case["space_group"]), "cellformula": "x", "year": "1994",
           "vol": str(atoms.get_volume()), "mineral": "M"}  # fmt: skip
    pressed = {**row, "file": "8", "diffrpressure": "190000"}
    asked = []

    def get(address: str) -> str:
        asked.append(address)
        return json.dumps([pressed, row]) if "?" in address else (tmp_path / "x.cif").read_text()

    monkeypatch.setattr(find, "get", get)
    (one,) = find.find({"formula": case["formula"], "space_group": None})["crystals"]
    assert asked[1:] == ["7.cif"] and one["name"] == "M"
    told = crystals._spec(crystals.Crystal(**one["crystal"]))
    assert told["space_group"] == case["space_group"]
    assert find._alike(kit.build(told), kit.build(case))


def test_the_database_is_asked_in_its_own_order(monkeypatch: pytest.MonkeyPatch) -> None:
    import find

    asked = []
    monkeypatch.setattr(find, "get", lambda address: asked.append(address) or "[]")
    for formula in ("BaTiO3", "SiO2", "Mg(OH)2", "CaCO3"):
        with pytest.raises(ValueError, match="has no crystal"):
            find.find({"formula": formula})
    names = [a.split("formula=")[1].split("&")[0] for a in asked]
    assert names == ["Ba+O3+Ti", "O2+Si", "H2+Mg+O2", "C+Ca+O3"]


def test_an_answer_cut_off_is_asked_for_again(monkeypatch: pytest.MonkeyPatch) -> None:
    import io
    from http.client import IncompleteRead

    import find

    class Cut(io.BytesIO):
        def read(self, *_: Any) -> bytes:
            raise IncompleteRead(b"[")

    answers: list[Any] = [Cut(), io.BytesIO(b'[{"file"'), io.BytesIO(b"[]")]
    monkeypatch.setattr(find, "PAUSES", (0, 0, 0))
    monkeypatch.setattr(find.urllib.request, "urlopen", lambda *_, **__: answers.pop(0))
    assert find.get("result?formula=Si") == "[]"
    answers += [Cut(), Cut(), Cut()]
    with pytest.raises(ValueError, match="does not answer now"):
        find.get("1.cif")


def test_a_long_job_does_not_hold_up_a_quick_one(tmp_path: Path) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    shelf = tmp_path / "pseudo"
    shelf.mkdir()
    entry = {"filename": "x.upf", "cutoff_wfc": 30, "cutoff_rho": 240}
    (shelf / "SSSP_1.3.0_PBEsol_efficiency.json").write_text(
        json.dumps(dict.fromkeys(("Ti", "O", "Si"), entry))
    )
    fake = tmp_path / "bin" / "mpirun"
    fake.parent.mkdir()
    fake.write_text("#!/bin/sh\nsleep 6\nexit 1\n")
    fake.chmod(0o755)
    env = {**os.environ, "ATOMS_HOME": str(tmp_path), "ATOMS_CORES": "1",
           "PATH": f"{fake.parent}:{os.environ['PATH']}"}  # fmt: skip

    def ask(order: str, question: dict[str, Any]) -> dict[str, Any]:
        done = subprocess.run([sys.executable, str(PACKAGE), order], input=json.dumps(question),
                              capture_output=True, text=True, env=env, check=True)  # fmt: skip
        answer: dict[str, Any] = json.loads(done.stdout)
        return answer

    rutile = spec("TiO2", 136, [4.594, 4.594, 2.959, 90, 90, 90], ("Ti", [0, 0, 0]),
                  ("O", [0.306, 0.306, 0]))  # fmt: skip
    long = {"kind": "dft", "crystal": rutile, "want": ["phonons"]}
    jobs = [ask("submit", case)["job_id"] for case in (
        long, {**long, "want": ["bands", "phonons"]}, {**long, "crystal": SILICON},
    )]  # fmt: skip
    time.sleep(1.5)
    first, second, quick = (ask("status", {"job_id": job}) for job in jobs)
    assert first["state"] == quick["state"] == "running"
    assert second["state"] == "queued" and second["jobs_before_it"] == 1
    # The minutes go on within a step, and vibrations say how far they are.
    folder = tmp_path / "jobs" / jobs[0]
    (folder / "work" / "phonons").mkdir()
    for name, text in (("dyn0", "x"), ("dyn1", "x"), ("dyn2", "")):
        (folder / "work" / "phonons" / name).write_text(text)
    state = json.loads((folder / "state.json").read_text())
    (folder / "state.json").write_text(json.dumps({**state, "began": time.time() - 600}))
    later = ask("status", {"job_id": jobs[0]})
    assert later["minutes"] == 10.0 and later["wave_vectors_done"] == 1 and "began" not in later
    assert ask("status", {"job_id": jobs[1], "wait": 30})["state"] == "failed"


def test_energies_to_compare_share_a_cutoff(tmp_path: Path) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import dft

    (tmp_path / "pseudo").mkdir()
    (tmp_path / "pseudo" / "SSSP_1.3.0_PBEsol_efficiency.json").write_text(json.dumps({
        "Si": {"filename": "s", "cutoff_wfc": 30, "cutoff_rho": 240},
        "C": {"filename": "c", "cutoff_wfc": 45, "cutoff_rho": 360},
    }))  # fmt: skip
    code = dft.Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    asked = []

    def program(name: str, text: str, *_: Any) -> None:
        asked.append(text.split("ecutwfc=")[1].split(", ")[0])
        raise dft.Failed("enough")

    code.program = program
    diamond = kit.build(spec("C", 227, [3.567], ("C", [0, 0, 0])))
    for alike in (False, True):
        for one in (kit.build(SILICON), diamond):
            with pytest.raises(dft.Failed, match="enough"):
                code.pw(one, "scf", alike=alike)
    assert asked == ["30", "45", "90", "90"]


def test_a_crashed_program_goes_on(tmp_path: Path) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import dft

    (tmp_path / "pseudo").mkdir()
    (tmp_path / "pseudo" / "SSSP_1.3.0_PBEsol_efficiency.json").write_text("{}")
    code = dft.Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    whys = ["ph.x stopped: process rank 8 exited on\nsignal 11", ""]
    asked = []

    def program(name: str, text: str, *_: Any) -> str:
        asked.append(text)
        (tmp_path / "ph.x.out").write_text("x")
        if why := whys.pop(0):
            raise dft.Failed(why)
        return "done"

    code.program = program
    assert code.lasting("ph.x", "anew", "go on", tmp_path, 1) == "done"
    assert asked == ["anew", "go on"]
    whys.append("the electrons did not converge")
    with pytest.raises(dft.Failed, match="converge"):
        code.lasting("ph.x", "anew", "go on", tmp_path, 1)


def test_each_run_has_its_own_shared_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytest.importorskip("seekpath")
    pytest.importorskip("matplotlib")
    import dft

    (tmp_path / "pseudo").mkdir()
    (tmp_path / "pseudo" / "SSSP_1.3.0_PBEsol_efficiency.json").write_text("{}")
    fake = tmp_path / "mpirun"
    fake.write_text('#!/bin/sh\ntest -d "$OMPI_MCA_btl_sm_backing_directory" || exit 1\n'
                    'echo "$OMPI_MCA_btl_sm_backing_directory"; echo "JOB DONE"\n')  # fmt: skip
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    code = dft.Espresso(tmp_path, tmp_path, time.time() + 60, lambda _: None)
    first, second = (code.program("pw.x", "", tmp_path).split()[0] for _ in range(2))
    assert first != second
    assert not Path(first).exists() and not Path(second).exists()
