"""``pair add`` refusals for a produced version's files (spec 0037 criteria 1-3).

Produced files are checked as hub files are, all at once: one refusal
lists every problem, each naming the argument it concerns, and nothing
is written. Codes follow the hub rule: a missing or wrong input (an id
spelled in another case, an unknown id or version, a file not in the
version's record, no SHA-256, a primary of another model, the same file
named twice) is 2; a file that drifted on disk or a recipe that no
longer hashes to its record's pin is 5; a version whose record or recipe
needs a newer reader stops the run at exit 1 saying "upgrade".

Each refusal of a kind today's code also refuses first checks that the
valid request passes (``plan=True``), so the test cannot pass on
today's blanket refusal.

Expected red (test-first): the valid-request precondition raises
``PairingRefusedError`` (today every produced file is refused), or a
behavior-level assert on the code or detail fails.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from migrate_shapes import Q4_REL, build_directory, tree_snapshot
from pairing_shapes import (
    MODEL_ID,
    Shelf,
    pair,
    refused,
    request,
    set_record_file,
    shelf,
)
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    make_output,
    plant_newer_recipe,
    plant_newer_record,
    unlock,
    version_path,
)

OWN_FILE = f"v1/{OUTPUT_REL}"
FULL_FILE = f"{PRODUCED_ID}/v1/{OUTPUT_REL}"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """The pairings shelf with ``PRODUCED_ID`` v1 admitted from its Q4."""
    shelved = shelf(tmp_path)
    admit(shelved.root, admit_request(shelved, make_output(tmp_path)))
    return shelved


def produced_request(arch: Shelf, *files: str, model_id: str = PRODUCED_ID) -> object:
    return request(arch, model_id=model_id, files=list(files) or [f"{OWN_FILE}:primary"])


def with_companion(arch: Shelf, text: str) -> object:
    """The hub ``MODEL_ID`` with its Q4 primary and ``text`` as a draft companion."""
    return request(arch, files=[f"{Q4_REL}:primary", f"{text}:draft"])


def nothing_written(root: Path) -> bool:
    return not (root / "pairings").exists()


def test_a_produced_id_in_another_case_is_refused_naming_the_archived_spelling(
    arch: Shelf,
) -> None:
    pair(arch.root, produced_request(arch), plan=True)  # precondition

    error = refused(arch.root, produced_request(arch, model_id="@ACME/Tiny-Chat-Q4"))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    assert any(PRODUCED_ID in p.detail for p in error.problems), error  # type: ignore[attr-defined]
    assert nothing_written(arch.root)


def _drop_sha(root: Path) -> None:
    record = version_path(root) / "model-record.json"
    unlock(record)
    set_record_file(version_path(root), OUTPUT_REL, sha256=None)


@pytest.mark.parametrize(
    ("text", "spoil"),
    [
        (f"{PRODUCED_ID}/v9/{OUTPUT_REL}", None),  # an unknown version
        (f"@acme/nobody/v1/{OUTPUT_REL}", None),  # an unknown id
        (f"{PRODUCED_ID}/v1/gguf/not-recorded.gguf", None),  # not in the version's record
        (FULL_FILE, _drop_sha),  # in the record with no SHA-256
    ],
    ids=["unknown-version", "unknown-id", "not-in-record", "no-sha256"],
)
def test_a_produced_file_the_archive_cannot_pin_is_refused_at_exit_two(
    arch: Shelf, text: str, spoil: Callable[[Path], None] | None
) -> None:
    pair(arch.root, with_companion(arch, FULL_FILE), plan=True)  # precondition
    if spoil is not None:
        spoil(arch.root)

    error = refused(arch.root, with_companion(arch, text))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert text in problem.input
    assert nothing_written(arch.root)


def _drift_size(root: Path) -> None:
    archived = version_path(root) / OUTPUT_REL
    unlock(archived)
    archived.write_bytes(b"truncated")


def _alter_recipe(root: Path) -> None:
    recipe = version_path(root) / "recipe" / "recipe.json"
    unlock(recipe)
    content = json.loads(recipe.read_text(encoding="utf-8"))
    content["note"] = "edited after admission"
    recipe.write_text(json.dumps(content, sort_keys=True, indent=2) + "\n", encoding="utf-8")


@pytest.mark.parametrize("spoil", [_drift_size, _alter_recipe], ids=["size", "recipe"])
def test_a_produced_file_or_recipe_that_changed_on_disk_is_refused_at_exit_five(
    arch: Shelf, spoil: Callable[[Path], None]
) -> None:
    spoil(arch.root)

    error = refused(arch.root, produced_request(arch))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert OWN_FILE in problem.input
    assert nothing_written(arch.root)


def test_every_produced_file_problem_is_listed_in_one_refusal(arch: Shelf) -> None:
    _drift_size(arch.root)

    error = refused(
        arch.root,
        produced_request(arch, f"{OWN_FILE}:primary", f"v9/{OUTPUT_REL}:draft"),
    )

    found = sorted((p.code, p.input) for p in error.problems)  # type: ignore[attr-defined]
    assert [code for code, _ in found] == [2, 5], found
    assert f"v9/{OUTPUT_REL}" in found[0][1]
    assert OWN_FILE in found[1][1]
    assert error.exit_code == 5  # type: ignore[attr-defined]
    assert nothing_written(arch.root)


@pytest.mark.parametrize(
    ("model_id", "primary"),
    [(MODEL_ID, FULL_FILE), (PRODUCED_ID, f"{MODEL_ID}/{Q4_REL}")],
    ids=["produced-primary-under-hub", "hub-primary-under-produced"],
)
def test_a_primary_of_another_model_is_refused(arch: Shelf, model_id: str, primary: str) -> None:
    pair(arch.root, produced_request(arch), plan=True)  # precondition

    error = refused(arch.root, produced_request(arch, f"{primary}:primary", model_id=model_id))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert primary in problem.input
    assert model_id in problem.detail
    assert nothing_written(arch.root)


def test_the_same_produced_file_named_twice_is_refused_by_its_full_target(arch: Shelf) -> None:
    error = refused(arch.root, produced_request(arch, f"{OWN_FILE}:primary", f"{FULL_FILE}:draft"))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert FULL_FILE in problem.detail
    assert "more than one" in problem.detail
    assert nothing_written(arch.root)


@pytest.mark.parametrize("plant", [plant_newer_record, plant_newer_recipe])
def test_a_version_needing_a_newer_reader_stops_at_exit_one_saying_upgrade(
    arch: Shelf, plant: Callable[[Path], None]
) -> None:
    from llm_preserver.sources.errors import SourceError

    plant(version_path(arch.root))
    before = tree_snapshot(arch.root)

    with pytest.raises(SourceError) as info:
        pair(arch.root, produced_request(arch))

    assert info.value.exit_code == 1, info.value
    assert "upgrade" in str(info.value).lower()
    assert tree_snapshot(arch.root) == before


LOOKALIKE_ID = "v1/gguf"
"""A hub repo whose id makes ``v1/gguf/<file>`` read as one of its files."""
LOOKALIKE_REL = OUTPUT_REL.removeprefix("gguf/")


def _lookalike(root: Path, rel: str = LOOKALIKE_REL) -> None:
    """Archive the hub model ``v1/gguf`` holding ``rel``."""
    build_directory(root, LOOKALIKE_ID, [("gguf", LOOKALIKE_ID, {rel: b"lookalike bytes"})])


def test_a_produced_path_a_hub_lookalike_also_holds_is_refused_as_ambiguous(arch: Shelf) -> None:
    pair(arch.root, produced_request(arch), plan=True)  # precondition: unambiguous before
    _lookalike(arch.root)

    error = refused(arch.root, produced_request(arch))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert OWN_FILE in problem.input
    assert "ambiguous" in problem.detail
    assert LOOKALIKE_ID in problem.detail
    assert nothing_written(arch.root)


def test_the_full_produced_form_escapes_the_lookalike_ambiguity(arch: Shelf) -> None:
    _lookalike(arch.root)

    result = pair(arch.root, produced_request(arch, f"{FULL_FILE}:primary"), plan=True)

    (paired,) = result.to_dict()["pairing"]["files"]  # type: ignore[attr-defined]
    assert paired["ref"]["target"] == FULL_FILE


def test_a_bare_path_under_a_produced_id_is_refused_naming_the_version_form(
    arch: Shelf,
) -> None:
    error = refused(arch.root, produced_request(arch, f"{OUTPUT_REL}:primary"))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert OUTPUT_REL in problem.input
    assert "v<N>/PATH" in problem.detail
    assert nothing_written(arch.root)


@pytest.mark.parametrize("lookalike", [False, True], ids=["no-hub-repo", "hub-repo-without-file"])
def test_a_drifted_own_file_beside_a_non_resolving_full_reading_reports_only_the_drift(
    arch: Shelf, lookalike: bool
) -> None:
    if lookalike:
        _lookalike(arch.root, rel="some-other-file.gguf")
    _drift_size(arch.root)

    error = refused(arch.root, produced_request(arch))

    (problem,) = error.problems  # type: ignore[attr-defined]
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert OWN_FILE in problem.input
    assert "ambiguous" not in problem.detail
    assert nothing_written(arch.root)
