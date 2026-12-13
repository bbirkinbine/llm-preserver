"""``status`` lists produced versions (spec 0036 criterion 18, status bullet).

Each version is its own row, ``@NAMESPACE/NAME v<N>``, with its size
(``human_size`` of its recorded files; the outputs here are whole MiB,
so the version's small recipe and record files cannot move the rounded
figure whichever way the size is summed) and its state. A version's
record keeps ``license: null`` (the licenses live in the recipe,
decision D2), so its row never says ``no license``. An archive holding
only produced versions is not "empty". Hub rows read as before.

Spec 0037 criterion 8 (decision D2): a version row's pairing cell shows
the same ``recorded`` / ``proven`` mark as a hub row, counting only the
pairings that use a file of that version. The id is bare when the
pairing is filed under that produced id, qualified
(``<filed-under>/<id>``) otherwise; a hub row that a pairing filed under
a produced id uses as a companion shows ``@NAMESPACE/NAME/<id>``. An
unreadable or newer pairing filed under the produced id makes its
version rows ``unknown`` / ``newer pairing``, as for hub rows.

Rows are found by the ``@NAMESPACE/NAME v<N>`` text; output is
``click.unstyle``d and lines are counted on ``result.output`` alone.

Expected red (test-first): spec 0036's ``status`` never listed ``@``
directories; spec 0037's version rows print ``-`` in the pairing cell
(behavior-level AssertionError).
"""

import re
from pathlib import Path

import click
import pytest
from loadtest_shapes import plant_outcome
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    model_pairings,
    pair,
    read_pairing,
    request,
    write_pairing,
)
from produced_shapes import (
    OUTPUT_REL,
    PRODUCED_ID,
    admit_version,
    produced_only_archive,
    produced_shelf,
)
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.pull_preflight import human_size

runner = CliRunner()
MIB = 1024 * 1024


@pytest.fixture
def arch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Shelf:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    return produced_shelf(tmp_path)


def status_text(root: Path) -> str:
    result = runner.invoke(app, ["status", str(root)])
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    return out


def version_row(out: str, version: int, produced_id: str = PRODUCED_ID) -> str:
    pattern = re.compile(rf"{re.escape(produced_id)}\s+v{version}\b")
    found = [line for line in out.splitlines() if pattern.search(line)]
    assert len(found) == 1, out
    return found[0]


def hub_row_cells(out: str, model_id: str) -> list[str]:
    found = [line.split() for line in out.splitlines() if line.split()[:1] == [model_id]]
    assert len(found) == 1, out
    return found[0]


def test_each_version_is_its_own_row_with_its_own_size(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path, content=b"3" * (3 * MIB))
    admit_version(arch, tmp_path, content=b"5" * (5 * MIB))

    out = status_text(arch.root)

    assert human_size(3 * MIB) in version_row(out, 1)
    assert human_size(5 * MIB) in version_row(out, 2)


def test_a_version_row_never_flags_a_missing_license(arch: Shelf, tmp_path: Path) -> None:
    admit_version(arch, tmp_path)

    assert "no license" not in version_row(status_text(arch.root), 1)


def test_hub_rows_read_the_same_after_an_admission(arch: Shelf, tmp_path: Path) -> None:
    before = status_text(arch.root)
    admit_version(arch, tmp_path)

    after = status_text(arch.root)

    for model_id in (MODEL_ID, COMPANION_ID):
        assert hub_row_cells(after, model_id) == hub_row_cells(before, model_id)


def test_an_archive_holding_only_produced_versions_is_not_empty(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path, content=b"3" * (3 * MIB))
    alone = produced_only_archive(arch, tmp_path / "alone")

    out = status_text(alone)

    assert "archive is empty" not in out
    assert human_size(3 * MIB) in version_row(out, 1)


# --- Spec 0037 criterion 8: the pairing cell of a version row. ---

OWN_V1 = f"v1/{OUTPUT_REL}"
FULL_V1 = f"{PRODUCED_ID}/v1/{OUTPUT_REL}"


def pair_produced(arch: Shelf, *files: str) -> str:
    """Pair under ``PRODUCED_ID`` (v1's file as primary by default); return the pairing id."""
    chosen = list(files) or [f"{OWN_V1}:primary"]
    result = pair(arch.root, request(arch, model_id=PRODUCED_ID, files=chosen))
    return str(result.id)  # type: ignore[attr-defined]


@pytest.mark.parametrize(("outcome", "state"), [(None, "recorded"), ("pass", "proven")])
def test_a_version_row_shows_the_bare_id_and_state_of_a_pairing_filed_under_its_id(
    arch: Shelf, tmp_path: Path, outcome: str | None, state: str
) -> None:
    admit_version(arch, tmp_path)
    pairing_id = pair_produced(arch)
    if outcome is not None:
        plant_outcome(model_pairings(arch.root, PRODUCED_ID)[0], outcome, "2026-12-01T12:00:00Z")

    row = version_row(status_text(arch.root), 1)

    assert f" {pairing_id} {state}" in row, row
    assert f"/{pairing_id}" not in row, row


def test_a_version_row_counts_only_pairings_using_that_versions_files(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path)
    admit_version(arch, tmp_path, content=b"a second admission")
    pairing_id = pair_produced(arch)

    out = status_text(arch.root)

    assert f"{pairing_id} recorded" in version_row(out, 1), out  # precondition
    v2 = version_row(out, 2)
    assert pairing_id not in v2, v2
    assert "recorded" not in v2, v2


def test_a_version_used_as_a_companion_names_the_qualified_pairing_id(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path)
    shared = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{FULL_V1}:draft"]))
    shared_id = shared.id  # type: ignore[attr-defined]

    out = status_text(arch.root)

    assert f"{MODEL_ID}/{shared_id} recorded" in version_row(out, 1), out


def test_a_hub_companion_of_a_produced_pairing_names_it_with_the_at_id(
    arch: Shelf, tmp_path: Path
) -> None:
    admit_version(arch, tmp_path)
    pairing_id = pair_produced(arch, f"{OWN_V1}:primary", f"{COMPANION_ARG}:draft")

    out = status_text(arch.root)

    companion = [line for line in out.splitlines() if line.split()[:1] == [COMPANION_ID]]
    assert len(companion) == 1, out
    assert f"{PRODUCED_ID}/{pairing_id} recorded" in companion[0], out


@pytest.mark.parametrize(
    ("content", "mark"),
    [("{not json", "unknown"), ("newer", "newer pairing")],
    ids=["unreadable", "newer"],
)
def test_an_unread_pairing_filed_under_the_produced_id_marks_its_version_rows(
    arch: Shelf, tmp_path: Path, content: str, mark: str
) -> None:
    admit_version(arch, tmp_path)
    pairing_id = pair_produced(arch)
    later = arch.root / "pairings" / PRODUCED_ID / "2099-01-01-llama.cpp"
    if content == "newer":
        stored = read_pairing(model_pairings(arch.root, PRODUCED_ID)[0])
        write_pairing(
            later, {**stored, "schema_version": 99, "min_reader_version": 99, "id": later.name}
        )
    else:
        later.mkdir()
        (later / "pairing.json").write_text(content, encoding="utf-8")

    row = version_row(status_text(arch.root), 1)

    assert row.endswith(f" {mark}"), row  # the pairing cell is the last column
    assert pairing_id not in row, row
    assert "recorded" not in row, row
