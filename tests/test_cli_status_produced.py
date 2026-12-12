"""``status`` lists produced versions (spec 0036 criterion 18, status bullet).

Each version is its own row, ``@NAMESPACE/NAME v<N>``, with its size
(``human_size`` of its recorded files; the outputs here are whole MiB,
so the version's small recipe and record files cannot move the rounded
figure whichever way the size is summed) and its state. A version's
record keeps ``license: null`` (the licenses live in the recipe,
decision D2), so its row never says ``no license``. An archive holding
only produced versions is not "empty". Hub rows read as before.

Rows are found by the ``@NAMESPACE/NAME v<N>`` text; output is
``click.unstyle``d and lines are counted on ``result.output`` alone.

Expected red (test-first): ``status`` never lists ``@`` directories
(the hub-model walk skips them; behavior-level AssertionError).
"""

import re
from pathlib import Path

import click
import pytest
from pairing_shapes import COMPANION_ID, MODEL_ID, Shelf
from produced_shapes import PRODUCED_ID, admit_version, produced_only_archive, produced_shelf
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
