"""No tool rewrites a ``sources.json`` it cannot fully read (spec 0034 criterion 7).

A ``sources.json`` newer than this tool, even one this tool may read
(``min_reader_version`` met), is never written by it: ``sources add``,
``sync``, ``sync --plan``, ``pin`` and ``pair add`` refuse at exit 1
with the existing "newer than this tool, upgrade" message before any
fetch or write, because a rewrite would drop the fields it does not
know. Each command is one wiring case of the strict loader
(``load_sources``), whose rule ``test_sources_store_versions.py`` pins.

These pass before the change too (today every newer file is refused);
they pin that the writers keep the strict loader once the read-only
commands move to the lenient one.
"""

from collections.abc import Callable
from pathlib import Path

import click
import pytest
from git_shapes import git, make_upstream, refs_of
from migrate_shapes import Q4_REL, tree_snapshot
from pairing_shapes import MODEL_ID, Shelf, shelf
from sources_shapes import file_policy, newer_readable_sources, source_dir
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


def add_new(arch: Shelf, tmp_path: Path) -> list[str]:
    stranger = make_upstream(tmp_path, owner="someone", repo="new-engine")
    return ["sources", "add", stranger.url, str(arch.root)]


def sync_all(arch: Shelf, tmp_path: Path) -> list[str]:
    return ["sources", "sync", str(arch.root)]


def sync_plan(arch: Shelf, tmp_path: Path) -> list[str]:
    return ["sources", "sync", str(arch.root), "--plan"]


def pin_older(arch: Shelf, tmp_path: Path) -> list[str]:
    older = git("--git-dir", str(arch.engine.bare), "rev-parse", "main~1")
    return ["sources", "pin", arch.engine.url, older, str(arch.root)]


def pair_add(arch: Shelf, tmp_path: Path) -> list[str]:
    return [
        "pair",
        "add",
        MODEL_ID,
        "--engine",
        arch.engine.url,
        "--commit",
        arch.engine_sha,
        "--file",
        f"{Q4_REL}:primary",
        str(arch.root),
    ]


COMMANDS: dict[str, Callable[[Shelf, Path], list[str]]] = {
    "sources-add": add_new,
    "sources-sync": sync_all,
    "sources-sync-plan": sync_plan,
    "sources-pin": pin_older,
    "pair-add": pair_add,
}


@pytest.mark.parametrize("command", sorted(COMMANDS))
def test_a_writer_refuses_a_newer_readable_sources_json_and_changes_nothing(
    tmp_path: Path, command: str
) -> None:
    arch = shelf(tmp_path)
    arch.engine.commit()  # something a sync would fetch
    newer_readable_sources(arch.root)
    argv = COMMANDS[command](arch, tmp_path)
    sources_before = (arch.root / "sources" / "sources.json").read_bytes()
    refs_before = {u.url: refs_of(source_dir(arch.root, u)) for u in (arch.engine, arch.dep)}
    tree_before = tree_snapshot(arch.root)

    result = runner.invoke(app, argv)

    out = click.unstyle(result.output).lower()
    assert result.exit_code == 1, out
    assert "newer" in out, out
    assert "upgrade" in out, out
    assert (arch.root / "sources" / "sources.json").read_bytes() == sources_before
    assert {u.url: refs_of(source_dir(arch.root, u)) for u in (arch.engine, arch.dep)} == (
        refs_before
    )
    assert not (arch.root / "pairings").exists()
    assert tree_snapshot(arch.root) == tree_before
