"""``verify`` on a produced version's inputs and stored copies (spec 0038 criteria 6, 10).

Criterion 10: a recipe input whose produced version needs a newer
reader cannot be checked, so it goes to the version's ``unchecked``
list (the version reads "not fully checked" and ``verify`` exits 3),
not to ``notes``; as spec 0037 did for a pairing's produced file. The
CLI exit and wording are pinned in ``test_cli_verify_produced.py``.

API (``llm_preserver.verify.produced``): ``verify_produced(root, *,
produced_id=None)`` returns a report whose ``versions`` each have
``id``, ``version``, ``problems``, ``newer``, ``unchecked`` and
``notes``.

Criterion 6 (aux half): a stored aux copy, ``recipe/auxiliary/<name>``, named
by the recipe (``stored: true``) is an expected file, checked like an
output: by size only under ``--quick``, by a streamed hash otherwise,
with the output progress events (the version's file count and bytes
include it). A missing or changed copy is drift naming its path. The
versions here are laid by hand (``stored_aux_shapes``), so these tests
pin ``verify`` whatever ``admit`` does.

Criterion 6 (license half): a license copy the recipe's
``license_files`` names (``stored_as`` under ``recipe/licenses/``) is
an expected file, hashed on every run, ``--quick`` included, like a
config. A missing or changed copy is drift naming its path. An unnamed
file under ``recipe/licenses/`` stays drift (``test_verify_produced.py``).

Expected red (test-first, pass 1): the input lands in ``notes`` and
``unchecked`` is empty (behavior-level ``AssertionError``). Pass 2: the
stored copy is reported as unrecorded, and a missing or resized one is
not checked at all (behavior-level ``AssertionError``). Pass 3: a
missing or changed license copy is not checked at all (behavior-level
``AssertionError``); an intact one already reads as expected (pass 1's
``stored_rels``), so that case passes now.
"""

from pathlib import Path

import pytest
from license_shapes import COPIED, LICENSE_REL, lay_license_copy, license_dest
from pairing_shapes import Shelf
from produced_shapes import (
    OUTPUT,
    OUTPUT_REL,
    PRODUCED_ID,
    admit,
    admit_request,
    admit_version,
    make_output,
    plant_newer_recipe,
    produced_shelf,
    unlock,
    version_path,
)
from stored_aux_shapes import STORED, lay_stored_aux, stored_rel

FIRST = "@ns/a"
SECOND = "@ns/b"
FIRST_VERSION = f"{FIRST}/v1"


@pytest.fixture
def chain(tmp_path: Path) -> Shelf:
    """``@ns/b`` v1 made from ``@ns/a`` v1's output."""
    arch = produced_shelf(tmp_path)
    admit(arch.root, admit_request(arch, make_output(tmp_path), produced_id=FIRST))
    local = make_output(tmp_path, "b.gguf", b"bytes made from a", subdir="b-run")
    admit(
        arch.root,
        admit_request(arch, local, produced_id=SECOND, inputs=[f"{FIRST_VERSION}/{OUTPUT_REL}"]),
    )
    return arch


def test_a_recipe_input_whose_version_needs_a_newer_reader_leaves_the_version_unchecked(
    chain: Shelf,
) -> None:
    from llm_preserver.produced.ids import ProducedId
    from llm_preserver.verify.produced import verify_produced

    plant_newer_recipe(version_path(chain.root, 1, FIRST))

    report = verify_produced(chain.root, produced_id=ProducedId.parse(SECOND))

    (check,) = report.versions
    assert (check.id, check.version, check.problems, check.newer) == (SECOND, 1, [], False)
    assert any(
        FIRST_VERSION in reason and "newer reader" in reason for reason in check.unchecked
    ), check.unchecked
    assert not any(FIRST_VERSION in note for note in check.notes), check.notes


# --- Criterion 6: a stored aux copy is checked like an output. ---


@pytest.fixture
def stored(tmp_path: Path) -> Shelf:
    """``PRODUCED_ID`` v1 with one stored aux input, laid by hand."""
    arch = produced_shelf(tmp_path)
    admit_version(arch, tmp_path)
    lay_stored_aux(version_path(arch.root))
    return arch


def v1_check(root: Path, *, quick: bool = False, events: object = None) -> object:
    from llm_preserver.verify.produced import verify_produced

    report = verify_produced(root, quick=quick, events=events)  # type: ignore[arg-type]
    (check,) = [c for c in report.versions if (c.id, c.version) == (PRODUCED_ID, 1)]
    assert check.newer is False
    return check


