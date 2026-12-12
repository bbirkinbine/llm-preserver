"""Inputs from produced versions: a checkable chain (spec 0036 criteria 3, 14; D2).

An ``--input`` may name a file of an admitted produced version,
``@NAMESPACE/NAME/v<N>/PATH``. It is checked as a hub input is (in the
version's record with a SHA-256, on disk at the recorded size: missing
is exit 5, unrecorded is exit 2), and that version's
``recipe/recipe.json`` is re-hashed against the SHA-256 its record
holds (a mismatch is exit 5); an unknown version is exit 2. The recipe
input then pins both the file (a ``model-file`` reference, target
``@NS/NAME/v<N>/PATH``, ``target_schema_version`` the version record's
``record_schema_version``) and the version (a ``produced`` reference,
target ``@NS/NAME/v<N>``, pinned by its recipe SHA-256). The input
version's recipe licenses are carried forward, each marked as coming
through that version.

Expected red (test-first): ``admit`` refuses every ``@`` input today
("not supported by this tool yet", exit 2), so admissions fail with
that refusal and the exit-5 cases see exit 2.
"""

import json
from pathlib import Path

import pytest
from migrate_shapes import sha256_hex, tree_snapshot
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    LICENSE,
    OUTPUT,
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    plant_newer_recipe,
    produced_shelf,
    read_recipe,
    read_record,
    refused,
    version_path,
)

from llm_preserver.records import load_record

FIRST = "@me/a"
SECOND = "@me/b"
FIRST_FILE = f"{FIRST}/v1/{OUTPUT_REL}"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    shelf = produced_shelf(tmp_path)
    admit(shelf.root, admit_request(shelf, make_output(tmp_path), produced_id=FIRST))
    return shelf


def second(arch: Shelf, tmp_path: Path, *inputs: str) -> object:
    """A request for ``@me/b`` made from ``inputs`` (default: ``@me/a`` v1's output)."""
    local = make_output(tmp_path, "b.gguf", b"bytes made from a", subdir="b-run")
    return admit_request(arch, local, produced_id=SECOND, inputs=list(inputs or [FIRST_FILE]))


def first_dir(arch: Shelf) -> Path:
    return version_path(arch.root, 1, FIRST)


def test_an_input_from_a_produced_version_pins_the_file_and_the_version(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, second(arch, tmp_path))

    (pinned,) = read_recipe(version_path(arch.root, 1, SECOND))["inputs"]
    assert pinned["file"] == {
        "ref_version": 1,
        "kind": "model-file",
        "target": FIRST_FILE,
        "pin": sha256_hex(OUTPUT),
        "target_schema_version": load_record(first_dir(arch)).record_schema_version,
    }
    version = pinned["version"]
    assert (version["kind"], version["target"]) == ("produced", f"{FIRST}/v1")
    assert version["pin"] == read_record(first_dir(arch))["produced"]["recipe_sha256"]
    assert isinstance(version["target_schema_version"], int)


def test_an_input_versions_damaged_recipe_is_exit_five(arch: Shelf, tmp_path: Path) -> None:
    recipe = first_dir(arch) / "recipe" / "recipe.json"
    recipe.chmod(0o644)
    content = json.loads(recipe.read_text(encoding="utf-8"))
    content["note"] = "edited after admission"
    recipe.write_text(json.dumps(content, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    before = tree_snapshot(arch.root / "models")

    error = refused(arch.root, second(arch, tmp_path))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert "--input" in problem.input
    assert tree_snapshot(arch.root / "models") == before


def test_an_input_file_missing_from_its_version_is_exit_five(arch: Shelf, tmp_path: Path) -> None:
    (first_dir(arch) / OUTPUT_REL).unlink()

    error = refused(arch.root, second(arch, tmp_path))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert FIRST_FILE in problem.input


@pytest.mark.parametrize(
    "text",
    [
        f"{FIRST}/v9/{OUTPUT_REL}",  # an unknown version
        f"@me/nobody/v1/{OUTPUT_REL}",  # an unknown id
        f"{FIRST}/v1/gguf/not-recorded.gguf",  # not in the version's record
    ],
)
def test_an_input_naming_no_admitted_file_is_exit_two(
    arch: Shelf, tmp_path: Path, text: str
) -> None:
    admit(arch.root, second(arch, tmp_path), plan=True)  # the real file is a valid input

    error = refused(arch.root, second(arch, tmp_path, text))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert text in problem.input


def test_an_input_version_this_tool_is_too_old_to_read_stops_at_exit_one_saying_upgrade(
    arch: Shelf, tmp_path: Path
) -> None:
    from llm_preserver.sources.errors import SourceError

    plant_newer_recipe(first_dir(arch))
    before = tree_snapshot(arch.root / "models")

    with pytest.raises(SourceError) as info:
        admit(arch.root, second(arch, tmp_path))

    details = [problem.detail for problem in getattr(info.value, "problems", [])]
    assert info.value.exit_code == 1, (info.value, details)
    assert "upgrade" in " ".join([str(info.value), *details]).lower()
    assert tree_snapshot(arch.root / "models") == before


def test_licenses_carry_forward_through_a_produced_input_marked_as_via_it(
    arch: Shelf, tmp_path: Path
) -> None:
    admit(arch.root, second(arch, tmp_path))

    licenses = read_recipe(version_path(arch.root, 1, SECOND))["licenses"]
    carried = [{str(v) for v in entry.values()} for entry in licenses]
    assert any(
        {MODEL_ID, LICENSE} <= values and any(FIRST in value for value in values)
        for values in carried
    ), licenses
