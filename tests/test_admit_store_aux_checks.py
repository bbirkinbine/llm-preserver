"""``admit --store-aux`` refusals (spec 0038 criteria 2, 13).

A ``--store-aux`` file takes ``--aux``'s checks: a regular file, and a
base name unique case-insensitively across ``--aux`` and
``--store-aux``. Its base name becomes a file name in the archive
(``recipe/auxiliary/<name>``), so an empty or control-character one is
refused at exit 2, as ``--config`` refuses one. Each refusal is exit 2
naming the flag, with nothing written. A file that changes between the
checks' hash and the staged copy's hash is exit 5 naming it ("changed
during admit"); nothing is published and staging is swept. What a
stored copy becomes is pinned in ``test_admit_store_aux.py``.

Expected red (test-first, pass 2): ``AdmitRequest`` has no
``store_aux`` field (``TypeError`` naming the unexpected keyword, the
planned attribute).
"""

from pathlib import Path

import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    NAMESPACE_DIR,
    admit_request,
    make_output,
    produced_shelf,
    refused,
    staged_dirs,
    version_path,
)
from pull_claim_shapes import MARKER_NAME

STORED_NAME = "calibration.txt"
STORED = b"calibration text the imatrix was computed from\n" * 8


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.fixture
def local(tmp_path: Path) -> Path:
    return make_output(tmp_path)


@pytest.fixture
def stored(tmp_path: Path) -> Path:
    return make_output(tmp_path, STORED_NAME, STORED, subdir="calibration")


def only_problem(error: object, flag: str) -> object:
    (problem,) = error.problems  # type: ignore[attr-defined]
    assert flag in problem.input, problem
    return problem


# --- Refusals: exit 2 naming the flag, nothing written. ---


@pytest.mark.parametrize(
    ("hashed_names", "stored_names"),
    [
        (["imatrix.dat"], ["IMATRIX.dat"]),
        ([], ["imatrix.dat", "Imatrix.DAT"]),
    ],
    ids=["across-aux-and-store-aux", "two-store-aux"],
)
def test_aux_base_names_colliding_case_insensitively_are_refused(
    arch: Shelf, local: Path, tmp_path: Path, hashed_names: list[str], stored_names: list[str]
) -> None:
    hashed_paths = [
        make_output(tmp_path, name, b"a", subdir=f"h{i}") for i, name in enumerate(hashed_names)
    ]
    stored_paths = [
        make_output(tmp_path, name, b"b", subdir=f"s{i}") for i, name in enumerate(stored_names)
    ]

    error = refused(arch.root, admit_request(arch, local, aux=hashed_paths, store_aux=stored_paths))

    assert (only_problem(error, "aux").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []


@pytest.mark.parametrize("kind", ["missing", "directory"])
def test_a_stored_aux_input_that_is_not_a_regular_file_is_refused(
    arch: Shelf, local: Path, tmp_path: Path, kind: str
) -> None:
    target = tmp_path / "nowhere.dat"
    if kind == "directory":
        target.mkdir()

    error = refused(arch.root, admit_request(arch, local, store_aux=[target]))

    assert (only_problem(error, "--store-aux").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not version_path(arch.root).exists()


@pytest.mark.parametrize(
    "name",
    ["", "cal\x1b[2J.txt", "cal\nibration.txt", "cal\x07.txt"],
    ids=["empty", "escape", "newline", "bell"],
)
def test_a_stored_aux_base_name_that_is_empty_or_holds_control_characters_is_exit_two(
    arch: Shelf, local: Path, tmp_path: Path, name: str
) -> None:
    # "/" (the filesystem root) is the one path whose base name is empty.
    target = make_output(tmp_path, name, STORED, subdir="odd") if name else Path(tmp_path.anchor)

    error = refused(arch.root, admit_request(arch, local, store_aux=[target]))

    assert (only_problem(error, "--store-aux").code, error.exit_code) == (2, 2)  # type: ignore[attr-defined]
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()


# --- A stored aux input that changes between the checks and the copy. ---


def test_a_stored_aux_input_changed_during_admit_is_exit_five_and_nothing_is_published(
    arch: Shelf, local: Path, stored: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from llm_preserver import hashing

    real_hash = hashing.sha256_of
    changed: list[Path] = []

    def hash_then_change(path: Path, progress: object = None) -> str:
        digest = real_hash(path, progress)  # type: ignore[arg-type]
        if Path(path) == stored and not changed:
            # The owner's tool rewrites the file after admit's checks hashed it.
            stored.write_bytes(bytes(reversed(STORED)))  # same size, other bytes
            changed.append(Path(path))
        return digest

    monkeypatch.setattr(hashing, "sha256_of", hash_then_change)

    error = refused(arch.root, admit_request(arch, local, store_aux=[stored]))

    assert changed, "the checks never hashed the --store-aux file"
    assert error.exit_code == 5  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    said = f"{problem.input} {problem.detail}"
    assert problem.code == 5
    assert STORED_NAME in said, said
    assert "changed during admit" in said, said
    assert not version_path(arch.root).exists()
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()
    assert staged_dirs(arch.root) == []
    assert not (arch.root / ".staging" / NAMESPACE_DIR / "tiny-chat-q4" / MARKER_NAME).exists()


def test_a_stored_aux_input_that_grows_while_hashed_is_exit_five_and_nothing_is_published(
    arch: Shelf, local: Path, stored: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review round 1: the size was taken before the hash, so a file appended to
    # between the two was published with a size that disagrees with its bytes.
    from llm_preserver import hashing

    real_hash = hashing.sha256_of
    grown: list[Path] = []

    def grow_then_hash(path: Path, progress: object = None) -> str:
        if Path(path) == stored and not grown:
            with stored.open("ab") as handle:  # a writer appends after admit's stat
                handle.write(b"appended while admit hashed it\n")
            grown.append(Path(path))
        return real_hash(path, progress)  # type: ignore[arg-type]

    monkeypatch.setattr(hashing, "sha256_of", grow_then_hash)

    error = refused(arch.root, admit_request(arch, local, store_aux=[stored]))

    assert grown, "the checks never hashed the --store-aux file"
    assert error.exit_code == 5  # type: ignore[attr-defined]
    (problem,) = error.problems  # type: ignore[attr-defined]
    said = f"{problem.input} {problem.detail}"
    assert STORED_NAME in said and "changed during admit" in said, said
    assert not (arch.root / "models" / NAMESPACE_DIR).exists()
    assert staged_dirs(arch.root) == []
