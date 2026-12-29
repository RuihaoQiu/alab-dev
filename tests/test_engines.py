"""Engine input scaffolds, output inspection and local inventory; no scientific execution."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from ase import Atoms
from ase.constraints import FixAtoms
from ase.io import read

from alab import compute, engines
from alab.paths import FIXTURES_DIR

ORIGIN = {"sha256": "fixture", "record_id": "sample"}
LARGE_OUTPUT_LINES = 300_000  # about 4 MB, past the 2 MiB prefix that used to be read


@pytest.fixture(scope="module")
def atoms():
    return read(FIXTURES_DIR / "structure.extxyz")


@pytest.fixture
def no_processes():
    with patch.object(compute.subprocess, "run", side_effect=AssertionError("process")) as run:
        yield run


@pytest.mark.parametrize("engine", engines.INPUTS)
def test_structure_round_trips_without_starting_a_process(
    engine: str, atoms, tmp_path: Path, no_processes
) -> None:
    filename, format_name, _, _ = engines.INPUTS[engine]
    engines.prepare(engine, atoms, tmp_path / engine, source=ORIGIN)
    lammps_types = {"Z_of_type": {1: 14}} if engine == "lammps" else {}
    restored = read(tmp_path / engine / filename, format=format_name, **lammps_types)
    assert restored.get_chemical_symbols() == atoms.get_chemical_symbols()
    np.testing.assert_allclose(restored.positions, atoms.positions, atol=1e-9)
    if engine != "cp2k":  # plain XYZ carries no cell; it is kept in provenance instead
        np.testing.assert_allclose(restored.cell, atoms.cell, atol=1e-9)


@pytest.mark.parametrize("engine", engines.INPUTS)
def test_provenance_records_origin_geometry_and_file_checksums(
    engine: str, atoms, tmp_path: Path
) -> None:
    target = tmp_path / engine
    engines.prepare(engine, atoms, target, source=ORIGIN)
    record = json.loads((target / "provenance.json").read_text())
    assert (record["source"], record["length_unit"], record["periodicity"]) == (
        ORIGIN,
        "angstrom",
        [True] * 3,
    )
    np.testing.assert_allclose(record["cell"], atoms.cell)
    for name, digest in record["files"].items():
        assert hashlib.sha256((target / name).read_bytes()).hexdigest() == digest


@pytest.mark.parametrize("engine", engines.INPUTS)
def test_scaffold_has_template_but_no_licensed_inputs(engine: str, atoms, tmp_path: Path) -> None:
    _, _, template, _ = engines.INPUTS[engine]
    engines.prepare(engine, atoms, tmp_path / engine)
    assert (tmp_path / engine / template).read_text()
    assert not (tmp_path / engine / "POTCAR").exists()


@pytest.mark.parametrize("engine", engines.INPUTS)
def test_existing_scaffold_is_never_overwritten(engine: str, atoms, tmp_path: Path) -> None:
    filename = engines.INPUTS[engine][0]
    engines.prepare(engine, atoms, tmp_path / engine)
    before = (tmp_path / engine / filename).read_bytes()
    with pytest.raises(FileExistsError):
        engines.prepare(engine, atoms, tmp_path / engine)
    assert (tmp_path / engine / filename).read_bytes() == before


@pytest.mark.parametrize("engine", engines.INPUTS)
def test_fixture_markers_never_claim_convergence(engine: str) -> None:
    result = engines.inspect_output(engine, FIXTURES_DIR / f"{engine}.out")
    assert "converged" not in result
    if engine == "gpumd":
        assert result["numeric_rows"] == 2 and "do not establish" in result["completion"]
    else:
        assert result["completion_marker_seen"]


def test_missing_marker_is_not_success(tmp_path: Path) -> None:
    path = tmp_path / "output"
    path.write_text("unfinished\n")
    assert not engines.inspect_output("vasp", path)["completion_marker_seen"]


@pytest.mark.parametrize("engine", engines.COMPLETION_MARKERS)
def test_marker_at_the_end_of_a_large_output_is_seen(engine: str, tmp_path: Path) -> None:
    path = tmp_path / "output"
    path.write_text("padding line\n" * LARGE_OUTPUT_LINES + engines.COMPLETION_MARKERS[engine])
    assert engines.inspect_output(engine, path)["completion_marker_seen"]


@pytest.mark.parametrize(("header", "species"), [("nep4 2 Si O\n", 2), ("nep3_zbl 1 Si\n", 1)])
def test_nep_text_header_declares_species(tmp_path: Path, header: str, species: int) -> None:
    path = tmp_path / "nep.txt"
    path.write_text(header)
    assert len(engines.model_metadata(path)["species"]) == species


@pytest.mark.parametrize(
    "header", ["pickle blob", "nep4 2 Si", "nep4 0", "nep9 1 Si", "nep4 -1 Si"]
)
def test_non_nep_or_inconsistent_header_is_rejected(tmp_path: Path, header: str) -> None:
    path = tmp_path / "nep.txt"
    path.write_text(header)
    with pytest.raises(ValueError):
        engines.model_metadata(path)


def test_inventory_checks_visibility_without_running_engines(isolated_settings: Path) -> None:
    with (
        patch.object(engines.shutil, "which", return_value=None),
        patch.object(engines.importlib.util, "find_spec", return_value=None),
        patch.object(compute.subprocess, "run") as run,
    ):
        result = engines.inventory()
    assert "awaiting" in result["vasp"]["status"] and "awaiting" in result["pytorch"]["status"]
    assert result["nep"]["status"] == "metadata adapter only"
    run.assert_not_called()


def test_lammps_data_lists_each_type_mass(atoms, tmp_path: Path) -> None:
    # Pair styles other than eam/alloy take masses from the data file.
    engines.prepare("lammps", atoms, tmp_path / "lammps", source=ORIGIN)
    assert "Masses" in (tmp_path / "lammps" / "structure.data").read_text()


def test_abinit_geometry_keeps_type_order_and_unwrapped_sites(tmp_path: Path, no_processes) -> None:
    atoms = Atoms(
        "SiOSi",
        cell=[[4, 0, 0], [1, 3, 0], [0.5, -1, 5]],
        scaled_positions=[[0, 0, 0], [0.25, 0.5, 0.25], [-0.1, 1.2, 0.75]],
        pbc=True,
    )
    folder = tmp_path / "abinit"
    engines.prepare("abinit", atoms, folder)
    geometry = folder / "geometry.abi"
    restored = read(geometry, format="abinit-in")
    assert restored.get_chemical_symbols() == atoms.get_chemical_symbols()
    np.testing.assert_allclose(restored.cell, atoms.cell)
    np.testing.assert_allclose(restored.positions, atoms.positions, atol=1e-12)
    tokens = geometry.read_text().split()
    assert tokens[tokens.index("znucl") + 1 :][:2] == ["14", "8"]
    assert tokens[tokens.index("typat") + 1 :][:3] == ["1", "2", "1"]
    assert not {"ixc", "nsppol", "ecut", "ngkpt", "pseudos"}.intersection(tokens)
    draft = (folder / "run.abi.template").read_text()
    assert 'include "geometry.abi"' in draft and "<SELECT>" in draft
    assert "Si O" in draft


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        (lambda a: a.set_pbc([1, 1, 0]), "periodic"),
        (lambda a: a.set_cell([3, 3, 0]), "cell"),
        (lambda a: a.set_cell([3, 3, -1]), "cell"),
        (lambda a: a.set_positions([[0, np.nan, 0], [0, 0, 0]]), "finite"),
        (lambda a: a.set_constraint(FixAtoms([0])), "constraints"),
        (lambda a: a.set_initial_magnetic_moments([1, -1]), "moments"),
        (lambda a: a.set_initial_charges([1, 0]), "charges"),
    ],
)
def test_abinit_invalid_geometry_leaves_no_draft(atoms, change, reason, tmp_path: Path) -> None:
    sample = atoms.copy()
    change(sample)
    folder = tmp_path / "abinit"
    with pytest.raises(ValueError, match=reason):
        engines.prepare("abinit", sample, folder)
    assert not folder.exists()


def test_abinit_requires_a_standalone_completion_line(tmp_path: Path) -> None:
    output = tmp_path / "run.abo"
    output.write_text("iterations are completed or convergence reached\n# Calculation completed.\n")
    assert engines.inspect_output("abinit", output) == {"completion_marker_seen": False}


def test_abinit_rejects_unresolved_cif_occupancies(atoms, tmp_path: Path) -> None:
    sample = atoms.copy()
    sample.info["occupancy"] = {"0": {"Si": 0.75, "Ge": 0.25}}
    with pytest.raises(ValueError, match="occupanc"):
        engines.prepare("abinit", sample, tmp_path / "abinit")
