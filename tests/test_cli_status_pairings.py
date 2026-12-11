"""``status`` coverage marks and engine-sources section (spec 0033 criteria 8, 8a).

Criterion 8: ``status`` gains a ``pairing`` column. A model no pairing
references (its own files or as a companion) reads ``unpaired``; a
paired model shows its latest pairing's id and its state (``recorded``
for every pairing here: none has a ``tests/`` result; ``proven`` is
pinned in ``test_cli_pairing_proven.py``), plus ``closure incomplete``
when that pairing's engine or dependency pin lacks its submodule
closure. An archive that never
used pairings (no ``pairings/``) marks every model ``unpaired``: the
criterion says "every archived model that no pairing references".

Criterion 8a: when the archive has ``sources/``, ``status`` prints one
line per declared source, found here by its URL (the argument ``show
URL`` takes), with its size (``human_size`` of what ``sources list``
reports), its last sync date (or ``never``), its pin count, and how
many pairings use it; a source no pairing uses is ``unpaired``. Counts
are matched as ``N pins`` / ``pins: N`` (any of the usual shapes), not
one exact wording. No ``sources/``, no section.

Rows are found by their first token, the model id, so lineage
indentation does not matter. Output is ``click.unstyle``d and lines
are counted on ``result.output`` alone, never through a stderr merge.

Spec 0034 criterion 3: a source whose recorded sync failure is newer
than its last success reads ``sync failed <date>`` in place of
``synced <date>``.

Expected red (test-first): ``status`` has no pairing column and no
engine section yet (behavior-level AssertionError).
"""

import json
import re
from pathlib import Path

import click
import pytest
from git_shapes import git
from migrate_shapes import Q4, Q4_REL, Q8, Q8_REL, build_directory
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    pair,
    partial_engine,
    read_pairing,
    request,
    shelf,
    write_pairing,
)
from sources_shapes import new_archive, pin, plant_sync_failure
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.pairings.index import scan_pairings
from llm_preserver.pull_preflight import human_size
from llm_preserver.sources.listing import list_sources

runner = CliRunner()


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


def status_text(root: Path) -> str:
    result = runner.invoke(app, ["status", str(root)])
    out = click.unstyle(result.output)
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


def shows_count(line: str, count: int, noun: str) -> bool:
    """``line`` states ``count`` of ``noun`` (``3 pairings``, ``pairings: 3``, ...)."""
    return re.search(rf"\b{count}\s+{noun}|{noun}\w*(\(s\))?\W+{count}\b", line) is not None


# --- Criterion 8: the pairing column. ---


def test_the_header_names_a_pairing_column(arch: Shelf) -> None:
    header = status_text(arch.root).splitlines()[0]

    assert "pairing" in header.split(), header


def test_a_model_no_pairing_references_is_marked_unpaired(arch: Shelf) -> None:
    pair(arch.root, request(arch))  # references only MODEL_ID's own Q4

    line = row(status_text(arch.root), COMPANION_ID)

    assert "unpaired" in line, line
    assert "recorded" not in line, line


def test_a_paired_model_shows_its_latest_pairing_id_and_recorded(arch: Shelf) -> None:
    latest = pair(arch.root, request(arch))
    home = arch.root / "pairings" / MODEL_ID
    older = home / "2020-01-01-llama.cpp"  # sorts first: walk order is not "latest"
    content = read_pairing(home / latest.id)  # type: ignore[attr-defined]
    write_pairing(older, {**content, "id": older.name, "created_at": "2020-01-01T00:00:00Z"})
    readable = {entry.id for entry in scan_pairings(arch.root).pairings}
    assert older.name in readable  # precondition: a real pairing, not an unreadable one

    line = row(status_text(arch.root), MODEL_ID)

    assert f"{latest.id} recorded" in line, line  # type: ignore[attr-defined]
    assert older.name not in line, line
    assert "unpaired" not in line, line
    assert "closure" not in line, line


def test_a_model_referenced_only_as_a_companion_counts_as_paired(arch: Shelf) -> None:
    paired = pair(arch.root, request(arch, files=[f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]))

    line = row(status_text(arch.root), COMPANION_ID)

    assert f"{paired.id} recorded" in line, line  # type: ignore[attr-defined]
    assert "unpaired" not in line, line


