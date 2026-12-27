---
name: structure-building
description: Build the cells a calculation runs on when a database record is not enough - orderings of disordered or partly filled sites, supercells, defects and dopants, surfaces and slabs, interfaces, magnetic orderings, and amorphous or liquid starting cells - and hand them on with how each was made. Use when a structure has mixed or partial occupancies, when a calculation needs a cell the source does not give, or when choosing how many configurations to sample.
---

# Building structures for a calculation

A calculation can only be as representative as the cells it starts from. A database usually gives one ordered cell; the material may be disordered, the property may depend on cell size, and a defect or surface has many possible configurations. Build from a saved source, keep every step in a script, and check each file with `structure-check` before it leaves you.

## Start from a source

- Fetch and save the structure (`alab source ... --save --task ID`). Prefer an experimental structure (ICSD, COD) when the occupancies matter: computed databases store one ordered cell and drop the disorder.
- Read the occupancies, the Wyckoff sites and the measured lattice from the source, and write them in `decisions.md`. They decide what has to be sampled.
- Record the script that builds the cells and every file it writes, with `--derived-from` each bundle used. The script must rebuild the same files: fix any random seed, run it twice and compare checksums.

## Disordered and partly filled sites

- **Decide what is frozen and what is mobile.** Framework cations (Ge/P in LGPS, Si/Al in a zeolite) do not move during MD or a relaxation, so the ordering you choose is the one you measure: it must be sampled. A mobile species (Li, Na, H) rearranges by itself at high temperature in MD; a few independent starting arrangements show whether the answer depends on the start, which matters most near room temperature.
- **Choose the supercell** that makes every occupancy a whole number of atoms, and is large enough for the calculation (see Supercells). Say what composition rounding the cell forces.
- **Enumerate the distinct orderings.** pymatgen's `OrderDisorderedStructureTransformation` needs oxidation states on every site (`add_oxidation_state_by_element`), and its ranked list contains orderings that are the same by symmetry: group them with `StructureMatcher` and keep each group's size as its multiplicity. `EnumerateStructureTransformation` needs the `enumlib` executables, which the lab does not install; say so if you need it.
- **The Ewald ranking is a crude filter, not an energy.** It sees only point charges, so it cannot tell apart ions of the same charge and ignores relaxation. Use it to drop clearly unfavourable orderings when there are too many, never to pick the ground state. Real energies come from `ml-agent` or `dft-agent`.
- **When there are too many orderings,** hand on the lowest few by the filter, a few at random and the most different ones, and say how many exist in total. For a random alloy, a special quasi-random structure (pymatgen `SQSTransformation`, which needs `icet` or ATAT's `mcsqs`, neither installed) is the usual choice; say so rather than substitute something else.
- **Check the result against the source:** the average occupancy of each site over the set, the composition, and the space group of the parent.

## Supercells

- Make every box length larger than twice the interaction range the engine uses: the potential's cutoff plus the neighbour skin for MD, and enough that a defect or molecule does not feel its images.
- Prefer near-cubic shapes for MD (ASE `find_optimal_cell_shape`, pymatgen `CubicSupercellTransformation`).
- Properties that depend on size (diffusion, defect energies, phonons) need a size check: hand on a second cell about twice as large, and say which property it is for.

## Defects, dopants and substitutions

- Enumerate the distinct sites for a vacancy, interstitial or substituent by symmetry, not by eye. The lab does not install `pymatgen-analysis-defects`; build them with pymatgen's site operations and `StructureMatcher`.
- An aliovalent dopant needs charge compensation. Choosing the mechanism (vacancy, interstitial, a change in the mobile species' content, an electronic hole) is a scientific choice: take it from the brief or the literature, record it, and build each mechanism the brief asks for.
- Keep defects and their images far enough apart, and state the distance and the defect concentration the cell implies.

## Surfaces and slabs

- Build with pymatgen's `SlabGenerator` from the relaxed bulk cell of the same method. Enumerate the terminations, and prefer symmetric slabs; say which are polar.
- Choose the thickness and vacuum by convergence where the brief asks for it, and hand on two thicknesses otherwise. Say which layers are meant to be fixed.

## Interfaces

- Find matching supercells with pymatgen's `CoherentInterfaceBuilder` and report the strain each side takes and the number of atoms. Which side is strained, and how far, is a choice to record.
- Hand on more than one registry (in-plane shift) when the energy may depend on it.

## Magnetic orderings

- Enumerate the collinear orderings with pymatgen's `MagneticStructureEnumerator` or `MagOrderingTransformation`, and say which the source or literature reports.

## Amorphous and liquid starts

- Build a random packing at the measured density, with a minimum distance between atoms, and name the density's source. The melt and quench that make it amorphous are MD work for `md-agent`.

## Handing on

Write `structures.md` in the attempt's `outputs/`: one row per file, with how it was made, its configuration or ordering, its multiplicity, any filter score with what it means, its composition, cell size and closest contact, and the `structure-check` result. Say what was not sampled and why, and what the next agent should compute to choose between the cells.
