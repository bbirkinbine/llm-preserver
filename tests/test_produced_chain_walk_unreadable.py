"""A step the walk cannot read is a problem on that step, never a crash (spec 0039 criterion 2).

A directory the walk must list or read can fail with ``OSError`` mid-walk
(an SMB share that drops, a permission change). That step gets exactly
one ``problem: cannot read ...`` text naming the failing path or the
error, the walk carries on, and ``show`` still exits 0 with its
``files:`` block.

Two paths reach a listing: a produced input's id directory
(``check_version`` lists its versions) and a hub input's owner directory
(``RecordBook`` lists it to find the archived spelling). Both are made
unreadable with ``chmod`` and restored before ``tmp_path`` cleanup.

Skipped when running as root: ``chmod`` does not deny root, so the
directory stays readable and the tests would pin nothing.

Output is ``click.unstyle``d and lines are counted on ``result.output``
alone, never through ``combined_output``.

Expected red (test-first): the walk raises ``PermissionError`` out of
``LineageWalker._version`` (produced edge) or ``LineageWalker._hub_edge``
(hub edge), and ``show`` exits 1 on it: the crash the criterion forbids.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import click
import pytest
from lineage_shapes import FIRST, SECOND, chain, hub_dir, walk
from pairing_shapes import Shelf
from produced_shapes import produced_home, produced_shelf
from typer.testing import CliRunner

from llm_preserver.cli import app

pytestmark = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="chmod does not deny root"
)

LISTABLE_NOT = 0o311
"""Owner write+search, group/other search: the directory can be entered but not listed."""


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    """``@acme/a`` v1 made from the hub Q4 file, ``@acme/b`` v1 from ``@acme/a`` v1."""
    built = produced_shelf(tmp_path)
    chain(built, tmp_path)
    return built


@contextmanager
def mode(directory: Path, bits: int) -> Iterator[None]:
    """``directory`` at ``bits`` for the block, its old mode restored after."""
    before = directory.stat().st_mode
    directory.chmod(bits)
    try:
        yield
    finally:
        directory.chmod(before)


def names_the_failure(problem: str, directory: Path) -> bool:
    """Whether a problem text names the unreadable directory or the OS error."""
    return str(directory) in problem or "Permission denied" in problem


def test_an_unreadable_produced_input_is_a_cannot_read_problem_on_that_step(arch: Shelf) -> None:
    directory = produced_home(arch.root, FIRST)

    with mode(directory, 0o000):
        node, tally = walk(arch.root, 1, SECOND)

    (child,) = node.children  # type: ignore[attr-defined]
    assert (child.kind, child.home) == ("produced", FIRST)
    (problem,) = child.problems
    assert problem.startswith("cannot read "), problem
    assert names_the_failure(problem, directory), problem
    assert child.children == []
    assert tally.problems == 1  # type: ignore[attr-defined]


def test_an_unlistable_hub_owner_directory_is_a_cannot_read_problem_on_the_root(
    arch: Shelf,
) -> None:
    directory = hub_dir(arch.root).parent

    with mode(directory, LISTABLE_NOT):
        node, tally = walk(arch.root, 1, FIRST)

    (child,) = node.children  # type: ignore[attr-defined]
    assert child.kind == "hub"
    (problem,) = child.problems
    assert problem.startswith("cannot read "), problem
    assert names_the_failure(problem, directory), problem
    assert tally.problems == 1  # type: ignore[attr-defined]


def test_show_reports_an_unreadable_step_as_broken_and_still_lists_files(arch: Shelf) -> None:
    with mode(produced_home(arch.root, FIRST), 0o000):
        result = CliRunner().invoke(app, ["show", SECOND, str(arch.root)])

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    lines = out.splitlines()
    assert lines.count("  lineage: broken (1 problem(s))") == 1, lines
    assert "  files:" in lines, lines
    assert any(line.strip().startswith("problem: cannot read ") for line in lines), lines
