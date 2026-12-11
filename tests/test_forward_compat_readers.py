"""Every read-only command reads newer-readable files (spec 0034 criterion 7).

A ``sources.json`` or ``pairing.json`` whose ``schema_version`` is newer
than this tool but whose ``min_reader_version`` is not is read as a
current file, its unknown fields ignored at every nesting level:
``status``, ``show`` (a URL and a model), ``sources list``, ``pair
list``, ``verify``, and ``remove``'s paired-file check all work on it
as they do on a current file. The rule itself is pinned at the loaders
(``test_sources_store_versions.py``, ``test_pairings_model.py``); each
test here proves one entry point is wired to the lenient reader.

The archive under test is the pairings shelf with one pairing (engine
plus a dependency), then both files rewritten the way a newer,
still-readable tool would write them (``newer_readable_sources``,
``newer_readable_pairing``).

Expected red (test-first): this tool refuses both files as newer
(behavior-level AssertionError: exit 1, ``newer pairing``, or a
``RemoveError`` where the paired-file check should run).
"""

import json
from dataclasses import dataclass
from pathlib import Path

import click
import pytest
from migrate_shapes import Q4_REL
from pairing_shapes import (
    MMPROJ_REL,
    MODEL_ID,
    Shelf,
    newer_readable_pairing,
    pair,
    read_pairing,
    request,
    shelf,
)
from sources_shapes import file_policy, future_keys, newer_readable_sources
from typer.testing import CliRunner, Result

from llm_preserver.cli import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def _cli_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)
    monkeypatch.setattr("llm_preserver.cli.sources_cmd.URL_POLICY", file_policy())


@dataclass
class Future:
    """The shelf after a newer, still-readable tool rewrote both files."""

    arch: Shelf
    pairing_id: str


@pytest.fixture
def future(tmp_path: Path) -> Future:
    arch = shelf(tmp_path)
    paired = pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))
    directory = Path(paired.path)  # type: ignore[attr-defined]
    rewritten = newer_readable_pairing(read_pairing(directory))
    (directory / "pairing.json").write_text(json.dumps(rewritten, indent=2), encoding="utf-8")
    newer_readable_sources(arch.root)
    return Future(arch=arch, pairing_id=directory.name)


def run(*argv: str) -> tuple[Result, str]:
    result = runner.invoke(app, list(argv))
    return result, click.unstyle(result.output)


def lines_with(out: str, text: str) -> list[str]:
    return [line for line in out.splitlines() if text in line]


def test_status_shows_the_engine_section_and_the_pairing_mark(future: Future) -> None:
    arch = future.arch

    result, out = run("status", str(arch.root))

    assert result.exit_code == 0, out
    (model_row,) = [line for line in out.splitlines() if line.split()[:1] == [MODEL_ID]]
    assert f"{future.pairing_id} recorded" in model_row, out
    (engine_line,) = lines_with(out, arch.engine.url)
    assert "synced" in engine_line, out
    assert "error" not in out.lower(), out
    assert "could not be read" not in out, out


def test_show_url_lists_the_source_its_pin_and_the_pairing(future: Future) -> None:
    arch = future.arch

    result, out = run("show", arch.engine.url, str(arch.root))

    assert result.exit_code == 0, out
    assert f"source: {arch.engine.url}" in out.splitlines(), out
    assert arch.engine_sha in out, out
    assert lines_with(out, future.pairing_id), out


def test_show_model_lists_the_pairing_as_recorded(future: Future) -> None:
    arch = future.arch

    result, out = run("show", MODEL_ID, str(arch.root))

    assert result.exit_code == 0, out
    (line,) = lines_with(out, future.pairing_id)
    assert "newer" not in line, out
    assert arch.engine_sha in out, out


def test_sources_list_lists_every_source(future: Future) -> None:
    arch = future.arch

    result, _ = run("sources", "list", str(arch.root), "--json")

    assert result.exit_code == 0, result.output
    doc = json.loads(result.stdout)
    assert [s["url"] for s in doc["data"]["sources"]] == [arch.engine.url, arch.dep.url]
    assert future_keys(doc["data"]) == []


def test_pair_list_lists_the_pairing_as_recorded(future: Future) -> None:
    arch = future.arch

    result, _ = run("pair", "list", MODEL_ID, str(arch.root), "--json")

    assert result.exit_code == 0, result.output
    (entry,) = json.loads(result.stdout)["data"]["pairings"]
    assert (entry["id"], entry["state"]) == (future.pairing_id, "recorded")
    assert entry["closure_incomplete"] is False
    assert entry["pairing"]["engine"]["pin"] == arch.engine_sha
    assert future_keys(entry["pairing"]) == []


def test_verify_checks_both_sections_and_exits_zero(future: Future) -> None:
    arch = future.arch

    result, out = run("verify", str(arch.root))

    assert result.exit_code == 0, out
    (engine_line,) = lines_with(out, f"source {arch.engine.url}")
    assert "intact" in engine_line, out
    (pairing_line,) = lines_with(out, f"pairing {MODEL_ID} {future.pairing_id}")
    assert "intact" in pairing_line, out


def test_remove_proceeds_for_an_unpaired_file_and_refuses_the_paired_one(future: Future) -> None:
    from llm_preserver.remove import plan_removal
    from llm_preserver.remove.pairing_guard import PairedFilesError

    root = future.arch.root

    planned = plan_removal(root, MODEL_ID, [MMPROJ_REL])
    with pytest.raises(PairedFilesError) as info:
        plan_removal(root, MODEL_ID, [Q4_REL])

    assert {entry.path for entry in planned.files} == {MMPROJ_REL}
    assert info.value.pairings == [(MODEL_ID, future.pairing_id)]
    assert future.pairing_id in str(info.value)
