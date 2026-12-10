"""Tests for llm_preserver.records — schema v6 (spec 0030) per-file transport.

Criteria 7 and 8. Each ``FileEntry`` gains two nullable fields:

- ``transport`` — what the tool requested for the transfer:
  ``client-default``, ``http``, or ``http-fallback``. Never ``xet``: the
  client chooses Xet inside ``hf_hub_download`` from a HEAD the tool
  never sees, so the label states only what the tool knows.
- ``client_versions`` — the ``huggingface_hub`` and ``hf_xet`` versions
  the file was fetched with (``hf_xet`` None = not installed).

None means unknown (adopted, reused, cache-copied, or pre-v6 entries are
never back-filled). Nullable fields serialize as explicit ``null``. The
schema bumps to 6 so a v5 tool flags such a record as newer. The new
names are reached through the module (``records.ClientVersions``) so a
missing name fails each test on its own, not the whole file at import.
Rendering, ``show``, and ``status`` live in ``test_records_v6_render.py``.
"""

import datetime
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_preserver import archive, records
from llm_preserver.archive import init_archive, inventory
from llm_preserver.records import (
    RECORD_FILENAME,
    FileEntry,
    ModelRecord,
    load_record,
    save_record,
)
from llm_preserver.replace_resolve import _as_superseded

HUB_VERSION = "1.33.0"
XET_VERSION = "1.8.2"
PATH = "gguf/tiny-chat-Q4_K_M.gguf"


def versions(hf_xet: str | None = XET_VERSION) -> "records.ClientVersions":
    return records.ClientVersions(huggingface_hub=HUB_VERSION, hf_xet=hf_xet)


def record_with_transport(sample_record_dict, transport: str, hf_xet: str | None) -> ModelRecord:
    record = ModelRecord(**sample_record_dict())
    entry = record.artifacts[0].files[0]
    entry.transport = transport
    entry.client_versions = versions(hf_xet)
    return record


def on_disk_entry(model_dir: Path) -> dict:
    data = json.loads((model_dir / RECORD_FILENAME).read_text(encoding="utf-8"))
    return data["artifacts"][0]["files"][0]


# --- schema version ----------------------------------------------------


def test_record_schema_version_is_six() -> None:
    assert records.RECORD_SCHEMA_VERSION == 6


def test_a_new_record_declares_schema_version_six(sample_record_dict) -> None:
    assert ModelRecord(**sample_record_dict()).record_schema_version == 6


# --- defaults and serialization ----------------------------------------


def test_a_file_entry_defaults_transport_and_client_versions_to_unknown() -> None:
    entry = FileEntry(path=PATH, source="original")

    assert entry.transport is None
    assert entry.client_versions is None


def test_unknown_transport_serializes_as_explicit_null(tmp_path: Path, sample_record_dict) -> None:
    save_record(ModelRecord(**sample_record_dict()), tmp_path)

    entry = on_disk_entry(tmp_path)
    assert "transport" in entry
    assert entry["transport"] is None
    assert "client_versions" in entry
    assert entry["client_versions"] is None


