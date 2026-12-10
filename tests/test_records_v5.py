"""Tests for llm_preserver.records — schema v5 (spec 0027) superseded copies.

``pull --replace`` keeps the archived copy of a changed file under a
dated name instead of discarding it. The copy stays in
``artifact.files`` as an ordinary ``FileEntry`` with two new fields:

- ``superseded_from`` — the archive-relative path it used to occupy,
  checked by the same path validator as ``path``;
- ``superseded_on`` — the UTC date of the replacement.

Both or neither, and ``superseded_from`` must differ from ``path``.
``is_superseded`` is a derived property, never stored. The schema bumps
to 5 so a v4 tool, which keeps the unknown fields via ``extra="allow"``,
flags the record as newer. v4 records load untouched.
"""

import datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_preserver import archive
from llm_preserver.archive import init_archive, inventory
from llm_preserver.records import (
    RECORD_FILENAME,
    RECORD_SCHEMA_VERSION,
    FileEntry,
    ModelRecord,
    load_record,
    save_record,
)

OLD_PATH = "hf-snapshot/chat_template.jinja"
COPY_PATH = "hf-snapshot/chat_template.jinja.superseded-2026-11-20"
ON = datetime.date(2026, 11, 20)
OLD_SHA = "a" * 64
OLD_REVISION = "b" * 40


def superseded_entry(**overrides) -> dict:
    entry = {
        "path": COPY_PATH,
        "sha256": OLD_SHA,
        "size": 17250,
        "source": "original",
        "provenance": "hashed-locally",
        "revision": OLD_REVISION,
        "superseded_from": OLD_PATH,
        "superseded_on": "2026-11-20",
    }
    entry.update(overrides)
    return entry


def test_record_schema_version_is_at_least_five() -> None:
    assert RECORD_SCHEMA_VERSION >= 5


def test_a_new_record_declares_the_current_schema_version(sample_record_dict) -> None:
    assert ModelRecord(**sample_record_dict()).record_schema_version == RECORD_SCHEMA_VERSION


def test_a_plain_file_entry_is_not_superseded() -> None:
    entry = FileEntry(path=OLD_PATH, source="original")

    assert entry.superseded_from is None
    assert entry.superseded_on is None
    assert entry.is_superseded is False


def test_a_superseded_entry_carries_both_fields_and_reports_superseded() -> None:
    entry = FileEntry(**superseded_entry())

    assert entry.superseded_from == OLD_PATH
    assert entry.superseded_on == ON
    assert isinstance(entry.superseded_on, datetime.date)
    assert entry.is_superseded is True


def test_superseded_from_without_superseded_on_is_rejected() -> None:
    with pytest.raises(ValidationError):
        FileEntry(**superseded_entry(superseded_on=None))


def test_superseded_on_without_superseded_from_is_rejected() -> None:
    with pytest.raises(ValidationError):
        FileEntry(**superseded_entry(superseded_from=None))


def test_superseded_from_equal_to_path_is_rejected() -> None:
    with pytest.raises(ValidationError):
        FileEntry(**superseded_entry(path=OLD_PATH, superseded_from=OLD_PATH))


@pytest.mark.parametrize(
    "bad_from",
    [
        "",
        "/etc/passwd",
        "../outside.jinja",
        "hf-snapshot/../../outside.jinja",
        "hf-snapshot\\chat_template.jinja",
        "hf-snapshot/chat\ntemplate.jinja",
        "hf-snapshot/chat\x9btemplate.jinja",
        "model-record.json",
    ],
)
def test_superseded_from_is_checked_by_the_path_validator(bad_from: str) -> None:
    with pytest.raises(ValidationError):
        FileEntry(**superseded_entry(superseded_from=bad_from))


def test_is_superseded_is_derived_and_never_serialized() -> None:
    entry = FileEntry(**superseded_entry())
    dumped = json.loads(entry.model_dump_json())

    assert entry.is_superseded is True
    assert "is_superseded" not in dumped
    assert dumped["superseded_from"] == OLD_PATH
    assert dumped["superseded_on"] == "2026-11-20"


def record_with_superseded_copy(sample_record_dict) -> dict:
    record = sample_record_dict()
    record["artifacts"][0]["format"] = "hf-snapshot"
    record["artifacts"][0]["files"] = [
        {
            "path": OLD_PATH,
            "sha256": "c" * 64,
            "size": 17235,
            "source": "original",
            "provenance": "hashed-locally",
            "revision": "d" * 40,
        },
        superseded_entry(),
    ]
    return record


def test_a_superseded_entry_round_trips_through_save_and_load(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(ModelRecord(**record_with_superseded_copy(sample_record_dict)), tmp_path)

    loaded = load_record(tmp_path)

    current, copy = loaded.artifacts[0].files
    assert current.is_superseded is False
    assert copy.is_superseded is True
    assert copy.path == COPY_PATH
    assert copy.superseded_from == OLD_PATH
    assert copy.superseded_on == ON
    assert copy.sha256 == OLD_SHA
    assert copy.size == 17250
    assert copy.provenance == "hashed-locally"
    assert copy.revision == OLD_REVISION


def test_a_saved_superseded_record_claims_at_least_v5_on_disk(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(ModelRecord(**record_with_superseded_copy(sample_record_dict)), tmp_path)

    on_disk = json.loads((tmp_path / RECORD_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["record_schema_version"] >= 5
    copy = on_disk["artifacts"][0]["files"][1]
    assert copy["superseded_from"] == OLD_PATH
    assert copy["superseded_on"] == "2026-11-20"


def test_v4_record_still_loads_unchanged(tmp_path: Path, sample_record_dict) -> None:
    v4 = sample_record_dict(record_schema_version=4)
    (tmp_path / RECORD_FILENAME).write_text(json.dumps(v4), encoding="utf-8")
    before = (tmp_path / RECORD_FILENAME).read_bytes()

    loaded = load_record(tmp_path)

    assert loaded.record_schema_version == 4
    assert all(not entry.is_superseded for entry in loaded.artifacts[0].files)
    assert (tmp_path / RECORD_FILENAME).read_bytes() == before


def test_v4_tool_reads_a_superseded_record_as_newer_not_corrupt(
    tmp_path: Path, write_model, sample_record_dict, monkeypatch
) -> None:
    # A v4 tool keeps unknown fields (extra="allow"), so the record
    # loads; what tells its reader those fields exist is the claim of a
    # schema newer than its own.
    init_archive(tmp_path)
    model_dir = write_model(tmp_path, record=None)
    save_record(ModelRecord(**record_with_superseded_copy(sample_record_dict)), model_dir)
    monkeypatch.setattr(archive, "RECORD_SCHEMA_VERSION", 4)

    (summary,) = inventory(tmp_path)

    assert summary.record_error is False
    assert summary.newer_record_schema is True
