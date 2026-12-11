"""``show`` when pairings or sources cannot be read (spec 0033 pass 3b review).

``show MODEL_ID`` and ``show URL`` follow ``status``'s pass 3b
decisions (spec ``## Standing decisions``): an unreadable ``pairings/``
never fails the command and never reads as ``unpaired``; a pairing filed
under the model that cannot be read is listed as ``unknown``, a newer
one as ``newer pairing``; a declared source whose bare repo is missing
says ``missing`` instead of a size. Also covered: ``show URL``'s block
for pairings on a commit with no pin record, a URL given with a
trailing ``/``, and ``show MODEL_ID`` stating ``closure incomplete``.

The ``file://`` seam is patched as in ``test_cli_show_pairings.py``.
Permission tests skip as root and restore the mode afterwards.
"""

import json
import os
import shutil
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import click
import pytest
from pairing_shapes import (
    MODEL_ID,
    Shelf,
    pair,
    partial_engine,
    read_pairing,
    request,
    shelf,
    write_pairing,
)
from sources_shapes import file_policy
from typer.testing import CliRunner, Result

from llm_preserver.cli import app
from llm_preserver.sources.listing import list_sources

runner = CliRunner()

needs_non_root = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0, reason="root reads a mode-0 directory"
)


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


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


def show(root: Path, target: str) -> tuple[Result, str]:
    result = runner.invoke(app, ["show", target, str(root)])
    out = click.unstyle(result.output)
    assert result.exception is None or isinstance(result.exception, SystemExit), (
        repr(result.exception),
        out,
    )
    return result, out


def line_with(out: str, text: str) -> str:
    found = [line for line in out.splitlines() if text in line]
    assert len(found) == 1, out
    return found[0]


# --- An unreadable pairings/ (items 1 and 2). ---


@needs_non_root
def test_show_model_with_unreadable_pairings_prints_the_note_and_exits_zero(
    arch: Shelf,
) -> None:
    pair(arch.root, request(arch))
    with unreadable(arch.root / "pairings"):
        result, out = show(arch.root, MODEL_ID)

    assert result.exit_code == 0, out
    assert "pairing marks are unknown" in out, out


@needs_non_root
def test_show_url_with_unreadable_pairings_marks_each_pin_unknown(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    with unreadable(arch.root / "pairings"):
        result, out = show(arch.root, arch.engine.url)

    assert result.exit_code == 0, out
    assert "unpaired" not in out, out
    lines = out.splitlines()
    at = next(i for i, line in enumerate(lines) if arch.engine_sha in line)
    assert lines[at + 1].strip() == "pairings unknown", out


# --- Unreadable or newer pairings filed under the model (item 3). ---


def test_show_model_lists_an_unreadable_pairing_filed_under_it_as_unknown(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    broken = arch.root / "pairings" / MODEL_ID / "2099-01-01-llama.cpp"
    broken.mkdir(parents=True)
    (broken / "pairing.json").write_text("{not json", encoding="utf-8")

    result, out = show(arch.root, MODEL_ID)

    assert result.exit_code == 0, out
    assert "unknown" in line_with(out, broken.name), out


def test_show_model_lists_a_newer_pairing_filed_under_it_as_newer(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch))
    content = read_pairing(arch.root / "pairings" / MODEL_ID / paired.id)  # type: ignore[attr-defined]
    newer = arch.root / "pairings" / MODEL_ID / "2099-01-01-llama.cpp"
    write_pairing(newer, {**content, "id": newer.name, "schema_version": 99})

    result, out = show(arch.root, MODEL_ID)

    assert result.exit_code == 0, out
    assert "newer pairing" in line_with(out, newer.name), out


# --- show MODEL_ID states closure incomplete (item 6). ---


def test_show_model_says_closure_incomplete(arch: Shelf, tmp_path: Path) -> None:
    url, sha = partial_engine(tmp_path, arch.root)
    partial = pair(arch.root, request(arch, engine=url, commit=sha))

    result, out = show(arch.root, MODEL_ID)

    assert result.exit_code == 0, out
    assert "closure incomplete" in line_with(out, partial.id), out  # type: ignore[attr-defined]


# --- show URL (items 5 and 6). ---


def test_show_url_of_a_source_whose_bare_repo_is_gone_says_missing(arch: Shelf) -> None:
    (repo,) = [Path(s.path) for s in list_sources(arch.root).sources if s.url == arch.dep.url]
    shutil.rmtree(repo)

    result, out = show(arch.root, arch.dep.url)

    assert result.exit_code == 0, out
    assert "missing" in line_with(out, "size:"), out
    assert "0 B" not in out, out


def test_show_url_lists_pairings_on_a_commit_with_no_pin_record(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch))
    path = arch.root / "sources" / "sources.json"
    declared = json.loads(path.read_text(encoding="utf-8"))
    for entry in declared["sources"]:
        if entry["url"] == arch.engine.url:
            entry["pins"] = []
    path.write_text(json.dumps(declared), encoding="utf-8")

    result, out = show(arch.root, arch.engine.url)

    assert result.exit_code == 0, out
    lines = out.splitlines()
    block = lines.index("pairings on commits with no pin record:")
    assert arch.engine_sha in lines[block + 1], out
    assert paired.id in lines[block + 2], out  # type: ignore[attr-defined]


def test_show_url_with_a_trailing_slash_finds_the_declared_source(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch))

    result, out = show(arch.root, arch.engine.url + "/")

    assert result.exit_code == 0, out
    assert "not declared" not in out, out
    assert paired.id in out, out  # type: ignore[attr-defined]
