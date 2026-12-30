# ADR-0021: Crystals from first principles and from a trained model

**Status:** Proposed
**Date:** 2026-12-29

## Context

The tools of ADR-0019 and ADR-0020 need the properties of materials, which an agent looks up. For a
crystal that nobody measured there is nothing to look up. Quantum ESPRESSO calculates them from first
principles, on processors or on a graphics card; NVIDIA ALCHEMI relaxes many crystals at once with a
model trained on such calculations. Both run on Linux only, and each needs a long list of settings
that a language model gets wrong without noticing.

## Decision

1. **Four tools** (`tools/crystals.py`, `kind: python`): `find_crystal` looks a crystal up in the
   Crystallography Open Database, which is in the public domain, and gives it in the form the others
   take, since agents seldom find the places of atoms on web pages. `dft_material` takes one crystal
   and what is wanted (`elastic`, `bands`, `phonons`), `relax_atoms` takes up to 100 crystals, and
   `atoms_result` waits for either. A call has no settings of the calculation.
2. **A crystal as tables give it:** formula, space group, cell, one atom for each site. The formula is
   there to check the rest: positions that make another one are sent back, as are atoms on top of each
   other and cells that do not fit their space group.
3. **A service of its own**, the package `tools/atoms/`, shipped here and started by
   `$AGENT_RT_ATOMS` with an outside Python, also on another system such as WSL. Questions and
   answers are JSON on its input and output, files included, so that both sides need no common
   folder. Jobs run one after another in three lanes, quick and long ones from first principles and
   those of the trained model, so that a long one does not hold up the quick ones; the same case is
   the same job and is calculated once; a job whose worker died says so and starts anew when asked
   again.
4. **Settings that are checked, not trusted.** Functional PBEsol with the SSSP library 1.3
   (efficiency), which suits cells and stiffness. For magnets it is PBE: PBEsol made the volume of
   iron 8 percent too small and its stiffness 40 percent too high. The mesh of wave vectors is made
   finer until the stress moves by less than 0.3 GPa and its answer to a strain by less than 3 GPa
   or 3 percent, and the coarser of two that agree is taken; then the cutoff is raised by a quarter
   as a check. What still moved is in the report. Whether a crystal conducts, and whether iron,
   cobalt or nickel make it a magnet, is found on the way.
5. **Elastic constants by strains of 0.5 percent**, back and forth, with the atoms free to settle. The
   symmetry says which constants there are and the fewest strains that give them, for any crystal;
   both kinds of solver share this code. The mean over grains (Voigt, Reuss, Hill) comes with them in
   the form that `phononic_bands` takes.
6. **The open toolkit, not the container.** ALCHEMI also comes as a container service, which needs a
   licence of NVIDIA AI Enterprise; the toolkit has the same optimizers under Apache 2.0. Its cell
   optimizer moves the lower triangle of a cell only and stops at a wrong place, without an error,
   if the cell lies another way: each cell is turned before and back after.

7. **Quantum ESPRESSO on the processor.** NVIDIA's build for graphics cards was tried on an RTX 3090:
   the same energy, but 59 s where 12 processor cores took 13 s, and about six times slower on a
   larger mesh. Small cells and double precision do not suit such a card.

All are off in `config/` until an operator enables them.

## First results

C11 / C12 / C44 in GPa; measured values near room temperature, the calculated ones are for 0 K.

| Crystal | First principles | Trained model | Measured |
|---|---|---|---|
| Si | 157 / 63 / 74 | 127 / 66 / 68 | 166 / 64 / 80 |
| GaAs | 111 / 50 / 55 | 92 / 51 / 46 | 119 / 53 / 60 |
| MgO | 305 / 91 / 145 | 265 / 89 / 136 | 297 / 95 / 155 |
| NaCl | 55 / 11 / 12 | 43 / 10 / 12 | 49 / 13 / 13 |
| Al | 119 / 64 / 37 | 115 / 65 / 29 | 107 / 61 / 28 |
| W | 554 / 228 / 149 | 589 / 257 / 142 | 523 / 203 / 160 |
| Cu | 211 / 147 / 91 | 157 / 117 / 78 | 170 / 123 / 76 |
| Fe | 306 / 163 / 117 | 295 / 163 / 130 | 243 / 138 / 122 |

The highest vibration of silicon at the zone centre is 15.3 THz (measured about 15.5). One crystal took
1 to 11 minutes from first principles, ten took one minute with the trained model.

## Consequences

- Each answer says what the method cannot do: band gaps too small, no strongly correlated electrons,
  only magnets with all moments alike, perfect crystals at 0 K. No glass, polymers or disorder.
- The trained model is quick and rougher: its cells are too long by one or two percent, and its elastic
  constants can be off by tens of percent.
- `phononic_bands` takes solids that are the same in all directions, so for now a crystal enters it as
  many small grains.

## Harder questions to the registered agent

Six questions, one agent (`standard@1`). Three of them (cristobalite, SiC, BaTiO3) had to be asked
again, after faults of the tools were fixed (`bench/web/BUGS.md`) or because queued jobs were ended.
So this shows what the tools can do now, not how often an agent succeeds at the first try.

| Question | Answer | Known |
|---|---|---|
| Rods in magnesium for a band gap of sound | tungsten, 153 to 210 kHz | agrees with the raw reports |
| Does α-cristobalite get fatter when pulled? | yes, Poisson's ratio −0.15 | about −0.16 measured |
| Does NiO conduct? | a metal, with the warning not to trust it | an insulator: a limit of the method |
| Gaps of TiO2, and its stable form | rutile 1.86 eV, anatase 2.10 eV; anatase lower by 0.02 eV per atom | 3.0 and 3.2 eV; rutile is stable: limits of the method, which the agent named |
| Energy of Si + C (diamond) → 3C-SiC | 0.55 eV released, 0.54 with one cutoff for all | about 0.7 eV |
| Is cubic BaTiO3 stable, and what moves? | no, −5.9 THz at Γ: O and Ti move, Ba does not | the ferroelectric mode |
