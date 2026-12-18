"""The produced-versions half of ``verify`` (spec 0036 criterion 18, verify bullet).

For every version under ``models/@NAMESPACE/NAME/v<N>/``: each output
file is re-hashed against the version's record; ``recipe/recipe.json``
is hashed against the SHA-256 the record stores; each stored config is
checked against the SHA-256 the recipe pins; a file inside the version
that nothing records is drift (a version never changes, unlike a hub
model); each recipe input must still be archived with its pinned
SHA-256 (after ``pull --replace`` a superseded copy that keeps the
pinned SHA-256 in its record still counts, as for pairings); the tool
commit must still resolve in ``sources/``. A version whose recipe or
record needs a newer reader is reported as newer and not checked.

API pinned here (planned ``llm_preserver.verify.produced``, modelled on
``verify.pairings.verify_pairings``): ``verify_produced(root) ->
report``; ``report.versions`` holds one check per version directory with
``id`` (``@NAMESPACE/NAME``), ``version`` (the integer ``N``),
``problems`` (text naming what failed; empty when intact) and
``newer``. Exit codes, ``--quick``, ``--repo`` and the never-rewrites
rule are CLI behavior, pinned in ``test_cli_verify_produced.py``.

Expected red (test-first): ``llm_preserver.verify.produced`` does not
exist (ModuleNotFoundError naming the planned module).
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import MODEL_ID, Shelf, set_record_file, supersede
from produced_shapes import (
    INPUT_ARG,
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    plant_newer_recipe,
    plant_newer_record,
    produced_shelf,
    read_recipe,
    unlock,
    version_path,
)
from sources_shapes import source_dir

CONFIG_NAME = "merge.yaml"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """A shelf with ``PRODUCED_ID`` v1 admitted, with one config and one aux file."""
    built = produced_shelf(tmp_path)
    config = tmp_path / "inputs" / CONFIG_NAME
    config.parent.mkdir()
    config.write_text("models:\n  - acme/tiny-chat\n", encoding="utf-8")
    aux = tmp_path / "inputs" / "imatrix.dat"
    aux.write_bytes(b"importance matrix")
    admit_version(built, tmp_path, configs=[config], aux=[aux])
    return built


def checks(root: Path) -> dict[tuple[str, int], object]:
    """Each version's check, by ``(id, version)``."""
    from llm_preserver.verify.produced import verify_produced

    return {(check.id, check.version): check for check in verify_produced(root).versions}


def v1_problems(root: Path) -> list[str]:
    check = checks(root)[(PRODUCED_ID, 1)]
    assert check.newer is False  # type: ignore[attr-defined]
    problems = [problem.text for problem in check.problems]  # type: ignore[attr-defined]
    return problems


def test_an_intact_version_has_no_problems(arch: Shelf) -> None:
    found = checks(arch.root)

    assert set(found) == {(PRODUCED_ID, 1)}
    check = found[(PRODUCED_ID, 1)]
    assert (check.problems, check.newer) == ([], False)  # type: ignore[attr-defined]


def test_every_version_of_an_id_gets_its_own_check(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path, content=b"a second, different q4")

    assert set(checks(arch.root)) == {(PRODUCED_ID, 1), (PRODUCED_ID, 2)}


# --- Damage inside the version: each is drift naming what changed. ---


def _output_bytes_changed(version: Path) -> str:
    target = version / OUTPUT_REL
    unlock(target)
    target.write_bytes(bytes(reversed(OUTPUT)))  # same size, other bytes
    return OUTPUT_REL


def _output_gone(version: Path) -> str:
    (version / OUTPUT_REL).unlink()
    return OUTPUT_REL


