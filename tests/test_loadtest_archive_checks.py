"""``pair test`` checks of the paired files and the archive (spec 0035 criterion 6).

Each model file the pairing lists must still be recorded with the
SHA-256 the pairing pins (a ``pull --replace`` since the pairing
changes it) and be on disk as a regular file of its recorded size; a
changed, missing or resized file is a code-5 problem, and 5 wins over
2 in the same refusal, as for ``pair add``. A newer ``pairing.json``
exits 1 with an upgrade message, and faults of the archive as a whole
(marker gate, not an archive) stop the run at once at exit 1, before
any input is checked. In every case the sandbox never opens and no
result is written. The input checks are in ``test_loadtest_checks.py``.

Expected red: behavior ``AssertionError`` (pytest's ``DID NOT RAISE``)
for the paired-file checks; the exit-1 faults pass on pass 1.
"""

from pathlib import Path

import pytest
from loadtest_shapes import (
    PairShelf,
    RecordingOpener,
    pair_shelf,
    pair_test_request,
    refused_test,
    result_files,
    run_loadtest,
    write_script,
)
from migrate_shapes import Q4, Q4_REL
from pairing_shapes import MMPROJ_REL, MODEL_ID, read_pairing, supersede, write_pairing
from sources_shapes import write_marker

from llm_preserver.sources.errors import SourceArchiveError

ANSWER = 'echo "answer: 4"\n'


@pytest.fixture
def arch(tmp_path: Path) -> PairShelf:
    return pair_shelf(tmp_path)


def problems_of(error: object) -> list:
    return list(error.problems)  # type: ignore[attr-defined]


# --- paired model files: exit 5 -----------------------------------------------


def _missing(path: Path, root: Path) -> None:
    path.unlink()


def _resized(path: Path, root: Path) -> None:
    path.write_bytes(Q4 + b" and more")


def _not_regular(path: Path, root: Path) -> None:
    path.unlink()
    path.mkdir()


def _replaced(path: Path, root: Path) -> None:
    """``pull --replace``: same size, new bytes, and a record that agrees with them."""
    supersede(root, MODEL_ID, Q4_REL, bytes(byte ^ 0xFF for byte in Q4))


@pytest.mark.parametrize(
    "change",
    [_missing, _resized, _not_regular, _replaced],
    ids=["missing", "resized", "not-a-regular-file", "replaced-since-pairing"],
)
def test_a_paired_file_changed_since_the_pairing_exits_5(
    arch: PairShelf, tmp_path: Path, change: object
) -> None:
    change(arch.primary, arch.root)  # type: ignore[operator]
    script = write_script(tmp_path / "scripts", ANSWER)

    error = refused_test(arch.root, pair_test_request(arch.qualified_id, script))

    (problem,) = problems_of(error)
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert Q4_REL in f"{problem.input} {problem.detail}"
    assert result_files(arch.pairing_dir) == []


def test_every_paired_file_is_checked_not_only_the_primary(tmp_path: Path) -> None:
    arch = pair_shelf(tmp_path, files=[f"{Q4_REL}:primary", f"{MMPROJ_REL}:projector"])
    (arch.root / "models" / MODEL_ID / MMPROJ_REL).unlink()
    script = write_script(tmp_path / "scripts", ANSWER)

    error = refused_test(arch.root, pair_test_request(arch.qualified_id, script))

    (problem,) = problems_of(error)
    assert (problem.code, error.exit_code) == (5, 5)  # type: ignore[attr-defined]
    assert MMPROJ_REL in f"{problem.input} {problem.detail}"


def test_a_changed_file_exits_5_even_beside_input_problems(arch: PairShelf, tmp_path: Path) -> None:
    _resized(arch.primary, arch.root)
    script = write_script(tmp_path / "scripts", "")

    error = refused_test(arch.root, pair_test_request(arch.qualified_id, script, timeout=0))

    assert error.exit_code == 5  # type: ignore[attr-defined]
    assert sorted(problem.code for problem in problems_of(error)) == [2, 2, 5]


# --- faults that stop the run at once: exit 1 ---------------------------------


def test_a_pairing_a_newer_tool_wrote_exits_1_with_an_upgrade_message(
    arch: PairShelf, tmp_path: Path
) -> None:
    write_pairing(arch.pairing_dir, {**read_pairing(arch.pairing_dir), "schema_version": 99})
    opener = RecordingOpener()
    script = write_script(tmp_path / "scripts", ANSWER)

    with pytest.raises(SourceArchiveError) as info:
        run_loadtest(arch.root, pair_test_request(arch.qualified_id, script), opener=opener)

    assert info.value.exit_code == 1
    assert "upgrade" in str(info.value)
    assert opener.calls == []


@pytest.mark.parametrize(
    "fault",
    [
        {"tool": "llm-preserver", "schema_version": 99},
        {"tool": "llm-preserver", "schema_version": 1},
        None,
    ],
    ids=["newer-marker", "pre-sources-marker", "not-an-archive"],
)
def test_an_archive_fault_stops_the_run_at_once_with_exit_1(
    arch: PairShelf, tmp_path: Path, fault: dict[str, object] | None
) -> None:
    root = arch.root
    if fault is None:
        root = tmp_path / "not-an-archive"
        root.mkdir()
    else:
        write_marker(root, fault)
    opener = RecordingOpener()
    script = write_script(tmp_path / "scripts", "")  # an input problem too: the fault wins

    with pytest.raises(SourceArchiveError) as info:
        run_loadtest(root, pair_test_request(arch.qualified_id, script), opener=opener)

    assert info.value.exit_code == 1
    assert opener.calls == []
    assert result_files(arch.pairing_dir) == []