def test_a_latest_pairing_with_an_incomplete_closure_says_so_on_the_row(
    arch: Shelf, tmp_path: Path
) -> None:
    url, sha = partial_engine(tmp_path, arch.root)
    partial = pair(arch.root, request(arch, engine=url, commit=sha))

    line = row(status_text(arch.root), MODEL_ID)

    assert partial.id in line, line  # type: ignore[attr-defined]
    assert "closure incomplete" in line, line


def test_an_archive_without_pairings_marks_every_model_unpaired(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    build_directory(root, MODEL_ID, [("gguf", MODEL_ID, {Q4_REL: Q4})])
    build_directory(root, COMPANION_ID, [("gguf", COMPANION_ID, {Q8_REL: Q8})])

    out = status_text(root)

    assert "unpaired" in row(out, MODEL_ID), out
    assert "unpaired" in row(out, COMPANION_ID), out
    assert not (root / "pairings").exists()  # status reads; it never creates


# --- Criterion 8a: the engine-sources section. ---


def test_each_source_line_gives_size_last_sync_pin_count_and_pairings_using_it(
    arch: Shelf,
) -> None:
    for note in ("first route", "second route", "third route"):
        pair(arch.root, request(arch, note=note))  # 3 pairings on one engine pin
    older = git("--git-dir", str(arch.engine.bare), "rev-parse", "main~1")
    pin(arch.root, arch.engine.url, older)  # a second pin no pairing uses
    (listed,) = [s for s in list_sources(arch.root).sources if s.url == arch.engine.url]
    assert listed.last_synced_at is not None

    line = source_line(status_text(arch.root), arch.engine.url)

    assert human_size(listed.size_bytes) in line, line
    assert listed.last_synced_at[:10] in line, line  # at least the date
    assert shows_count(line, 2, "pin"), line
    assert shows_count(line, 3, "pairing"), line
    assert "unpaired" not in line, line


def test_a_dependency_counts_as_using_its_source(arch: Shelf) -> None:
    pair(arch.root, request(arch, depends=[f"{arch.dep.url}@{arch.dep_sha}"]))

    line = source_line(status_text(arch.root), arch.dep.url)

    assert shows_count(line, 1, "pairing"), line
    assert "unpaired" not in line, line


def test_a_source_no_pairing_uses_is_marked_unpaired(arch: Shelf) -> None:
    pair(arch.root, request(arch))  # uses the engine, not the dependency

    line = source_line(status_text(arch.root), arch.dep.url)

    assert "unpaired" in line, line


def test_a_source_never_synced_says_never(arch: Shelf) -> None:
    path = arch.root / "sources" / "sources.json"
    declared = json.loads(path.read_text(encoding="utf-8"))
    for entry in declared["sources"]:
        if entry["url"] == arch.dep.url:
            entry["last_synced_at"] = None
    path.write_text(json.dumps(declared), encoding="utf-8")

    line = source_line(status_text(arch.root), arch.dep.url)

    assert "never" in line, line


@pytest.mark.parametrize(
    ("synced_at", "cell", "not_cell"),
    [
        ("2026-11-20T09:00:00Z", "sync failed 2026-12-01", "synced 2026-11-20"),
        ("2026-12-02T09:00:00Z", "synced 2026-12-02", "sync failed"),
    ],
    ids=["failure-newer", "failure-older"],
)
def test_a_source_whose_last_sync_failed_reads_sync_failed_with_its_date(
    arch: Shelf, synced_at: str, cell: str, not_cell: str
) -> None:
    # Spec 0034 criterion 3: in place of "synced <date>" when the
    # failure is newer than the last success.
    plant_sync_failure(
        arch.root,
        arch.engine.url,
        at="2026-12-01T10:00:00Z",
        error="fetching the engine failed: fatal: could not read from remote repository",
        synced_at=synced_at,
    )

    line = source_line(status_text(arch.root), arch.engine.url)

    assert cell in line, line
    assert not_cell not in line, line


# --- Current behavior the section must keep (passes before and after). ---


def test_an_archive_without_sources_prints_no_engine_section(tmp_path: Path) -> None:
    root = new_archive(tmp_path)
    build_directory(root, MODEL_ID, [("gguf", MODEL_ID, {Q4_REL: Q4})])
    assert not (root / "sources").exists()

    lines = [line for line in status_text(root).splitlines() if line.strip()]

    assert len(lines) == 2, lines  # the header and the one model row
    assert lines[1].split()[0] == MODEL_ID, lines
