"""ADR-0020: the solver of phononic bands against exact answers. Skipped without its packages."""

from __future__ import annotations

from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("gmsh")

from agent_runtime.tools.bloch import crystal, pictures, waves  # noqa: E402

STEEL = {"kind": "solid", "E_GPa": 210, "nu": 0.3, "density": 7800}
EPOXY = {"kind": "solid", "E_GPa": 4.35, "nu": 0.368, "density": 1180}
WATER = {"kind": "fluid", "speed": 1480, "density": 1000}
AIR = {"kind": "fluid", "speed": 343, "density": 1.2}
VOID = {"kind": "void"}


def part(material: dict[str, Any], *size_mm: float, **more: Any) -> dict[str, Any]:
    plain = {"shape": "circle" if len(size_mm) == 2 else "sphere", "size_mm": list(size_mm)}
    plain |= {"axis": "z", "turn_deg": 0, "points_mm": []}
    return {**plain, "at_mm": [5.0] * len(size_mm), "material": material, **more}


def case(dim: int = 2, **more: Any) -> dict[str, Any]:
    """A cell with one part in its middle, or with ``parts``."""
    one = {"cell_mm": [10] * dim, "periodic": "xyz"[:dim], "bands": 8, "matrix": EPOXY}
    one |= {"inclusion": STEEL, "size_mm": [8] * dim, "shape": "circle" if dim == 2 else "sphere"}
    one |= more
    material, size, shape = (one.pop(key) for key in ("inclusion", "size_mm", "shape"))
    middle = [c / 2 for c in one["cell_mm"]]
    alone = [part(material, *size, shape=shape, at_mm=middle)]
    return {"parts": alone, "background": one.pop("matrix"), **one}


@pytest.mark.parametrize("medium", [EPOXY, WATER])
@pytest.mark.parametrize("cell_mm", [[10, 10], [10, 6], [10, 10, 10], [10, 8, 12]])
def test_one_medium_carries_plain_waves(cell_mm: list[float], medium: dict[str, Any]) -> None:
    dim = len(cell_mm)
    one = {"matrix": medium, "inclusion": medium, "cell_mm": cell_mm, "size_mm": [4] * dim}
    cell = waves.Cell(case(dim, **one), 0.06 if dim == 2 else 0.2)
    k = np.array([0.7, 0.3, 0.4][:dim]) * np.pi / cell.steps
    g = np.array(list(np.ndindex((7,) * dim))) - 3
    q = np.linalg.norm(k + g * 2 * np.pi / cell.steps, axis=1) / (2 * np.pi)
    fast, *slow = waves.speeds(medium)
    exact = np.sort(np.concatenate([fast * q, *(s * q for s in slow for _ in range(2))]))
    found = cell.waves(k, 10)
    assert found["frequency"] == pytest.approx(exact[:10], rel=1e-3 if dim == 2 else 2e-2)
    assert found["residual"] < 1e-6


def rytov(a: dict, b: dict, d: float, phase: float, kind: int) -> list[float]:
    """The exact frequencies of waves across layers, each d thick, of two media."""
    (c1, c2), (r1, r2) = zip(*((waves.speeds(m)[kind], m["density"]) for m in (a, b)), strict=True)
    z = r1 * c1 / (r2 * c2)
    f = np.linspace(10, 4e5, 400001)
    x, y = 2 * np.pi * f * d / c1, 2 * np.pi * f * d / c2
    left = np.cos(x) * np.cos(y) - (z + 1 / z) / 2 * np.sin(x) * np.sin(y) - np.cos(phase)
    return list(f[:-1][left[:-1] * left[1:] < 0])


@pytest.mark.parametrize("dim", [2, 3])
@pytest.mark.parametrize("matrix, kinds", [(EPOXY, 2), (WATER, 1)])
def test_layers_follow_rytovs_relation(dim: int, matrix: dict[str, Any], kinds: int) -> None:
    shape = {"shape": "rectangle" if dim == 2 else "box", "size_mm": [5, *[10] * (dim - 1)]}
    if dim == 3:
        shape |= {"cell_mm": [10, 4, 4], "size_mm": [5, 4, 4]}
    cell = waves.Cell(case(dim, matrix=matrix, **shape), 0.06 if dim == 2 else 0.1)
    compared = 0
    for part in (0.2, 0.9):
        k = np.zeros(dim)
        k[0] = part * np.pi / 0.01
        found = cell.waves(k, 14)["frequency"]
        for kind in range(kinds):
            for exact in rytov(STEEL, matrix, 0.005, part * np.pi, kind):
                if exact < found[-1] * 0.98:
                    assert min(abs(found / exact - 1)) < (1e-3 if dim == 2 else 5e-3)
                    compared += 1
    assert compared >= 4


