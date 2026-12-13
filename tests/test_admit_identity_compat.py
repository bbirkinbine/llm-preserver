"""Identical re-admission across the recipe schema bump (spec 0038 criteria 1, 13).

The recipe identity drops ``schema_version``, ``min_reader_version``,
``licenses`` and the new ``license_files`` list, so:

* a version 0.4.0 wrote (recipe ``schema_version`` 1,
  ``min_reader_version`` 1, no ``license_files``; the record's
  ``recipe_schema_version`` 1) is still ``already admitted`` (exit 0)
  when the same recipe is admitted again by this tool, and that recipe
  is never rewritten;
* a schema-2 version this tool wrote, whose recipe lists the license
  files it copied, is also ``already admitted``, whatever the new
  admission would copy.

Storing an aux input the earlier admission did not store is a new
recipe; that needs ``--store-aux`` and is pinned in
``test_admit_store_aux.py``. The
projection's rules are pinned at the model level in
``test_recipe_schema2.py``; these tests pin that ``admit`` matches
through it.

Expected red (test-first, pass 1): a recipe carrying ``license_files``
is not a valid schema-1 recipe, so the existing version is skipped as
unreadable and ``v2`` is written (behavior-level ``AssertionError``).
The 0.4.0 case passes today, as it must: it pins the behavior the
schema bump must keep (see the return report).
"""

import json
from pathlib import Path

import pytest
from migrate_shapes import tree_snapshot
from pairing_shapes import MODEL_ID, Shelf
from produced_shapes import (
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_recipe,
    read_record,
    rewrite_recipe,
    unlock,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


def _write(path: Path, content: dict) -> None:
    unlock(path)
    path.write_text(json.dumps(content, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def as_written_by_0_4_0(version_dir: Path) -> None:
    """Rewrite a version's recipe and record block as 0.4.0 wrote them (recipe schema 1)."""
    record = read_record(version_dir)
    record["produced"]["recipe_schema_version"] = 1
    _write(version_dir / "model-record.json", record)
    recipe = read_recipe(version_dir)
    recipe.pop("license_files", None)
    _write(version_dir / "recipe" / "recipe.json", recipe)
    # Canonical bytes, the record's recipe_sha256 and the manifest, all consistent.
    rewrite_recipe(version_dir, schema_version=1, min_reader_version=1)


def test_a_version_0_4_0_wrote_is_already_admitted_and_never_rewritten(
    arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    as_written_by_0_4_0(version_path(arch.root, 1))
    before = tree_snapshot(arch.root / "models")

    again = admit(arch.root, admit_request(arch, local))

    assert (again.version, again.already_admitted, again.exit_code) == (1, True, 0)  # type: ignore[attr-defined]
    assert not version_path(arch.root, 2).exists()
    assert tree_snapshot(arch.root / "models") == before
    recipe = read_recipe(version_path(arch.root, 1))
    assert (recipe["schema_version"], "license_files" in recipe) == (1, False)


def test_a_version_whose_recipe_lists_copied_license_files_is_already_admitted(
    arch: Shelf, tmp_path: Path
) -> None:
    local = make_output(tmp_path)
    admit(arch.root, admit_request(arch, local))
    owner, _, repo = MODEL_ID.partition("/")
    copied = {
        "model_id": MODEL_ID,
        "source_path": "LICENSE",
        "stored_as": f"recipe/licenses/{owner}--{repo}/LICENSE",
        "sha256": "c" * 64,
        "size": 11357,
        "via": None,
    }
    rewrite_recipe(version_path(arch.root, 1), license_files=[copied])
    before = tree_snapshot(arch.root / "models")

    again = admit(arch.root, admit_request(arch, local))

    assert (again.version, again.already_admitted, again.exit_code) == (1, True, 0)  # type: ignore[attr-defined]
    assert not version_path(arch.root, 2).exists()
    assert tree_snapshot(arch.root / "models") == before
