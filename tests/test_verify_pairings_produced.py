"""The pairings half of ``verify`` on produced references (spec 0037 criterion 9).

For each pairing, each produced file's version must exist, its recipe
must still hash to the SHA-256 the pairing pins (the ``version``
reference), and the file must be in that version's record with the
pinned SHA-256 (and on disk at its recorded size, as hub files are). A
mismatch or a missing target is a pairing problem naming the target.
A version that needs a newer reader is never a problem, but it leaves
the pairing not fully checked: the reason goes in ``unchecked``, as for
a pinned commit git cannot check, so ``verify`` exits 3 rather than
calling the pairing intact (review round 2).

The pairing here is filed under the produced id with the admitted file
as its primary (``v1/<path>``); the same check covers a produced
companion of a hub pairing (one resolver, spec 0037 D1).

API pinned here: ``llm_preserver.verify.pairings.verify_pairings`` as in
``test_verify_pairings.py`` (``problems``, ``newer``,
``unchecked``, ``notes``).

Expected red (test-first): the hub-only file check raises on an ``@``
target today (``split_model_file_target``), so ``verify_pairings``
fails before any check is reported.
"""

import json
import shutil
from collections.abc import Callable
from pathlib import Path

import pytest
from pairing_shapes import Shelf, pair, request, set_record_file, shelf
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    plant_newer_recipe,
    plant_newer_record,
    read_recipe,
    rewrite_recipe,
    unlock,
    version_path,
)

VERSION = f"{PRODUCED_ID}/v1"
"""How every problem and note about the paired version names it."""


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The shelf with ``PRODUCED_ID`` v1 admitted and paired as a primary under its id."""
    shelved = shelf(tmp_path)
    admit(shelved.root, admit_request(shelved, make_output(tmp_path)))
    pair(
        shelved.root,
        request(shelved, model_id=PRODUCED_ID, files=[f"v1/{OUTPUT_REL}:primary"]),
    )
    return shelved


def only_check(root: Path) -> object:
    """The one pairing's check."""
    from llm_preserver.verify.pairings import verify_pairings

    (check,) = verify_pairings(root).pairings
    return check


def test_an_intact_produced_reference_has_no_problems(arch: Shelf) -> None:
    check = only_check(arch.root)

    assert check.model_id == PRODUCED_ID  # type: ignore[attr-defined]
    assert (check.problems, check.newer, check.notes) == ([], False, [])  # type: ignore[attr-defined]


def _recipe_bytes_altered(root: Path) -> None:
    # The recipe no longer hashes to the SHA-256 its own record holds.
    target = version_path(root) / "recipe" / "recipe.json"
    recipe = read_recipe(version_path(root))
    recipe["note"] = "edited by hand after admission"
    unlock(target)
    target.write_text(json.dumps(recipe, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _record_sha_changed(root: Path) -> None:
    record = version_path(root) / "model-record.json"
    unlock(record)
    set_record_file(version_path(root), OUTPUT_REL, sha256="0" * 64)


def _file_gone_from_disk(root: Path) -> None:
    (version_path(root) / OUTPUT_REL).unlink()


def _version_gone(root: Path) -> None:
    shutil.rmtree(version_path(root))


@pytest.mark.parametrize(
    "damage",
    [
        _recipe_bytes_altered,
        _record_sha_changed,
        _file_gone_from_disk,
        _version_gone,
    ],
    ids=[
        "recipe-altered",
        "file-sha-mismatch",
        "file-not-on-disk",
        "version-dir-gone",
    ],
)
def test_a_broken_produced_reference_is_a_problem_naming_the_version(
    arch: Shelf, damage: Callable[[Path], None]
) -> None:
    damage(arch.root)

    check = only_check(arch.root)

    problems = [problem.text for problem in check.problems]  # type: ignore[attr-defined]
    assert problems, check
    assert all(VERSION in problem for problem in problems), problems
    assert check.newer is False  # type: ignore[attr-defined]


def test_a_version_rewritten_in_place_is_a_problem_naming_both_recipe_sha256s(
    arch: Shelf,
) -> None:
    # Recipe, record and manifest agree with each other: only the
    # pairing's version pin still holds the old recipe SHA-256.
    from llm_preserver.pairings.index import scan_pairings

    (indexed,) = scan_pairings(arch.root).pairings
    (paired,) = indexed.pairing.files
    assert paired.version is not None  # precondition: pass 1 stored the version pin
    pinned = paired.version.pin
    now = rewrite_recipe(version_path(arch.root), note="the version was rewritten in place")

    found = only_check(arch.root).problems  # type: ignore[attr-defined]
    problems = [problem.text for problem in found]

    assert any(
        VERSION in problem and pinned in problem and now in problem for problem in problems
    ), problems


@pytest.mark.parametrize(
    "plant", [plant_newer_recipe, plant_newer_record], ids=["newer-recipe", "newer-record"]
)
def test_a_version_needing_a_newer_reader_leaves_the_pairing_not_fully_checked(
    arch: Shelf, plant: Callable[[Path], None]
) -> None:
    # Review round 2: a note alone let the pairing read intact (verify exit 0).
    plant(version_path(arch.root))

    check = only_check(arch.root)

    assert (check.problems, check.newer) == ([], False)  # type: ignore[attr-defined]
    unchecked: list[str] = check.unchecked  # type: ignore[attr-defined]
    assert any(VERSION in reason and "newer reader" in reason for reason in unchecked), unchecked
    assert check.notes == []  # type: ignore[attr-defined]