def test_an_uninstalled_hf_xet_serializes_as_explicit_null(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(record_with_transport(sample_record_dict, "http", None), tmp_path)

    entry = on_disk_entry(tmp_path)
    assert entry["transport"] == "http"
    assert entry["client_versions"] == {"huggingface_hub": HUB_VERSION, "hf_xet": None}


# --- round trip --------------------------------------------------------


@pytest.mark.parametrize("transport", ["client-default", "http", "http-fallback"])
def test_transport_and_client_versions_round_trip_through_save_and_load(
    tmp_path: Path, sample_record_dict, transport: str
) -> None:
    save_record(record_with_transport(sample_record_dict, transport, XET_VERSION), tmp_path)

    loaded = load_record(tmp_path).artifacts[0].files[0]

    assert loaded.transport == transport
    assert isinstance(loaded.client_versions, records.ClientVersions)
    assert loaded.client_versions.huggingface_hub == HUB_VERSION
    assert loaded.client_versions.hf_xet == XET_VERSION


def test_a_saved_transport_record_claims_v6_on_disk(tmp_path: Path, sample_record_dict) -> None:
    save_record(record_with_transport(sample_record_dict, "client-default", XET_VERSION), tmp_path)

    on_disk = json.loads((tmp_path / RECORD_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["record_schema_version"] == 6


# --- v5 records --------------------------------------------------------


def test_a_v5_record_loads_with_transport_unknown(tmp_path: Path, sample_record_dict) -> None:
    v5 = sample_record_dict(record_schema_version=5)
    (tmp_path / RECORD_FILENAME).write_text(json.dumps(v5), encoding="utf-8")
    before = (tmp_path / RECORD_FILENAME).read_bytes()

    loaded = load_record(tmp_path)

    assert loaded.record_schema_version == 5
    (entry,) = loaded.artifacts[0].files
    assert entry.transport is None
    assert entry.client_versions is None
    assert (tmp_path / RECORD_FILENAME).read_bytes() == before


def test_resaving_a_v5_record_stamps_v6_and_leaves_transport_null(
    tmp_path: Path, sample_record_dict
) -> None:
    # Criterion 7: an entry the pull did not transfer is never
    # back-filled; the re-save writes the field as unknown.
    v5 = sample_record_dict(record_schema_version=5)
    (tmp_path / RECORD_FILENAME).write_text(json.dumps(v5), encoding="utf-8")

    save_record(load_record(tmp_path), tmp_path)

    on_disk = json.loads((tmp_path / RECORD_FILENAME).read_text(encoding="utf-8"))
    assert on_disk["record_schema_version"] == 6
    entry = on_disk["artifacts"][0]["files"][0]
    assert entry["transport"] is None
    assert entry["client_versions"] is None


def test_v5_tool_reads_a_transport_record_as_newer_not_corrupt(
    tmp_path: Path, write_model, sample_record_dict, monkeypatch
) -> None:
    init_archive(tmp_path)
    model_dir = write_model(tmp_path, record=None)
    save_record(record_with_transport(sample_record_dict, "client-default", XET_VERSION), model_dir)
    monkeypatch.setattr(archive, "RECORD_SCHEMA_VERSION", 5)

    (summary,) = inventory(tmp_path)

    assert summary.record_error is False
    assert summary.newer_record_schema is True


# --- validation --------------------------------------------------------


@pytest.mark.parametrize("bad", ["xet", "ftp", "HTTP", "client_default", ""])
def test_a_transport_outside_the_vocabulary_is_rejected(bad: str) -> None:
    # "xet" in particular (criterion 8): the tool cannot observe which
    # path the client took, so the record must never be able to claim it.
    with pytest.raises(ValidationError):
        FileEntry(path=PATH, source="original", transport=bad)


def test_client_versions_that_are_not_an_object_are_rejected() -> None:
    with pytest.raises(ValidationError):
        FileEntry(path=PATH, source="original", transport="http", client_versions="1.33.0")


def test_client_versions_requires_the_huggingface_hub_version() -> None:
    with pytest.raises(ValidationError):
        records.ClientVersions(hf_xet=XET_VERSION)


def test_client_versions_rejects_a_null_huggingface_hub_version() -> None:
    with pytest.raises(ValidationError):
        records.ClientVersions(huggingface_hub=None, hf_xet=XET_VERSION)


def test_client_versions_accepts_hf_xet_not_installed() -> None:
    cv = records.ClientVersions(huggingface_hub=HUB_VERSION, hf_xet=None)

    assert cv.huggingface_hub == HUB_VERSION
    assert cv.hf_xet is None


def test_client_versions_keeps_unknown_fields_like_every_record_model() -> None:
    # A newer tool may record another client's version; a re-save by
    # this one must not drop it (extra="allow").
    cv = records.ClientVersions.model_validate(
        {"huggingface_hub": HUB_VERSION, "hf_xet": XET_VERSION, "hf_transfer": "0.1.9"}
    )

    assert cv.model_dump()["hf_transfer"] == "0.1.9"


# --- superseded copies keep their provenance ---------------------------


def test_a_superseded_copy_keeps_its_transport_and_client_versions() -> None:
    live = FileEntry(
        path="hf-snapshot/chat_template.jinja",
        sha256="a" * 64,
        size=10,
        source="original",
        transport="http",
        client_versions=versions(None),
    )

    copy = _as_superseded(
        live,
        "hf-snapshot/chat_template.jinja.superseded-2026-12-10",
        "hf-snapshot/chat_template.jinja",
        datetime.date(2026, 12, 10),
    )

    assert copy.is_superseded is True
    assert copy.transport == "http"
    assert isinstance(copy.client_versions, records.ClientVersions)
    assert copy.client_versions.huggingface_hub == HUB_VERSION
    assert copy.client_versions.hf_xet is None
