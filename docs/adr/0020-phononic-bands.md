# ADR-0020: Phononic bands of crystals, in 2D and 3D, of solids and fluids

**Status:** Proposed
**Date:** 2026-12-29

## Context

The FEA service of ADR-0019 takes one material for each case and has neither periodic edges nor a
solver for frequencies. A band structure needs all three: which waves a crystal of two materials
carries, and which frequencies it stops.

## Decision

1. **One tool**, `phononic_bands` (`tools/phononic.py`, `kind: python`), and a call says only what a
   person would: the type of crystal (`1D`, `2D` or `3D`, by the axes it repeats along), the unit
   cell, and the properties of the materials. All else follows from these or is worked out: the 2D or
   3D model from whether the cell has a z, the periodic sides, the wave vectors, the mesh. A call that
   makes no sense is sent back with what to change.
   **The unit cell is free.** It is a rectangle or box of a background, with up to 40 parts laid over
   it: circles, rectangles, polygons, spheres, cylinders and boxes, each at any place, turned if need
   be, of any material or empty. Where parts overlap the later one counts, so a coated rod is two
   circles. A part that crosses a periodic side comes back in on the other. So any lattice with a
   rectangular or box-shaped cell is covered: a hexagonal one is a cell of a by √3 a with two rods.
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
   zone, and on a grid over it, so that a gap is one for all directions. The symmetry of the cell is
   looked for, not assumed: only wave vectors that it makes alike are solved once. The modes below a frequency
   are also counted by Sylvester's law; if the two disagree the job fails. Solutions at frequency 0
   that are no waves, as a solid that lies loose in a fluid, are counted but not reported. One that
   is a wave for other k, as a long rod that slides, stays a band and stands at 0.
6. **The mesh is refined** until a finer one changes no frequency by more than 0.3 percent in 2D and 1
   percent in 3D, at two corners of the zone. Past 40000 nodes, in 3D 6000, it stops, and the result
   says so.
7. **Modes are kept** for every wave vector on the path, up to 150 MB; beyond that evenly fewer, and
   always those of the corners. All frequencies are kept.
8. **Modes are also told in numbers**, since most agents cannot see a picture: how much of the motion
   energy is in each part, and whether the liveliest solid one shifts, turns or changes shape; the parts of it
   along x, y and z; the least motion over the most, and where the most is. Each gap comes with the
   modes at its two edges, also a gap for one kind of motion. In the picture each mode has its own scale, from blue at its least motion
   to red at its most, and the outline of the parts.
9. **The agent reads, it does not work out.** The result says what was taken for granted (`assumed`),
   so that the agent can hold it against the part, and what each number means (`how_to_read`).
10. The result's folder is named after the case, so that a repeated call returns the same files.

It is off in `config/` until an operator enables it.

## Checks

`tests/unit/test_bloch.py`, in 2D and 3D: one medium against c|k+G|, layers of two solids and of a solid
and a fluid against Rytov's exact relation, long rods in 3D against the same crystal in 2D, a
free plate in both models against Rayleigh and Lamb, a bar against St. Venant, a duct of fluid, the phase
shift on the sides along x, y and z, a whole turn of the phase as no change, the count of modes, a part
moved over the sides as no change, a cell twice as long against the folded waves of the small one, a
hexagonal crystal by its six ways that are alike, and the symmetry of cells without any. These tests need the solver's packages and are skipped
without them.

## Consequences

- Covered: linear elastic solids, fluids without friction, holes; any crystal with a rectangular or
  box-shaped cell. A cell that holds n smallest ones has n times as many bands, folded; the gaps are
  the same.
- Refused with the reason: a cell that falls apart, and a fluid next to an empty place.
- Bars, strips and plates are crystals that are periodic along one or two axes.
- Not covered: damping, flow, sound that leaves a plate into the air around it,
  piezoelectric or other coupled solids, and in 2D waves with a part along z (a 3D cell has them).
- 3D takes minutes where 2D takes seconds.
- A discretised cell has as many frequencies as free nodes, but only the lower ones are those of the
  crystal. So the tool takes a number of bands (60 at most), not "all".
