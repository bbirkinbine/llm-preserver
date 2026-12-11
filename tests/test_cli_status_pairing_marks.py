"""``status`` marks when pairings or sources cannot be read (spec 0033 pass 3b review).

The pass 3b review decisions (spec ``## Standing decisions``): a
``pairings/`` or ``sources/`` this tool cannot read (a permission
change, a stale network handle) never fails ``status``; the pairing
cells read ``unknown`` and the engine section prints one ``error:``
line. A model with an unreadable pairing filed under it is ``unknown``
and one with a newer-schema pairing is ``newer pairing``: the tool
cannot tell which is latest. A model paired only as a companion names
the owning pairing ``<owner>/<repo>/<id>``. A declared source whose
bare repo is missing or unreadable shows ``missing``, not ``0 B``.

The permission tests skip as root (root reads a mode-0 directory) and
restore the mode afterwards so ``tmp_path`` cleanup works. Output is
``click.unstyle``d; lines are counted on ``result.output`` alone.
"""

import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    corrupt_sources_json,
    pair,
    read_pairing,
    request,
    shelf,
    write_pairing,
)
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.sources.listing import list_sources

runner = CliRunner()

needs_non_root = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads a mode-0 directory"
)


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


@contextmanager
def unreadable(directory: Path) -> Iterator[None]:
    """``directory`` at mode 0 for the block, restored after."""
    mode = directory.stat().st_mode
    directory.chmod(0)
    try:
        yield
    finally:
        directory.chmod(mode)


def status_text(root: Path) -> str:
    result = runner.invoke(app, ["status", str(root)])
    out = click.unstyle(result.output)
    assert result.exception is None or isinstance(result.exception, SystemExit), (
        repr(result.exception),
        out,
    )
    assert result.exit_code == 0, out
    return out


def row(out: str, model_id: str) -> str:
    found = [line for line in out.splitlines() if line.split()[:1] == [model_id]]
    assert len(found) == 1, out
    return found[0]


def source_line(out: str, url: str) -> str:
    found = [line for line in out.splitlines() if url in line]
    assert len(found) == 1, out
    return found[0]


def file_later_pairing(root: Path, model_id: str, name: str, content: object) -> Path:
    """Hand-file a pairing under ``model_id`` whose id sorts after any real one."""
    directory = root / "pairings" / model_id / name
    if isinstance(content, dict):
        return write_pairing(directory, content)
    directory.mkdir(parents=True)
    (directory / "pairing.json").write_text(str(content), encoding="utf-8")
    return directory


def bare_repo(root: Path, url: str) -> Path:
    (found,) = [Path(s.path) for s in list_sources(root).sources if s.url == url]
    assert found.is_dir()  # precondition: the repo is there to take away
    return found


# --- Item 1: an unreadable pairings/ or sources/ never fails status. ---


@needs_non_root
def test_an_unreadable_pairings_dir_marks_every_model_unknown(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    with unreadable(arch.root / "pairings"):
        out = status_text(arch.root)

    assert "unknown" in row(out, MODEL_ID).split(), out
    assert "pairing marks are unknown" in out, out
    assert "pairings unknown" in source_line(out, arch.engine.url), out


@needs_non_root
def test_an_unreadable_sources_dir_prints_one_engine_error_line(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    with unreadable(arch.root / "sources"):
        out = status_text(arch.root)

    errors = [line for line in out.splitlines() if line.strip().startswith("error:")]
    assert len(errors) == 1, out
    assert "recorded" in row(out, MODEL_ID), out  # pairings still read


def test_a_corrupt_sources_json_is_an_engine_error_line_and_status_exits_zero(
    arch: Shelf,
) -> None:
    corrupt_sources_json(arch.root)

    out = status_text(arch.root)

    errors = [line for line in out.splitlines() if line.strip().startswith("error:")]
    assert len(errors) == 1, out
    assert "sources.json" in errors[0], out


# --- Item 3 and the note: unreadable or newer pairings filed under a model. ---


def test_an_unreadable_pairing_filed_under_a_model_marks_it_unknown(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    file_later_pairing(arch.root, MODEL_ID, "2099-01-01-llama.cpp", "{not json")

    out = status_text(arch.root)
    line = row(out, MODEL_ID)

    assert "unknown" in line.split(), line
    assert "recorded" not in line, line
    assert "unpaired" not in line, line
    assert "1 pairing(s) could not be read" in out, out


def test_a_newer_pairing_filed_under_a_model_marks_it_newer_pairing(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch))
    content = read_pairing(arch.root / "pairings" / MODEL_ID / paired.id)  # type: ignore[attr-defined]
    file_later_pairing(
        arch.root, MODEL_ID, "2099-01-01-llama.cpp", {**content, "schema_version": 99}
    )

    out = status_text(arch.root)
    line = row(out, MODEL_ID)

    assert "newer pairing" in line, line
    assert paired.id not in line, line  # type: ignore[attr-defined]
    assert "could not be read" in out, out


# --- Item 4: a companion-only model names the owning pairing. ---


def test_a_companion_only_model_names_the_owner_qualified_pairing(arch: Shelf) -> None:
    shared = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))
    shared_id = shared.id  # type: ignore[attr-defined]

    out = status_text(arch.root)

    assert f"{MODEL_ID}/{shared_id} recorded" in row(out, COMPANION_ID), out
    own = row(out, MODEL_ID)
    assert f" {shared_id} recorded" in own, own
    assert f"/{shared_id}" not in own, own


# --- Item 5: a missing or unreadable bare repo says missing. ---


def test_a_source_whose_bare_repo_is_gone_says_missing(arch: Shelf) -> None:
    listed_path = bare_repo(arch.root, arch.dep.url)
    shutil.rmtree(listed_path)

    line = source_line(status_text(arch.root), arch.dep.url)

    assert "missing" in line.split(), line
    assert "0 B" not in line, line


@needs_non_root
def test_a_source_whose_bare_repo_is_unreadable_says_missing(arch: Shelf) -> None:
    listed_path = bare_repo(arch.root, arch.dep.url)
    with unreadable(listed_path):
        line = source_line(status_text(arch.root), arch.dep.url)

    assert "missing" in line.split(), line
    assert "0 B" not in line, line
