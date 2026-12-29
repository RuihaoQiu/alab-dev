"""Engine input scaffolds, output inspection and local engine inventory."""

import hashlib
import importlib.util
import json
import re
import shutil
import textwrap

from alab import config
from alab.paths import DATA_DIR

BACKENDS = json.loads((DATA_DIR / "backends.json").read_text(encoding="utf-8"))

INPUTS = {
    "vasp": (
        "POSCAR",
        "vasp",
        "INCAR.template",
        "# Select and document electronic settings.\n# Supply KPOINTS and authorized POTCAR separately.\n",
    ),
    "cp2k": (
        "coordinates.xyz",
        "xyz",
        "cp2k.inp.template",
        "&GLOBAL\n  PROJECT alab\n  RUN_TYPE <SELECT>\n&END GLOBAL\n# Add FORCE_EVAL, cell, coordinate reference and explicit KIND basis/potentials.\n",
    ),
    "abinit": (
        "geometry.abi",
        "abinit-in",
        "run.abi.template",
        "# Complete this draft as run.abi in the same directory.\n"
        'include "geometry.abi"\n'
        "# Supply one pseudopotential per type in znucl order: {elements}\n"
        'pseudos "<SELECT>"\n'
        "ixc <SELECT>\n"
        "ecut <SELECT> # Hartree\n"
        "# Specify k-point sampling and shifts, spin, occupations, convergence and run type.\n",
    ),
    "lammps": (
        "structure.data",
        "lammps-data",
        "in.lammps.template",
        "# Select units and atom style before using read_data.\n# Add compatible pair_style, pair_coeff and protocol.\n",
    ),
    "gpumd": (
        "model.xyz",
        "extxyz",
        "run.in.template",
        "# Select a compatible NEP potential and verify species order.\n# Add an explicit simulation protocol only for a research task.\n",
    ),
}


# The structure alone, with no template: for a Python or ASE script (an ML potential run).
PLAIN_STRUCTURE = "structure"
PLAIN_STRUCTURE_FILE = ("structure.extxyz", "extxyz")
PREPARE_TARGETS = (*INPUTS, PLAIN_STRUCTURE)
# A LAMMPS data file names each type's mass; only eam/alloy-style pair styles set their own.
WRITE_OPTIONS = {"lammps-data": {"masses": True}}


def _abinit_geometry(atoms):
    """Write only geometry. ASE's ABINIT writer also chooses ixc and nsppol."""
    import numpy as np
    from ase.data import chemical_symbols

    if not len(atoms) or (atoms.numbers <= 0).any():
        raise ValueError("ABINIT needs at least one atom and known chemical elements")
    # ASE's CIF reader represents a mixed site by its dominant element.
    for site in atoms.info.get("occupancy", {}).values():
        if len(site) != 1 or next(iter(site.values())) != 1:
            raise ValueError("Resolve mixed or partial site occupancies before preparing ABINIT")
    if not atoms.pbc.all():
        raise ValueError("ABINIT needs a fully periodic cell, including any intended vacuum")
    if not np.isfinite(atoms.cell).all() or not np.isfinite(atoms.positions).all():
        raise ValueError("ABINIT cell and coordinates must be finite")
    if np.linalg.det(atoms.cell) <= 0 or np.linalg.matrix_rank(atoms.cell) != 3:
        raise ValueError("ABINIT needs a nonsingular right-handed cell")
    if (
        atoms.constraints
        or atoms.get_initial_magnetic_moments().any()
        or atoms.get_initial_charges().any()
    ):
        raise ValueError(
            "ABINIT geometry cannot carry constraints, initial moments or charges. "
            "Translate them explicitly before preparing a geometry-only copy."
        )

    def rows(vectors):
        return ["  " + " ".join(f"{value:.16g}" for value in vector) for vector in vectors]

    numbers = atoms.get_atomic_numbers().tolist()
    types = {number: i for i, number in enumerate(dict.fromkeys(numbers), start=1)}
    lines = [
        "acell 1 1 1 angstrom",
        "rprim",
        *rows(atoms.cell),
        f"natom {len(atoms)}",
        f"ntypat {len(types)}",
        textwrap.fill("znucl " + " ".join(map(str, types))),
        textwrap.fill("typat " + " ".join(str(types[number]) for number in numbers)),
        "xred",
        *rows(atoms.get_scaled_positions(wrap=False)),
    ]
    return "\n".join(lines) + "\n", " ".join(chemical_symbols[z] for z in types)