@pytest.mark.parametrize("matrix, inclusion", [(EPOXY, STEEL), (WATER, STEEL), (EPOXY, VOID)])
def test_long_rods_in_3d_are_a_2d_crystal(matrix: dict[str, Any], inclusion: dict) -> None:
    both = {"matrix": matrix, "inclusion": inclusion}
    k = np.array([0.6, 0.25]) * np.pi / 0.01
    flat = waves.Cell(case(**both, size_mm=[6, 6]), 0.06).waves(k, 6)["frequency"]
    # So thin a cell has its waves along z far up.
    thin = {"shape": "cylinder", "cell_mm": [10, 10, 2.5], "size_mm": [6, 6, 2.5]}
    deep = waves.Cell(case(3, **both, **thin), 0.13).waves(np.array([*k, 0]), 10)["frequency"]
    if matrix is WATER:  # a long rod can shift two ways, slide and turn: waves that stand at kz = 0
        assert not deep[:4].any()
        deep = deep[4:]
    deep = deep[:6]
    assert deep == pytest.approx(flat, rel=1e-2)


def lamb(c: tuple[float, float], h: float, q: float, top: float) -> list[float]:
    """The exact waves in the plane of a free plate, h thick, for a wave number q (Rayleigh, Lamb),
    in Hz up to ``top``."""
    w = np.linspace(20, 2 * np.pi * top, 400001) + 0j
    p, s = np.sqrt((w / c[0]) ** 2 - q**2), np.sqrt((w / c[1]) ** 2 - q**2)
    a = s * h / 2
    b = p * h / 2
    even = (q**2 - s**2) ** 2 * np.cos(b) * np.sin(a) / s + 4 * q**2 * p * np.sin(b) * np.cos(a)
    odd = (q**2 - s**2) ** 2 * np.sin(b) / p * np.cos(a) + 4 * q**2 * s * np.sin(a) * np.cos(b)
    f = w.real / (2 * np.pi)
    return [x for y in (even.real, odd.real) for x in f[:-1][y[:-1] * y[1:] < 0]]


@pytest.mark.parametrize("dim, periodic", [(2, "x"), (3, "xy")])
def test_a_free_plate_carries_the_waves_of_rayleigh_and_lamb(dim: int, periodic: str) -> None:
    """Periodic along the plate only: a 1D crystal in a 2D model, and a 2D crystal in a 3D one."""
    thick = 4
    cell_mm, size = [10] * (dim - 1) + [thick], [2] * dim
    one = case(dim, inclusion=EPOXY, periodic=periodic, cell_mm=cell_mm, size_mm=size)
    cell = waves.Cell(one, 0.06 if dim == 2 else 0.14)
    k = np.zeros(dim)
    k[: dim - 1] = np.array([0.6, 0.25])[: dim - 1] * np.pi / 0.01
    found = cell.waves(k, 10)["frequency"]
    exact, slow = [], waves.speeds(EPOXY)[1]
    for m in np.ndindex((5,) * (dim - 1)):
        q = k.copy()
        q[: dim - 1] += (np.array(m) - 2) * 2 * np.pi / 0.01
        q = np.linalg.norm(q)
        exact += lamb(tuple(waves.speeds(EPOXY)), thick / 1e3, q, found[-1] * 1.02)
        exact += [slow * np.hypot(q / 2 / np.pi, n / 2 / thick * 1e3) for n in range(4)]
    assert found == pytest.approx(np.sort(exact)[:10], rel=1e-3 if dim == 2 else 1e-2)


