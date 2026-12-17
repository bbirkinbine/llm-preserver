"""The runtime-view surface is gone from the CLI (spec 0040 criteria 1-3).

``views`` is no longer a command, ``discover`` no longer knows
``--match-ollama`` / ``--search`` / ``--limit``, and ``migrate`` no
longer knows ``--view-dest`` or prints anything about view trees. Each
is refused by the parser itself (exit 2, "No such command" / "No such
option"), not by a hand-written message, which is what tells a removed
flag from one the command still defines and rejects in some mode.

Everything else about ``discover`` and ``migrate`` is pinned where it
always was (``test_cli_discover*.py``, ``test_cli_migrate*.py``).

Output is ``click.unstyle``d before every substring assert; line
positions are read from stdout alone, never through ``combined_output``.

Expected red (test-first): the command and flags still exist, so each
test fails on a behavior-level AssertionError: ``views`` reports a
missing ``--dest`` and is listed in ``--help``, ``--match-ollama`` runs
match mode, ``--search`` / ``--limit`` get the "only applies together
with --match-ollama" refusal, ``--view-dest`` is accepted, and the
preview ends with the stale-view note.
"""

import re
from pathlib import Path

import click
import pytest
from migrate_shapes import (
    RENAME_DIR_ID,
    init_archive_dir,
    output_of,
    pure_rename_archive,
    split_archive,
    stdout_of,
    tree_snapshot,
)
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


def install_fake_hub(monkeypatch: pytest.MonkeyPatch, client: object) -> None:
    """Swap the CLI's hub-client seam for a fake (see test_cli_pull.py)."""
    import llm_preserver.cli as cli_module

    monkeypatch.setattr(cli_module, "HubClient", lambda: client)


@pytest.fixture
def unmigrated(tmp_path: Path) -> Path:
    """An archive ``migrate`` has work in: one pure rename and one split."""
    root = init_archive_dir(tmp_path)
    pure_rename_archive(root)
    split_archive(root)
    return root


# --- criterion 1: views ------------------------------------------------------


def test_views_is_an_unknown_command(tmp_path: Path) -> None:
    archive = init_archive_dir(tmp_path)
    dest = tmp_path / "view"

    result = runner.invoke(app, ["views", str(archive), "--dest", str(dest)])

    out = output_of(result)
    assert result.exit_code == 2, out
    assert "No such command" in out
    assert "views" in out
    assert not dest.exists()


def test_top_level_help_does_not_list_views() -> None:
    result = runner.invoke(app, ["--help"])

    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    # The first word of each row in the help's command table.
    commands = set(re.findall(r"^\W*([a-z][a-z-]*)\s{2,}\S", out, re.MULTILINE))
    assert {"status", "show", "verify", "migrate", "discover"} <= commands, out  # control
    assert "views" not in commands


# --- criterion 2: discover --match-ollama, --search, --limit -----------------


@pytest.mark.parametrize(
    ("flag", "value"),
    [("--match-ollama", "bge-m3"), ("--search", "bge"), ("--limit", "50")],
)
def test_discover_rejects_the_match_mode_flags_as_unknown_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_hub_factory, flag: str, value: str
) -> None:
    archive = init_archive_dir(tmp_path)
    client = fake_hub_factory(search_results=[])
    install_fake_hub(monkeypatch, client)

    result = runner.invoke(app, ["discover", "tiny", str(archive), flag, value])

    out = output_of(result)
    assert result.exit_code == 2, out
    assert f"No such option: {flag}" in out
    assert client.search_calls == []


# --- criterion 3: migrate --view-dest and the view lines in the preview -------


def test_migrate_rejects_view_dest_as_an_unknown_option(unmigrated: Path, tmp_path: Path) -> None:
    before = tree_snapshot(unmigrated)

    result = runner.invoke(
        app, ["migrate", str(unmigrated), "--plan", "--view-dest", str(tmp_path / "view")]
    )

    out = output_of(result)
    assert result.exit_code == 2, out
    assert "No such option: --view-dest" in out
    assert tree_snapshot(unmigrated) == before


def test_migrate_preview_ends_at_its_totals_line_and_says_nothing_of_views(
    unmigrated: Path,
) -> None:
    result = runner.invoke(app, ["migrate", str(unmigrated), "--plan"])

    assert result.exit_code == 0, output_of(result)
    lines = stdout_of(result).rstrip().splitlines()
    assert any(RENAME_DIR_ID in line for line in lines)  # control: the plan was printed
    assert re.fullmatch(r"2 directories to convert, .+ moving", lines[-1]), lines[-1]
    assert not re.search(r"\bviews?\b", output_of(result), re.IGNORECASE)
