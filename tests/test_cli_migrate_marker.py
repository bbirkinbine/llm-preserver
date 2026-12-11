"""``migrate`` raises a stale marker on an already-converted archive — spec 0032 criterion 7.

Every directory already holds one repo's files, but ``archive.json``
still says 1. The library flip exists (test_migrate_marker.py pins
``execute_migration`` on an empty plan); the command returned before
reaching it, so ``sources add``'s "run 'llm-preserver migrate'" hint
left the archive at marker 1 forever.

The raise sits behind the same confirmation as any migration, ``--plan``
only announces it, ``--repo`` never does it, and a marker already at or
above the layout version (2) is left alone with only "nothing to
migrate" printed.

Expected red (test-first): the command returns early on an empty plan,
so the marker stays 1, no marker line is printed, and the
no-confirmation case exits 0 instead of refusing.
"""

import json
import re
from pathlib import Path

import pytest
from local_derivative_shapes import marker_version, set_marker
from migrate_shapes import (
    Q4,
    Q4_REL,
    build_directory,
    init_archive_dir,
    output_of,
    stdout_of,
)
from typer.testing import CliRunner

from llm_preserver.archive import MARKER_FILENAME
from llm_preserver.cli import app

runner = CliRunner()

CONVERTED_ID = "acme/tiny-chat"

MARKER_WORD = re.compile(r"marker", re.IGNORECASE)
"""Any mention of the archive marker at all."""

RAISE_LINE = re.compile(r"^.*marker.*\b2\b.*$", re.IGNORECASE | re.MULTILINE)
"""A line naming the marker and the version it is raised to. The spec
fixes the behavior, not the wording; this is the least the line can say."""


@pytest.fixture
def converted(tmp_path: Path) -> Path:
    """A converted archive whose marker was never raised from 1."""
    root = init_archive_dir(tmp_path)
    build_directory(root, CONVERTED_ID, [("gguf", CONVERTED_ID, {Q4_REL: Q4})])
    set_marker(root, 1)
    return root


def invoke_migrate(archive: Path, *extra: str):
    """Run ``migrate <archive> [extra...]`` with no stdin."""
    return runner.invoke(app, ["migrate", str(archive), *extra])


def test_yes_says_nothing_moves_then_raises_the_marker(converted: Path) -> None:
    result = invoke_migrate(converted, "--yes")

    out = output_of(result)
    assert result.exit_code == 0, out
    assert "nothing to migrate" in out
    assert RAISE_LINE.search(out), out
    assert marker_version(converted) == 2


def test_plan_says_the_marker_would_be_raised_and_writes_nothing(converted: Path) -> None:
    before = (converted / MARKER_FILENAME).read_bytes()

    result = invoke_migrate(converted, "--plan")

    out = output_of(result)
    assert result.exit_code == 0, out
    assert RAISE_LINE.search(out), out
    assert (converted / MARKER_FILENAME).read_bytes() == before


def test_a_scoped_run_never_raises_the_marker(converted: Path) -> None:
    # Pins kept behavior: --repo converts part of an archive and must not
    # claim the whole one is done (spec 0017 criterion 24).
    result = invoke_migrate(converted, "--repo", CONVERTED_ID, "--yes")

    assert result.exit_code == 0, output_of(result)
    assert not MARKER_WORD.search(output_of(result))
    assert marker_version(converted) == 1


def test_without_a_confirmation_the_raise_is_refused(converted: Path) -> None:
    # The raise is a write, so it sits behind the same gate as a move: a
    # non-interactive run without --yes refuses on exit 2.
    result = invoke_migrate(converted)

    assert result.exit_code == 2, output_of(result)
    assert "--yes" in output_of(result)
    assert marker_version(converted) == 1


@pytest.mark.parametrize(
    ("schema_version", "min_reader"),
    [(2, None), (3, 2)],
    ids=["marker-2", "marker-3"],
)
def test_a_current_marker_is_left_alone_and_only_nothing_to_migrate_prints(
    converted: Path, schema_version: int, min_reader: int | None
) -> None:
    # Pins kept behavior: never lowers a marker, never rewrites one that
    # is already current, and says nothing about it.
    set_marker(converted, schema_version, min_reader)
    before = (converted / MARKER_FILENAME).read_bytes()

    result = invoke_migrate(converted, "--yes")

    assert result.exit_code == 0, output_of(result)
    lines = [line for line in stdout_of(result).splitlines() if line.strip()]
    assert len(lines) == 1, lines
    assert lines[0].startswith("nothing to migrate")
    assert not MARKER_WORD.search(output_of(result))
    assert (converted / MARKER_FILENAME).read_bytes() == before


@pytest.fixture
def mismatched(tmp_path: Path) -> Path:
    """Converted payload, marker 1, but one record's ``hub_id`` disagrees.

    The plan is empty (every ``source_repo`` names the directory), yet
    ``layout_state`` still calls the directory unmigrated, so the marker
    flip refuses. Found by both reviewers of spec 0032.
    """
    root = init_archive_dir(tmp_path)
    model_dir = build_directory(root, CONVERTED_ID, [("gguf", CONVERTED_ID, {Q4_REL: Q4})])
    record_path = model_dir / "model-record.json"
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["hub_id"] = "acme/Tiny-Chat"
    record_path.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    set_marker(root, 1)
    return root


def test_plan_does_not_promise_a_raise_it_cannot_make(mismatched: Path) -> None:
    result = invoke_migrate(mismatched, "--plan")

    out = output_of(result)
    assert result.exit_code == 0, out
    assert not RAISE_LINE.search(out.replace("acme/tiny-chat", "")), out
    assert CONVERTED_ID in out
    assert marker_version(mismatched) == 1


def test_yes_never_claims_a_raise_that_did_not_happen(mismatched: Path) -> None:
    result = invoke_migrate(mismatched, "--yes")

    out = output_of(result)
    assert result.exit_code == 1, out
    assert "raised the archive marker" not in out
    assert CONVERTED_ID in out
    assert marker_version(mismatched) == 1
