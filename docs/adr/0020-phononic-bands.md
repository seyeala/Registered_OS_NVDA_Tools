# ADR-0020: Phononic bands of a crystal of two materials

**Status:** Proposed
**Date:** 2026-12-29

## Context

The FEA service of ADR-0019 takes one material for each case and has neither periodic edges nor a
solver for frequencies. A band structure needs all three: which waves a crystal of two materials
carries, and which frequencies it stops.

## Decision

1. **One tool**, `phononic_bands` (`tools/phononic.py`, `kind: python`). A crystal is data: the cell, a
   circle or rectangle in its middle, and two materials.
2. **Its own solver**, `tools/phononic_solver.py`, shipped here and run by an outside Python
   (`$AGENT_RT_PHONONIC_PYTHON`), as Blender runs `blender_scene.py`. The runtime gets no new
   dependency.
3. **The equation in the frequency domain:** K u = w² M u on one cell, with u(x + R) = exp(ik·R) u(x) on
   its edges. The phase shift is put in exactly, by writing each edge node through its partner.
4. **All modes up to the number asked for**, at each wave vector: on the lines between the corners of the
   zone, and on a grid inside it, so that a gap is one for all directions. The modes below a frequency
   are also counted by Sylvester's law; if the two disagree the job fails.
5. **The mesh is refined** until a finer one changes no frequency by more than 0.3 percent, at two
   corners of the zone. Past 40000 nodes it stops, and the result says so.
6. **Modes are kept** for every wave vector on the path, up to 150 MB; beyond that evenly fewer, and
   always those of the corners. All frequencies are kept.
7. The result's folder is named after the case, so that a repeated call returns the same files.

8. **Modes are also told in numbers**, since most agents cannot see a picture: how much of the motion
   energy is in the rod, and whether the rod shifts, turns or changes shape. Each gap comes with the
   modes at its two edges.

It is off in `config/` until an operator enables it.

## Checks

`tests/unit/test_phononic_solver.py`: one material against c|k+G|, layers against Rytov's exact
relation, and the count of modes. These tests need the solver's packages and are skipped without them.

## Consequences

- Covered: 2D, plane strain, waves across the rods, linear elastic, no damping, square and rectangular
  cells. Not covered: waves with a part along the rods, holes, fluids, hexagonal cells, plates and 3D.
- A discretised cell has as many frequencies as free nodes, but only the lower ones are those of the
  crystal. So the tool takes a number of bands (60 at most), not "all".