def naming_copy(check: object) -> list[str]:
    """The problems that name the stored copy."""
    return [p.text for p in check.problems if stored_rel() in p.text]  # type: ignore[attr-defined]


@pytest.mark.parametrize("quick", [False, True], ids=["full", "quick"])
def test_an_intact_stored_aux_copy_is_an_expected_file_not_drift(
    stored: Shelf, quick: bool
) -> None:
    check = v1_check(stored.root, quick=quick)

    assert check.problems == []  # type: ignore[attr-defined]


def test_a_missing_stored_aux_copy_is_drift_naming_its_path(stored: Shelf) -> None:
    (version_path(stored.root) / stored_rel()).unlink()

    problems = naming_copy(v1_check(stored.root))

    assert problems, "a stored copy the recipe names must be there"


def _rewrite_copy(root: Path, content: bytes) -> None:
    copy = version_path(root) / stored_rel()
    unlock(copy)
    copy.write_bytes(content)


@pytest.mark.parametrize(("quick", "drift"), [(False, True), (True, False)], ids=["full", "quick"])
def test_a_stored_aux_copy_changed_at_the_same_size_is_drift_only_when_hashed(
    stored: Shelf, quick: bool, drift: bool
) -> None:
    _rewrite_copy(stored.root, bytes(reversed(STORED)))

    problems = naming_copy(v1_check(stored.root, quick=quick))

    assert bool(problems) is drift, problems
    assert not any("unrecorded" in p for p in problems), problems


def test_a_resized_stored_aux_copy_is_drift_even_under_quick(stored: Shelf) -> None:
    _rewrite_copy(stored.root, STORED + b"appended")

    problems = naming_copy(v1_check(stored.root, quick=True))

    assert problems, "--quick still checks a stored copy's size"
    assert not any("unrecorded" in p for p in problems), problems


def test_hashing_a_stored_aux_copy_fires_the_output_progress_events(stored: Shelf) -> None:
    from llm_preserver.verify.models import ProgressEvents

    models: list[tuple[str, int, int]] = []
    files: list[tuple[str, int | None]] = []
    chunks: list[int] = []
    events = ProgressEvents(
        on_model_start=lambda label, count, size: models.append((label, count, size)),
        on_file_start=lambda rel, size: files.append((rel, size)),
        on_file_bytes=chunks.append,
    )

    v1_check(stored.root, events=events)

    assert [(count, size) for _, count, size in models] == [(2, len(OUTPUT) + len(STORED))]
    assert (stored_rel(), len(STORED)) in files, files
    assert sum(chunks) == len(OUTPUT) + len(STORED), chunks


# --- Criterion 6 (license half): a license copy is hashed every time. ---


@pytest.fixture
def licensed(tmp_path: Path) -> Shelf:
    """``PRODUCED_ID`` v1 with one license copy, laid by hand."""
    arch = produced_shelf(tmp_path)
    admit_version(arch, tmp_path)
    lay_license_copy(version_path(arch.root))
    return arch


def naming_license(check: object) -> list[str]:
    """The problems that name the license copy."""
    return [p.text for p in check.problems if license_dest(LICENSE_REL) in p.text]  # type: ignore[attr-defined]


@pytest.mark.parametrize("quick", [False, True], ids=["full", "quick"])
def test_an_intact_license_copy_is_an_expected_file_not_drift(licensed: Shelf, quick: bool) -> None:
    check = v1_check(licensed.root, quick=quick)

    assert check.problems == []  # type: ignore[attr-defined]


def test_a_missing_license_copy_is_drift_naming_its_path(licensed: Shelf) -> None:
    (version_path(licensed.root) / license_dest(LICENSE_REL)).unlink()

    problems = naming_license(v1_check(licensed.root, quick=True))

    assert problems, "a license copy the recipe names must be there"


@pytest.mark.parametrize("quick", [False, True], ids=["full", "quick"])
def test_a_license_copy_changed_at_the_same_size_is_drift_even_under_quick(
    licensed: Shelf, quick: bool
) -> None:
    copy = version_path(licensed.root) / license_dest(LICENSE_REL)
    unlock(copy)
    copy.write_bytes(bytes(reversed(COPIED[LICENSE_REL])))

    problems = naming_license(v1_check(licensed.root, quick=quick))

    assert problems, "a license copy is hashed on every run, like a config"
    assert not any("unrecorded" in p for p in problems), problems
