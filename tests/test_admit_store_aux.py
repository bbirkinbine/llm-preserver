"""``admit --store-aux``: an auxiliary input copied into the version (spec 0038 criteria 1, 2, 13).

API pinned here (through ``produced_shapes``): ``AdmitRequest`` gains
``store_aux`` (a list of ``Path``, one per ``--store-aux``, default
empty). A stored aux input is recorded in the recipe's ``aux`` list as
``--aux`` records one, with ``stored: true``, and copied to
``v<N>/recipe/auxiliary/<name>``, hashed from the staged copy and locked
``a-w`` like an output. Its refusals, and a file that changes during
the admission, are pinned in ``test_admit_store_aux_checks.py``.
Copy progress reuses the output copy and hash
events, with path ``recipe/auxiliary/<name>``. ``AdmitResult.to_dict()``
gains ``stored_aux``: what this run stored (empty when the version was
already admitted). The recipe pins the copy; the record and the
manifest stay outputs only.

``aux[].stored`` is part of the recipe identity: storing an input an
earlier admission recorded by hash only writes a new version, while
repeating a ``--store-aux`` admission is ``already admitted``.

Expected red (test-first, pass 2): ``AdmitRequest`` has no
``store_aux`` field (``TypeError`` naming the unexpected keyword, the
planned attribute).
"""

from pathlib import Path

import pytest
from migrate_shapes import sha256_hex, tree_snapshot
from pairing_shapes import Shelf
from produced_shapes import (
    OUTPUT_REL,
    admit,
    admit_request,
    make_output,
    produced_shelf,
    read_recipe,
    read_record,
    version_path,
)
from sources_shapes import file_policy
from stored_aux_shapes import stored_aux_listing

STORED_NAME = "calibration.txt"
STORED = b"calibration text the imatrix was computed from\n" * 8
HASHED_NAME = "imatrix.dat"
HASHED = b"importance matrix bytes \x00\x01\x02"


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


@pytest.fixture
def stored(tmp_path: Path) -> Path:
    return make_output(tmp_path, STORED_NAME, STORED, subdir="calibration")


@pytest.fixture
def hashed(tmp_path: Path) -> Path:
    return make_output(tmp_path, HASHED_NAME, HASHED, subdir="imatrix")


def aux_rel(name: str) -> str:
    return f"recipe/auxiliary/{name}"


def only_problem(error: object, flag: str) -> object:
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert flag in problem.input, problem
    return problem


# --- What a stored aux input becomes inside the version. ---


def test_a_stored_aux_input_is_copied_under_recipe_aux_by_base_name(
    arch: Shelf, local: Path, stored: Path
) -> None:
    admit(arch.root, admit_request(arch, local, store_aux=[stored]))

    copy = version_path(arch.root) / aux_rel(STORED_NAME)
    assert copy.read_bytes() == STORED
    assert stored.read_bytes() == STORED  # the local file is left alone


def test_a_stored_aux_copy_is_read_only_like_an_output(
    arch: Shelf, local: Path, stored: Path
) -> None:
    admit(arch.root, admit_request(arch, local, store_aux=[stored]))

    mode = (version_path(arch.root) / aux_rel(STORED_NAME)).stat().st_mode
    assert mode & 0o222 == 0, oct(mode)


def test_the_recipe_records_stored_and_hash_only_aux_inputs_with_their_storage_state(
    arch: Shelf, local: Path, stored: Path, hashed: Path
) -> None:
    admit(arch.root, admit_request(arch, local, aux=[hashed], store_aux=[stored]))

    vdir = version_path(arch.root)
    by_name = {entry["name"]: entry for entry in read_recipe(vdir)["aux"]}
    assert by_name == {
        HASHED_NAME: {
            "name": HASHED_NAME,
            "sha256": sha256_hex(HASHED),
            "size": len(HASHED),
            "stored": False,
        },
        STORED_NAME: {
            "name": STORED_NAME,
            "sha256": sha256_hex(STORED),
            "size": len(STORED),
            "stored": True,
        },
    }
    assert not (vdir / aux_rel(HASHED_NAME)).exists()
    assert sorted(p.name for p in (vdir / "recipe" / "auxiliary").iterdir()) == [STORED_NAME]


def test_the_stored_copy_is_pinned_by_the_recipe_not_listed_in_the_record_or_manifest(
    arch: Shelf, local: Path, stored: Path
) -> None:
    admit(arch.root, admit_request(arch, local, store_aux=[stored]))

    vdir = version_path(arch.root)
    assert (vdir / aux_rel(STORED_NAME)).is_file()
    recorded = [f["path"] for a in read_record(vdir)["artifacts"] for f in a["files"]]
    assert recorded == [OUTPUT_REL]
    manifest = (vdir / "manifest-sha256.txt").read_text(encoding="utf-8")
    assert STORED_NAME not in manifest, manifest


def test_the_result_lists_what_this_run_stored(
    arch: Shelf, local: Path, stored: Path, hashed: Path
) -> None:
    result = admit(arch.root, admit_request(arch, local, aux=[hashed], store_aux=[stored]))

    # The documented shape, {name, path, size, sha256}; the --aux file is not listed.
    assert result.to_dict()["stored_aux"] == [  # type: ignore[attr-defined]
        stored_aux_listing(STORED_NAME, STORED)
    ]


def test_storing_reuses_the_output_copy_and_hash_events_with_the_recipe_aux_path(
    arch: Shelf, local: Path, stored: Path
) -> None:
    from llm_preserver.produced.admit import admit as run_admit

    events: list[tuple[str, dict[str, object]]] = []

    run_admit(
        arch.root,
        admit_request(arch, local, store_aux=[stored]),  # type: ignore[arg-type]
        policy=file_policy(),
        on_event=lambda name, fields: events.append((name, fields)),
    )

    def naming(rel: str) -> list[str]:
        return [name for name, fields in events if fields.get("path") == rel]

    output_events = naming(OUTPUT_REL)
    assert len(output_events) == 2 and len(set(output_events)) == 2, events
    assert sorted(naming(aux_rel(STORED_NAME))) == sorted(output_events), events


# --- Identity: aux[].stored counts (criterion 1). ---


def test_storing_an_aux_input_an_earlier_admission_only_hashed_writes_a_new_version(
    arch: Shelf, local: Path, stored: Path
) -> None:
    first = admit(arch.root, admit_request(arch, local, aux=[stored]))

    second = admit(arch.root, admit_request(arch, local, store_aux=[stored]))

    assert (first.version, second.version) == (1, 2)  # type: ignore[attr-defined]
    assert second.already_admitted is False  # type: ignore[attr-defined]
    assert second.recipe_sha256 != first.recipe_sha256  # type: ignore[attr-defined]
    assert not (version_path(arch.root, 1) / aux_rel(STORED_NAME)).exists()
    assert (version_path(arch.root, 2) / aux_rel(STORED_NAME)).read_bytes() == STORED


def test_repeating_a_store_aux_admission_is_already_admitted_and_stores_nothing(
    arch: Shelf, local: Path, stored: Path
) -> None:
    admit(arch.root, admit_request(arch, local, store_aux=[stored]))
    before = tree_snapshot(arch.root / "models")

    again = admit(arch.root, admit_request(arch, local, store_aux=[stored]))

    assert (again.version, again.already_admitted, again.exit_code) == (1, True, 0)  # type: ignore[attr-defined]
    assert again.to_dict()["stored_aux"] == []  # type: ignore[attr-defined]
    assert not version_path(arch.root, 2).exists()
    assert tree_snapshot(arch.root / "models") == before