def _recipe_bytes_changed(version: Path) -> str:
    recipe = read_recipe(version)
    recipe["note"] = "edited by hand after admission"
    target = version / "recipe" / "recipe.json"
    unlock(target)
    target.write_text(json.dumps(recipe, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return "recipe.json"


def _config_changed(version: Path) -> str:
    target = version / "recipe" / "configs" / CONFIG_NAME
    unlock(target)
    target.write_text("models:\n  - someone/else\n", encoding="utf-8")
    return CONFIG_NAME


def _config_gone(version: Path) -> str:
    (version / "recipe" / "configs" / CONFIG_NAME).unlink()
    return CONFIG_NAME


@pytest.mark.parametrize(
    "damage",
    [_output_bytes_changed, _output_gone, _recipe_bytes_changed, _config_changed, _config_gone],
    ids=["output-bytes", "output-gone", "recipe-bytes", "config-altered", "config-gone"],
)
def test_a_changed_or_missing_file_of_the_version_is_a_problem_naming_it(
    arch: Shelf, damage: Callable[[Path], str]
) -> None:
    named = damage(version_path(arch.root))

    problems = v1_problems(arch.root)

    assert problems, "damage inside a version must be drift"
    assert any(named in problem for problem in problems), problems


@pytest.mark.parametrize(
    "stray",
    [
        "gguf/stray-Q2_K.gguf",
        "notes.txt",
        "recipe/configs/extra.yaml",
        "recipe/scratch.json",
        # Spec 0038: recipe/auxiliary/ holds only the aux inputs the recipe marks
        # stored; an unnamed file, or a copy of one recorded by hash only
        # (the fixture's imatrix.dat, stored: false), is still drift.
        "recipe/auxiliary/unnamed.dat",
        "recipe/auxiliary/imatrix.dat",
        # A file under recipe/licenses/ that the recipe's license_files
        # does not name is drift too.
        "recipe/licenses/x--y/LICENSE",
    ],
)
def test_an_unrecorded_file_anywhere_inside_a_version_is_a_problem_naming_it(
    arch: Shelf, stray: str
) -> None:
    path = version_path(arch.root) / stray
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"left here by hand")

    problems = v1_problems(arch.root)

    assert any(stray.rsplit("/", 1)[-1] in problem for problem in problems), problems


# --- Recipe inputs and the tool: still archived, still resolvable. ---


def _input_sha_changed(arch: Shelf) -> None:
    set_record_file(arch.root / "models" / MODEL_ID, Q4_REL, sha256="0" * 64)


def _input_entry_dropped(arch: Shelf) -> None:
    path = arch.root / "models" / MODEL_ID / "model-record.json"
    record = json.loads(path.read_text(encoding="utf-8"))
    for artifact in record["artifacts"]:
        artifact["files"] = [e for e in artifact["files"] if e["path"] != Q4_REL]
    path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")


def _input_model_gone(arch: Shelf) -> None:
    shutil.rmtree(arch.root / "models" / MODEL_ID)


@pytest.mark.parametrize(
    "damage",
    [_input_sha_changed, _input_entry_dropped, _input_model_gone],
    ids=["record-sha-changed", "entry-dropped", "input-model-gone"],
)
def test_a_recipe_input_no_longer_archived_with_its_pinned_sha256_is_a_problem(
    arch: Shelf, damage: Callable[[Shelf], None]
) -> None:
    damage(arch)

    problems = v1_problems(arch.root)

    assert any(INPUT_ARG in problem for problem in problems), problems


def test_a_recipe_input_whose_record_holds_another_sha256_names_the_recipe_as_pinning_it(
    arch: Shelf,
) -> None:
    _input_sha_changed(arch)

    (problem,) = [p for p in v1_problems(arch.root) if INPUT_ARG in p]

    assert "recipe" in problem, problem
    assert "pairing" not in problem, problem


def test_a_replaced_input_whose_superseded_copy_keeps_the_pinned_sha256_is_intact(
    arch: Shelf,
) -> None:
    # pull --replace (spec 0027): the old bytes move to a dated path and
    # keep their record entry and SHA-256, so the pinned bytes are
    # still archived.
    supersede(arch.root, MODEL_ID, Q4_REL, b"q4 weight bytes, requantized")

    assert v1_problems(arch.root) == []


def test_a_tool_commit_no_longer_in_sources_is_a_problem_naming_it(arch: Shelf) -> None:
    shutil.rmtree(source_dir(arch.root, arch.engine))

    problems = v1_problems(arch.root)

    assert any(arch.engine_sha in problem for problem in problems), problems


# --- A version written by a newer tool: reported, not checked. ---


@pytest.mark.parametrize(
    "plant", [plant_newer_recipe, plant_newer_record], ids=["newer-recipe", "newer-record"]
)
def test_a_version_needing_a_newer_reader_is_reported_as_newer_not_as_a_problem(
    arch: Shelf, plant: Callable[[Path], None]
) -> None:
    plant(version_path(arch.root))

    check = checks(arch.root)[(PRODUCED_ID, 1)]

    assert (check.newer, check.problems) == (True, [])  # type: ignore[attr-defined]