def prepare(engine, atoms, output, *, source=None, replace=False):
    from ase.io import write

    if engine == PLAIN_STRUCTURE:
        (filename, format_name), template = PLAIN_STRUCTURE_FILE, None
    else:
        filename, format_name, template, content = INPUTS[engine]
    geometry = None
    if engine == "abinit":
        geometry, elements = _abinit_geometry(atoms)
        content = content.format(elements=elements)
    output.mkdir(parents=True, exist_ok=replace)
    if geometry is not None:
        (output / filename).write_text(geometry, encoding="utf-8")
    else:
        structure = atoms.copy()
        # Velocities (a CONTCAR's last block) are not structure; a rerun keeps them with --use.
        structure.set_momenta(None)
        write(
            output / filename, structure, format=format_name, **WRITE_OPTIONS.get(format_name, {})
        )
    if template:
        (output / template).write_text(content, encoding="utf-8")
    record = {
        "engine": engine,
        "format": format_name,
        "length_unit": "angstrom",
        "cell": atoms.cell.tolist(),
        "periodicity": atoms.pbc.tolist(),
        "species": atoms.get_chemical_symbols(),
        "source": source,
        "files": {
            name: hashlib.sha256((output / name).read_bytes()).hexdigest()
            for name in (filename, template)
            if name
        },
    }
    (output / "provenance.json").write_text(json.dumps(record, indent=2) + "\n")


COMPLETION_MARKERS = {
    "vasp": "General timing and accounting informations",
    "cp2k": "PROGRAM ENDED AT",
    "abinit": "Calculation completed.",
    "lammps": "Total wall time:",
}
THERMO_ROW = re.compile(r"^\s*[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?\s+")


def inspect_output(engine, path):
    """Scan the whole output line by line; memory stays small however large the file is."""
    with path.open(encoding="utf-8", errors="replace") as stream:
        if engine == "gpumd":
            rows = sum(bool(THERMO_ROW.match(line)) for line in stream)
            return {
                "numeric_rows": rows,
                "completion": "thermo rows do not establish job completion",
            }
        marker = COMPLETION_MARKERS[engine]
        if engine == "abinit":
            return {"completion_marker_seen": any(line.strip() == marker for line in stream)}
        return {"completion_marker_seen": any(marker in line for line in stream)}


def model_metadata(path):
    with path.open(encoding="utf-8") as stream:
        fields = stream.readline(4096).split()
    if len(fields) < 3 or not re.fullmatch(r"nep[345](?:_[a-z0-9]+)*", fields[0]):
        raise ValueError("expected a text NEP model header")
    count = int(fields[1])
    if count < 1 or count != len(fields[2:]):
        raise ValueError("NEP header has inconsistent species count")
    return {"format": fields[0], "species": fields[2:], "bytes": path.stat().st_size}


def inventory():
    results = {}
    for name, item in BACKENDS.items():
        if "command" in item:
            setting = item["setting"]
            executable = shutil.which(config.setting(setting) or item["command"])
            results[name] = {
                "status": "visible" if executable else "awaiting engine installation/access",
                "executable": executable,
                "setting": setting,
            }
        elif "module" in item:
            module = item["module"]
            present = importlib.util.find_spec(module) is not None
            results[name] = {
                "status": "module visible" if present else "awaiting ML environment",
                "module": module,
            }
        else:
            results[name] = {"status": "metadata adapter only", "runtime": item["engine"]}
    return results