def test_a_bar_that_is_periodic_along_its_length_only() -> None:
    """A 1D crystal in a 3D model. Long waves bend, bend, twist and stretch it."""
    sides = {"cell_mm": [10, 5, 5], "size_mm": [2, 2, 2], "periodic": "x"}
    cell = waves.Cell(case(3, inclusion=EPOXY, **sides), 0.15)
    k = 0.05 * np.pi / 0.01
    bend, other, twist, stretch = cell.waves(np.array([k, 0, 0]), 4)["frequency"] * 2 * np.pi
    c = (4.35e9 / 1180) ** 0.5
    assert stretch == pytest.approx(c * k, rel=2e-3)
    assert bend == pytest.approx(other, rel=1e-3)
    assert bend == pytest.approx(c * k**2 * 0.005 / 12**0.5, rel=2e-2)
    # St. Venant's twist of a square: 0.1406 a^4 over a^4 / 6
    assert twist == pytest.approx(waves.speeds(EPOXY)[1] * k * (0.1406 * 6) ** 0.5, rel=1e-2)
    still = cell.waves(np.zeros(3), 5)["frequency"]
    assert not still[:4].any() and still[4] > 1e4


def test_a_duct_of_fluid() -> None:
    sides = {"cell_mm": [10, 8, 6], "size_mm": [2, 2, 2], "periodic": "x"}
    cell = waves.Cell(case(3, matrix=WATER, inclusion=WATER, **sides), 0.14)
    k = 0.6 * np.pi / 0.01
    exact = [
        740 * np.linalg.norm([k / np.pi + m * 200, a / 0.008, b / 0.006])
        for m in range(-3, 4) for a in range(4) for b in range(4)
    ]  # fmt: skip
    found = cell.waves(np.array([k, 0, 0]), 8)["frequency"]
    assert found == pytest.approx(np.sort(exact)[:8], rel=5e-3)


@pytest.mark.parametrize("dim, periodic", [(2, "x"), (3, "x"), (3, "xy"), (3, "xyz")])
def test_loose_rods_in_a_fluid_are_left_out(dim: int, periodic: str) -> None:
    one = case(dim, matrix=WATER, periodic=periodic, size_mm=[6] * dim)
    cell = waves.Cell(one, 0.1 if dim == 2 else 0.25)
    assert cell.families[0].loose == (3 if dim == 2 else 6)
    still = cell.waves(np.zeros(dim), 4)["frequency"]
    assert still[0] == 0 and still[1] > 1e4


def test_long_waves_in_layers_of_two_fluids() -> None:
    """They take the mean density and the mean give."""
    heavy = {**WATER, "density": 3000}
    shape = {"shape": "rectangle", "size_mm": [5, 10], "matrix": WATER, "inclusion": heavy}
    cell = waves.Cell(case(**shape), 0.06)
    k = np.array([0.02, 0]) * np.pi / 0.01
    speed = cell.waves(k, 4)["frequency"][0] * 2 * np.pi / k[0]
    bulk = 2 / (1 / 1000 + 1 / 3000) * 1480**2
    assert speed == pytest.approx((bulk / 2000) ** 0.5, rel=2e-3)


def test_a_slow_gas_and_a_hard_solid() -> None:
    """Steel in air is as good as a rigid wall, and the loose rods make no wave."""
    k = np.array([0.5, 0.2]) * np.pi / 0.01
    hard = {**STEEL, "E_GPa": 2000, "density": 30000}
    real, rigid = (
        waves.Cell(case(matrix=AIR, inclusion=m), 0.08).waves(k, 6) for m in (STEEL, hard)
    )
    assert real["frequency"] == pytest.approx(rigid["frequency"], rel=1e-3)
    assert real["frequency"][0] > 1e3 and real["said"][:, 1, 0].max() < 1e-2


@pytest.mark.parametrize("matrix, inclusion", [(EPOXY, STEEL), (WATER, STEEL), (EPOXY, WATER)])
def test_the_edges_differ_by_the_phase_shift(matrix: dict[str, Any], inclusion: dict) -> None:
    cell = waves.Cell(case(matrix=matrix, inclusion=inclusion), 0.1)
    k = np.array([0.6, 0.25]) * np.pi / cell.steps
    modes = cell.waves(k, 5)["modes"]
    left = {round(y, 9): i for i, (x, y) in enumerate(cell.nodes) if x < 1e-9}
    right = [(i, left[round(y, 9)]) for i, (x, y) in enumerate(cell.nodes) if x > 0.01 - 1e-9]
    assert len(right) == len(left) > 10
    far, near = np.array(right).T
    assert np.allclose(modes[:, far], np.exp(1j * k[0] * 0.01) * modes[:, near], rtol=1e-4)


