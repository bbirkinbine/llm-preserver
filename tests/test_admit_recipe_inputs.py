"""``admit`` configs, auxiliary inputs and reproducibility (spec 0036 criteria 6, 7, 8).

API pinned here (through ``produced_shapes``): ``AdmitRequest`` gains
``configs`` and ``aux`` (lists of ``Path``, one per ``--config`` /
``--aux``) and ``reproducible`` (the ``--reproducible`` text, default
``"unknown"``). A config is copied into the version's
``recipe/configs/`` under its base name, and the recipe lists it by
name and SHA-256. An auxiliary input is hashed and recorded by base
name, SHA-256 and size with ``stored: false``; nothing is copied. A
refusal is exit 2 naming the flag, with nothing written. The command
file's trailing-newline rule is pinned in ``test_recipe.py``.

Expected red (test-first): ``AdmitRequest`` has no ``configs``, ``aux``
or ``reproducible`` field yet (a ``TypeError`` naming the missing
keyword).
"""

from pathlib import Path

import pytest
from migrate_shapes import sha256_hex
from pairing_shapes import Shelf
from produced_shapes import (
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_recipe,
    refused,
    staged_dirs,
    version_path,
)

MIB = 1024 * 1024
MERGE = b"merge_method: slerp\nslices:\n  - sources: [a, b]\n"
QUANT = b'{"bits": 4, "group_size": 128}\n'
AUX = b"imatrix calibration bytes, spec 0036 \x00\x01\x02"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


def only_problem(error: object, flag: str) -> object:
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert flag in problem.input, problem
    return problem


def test_each_config_is_copied_under_its_base_name_and_pinned_in_the_recipe(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    merge = make_output(tmp_path, "merge.yaml", MERGE, subdir="run/configs")
    quant = make_output(tmp_path, "quant.json", QUANT, subdir="elsewhere")

    admit(arch.root, admit_request(arch, local, configs=[merge, quant]))

    vdir = version_path(arch.root)
    stored = vdir / "recipe" / "configs"
    assert sorted(p.name for p in stored.iterdir()) == ["merge.yaml", "quant.json"]
    assert (stored / "merge.yaml").read_bytes() == MERGE
    assert (stored / "quant.json").read_bytes() == QUANT
    pinned = {(c["name"], c["sha256"]) for c in read_recipe(vdir)["configs"]}
    assert pinned == {("merge.yaml", sha256_hex(MERGE)), ("quant.json", sha256_hex(QUANT))}


def test_two_configs_with_the_same_base_name_are_refused(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    first = make_output(tmp_path, "config.yaml", MERGE, subdir="a")
    second = make_output(tmp_path, "config.yaml", QUANT, subdir="b")

    error = refused(arch.root, admit_request(arch, local, configs=[first, second]))

    assert (only_problem(error, "--config").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []


@pytest.mark.parametrize("problem", ["not-utf8", "over-one-mib", "missing"])
def test_a_config_that_is_not_utf8_text_of_at_most_one_mib_is_refused(
    arch: Shelf, local: Path, tmp_path: Path, problem: str
) -> None:
    config = tmp_path / "cfg" / "merge.yaml"
    config.parent.mkdir()
    if problem == "not-utf8":
        config.write_bytes(b"merge_method: \xff\xfe slerp\n")
    elif problem == "over-one-mib":
        config.write_bytes(b"x" * (MIB + 1))

    error = refused(arch.root, admit_request(arch, local, configs=[config]))

    assert (only_problem(error, "--config").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not version_path(arch.root).exists()


def test_an_aux_input_is_recorded_by_base_name_hash_and_size_and_never_copied(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    aux = make_output(tmp_path, "imatrix.dat", AUX, subdir="calibration")

    admit(arch.root, admit_request(arch, local, aux=[aux]))

    vdir = version_path(arch.root)
    assert read_recipe(vdir)["aux"] == [
        {"name": "imatrix.dat", "sha256": sha256_hex(AUX), "size": len(AUX), "stored": False}
    ]
    for path in vdir.rglob("*"):
        assert path.name != "imatrix.dat", path
        if path.is_file():
            assert AUX not in path.read_bytes(), path
    assert aux.read_bytes() == AUX


def test_a_missing_aux_input_is_refused(arch: Shelf, local: Path, tmp_path: Path) -> None:
    error = refused(arch.root, admit_request(arch, local, aux=[tmp_path / "nowhere.dat"]))

    assert (only_problem(error, "--aux").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]


def test_two_aux_inputs_with_the_same_base_name_are_refused(
    arch: Shelf, local: Path, tmp_path: Path
) -> None:
    first = make_output(tmp_path, "imatrix.dat", AUX, subdir="run-a")
    second = make_output(tmp_path, "imatrix.dat", b"another calibration", subdir="run-b")

    error = refused(arch.root, admit_request(arch, local, aux=[first, second]))

    assert (only_problem(error, "--aux").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []


@pytest.mark.parametrize("claim", ["deterministic", "nondeterministic", "unknown"])
def test_reproducible_is_recorded_as_given(
    arch: Shelf, local: Path, tmp_path: Path, claim: str
) -> None:
    admit(arch.root, admit_request(arch, local, reproducible=claim))

    assert read_recipe(version_path(arch.root))["reproducible"] == claim


def test_reproducible_defaults_to_unknown(arch: Shelf, local: Path) -> None:
    admit(arch.root, admit_request(arch, local))

    assert read_recipe(version_path(arch.root))["reproducible"] == "unknown"
