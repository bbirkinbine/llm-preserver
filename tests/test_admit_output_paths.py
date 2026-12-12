"""``--output`` paths that would collide inside a version (spec 0036 criterion 10).

Two ``ARCHIVED`` paths that differ only by case in any component (an
archive is copied to case-insensitive shares), or where one is a
directory prefix of another (one would have to be a file and a
directory at once), are refused at exit 2 naming ``--output``, with
nothing written. The same ``ARCHIVED`` twice is pinned in
``test_admit_checks.py``.

Expected red (review round 1 fixes): overlapping and case-variant
output directories pass the checks today (``DID NOT RAISE``).
"""

from pathlib import Path

import pytest
from pairing_shapes import Shelf
from produced_shapes import (
    admit_request,
    make_output,
    produced_shelf,
    refused,
    staged_dirs,
    version_path,
)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return produced_shelf(tmp_path)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("hf-snapshot/Sub/x.safetensors", "hf-snapshot/sub/y.safetensors"),
        ("gguf/Model-Q4.gguf", "gguf/model-q4.gguf"),
        ("gguf/x", "gguf/x/y.gguf"),
        ("gguf/x/y.gguf", "gguf/x"),
    ],
    ids=["case-variant-directory", "case-variant-file", "file-then-below-it", "below-then-file"],
)
def test_archived_paths_that_would_collide_are_refused_naming_the_flag(
    arch: Shelf, tmp_path: Path, first: str, second: str
) -> None:
    a = make_output(tmp_path, "a.bin", b"first output", subdir="a")
    b = make_output(tmp_path, "b.bin", b"second output", subdir="b")
    marker = (arch.root / "archive.json").read_bytes()

    error = refused(arch.root, admit_request(arch, a, outputs=[f"{a}:{first}", f"{b}:{second}"]))

    assert error.exit_code == 2  # type: ignore[attr-defined]
    problems = error.problems  # type: ignore[attr-defined]
    assert problems and all("--output" in problem.input for problem in problems), problems
    assert not version_path(arch.root).exists()
    assert staged_dirs(arch.root) == []
    assert (arch.root / "archive.json").read_bytes() == marker