@pytest.mark.parametrize("matrix, inclusion", [(EPOXY, STEEL), (WATER, STEEL), (EPOXY, VOID)])
def test_a_3d_cell_is_periodic_along_all_three_axes(
    matrix: dict[str, Any], inclusion: dict[str, Any]
) -> None:
    sides = {"cell_mm": [10, 11, 12], "size_mm": [6, 6, 6]}
    cell = waves.Cell(case(3, matrix=matrix, inclusion=inclusion, **sides), 0.25)
    k = np.array([0.6, 0.25, 0.4]) * np.pi / cell.steps
    found = cell.waves(k, 5)
    place = {tuple(np.round(x, 9)): i for i, x in enumerate(cell.nodes)}
    for axis in range(3):
        far = np.flatnonzero(cell.nodes[:, axis] > cell.steps[axis] - 1e-9)
        step = np.eye(3)[axis] * cell.steps
        near = [place[tuple(np.round(x - step, 9) + 0.0)] for x in cell.nodes[far]]
        assert len(far) > 20 and np.abs(found["modes"][:, far]).max() > 0
        shift = np.exp(1j * k[axis] * cell.steps[axis])
        assert np.allclose(found["modes"][:, far], shift * found["modes"][:, near], rtol=1e-4)
        # A whole turn of the phase over the cell is no change at all.
        again = k + 2 * np.pi * np.eye(3)[axis] / cell.steps
        assert cell.waves(again, 5)["frequency"] == pytest.approx(found["frequency"], rel=1e-6)


