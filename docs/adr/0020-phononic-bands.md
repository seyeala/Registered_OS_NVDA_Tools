# ADR-0020: Phononic bands of crystals, in 2D and 3D, of solids and fluids

**Status:** Proposed
**Date:** 2026-12-29

## Context

The FEA service of ADR-0019 takes one material for each case and has neither periodic edges nor a
solver for frequencies. A band structure needs all three: which waves a crystal of two materials
carries, and which frequencies it stops.

## Decision

1. **One tool**, `phononic_bands` (`tools/phononic.py`, `kind: python`), and the kind of crystal is part
   of its input, as three separate choices. `periodic` is `x`, `xy` or `xyz`: a 1D, 2D or 3D phononic
   crystal. `model` is `2D` or `3D`; only a crystal along all three axes needs 3D. The matrix is a
   `solid` or a `fluid`, the inclusion a `solid`, a `fluid` or a `void`. A combination that makes no
   sense is refused with the reason.
2. **Its own solver**, the package `tools/bloch/`, shipped here and run by an outside Python
   (`$AGENT_RT_PHONONIC_PYTHON`), as Blender runs `blender_scene.py`. The runtime gets no new
   dependency. Its parts are `mesh`, `waves` (the equations), `crystal` (the zone) and `pictures`; a
   new kind of medium belongs in `waves`, a new shape in `mesh`.
3. **The equations in the frequency domain**, on one cell of quadratic triangles or tetrahedra. A solid
   moves by u, a fluid has a pressure p, and they act on each other where they meet:
   K_s u - w² M_s u = C p and K_f p - w² M_f p = w² C* u. Fluids have no friction.
4. **Periodic sides with a phase shift** along each periodic axis: u(x + R) = exp(ik·R) u(x), and p
   alike. It is put in exactly, by writing each node of a side through its partner. The other sides
   are surfaces: free for a solid, a rigid wall for a fluid.
5. **All modes up to the number asked for**, at each wave vector: on the lines between the corners of the
   zone, and on a grid inside it, so that a gap is one for all directions. The modes below a frequency
   are also counted by Sylvester's law; if the two disagree the job fails. Solutions at frequency 0
   that are no waves, as a solid that lies loose in a fluid, are counted but not reported. One that
   is a wave for other k, as a long rod that slides, stays a band and stands at 0.
6. **The mesh is refined** until a finer one changes no frequency by more than 0.3 percent in 2D and 1
   percent in 3D, at two corners of the zone. Past 40000 nodes, in 3D 6000, it stops, and the result
   says so.
7. **Modes are kept** for every wave vector on the path, up to 150 MB; beyond that evenly fewer, and
   always those of the corners. All frequencies are kept.
8. **Modes are also told in numbers**, since most agents cannot see a picture: how much of the motion
   energy is in the inclusion, and whether a solid one shifts, turns or changes shape; the parts of it
   along x, y and z; the least motion over the most, and where the most is. Each gap comes with the
   modes at its two edges. In the picture each mode has its own scale, from blue at its least motion
   to red at its most, and the outline of the inclusion.
9. **The agent picks, with what it needs to pick.** The tool's description says how to get from a real
   part to `periodic`, `model`, the cell and the media. The result says what was taken for granted
   (`assumed`), so that the agent can hold it against the part, and what each number means
   (`how_to_read`).
10. The result's folder is named after the case, so that a repeated call returns the same files.

It is off in `config/` until an operator enables it.

## Checks

`tests/unit/test_bloch.py`, in 2D and 3D: one medium against c|k+G|, layers of two solids and of a solid
and a fluid against Rytov's exact relation, long rods in 3D against the same crystal in 2D, a
free plate in both models against Rayleigh and Lamb, a bar against St. Venant, a duct of fluid, the phase
shift on the sides along x, y and z, a whole turn of the phase as no change, and the count of modes. These tests need the solver's packages and are skipped
without them.

## Consequences

- Covered: linear elastic solids, fluids without friction, holes; square, rectangular, cubic and
  box-shaped cells; circle, rectangle, sphere, cylinder and box, one in each cell.
- Bars, strips and plates are crystals that are periodic along one or two axes.
- Not covered: damping, flow, hexagonal cells, sound that leaves a plate into the air around it, several inclusions in a cell,
  piezoelectric or other coupled solids, and in 2D waves with a part along z (a 3D cell has them).
- 3D takes minutes where 2D takes seconds.
- A discretised cell has as many frequencies as free nodes, but only the lower ones are those of the
  crystal. So the tool takes a number of bands (60 at most), not "all".
