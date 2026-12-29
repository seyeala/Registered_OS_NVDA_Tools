"""ADR-0020: the phononic solver against exact answers. Needs its packages, else it is skipped."""

from __future__ import annotations

from typing import Any

import pytest

np = pytest.importorskip("numpy")
pytest.importorskip("scipy")
pytest.importorskip("gmsh")

from agent_runtime.tools import phononic_solver as solver  # noqa: E402

STEEL = {"E_GPa": 210, "nu": 0.3, "density": 7800}
EPOXY = {"E_GPa": 4.35, "nu": 0.368, "density": 1180}


def case(**more: Any) -> dict[str, Any]:
    plain = {"width_mm": 10, "height_mm": 10, "shape": "circle", "size_mm": [8, 8], "bands": 8}
    return {**plain, "matrix": EPOXY, "inclusion": STEEL, **more}


@pytest.mark.parametrize("height", [10, 6])
def test_one_material_carries_plain_waves(height: float) -> None:
    cell = solver.Cell(case(inclusion=EPOXY, height_mm=height, size_mm=[4, 4]), 0.06)
    k = np.array([0.7, 0.3]) * np.pi / cell.steps
    g = np.array([[i, j] for i in range(-5, 6) for j in range(-5, 6)]) * 2 * np.pi / cell.steps
    q = np.linalg.norm(k + g, axis=1) / (2 * np.pi)
    fast, slow = solver.speeds(EPOXY)
    for family, exact in ((0, [*(fast * q), *(slow * q)]), (1, slow * q)):
        found, _, residual = cell.waves(k, family, 10)
        assert found == pytest.approx(np.sort(exact)[:10], rel=1e-3) and residual < 1e-6


def test_layers_follow_rytovs_relation() -> None:
    cell = solver.Cell(case(shape="rectangle", size_mm=[5, 10]), 0.06)
    d, compared = 0.005, 0
    for part in (0.2, 0.55, 0.9):
        k = part * np.pi / 0.01
        exact = []
        for kind in (0, 1):
            (c1, c2), (r1, r2) = zip(*((solver.speeds(m)[kind], m["density"])
                                       for m in (STEEL, EPOXY)), strict=True)  # fmt: skip
            z = r1 * c1 / (r2 * c2)
            f = np.linspace(10, 6e5, 600001)
            a, b = 2 * np.pi * f * d / c1, 2 * np.pi * f * d / c2
            left = np.cos(a) * np.cos(b) - (z + 1 / z) / 2 * np.sin(a) * np.sin(b)
            left -= np.cos(k * 0.01)
            exact += list(f[:-1][left[:-1] * left[1:] < 0])
        found, modes, _ = cell.waves(np.array([k, 0]), 0, 14)
        side = np.abs(cell.nodes[:, 0]) < 1e-9  # waves across the layers do not vary along them
        middle = np.abs(cell.nodes[:, 0] - 0.0075) < 1e-9
        for f, u in zip(found, modes, strict=True):
            spread = sum(np.linalg.norm(u[s] - u[s].mean(0)) for s in (side, middle) if s.any())
            if spread < 1e-3 * np.linalg.norm(u):
                assert min(abs(np.array(exact) / f - 1)) < 1e-3
                compared += 1
    assert compared >= 12


def test_the_edges_differ_by_the_phase_shift() -> None:
    cell = solver.Cell(case(), 0.1)
    k = np.array([0.6, 0.25]) * np.pi / cell.steps
    _, modes, _ = cell.waves(k, 0, 5)
    left = {round(y, 9): i for i, (x, y) in enumerate(cell.nodes) if x < 1e-9}
    right = [(i, left[round(y, 9)]) for i, (x, y) in enumerate(cell.nodes) if x > 0.01 - 1e-9]
    assert len(right) == len(left) > 10
    far, near = np.array(right).T
    assert np.allclose(modes[:, far], np.exp(1j * k[0] * 0.01) * modes[:, near])


def test_a_mode_left_out_is_noticed(monkeypatch: pytest.MonkeyPatch) -> None:
    cell = solver.Cell(case(), 0.1)
    k, real = np.array([200.0, 100.0]), solver.sla.eigsh

    def forgetful(*args: Any, **kw: Any) -> Any:
        values, v = real(*args, **kw)
        keep = np.argsort(values) != 2
        return values[np.argsort(values)][keep], v[:, np.argsort(values)][:, keep]

    monkeypatch.setattr(solver.sla, "eigsh", forgetful)
    with pytest.raises(RuntimeError, match="count of modes"):
        cell.waves(k, 0, 6)


def test_a_mode_is_told_in_numbers() -> None:
    cell = solver.Cell(case(), 0.07)
    still = cell.all_waves(np.zeros(2), 4)  # at rest: three shifts of the whole crystal
    heavy = np.pi * 0.16 * 7800
    share = heavy / (heavy + (1 - np.pi * 0.16) * 1180)
    assert still["rod"][:3] == pytest.approx(np.array([[share, 1, 0]] * 3), abs=1e-3)
    assert still["rod"][3][2] > 0.95 and still["rod"][3][1] < 1e-3  # the rod turns in the epoxy
    assert ((still["rod"] >= -1e-9) & (still["rod"] <= 1 + 1e-9)).all()


def test_a_known_gap_and_no_gap() -> None:
    bands = np.array([[1.0, 2.0, 5.0, 5.5], [2.5, 3.0, 4.0, 4.8]]) * 1e3
    assert solver.gaps(bands) == [{"from_khz": 3.0, "to_khz": 4.0, "above_band": 2}]