@pytest.mark.parametrize("matrix, name", [(EPOXY, "eigsh"), (WATER, "eigs")])
def test_a_mode_left_out_is_noticed(
    matrix: dict[str, Any], name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    cell = waves.Cell(case(matrix=matrix), 0.1)
    real = getattr(waves.sla, name)

    def forgetful(*args: Any, **kw: Any) -> Any:
        values, v = real(*args, **kw)
        order = np.argsort(values if name == "eigsh" else (1 / values).real)
        keep = np.delete(order, 4)  # past the rods that lie loose in the water
        return values[keep], v[:, keep]

    monkeypatch.setattr(waves.sla, name, forgetful)
    with pytest.raises(RuntimeError, match="count of modes"):
        cell.waves(np.array([200.0, 100.0]), 6)


def test_a_mode_is_told_in_numbers() -> None:
    cell = waves.Cell(case(), 0.07)
    still = cell.waves(np.zeros(2), 4)  # at rest: three shifts of the whole crystal
    heavy = np.pi * 0.16 * 7800
    share = heavy / (heavy + (1 - np.pi * 0.16) * 1180)
    assert not still["frequency"][:3].any() and still["frequency"][3] > 1e4
    rod = still["said"][:, 1]
    assert rod[:3] == pytest.approx(np.array([[share, 1, 0]] * 3), abs=1e-3)
    assert rod[3][2] > 0.95 and rod[3][1] < 1e-3  # the rod turns in the epoxy
    assert ((rod >= -1e-9) & (rod <= 1 + 1e-9)).all()
    assert still["said"][:, :, 0].sum(1) == pytest.approx(1)


def test_a_wave_vector_is_told_by_the_corners_of_the_zone() -> None:
    marks = crystal.corners(case())
    m = dict(marks)["M"]
    assert [crystal.where(marks, k) for k in (0 * m, m)] == ["Γ", "M"]
    assert crystal.where(marks, m / 2) == "between M and Γ, 50% of the way"
    assert crystal.where(marks, m * [0.5, 0.25]).startswith("inside")


def test_a_mode_is_told_as_its_picture_shows_it() -> None:
    cell = waves.Cell(case(inclusion=EPOXY, size_mm=[4, 4]), 0.08)  # plain waves along x
    found = cell.waves(np.array([0.5, 0]) * np.pi / cell.steps, 3)
    looks = [p["along"].round(3).tolist() for p in found["plot"]]
    assert looks == [[0, 1, 0], [0, 0, 1], [1, 0, 0]] or looks == [[0, 0, 1], [0, 1, 0], [1, 0, 0]]
    assert all(p["least"] > 0.99 and p["at_mm"] is None for p in found["plot"])
    sound = waves.Cell(case(matrix=WATER), 0.08).waves(np.array([1, 0]) * np.pi / 0.01, 1)
    (look,) = sound["plot"]
    assert look["along"].sum() == pytest.approx(1)
    assert look["in"] in ("the background", "part 1 on the background")
    x, y = np.abs(np.array(look["at_mm"]) - 5)
    assert x < 1.5 and y > 3.5 and look["least"] < 0.2  # through the narrow way over the rod


def test_the_parts_of_the_zone_that_are_solved() -> None:
    def names(**more: Any) -> str:
        return "".join(name for name, _ in crystal.corners(case(len(more["cell_mm"]), **more)))

    assert names(cell_mm=[10, 10]) == "ΓXMΓ" and names(cell_mm=[10, 8], size_mm=[4, 4]) == "ΓXMYΓ"
    assert names(cell_mm=[10] * 3) == "ΓXMΓRX"
    assert names(cell_mm=[10] * 3, shape="cylinder") == "ΓXSΓZURZ"  # not alike along z
    assert names(cell_mm=[10, 9, 8], size_mm=[4] * 3) == "ΓXSYΓZURTZ"
    assert names(cell_mm=[10, 10], periodic="x") == names(cell_mm=[10] * 3, periodic="x") == "ΓX"
    assert names(cell_mm=[10] * 3, periodic="xy") == "ΓXMΓ"
    assert not crystal.inner(case(3, periodic="x"))
    flat = np.array(crystal.inner(case(3, periodic="xy")))
    assert len(flat) == 15 and not flat[:, 2].any()
    assert len(crystal.inner(case(3))) == 35
    assert len(crystal.inner(case(3, size_mm=[8, 7, 6]))) == 125


@pytest.mark.parametrize("dim, inclusion", [(3, STEEL), (3, VOID), (2, WATER)])
def test_the_pictures(dim: int, inclusion: dict[str, Any], tmp_path: Any) -> None:
    pyplot = pytest.importorskip("matplotlib.pyplot")
    one = case(dim, inclusion=inclusion, bands=4)
    cell, marks = waves.Cell(one, 0.25 if dim == 3 else 0.1), crystal.corners(one)
    path = np.array([k for _, k in marks])
    on = [cell.waves(k, 4) for k in path]
    every = list(range(len(path)))
    solved = {"cell": cell, "path": path, "on": on, "places": every, "kept": every}
    pictures._modes(pyplot, one, solved, tmp_path)
    assert (tmp_path / "modes.png").stat().st_size > 20000


def test_each_kind_of_motion_has_its_gaps_with_their_modes() -> None:
    rubber = {"kind": "solid", "E_GPa": 0.001, "nu": 0.47, "density": 1300}
    lead = {"kind": "solid", "E_GPa": 16, "nu": 0.44, "density": 11300}
    cell = waves.Cell(case(parts=[part(rubber, 8, 8), part(lead, 6, 6)]), 0.08)
    marks = crystal.corners(case())
    at = np.array([k for _, k in marks])
    found = [cell.waves(k, 7) for k in at]
    which = np.array([np.flatnonzero(f["family"] == 1)[:2] for f in found])
    (gap,) = crystal._with_edges(marks, cell, found, at, which)
    # The lead slides in its coat; above, the epoxy slides against it.
    below, above = gap["mode_below"], gap["mode_above"]
    assert (gap["from_khz"], gap["to_khz"]) == (below["khz"], above["khz"])
    assert below["motion"] == above["motion"] == "along z" and gap["above_band"] == 1
    assert below["energy_in_parts"][1] > 0.9 and below["it_shifts"] > 0.99
    assert sum(above["energy_in_parts"]) < 0.5 and above["wave_vector"] == "Γ"


def test_a_known_gap_and_no_gap() -> None:
    bands = np.array([[1.0, 2.0, 5.0, 5.5], [2.5, 3.0, 4.0, 4.8]]) * 1e3
    assert crystal.gaps(bands) == [{"from_khz": 3.0, "to_khz": 4.0, "above_band": 2}]


# -- any unit cell -----------------------------------------------------------------------------

K = np.array([0.6, 0.25]) * np.pi / 0.01


def lowest(one: dict[str, Any], h: float, k: Any = K, count: int = 8) -> Any:
    return waves.Cell(one, h).waves(np.asarray(k), count)["frequency"]


@pytest.mark.parametrize("matrix, inclusion", [(EPOXY, STEEL), (WATER, STEEL), (EPOXY, VOID)])
def test_where_the_cell_begins_changes_nothing(matrix: dict[str, Any], inclusion: dict) -> None:
    """A rod over a side, and one over a corner, come back in on the other side."""
    found = []
    for at in ([5, 5], [9, 4], [0, 0], [3, 5]):  # the last one grazes a side
        cell = waves.Cell(case(matrix=matrix, parts=[part(inclusion, 6, 6, at_mm=at)]), 0.06)
        found.append(cell.waves(K, 6))
    for other in found[1:]:
        assert other["frequency"] == pytest.approx(found[0]["frequency"], rel=3e-3)
        # Also the energy in the rod, and how it shifts and turns, though it is in four pieces.
        assert other["said"][:4] == pytest.approx(found[0]["said"][:4], abs=0.02)


def test_a_ball_over_the_corner_of_a_3d_cell() -> None:
    k = [*K, 0.4 * np.pi / 0.01]
    middle, corner, grazing = (
        lowest(case(3, parts=[part(STEEL, 6, 6, 6, at_mm=at)]), 0.15, k, 5)
        for at in ([5, 5, 5], [0, 0, 0], [4, 3, 1])
    )
    assert corner == pytest.approx(middle, rel=2.5e-2)
    assert grazing == pytest.approx(middle, rel=2.5e-2)


def test_a_cell_twice_as_long_has_the_same_waves_folded() -> None:
    small = waves.Cell(case(size_mm=[6, 6]), 0.06)
    turn = np.array([2 * np.pi / 0.02, 0])
    folded = np.sort(np.concatenate([small.waves(k, 8)["frequency"] for k in (K, K + turn)]))
    rods = [part(STEEL, 6, 6, at_mm=[x, 5]) for x in (5, 15)]
    assert lowest(case(cell_mm=[20, 10], parts=rods), 0.03) == pytest.approx(folded[:8], rel=2e-3)


def hexagonal(matrix: dict[str, Any], inclusion: dict[str, Any], d: float = 6) -> dict[str, Any]:
    high = 10 * 3**0.5
    rods = [part(inclusion, d, d, at_mm=at) for at in ([5, high / 2], [0, 0])]
    return case(matrix=matrix, cell_mm=[10, high], parts=rods)


@pytest.mark.parametrize("matrix, inclusion", [(EPOXY, STEEL), (WATER, STEEL)])
def test_a_hexagonal_crystal_from_a_cell_with_two_rods(matrix: dict, inclusion: dict) -> None:
    cell = waves.Cell(hexagonal(matrix, inclusion), 0.05)
    # Only a crystal with six ways that are alike carries these waves as fast at 0 and at 30 degrees
    # up to the fourth power of k; and the same at any 60 degrees.
    count, size = (3 if matrix is EPOXY else 1), 0.25 * np.pi / 0.01
    along = [
        cell.waves(size * np.array([np.cos(a), np.sin(a)]), count)["frequency"]
        for a in np.deg2rad([0, 60, 90, 30, 17, 77])
    ]
    for one, other in zip(along[::2], along[1::2], strict=True):
        assert one == pytest.approx(other, rel=1e-3)
    # Three corners of the hexagon are one: there two bands of the same motion meet, and k past it
    # is as k before it.
    corner = cell.waves(np.array([4 * np.pi / 0.03, 0]), 12)
    meet = 0
    for family in range(len(cell.families)):
        f = corner["frequency"][corner["family"] == family]
        meet += int((np.diff(f) < 2e-3 * f[1:]).sum())
    assert meet >= 2


def test_a_square_crystal_is_not_taken_for_a_hexagonal_one() -> None:
    cell = waves.Cell(case(size_mm=[6, 6]), 0.06)
    size = 0.25 * np.pi / 0.01
    a, b = (cell.waves(size * np.array([np.cos(t), np.sin(t)]), 3) for t in (0, np.pi / 3))
    assert max(abs(a["frequency"] / b["frequency"] - 1)) > 3e-3


def test_a_later_part_lies_over_an_earlier_one() -> None:
    rubber = {"kind": "solid", "E_GPa": 0.001, "nu": 0.47, "density": 1300}
    coat, core = part(rubber, 8, 8), part(STEEL, 6, 6)
    coated = waves.Cell(case(parts=[coat, core]), 0.08)
    area = [coated.motion[i].sum() / 1e-6 for i in (1, 2)]
    assert area == pytest.approx([1300 * np.pi * 7, 7800 * np.pi * 9], rel=1e-3)
    # The core swings on its coat, far under any wave of the epoxy: a band that hardly moves.
    edge = np.pi / 0.01
    first = [coated.waves(np.array(k) * edge, 3) for k in ((1, 0), (1, 1))]
    assert first[0]["frequency"] == pytest.approx(first[1]["frequency"], rel=1e-2)
    assert first[0]["frequency"][2] < 0.1 * waves.speeds(EPOXY)[1] / 0.02
    assert first[1]["said"][0, 2, 0] > 0.9
    assert lowest(case(parts=[core, coat]), 0.08) == pytest.approx(
        lowest(case(parts=[coat]), 0.08), rel=3e-3
    )


SQUARE = [[-3, -3], [3, -3], [3, 3], [-3, 3]]


def test_shapes_that_are_the_same() -> None:
    box = lowest(case(parts=[part(STEEL, 6, 6, shape="rectangle")]), 0.06)
    shape = {"shape": "polygon", "points_mm": SQUARE}
    assert lowest(case(parts=[part(STEEL, 6, 6, **shape)]), 0.06) == pytest.approx(box, rel=1e-3)
    turned = [part(STEEL, 6, 6, shape="rectangle", turn_deg=90)]
    assert lowest(case(parts=turned), 0.06) == pytest.approx(box, rel=1e-3)
    turned = [part(STEEL, 6, 6, **shape, turn_deg=30)]
    other = lowest(case(parts=turned), 0.06)
    turned = [part(STEEL, 6, 6, shape="rectangle", turn_deg=30)]
    assert lowest(case(parts=turned), 0.06) == pytest.approx(other, rel=1e-3)
    assert max(abs(other / box - 1)) > 5e-3


def test_a_cylinder_along_each_axis() -> None:
    found = []
    for i, axis in enumerate("xyz"):
        size = [6, 6, 6]
        size[i] = 10
        rod = part(STEEL, *size, shape="cylinder", axis=axis)
        k = np.roll([*K, 0], i + 1)
        found.append(lowest(case(3, parts=[rod]), 0.2, k, 5))
    assert found[1] == pytest.approx(found[0], rel=1e-2)
    assert found[2] == pytest.approx(found[0], rel=1e-2)


def test_pillars_on_a_plate_in_empty_space() -> None:
    plate = part(EPOXY, 10, 10, 2, shape="box", at_mm=[5, 5, 1])
    pillar = part(EPOXY, 5, 5, 5, shape="cylinder", at_mm=[5, 5, 4.5])
    one = {"periodic": "xy", "matrix": VOID, "cell_mm": [10, 10, 7]}
    cell = waves.Cell(case(3, parts=[plate, pillar], **one), 0.2)
    solid = sum(m.sum() for m in cell.motion) / 1180
    assert solid == pytest.approx((200 + np.pi * 6.25 * 5) * 1e-9, rel=2e-3)
    alone = waves.Cell(case(3, parts=[plate], **one), 0.2)
    k = np.array([0.5, 0, 0]) * np.pi / 0.01
    flat = case(3, inclusion=EPOXY, periodic="xy", cell_mm=[10, 10, 2], size_mm=[1] * 3)
    thin = lowest(flat, 0.2, k)
    assert alone.waves(k, 8)["frequency"] == pytest.approx(thin, rel=1e-2)
    assert cell.waves(k, 1)["frequency"][0] < 0.9 * thin[0]  # the pillars weigh on it


def test_a_groove_is_cut_off_at_a_free_side() -> None:
    cell = waves.Cell(case(periodic="x", parts=[part(VOID, 4, 4, at_mm=[5, 10])]), 0.06)
    assert cell.motion[0].sum() == pytest.approx(1180 * (100 - np.pi * 2) * 1e-6, rel=1e-3)
    assert cell.nodes[:, 1].max() == pytest.approx(0.01)


def test_a_plate_with_nothing_in_it() -> None:
    cell = waves.Cell(case(parts=[]), 0.1)
    assert cell.waves(K, 1)["frequency"][0] == pytest.approx(
        waves.speeds(EPOXY)[1] * np.linalg.norm(K) / 2 / np.pi, rel=1e-3
    )


@pytest.mark.parametrize(
    "more, said",
    [
        ({"parts": [part(VOID, 5, 10, shape="rectangle")]}, "nothing joins"),
        ({"matrix": VOID, "parts": [part(STEEL, 6, 6)]}, "nothing joins"),
        (
            {"parts": [part(VOID, 8, 8), part(STEEL, 4, 4)]},
            "hangs in empty space",
        ),
        ({"matrix": WATER, "parts": [part(VOID, 6, 6)]}, "take air"),
        ({"matrix": VOID, "parts": []}, "empty"),
        ({"periodic": "x", "parts": [part(STEEL, 4, 4, at_mm=[5, 14])]}, "part 1 is outside"),
    ],
)
def test_a_cell_that_can_not_be_is_refused(more: dict[str, Any], said: str) -> None:
    with pytest.raises(ValueError, match=said):
        waves.Cell(case(**more), 0.08)


def test_the_symmetry_is_that_of_the_cell_itself() -> None:
    """What is not alike is solved: a wrong symmetry would hide a wave and show a false gap."""
    count = {
        "square": len(crystal.symmetries(case())),
        "shifted": len(crystal.symmetries(case(parts=[part(STEEL, 6, 6, at_mm=[1, 3])]))),
        "hexagonal": len(crystal.symmetries(hexagonal(EPOXY, STEEL))),
        "turned": len(
            crystal.symmetries(case(parts=[part(STEEL, 6, 6, shape="rectangle", turn_deg=20)]))
        ),
        "slanted": len(
            crystal.symmetries(case(parts=[part(STEEL, 6, 3, shape="rectangle", turn_deg=20)]))
        ),
    }
    assert count == {"square": 8, "shifted": 8, "hexagonal": 4, "turned": 4, "slanted": 2}
    slanted = case(parts=[part(STEEL, 6, 3, shape="rectangle", turn_deg=20)])
    names = [name for name, _ in crystal.corners(slanted)]
    assert names == ["Γ", "X", "M", "Y", "Γ", "M'"]
    two = [part(STEEL, 4, 4, at_mm=[3, 3]), part(VOID, 3, 3, at_mm=[7, 6])]
    assert len(crystal.symmetries(case(parts=two))) == 2
    assert len(crystal.inner(case(parts=two))) == 130  # half of the zone


def test_waves_that_the_symmetry_calls_alike_are_alike() -> None:
    one = case(parts=[part(STEEL, 6, 3, shape="rectangle", turn_deg=20)])
    cell = waves.Cell(one, 0.07)
    there, back, mirrored = (cell.waves(K * s, 6)["frequency"] for s in ((1, 1), (-1, -1), (1, -1)))
    assert back == pytest.approx(there, rel=1e-6)
    assert max(abs(mirrored / there - 1)) > 5e-3


def test_the_picture_of_a_cell_with_many_parts(tmp_path: Any) -> None:
    pyplot = pytest.importorskip("matplotlib.pyplot")
    plate = part(EPOXY, 10, 10, 3, shape="box", at_mm=[5, 5, 1.5])
    pillar = part(STEEL, 4, 4, 5, shape="cylinder", at_mm=[5, 5, 5.5])
    on_plate = {"periodic": "xy", "matrix": VOID, "cell_mm": [10, 10, 8]}
    for one, h in (
        (case(3, parts=[plate, pillar], bands=4, **on_plate), 0.25),
        ({**hexagonal(WATER, STEEL), "bands": 4}, 0.1),
    ):
        cell, marks = waves.Cell(one, h), crystal.corners(one)
        path = np.array([k for _, k in marks])
        every = list(range(len(path)))
        on = [cell.waves(k, 4) for k in path]
        solved = {"cell": cell, "path": path, "on": on, "places": every, "kept": every}
        pictures._modes(pyplot, one, solved, tmp_path)
        assert (tmp_path / "modes.png").stat().st_size > 20000
