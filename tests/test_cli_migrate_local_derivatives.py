"""``llm-preserver migrate`` on an archive holding local derivatives — spec 0032.

Criterion 1's CLI half (``--plan`` and the run itself do not refuse)
and criterion 5: an old-layout archive whose only blockers were local
derivatives migrates end to end, and ``verify`` afterwards reports the
derivatives intact. The rule's cases are pinned once, at library level,
in test_migrate_local_derivatives.py; these prove the command is wired
to it.

Expected red (test-first): the plan raises ``MigrateError`` ("no
recorded source_repo"), so the command exits 1 before moving anything.
"""

import re
from pathlib import Path

import pytest
from local_derivative_shapes import (
    EXL3,
    EXL3_REL,
    FOREIGN_ID,
    LOCAL_ID,
    marker_version,
    mixed_derivative,
    set_marker,
    standalone_derivative,
)
from migrate_shapes import (
    Q4,
    Q4_REL,
    RENAME_DIR_ID,
    init_archive_dir,
    output_of,
    tree_snapshot,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture
def archive(tmp_path: Path) -> Path:
    """A marker-1 archive: a mixed directory plus a standalone derivative.

    Without spec 0032 both derivatives refuse the run; nothing else in
    it would.
    """
    root = init_archive_dir(tmp_path)
    set_marker(root, 1)
    mixed_derivative(root)
    standalone_derivative(root)
    return root


def line_for(out: str, model_id: str) -> str:
    """The verify report line naming ``model_id``."""
    return next(line for line in out.splitlines() if line.startswith(model_id))


def test_plan_previews_the_hub_move_and_changes_nothing(archive: Path) -> None:
    before = tree_snapshot(archive)

    result = runner.invoke(app, ["migrate", str(archive), "--plan"])

    out = output_of(result)
    assert result.exit_code == 0, out
    assert "no recorded source_repo" not in out
    assert f"models/{FOREIGN_ID}" in out
    assert tree_snapshot(archive) == before


def test_migrate_converts_the_archive_and_leaves_derivatives_in_place(archive: Path) -> None:
    result = runner.invoke(app, ["migrate", str(archive), "--yes"])

    assert result.exit_code == 0, output_of(result)
    assert (archive / "models" / FOREIGN_ID / Q4_REL).read_bytes() == Q4
    assert (archive / "models" / RENAME_DIR_ID / EXL3_REL).read_bytes() == EXL3
    assert (archive / "models" / LOCAL_ID / EXL3_REL).read_bytes() == EXL3
    # Nothing is left unconverted, so the marker records it (spec 0017
    # criterion 24).
    assert marker_version(archive) == 2


def test_verify_after_migration_reports_the_derivatives_intact(archive: Path) -> None:
    # Criterion 5: hashes still match where the derivatives sit, and
    # neither directory reads as unmigrated.
    assert runner.invoke(app, ["migrate", str(archive), "--yes"]).exit_code == 0

    result = runner.invoke(app, ["verify", str(archive)])

    out = output_of(result)
    assert result.exit_code == 0, out
    for model_id in (LOCAL_ID, RENAME_DIR_ID, FOREIGN_ID):
        line = line_for(out, model_id)
        assert re.search(r"\bvalid\b", line), line  # never "invalid"
        assert "unmigrated" not in line
