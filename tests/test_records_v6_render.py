"""Spec 0030 criterion 9: the rendered record and ``show`` carry the transport.

The file table (``MODEL-RECORD.md`` and ``show``) gains a ``Transport``
column. Checkpoint answer 5: the cell carries the client versions too —
``client-default (huggingface_hub 1.33.0, hf_xet 1.8.2)``, ``hf_xet not
installed`` when absent, and the renderer's ``unknown`` placeholder when
the transport was never recorded. Version strings come from installed
metadata, but a record may have been authored elsewhere, so the cell
still goes through the table scrubber. ``status`` does not change.
``tmp_path`` archives only.
"""

import json

import click
import pytest
from test_replace_readers import table_rows
from typer.testing import CliRunner

from llm_preserver import records
from llm_preserver.cli import app
from llm_preserver.records import FileEntry, ModelRecord, load_record, save_record
from llm_preserver.render import render_model_record

runner = CliRunner()

HUB_VERSION = "1.33.0"
XET_VERSION = "1.8.2"
PATH = "gguf/tiny-chat-Q4_K_M.gguf"


def record_with(sample_record_dict, transport: str | None, cv: dict | None) -> ModelRecord:
    data = sample_record_dict()
    data["artifacts"][0]["files"][0].update(transport=transport, client_versions=cv)
    return ModelRecord.model_validate(data)


def cv(hf_xet: str | None = XET_VERSION) -> dict:
    return {"huggingface_hub": HUB_VERSION, "hf_xet": hf_xet}


def init_archive_dir(tmp_path):
    archive = tmp_path / "archive"
    archive.mkdir()
    assert runner.invoke(app, ["init", str(archive)]).exit_code == 0
    return archive


# --- MODEL-RECORD.md ---------------------------------------------------


def test_the_file_table_header_names_a_transport_column(sample_record_dict):
    header, _ = table_rows(render_model_record(record_with(sample_record_dict, None, None)))

    assert "Transport" in header


def test_the_separator_row_matches_the_wider_header(sample_record_dict):
    lines = render_model_record(record_with(sample_record_dict, None, None)).splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| File |"))
    header = [cell.strip() for cell in lines[start].strip().strip("|").split("|")]
    separator = [cell.strip() for cell in lines[start + 1].strip().strip("|").split("|")]

    assert "Transport" in header
    assert separator == ["---"] * len(header)


@pytest.mark.parametrize(
    ("transport", "versions", "expected"),
    [
        (
            "client-default",
            cv(),
            "client-default (huggingface_hub 1.33.0, hf_xet 1.8.2)",
        ),
        ("http", cv(None), "http (huggingface_hub 1.33.0, hf_xet not installed)"),
        ("http-fallback", cv(), "http-fallback (huggingface_hub 1.33.0, hf_xet 1.8.2)"),
        (None, None, "unknown"),
    ],
)
def test_the_transport_cell_names_the_transport_and_client_versions(
    sample_record_dict, transport, versions, expected
):
    _, rows = table_rows(render_model_record(record_with(sample_record_dict, transport, versions)))

    assert rows[PATH]["Transport"] == expected


def test_saved_model_record_md_carries_the_transport_cell(tmp_path, sample_record_dict):
    save_record(record_with(sample_record_dict, "client-default", cv()), tmp_path)

    rendered = (tmp_path / records.RENDERED_FILENAME).read_text(encoding="utf-8")
    _, rows = table_rows(rendered)
    assert rows[PATH]["Transport"] == "client-default (huggingface_hub 1.33.0, hf_xet 1.8.2)"


def test_a_hostile_version_string_cannot_forge_table_rows_or_columns(sample_record_dict):
    # A copied archive's record is untrusted input: a pipe would add a
    # column and a newline a whole row. Both go through the scrubber.
    versions = {"huggingface_hub": "1.33.0|forged\n| evil.gguf | x |", "hf_xet": None}
    markdown = render_model_record(record_with(sample_record_dict, "http", versions))
    lines = markdown.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("| File |"))
    body = [line for line in lines[start + 2 :] if line.startswith("|")]

    assert len(body) == 1
    assert "Transport" in lines[start]
    assert "huggingface_hub 1.33.0\\|forged \\| evil.gguf \\| x \\|" in body[0]


# --- show --------------------------------------------------------------


def test_show_prints_the_transport_cell(tmp_path, write_model, sample_record_dict):
    archive = init_archive_dir(tmp_path)
    model_dir = write_model(archive, record=None)
    save_record(record_with(sample_record_dict, "client-default", cv()), model_dir)

    result = runner.invoke(app, ["show", "acme/tiny-chat", str(archive)])

    assert result.exit_code == 0
    output = click.unstyle(result.output)
    assert "| client-default (huggingface_hub 1.33.0, hf_xet 1.8.2) |" in output


def test_show_prints_unknown_transport_for_a_v5_record(tmp_path, write_model, sample_record_dict):
    archive = init_archive_dir(tmp_path)
    write_model(archive, sample_record_dict(record_schema_version=5))

    result = runner.invoke(app, ["show", "acme/tiny-chat", str(archive)])

    assert result.exit_code == 0
    _, rows = table_rows(click.unstyle(result.output))
    assert rows[PATH]["Transport"] == "unknown"


# --- status (criterion 9: unchanged) -----------------------------------


def test_status_output_is_unchanged_by_recorded_transports(
    tmp_path, write_model, sample_record_dict
):
    # Differential: the same archive path, first without transport
    # fields, then with them; status must print the same bytes.
    archive = init_archive_dir(tmp_path)
    model_dir = write_model(archive, record=None)
    save_record(record_with(sample_record_dict, None, None), model_dir)
    before = runner.invoke(app, ["status", str(archive)])

    save_record(record_with(sample_record_dict, "http-fallback", cv()), model_dir)
    loaded: FileEntry = load_record(model_dir).artifacts[0].files[0]
    assert loaded.transport == "http-fallback"  # precondition: the v6 fields landed
    assert isinstance(loaded.client_versions, records.ClientVersions)
    after = runner.invoke(app, ["status", str(archive)])

    assert before.exit_code == 0
    assert after.exit_code == 0
    assert after.output == before.output
    on_disk = json.loads((model_dir / records.RECORD_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["artifacts"][0]["files"][0]["transport"] == "http-fallback"
