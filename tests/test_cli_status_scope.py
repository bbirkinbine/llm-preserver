"""``status --models`` / ``--engines``: narrow the view (spec 0033 criterion 8a).

``status`` shows both by default. ``--models`` prints only the model
table and skips the engine section, including its per-repo size walk;
``--engines`` prints only the engine section. Both flags, like neither,
show everything.
"""

from __future__ import annotations

from pathlib import Path

import click
import pytest
from pairing_shapes import MODEL_ID, Shelf, shelf
from typer.testing import CliRunner

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def status(root: Path, *flags: str) -> str:
    result = runner.invoke(app, ["status", *flags, str(root)])
    out = click.unstyle(result.output)
    assert result.exit_code == 0, out
    return out


@pytest.mark.parametrize("flags", [(), ("--models", "--engines")], ids=["neither", "both"])
def test_status_shows_models_and_engines_by_default_or_with_both_flags(
    arch: Shelf, flags: tuple[str, ...]
) -> None:
    out = status(arch.root, *flags)

    assert MODEL_ID in out
    assert "engine sources:" in out
    assert arch.engine.url in out


def test_models_flag_prints_only_the_model_table(
    arch: Shelf, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The engine section's size walk is what makes status slow on a
    # network mount; --models must not run it at all.
    from llm_preserver.cli import status_sources

    def no_engines(*args: object, **kwargs: object) -> list[str]:
        raise AssertionError("status --models built the engine section")

    monkeypatch.setattr(status_sources, "engine_section", no_engines)
    monkeypatch.setattr("llm_preserver.cli.archive_cmds.engine_section", no_engines)

    out = status(arch.root, "--models")

    assert MODEL_ID in out
    assert "engine sources:" not in out
    assert arch.engine.url not in out


def test_engines_flag_prints_only_the_engine_section(arch: Shelf) -> None:
    out = status(arch.root, "--engines")

    assert "engine sources:" in out
    assert arch.engine.url in out
    assert MODEL_ID not in out
    assert "completeness" not in out


def test_engines_flag_on_an_archive_without_sources_says_so(tmp_path: Path) -> None:
    from sources_shapes import new_archive

    root = new_archive(tmp_path)

    out = status(root, "--engines")

    assert "no engine sources" in out
    assert not (root / "sources").exists()
