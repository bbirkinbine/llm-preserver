"""Spec 0027 pass 5: the rendered record shows revisions and superseded rows.

Criterion 7. The rendered record (what ``MODEL-RECORD.md`` holds and
``show`` prints) gains a ``Revision`` column carrying each file's own
commit, and marks superseded rows in their File cell. ``status``'s
change lives in ``test_replace_readers_status.py``; the readers that
already treat superseded copies correctly are pinned in
``test_replace_readers_guards.py``.

A superseded copy's own path (``<name>.superseded-2026-11-20``) already
contains the word and the date, so every marker assertion strips the
path out of the File cell first; otherwise it would pass with no marker
at all. ``tmp_path`` archives only.
"""

import datetime

import click
import pytest
from replace_shapes import (
    COMMIT_A,
    COMMIT_B,
    REPO_ID,
    TEMPLATE,
    TEMPLATE_DATED,
    TEMPLATE_REL,
    TEMPLATE_V2,
    TOKENIZER_REL,
    archived,
    do_pull,
    hub_files,
    model_dir,
    pin_today,
)
from typer.testing import CliRunner

from llm_preserver.cli import app
from llm_preserver.records import ArtifactEntry, FileEntry, ModelRecord
from llm_preserver.render import render_model_record

runner = CliRunner()

ON = datetime.date(2026, 11, 20)
LIVE = "hf-snapshot/chat_template.jinja"
KEPT = "hf-snapshot/chat_template.jinja.superseded-2026-11-20"
OTHER = "hf-snapshot/config.json"
UNKNOWN = "unknown"  # the renderer's placeholder for a None field


# --- helpers -----------------------------------------------------------


def table_rows(markdown: str) -> tuple[list[str], dict[str, dict[str, str]]]:
    """The first file table's header cells and its rows keyed by file path.

    The key is the File cell's first token (paths carry no spaces), so a
    marker appended to a superseded row does not change its key.
    """
    lines = markdown.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| File |"))
    header = _cells(lines[start])
    rows: dict[str, dict[str, str]] = {}
    for line in lines[start + 2 :]:
        if not line.startswith("|"):
            break
        row = dict(zip(header, _cells(line), strict=True))
        rows[row["File"].split()[0]] = row
    return header, rows


def _cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def marker_text(row: dict[str, str], path: str) -> str:
    """The File cell with the path itself removed: what the marker adds."""
    return row["File"].replace(path, "", 1)


def entry(path: str, **fields: object) -> FileEntry:
    data: dict[str, object] = {"path": path, "sha256": "0" * 64, "size": 10, "source": "original"}
    data.update(fields)
    return FileEntry.model_validate(data)


def record_with(*files: FileEntry) -> ModelRecord:
    return ModelRecord(
        name="Hy4-flash",
        hub_id=REPO_ID,
        roles=["chat"],
        artifacts=[
            ArtifactEntry(
                format="hf-snapshot",
                source_repo=f"https://huggingface.co/{REPO_ID}",
                revision=COMMIT_B,
                provenance="verified",
                files=list(files),
            )
        ],
    )


def mixed_record() -> ModelRecord:
    """A live template at B, its superseded copy at A, a file with no revision."""
    return record_with(
        entry(LIVE, revision=COMMIT_B),
        entry(KEPT, revision=COMMIT_A, superseded_from=LIVE, superseded_on=ON),
        entry(OTHER, revision=None),
    )


# --- render: the Revision column (criterion 7) -------------------------


def test_the_file_table_header_names_a_revision_column():
    header, _ = table_rows(render_model_record(mixed_record()))

    assert "Revision" in header
    assert header[0] == "File"


def test_each_row_shows_its_own_full_commit():
    _, rows = table_rows(render_model_record(mixed_record()))

    assert rows[LIVE].get("Revision") == COMMIT_B
    assert rows[KEPT].get("Revision") == COMMIT_A


def test_a_file_with_no_recorded_revision_shows_the_placeholder():
    _, rows = table_rows(render_model_record(mixed_record()))

    assert rows[OTHER].get("Revision") == UNKNOWN


def test_the_separator_row_matches_the_header_width():
    markdown = render_model_record(mixed_record())
    lines = markdown.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| File |"))

    assert "Revision" in _cells(lines[start])
    assert _cells(lines[start + 1]) == ["---"] * len(_cells(lines[start]))


# --- render: the superseded marker (criterion 7) -----------------------


def test_a_superseded_row_is_marked_with_the_word_date_and_former_path():
    _, rows = table_rows(render_model_record(mixed_record()))

    marker = marker_text(rows[KEPT], KEPT)
    assert "superseded" in marker
    assert "2026-11-20" in marker
    assert LIVE in marker


def test_the_marker_reports_the_recorded_date_not_the_name_suffix():
    # The dated name's suffix and superseded_on agree for a tool-made
    # copy; a record where they differ proves the marker reads the field.
    later = datetime.date(2026, 12, 1)
    record = record_with(
        entry(LIVE, revision=COMMIT_B),
        entry(KEPT, revision=COMMIT_A, superseded_from=LIVE, superseded_on=later),
    )
    _, rows = table_rows(render_model_record(record))

    assert "2026-12-01" in marker_text(rows[KEPT], KEPT)


def test_a_live_row_carries_no_superseded_marker():
    _, rows = table_rows(render_model_record(mixed_record()))

    assert "superseded" in marker_text(rows[KEPT], KEPT)
    assert "superseded" not in rows[LIVE]["File"]
    assert "superseded" not in rows[OTHER]["File"]


# --- show and MODEL-RECORD.md after a real replacement -----------------


@pytest.fixture
def replaced(tmp_path, fake_hub_factory, monkeypatch):
    """An archive whose template was replaced at COMMIT_B, the old copy kept."""
    pin_today(monkeypatch)
    root = archived(tmp_path, fake_hub_factory)
    client = fake_hub_factory(files=hub_files({TEMPLATE: TEMPLATE_V2}), commit=COMMIT_B)
    do_pull(root, client, replace=[TEMPLATE])
    return root


def show_rows(archive_root) -> dict[str, dict[str, str]]:
    result = runner.invoke(app, ["show", REPO_ID, str(archive_root)])
    assert result.exit_code == 0, result.output
    _, rows = table_rows(click.unstyle(result.output))
    return rows


def test_show_lists_the_live_file_at_the_new_commit(replaced):
    rows = show_rows(replaced)

    assert rows[TEMPLATE_REL].get("Revision") == COMMIT_B
    assert "superseded" not in rows[TEMPLATE_REL]["File"]


def test_show_lists_the_superseded_copy_at_the_old_commit_and_marks_it(replaced):
    rows = show_rows(replaced)

    kept = rows[TEMPLATE_DATED]
    assert kept.get("Revision") == COMMIT_A
    marker = marker_text(kept, TEMPLATE_DATED)
    assert "superseded" in marker
    assert TEMPLATE_REL in marker


def test_show_keeps_an_unchanged_file_at_its_original_commit(replaced):
    rows = show_rows(replaced)

    assert rows[TOKENIZER_REL].get("Revision") == COMMIT_A


def test_the_written_model_record_markdown_carries_the_column_and_marker(replaced):
    markdown = (model_dir(replaced) / "MODEL-RECORD.md").read_text(encoding="utf-8")
    header, rows = table_rows(markdown)

    assert "Revision" in header
    assert "superseded" in marker_text(rows[TEMPLATE_DATED], TEMPLATE_DATED)
