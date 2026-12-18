"""Record schema 7 (spec 0036 criterion 15, Notes "Record schema 7").

A produced version's record marks its artifacts and files with
provenance ``produced`` and carries a ``produced`` block naming the
version and the recipe SHA-256 (``llm_preserver.records.produced_info.
ProducedInfo(version, recipe_sha256, recipe_schema_version)``, reached
as ``ModelRecord.produced``). Hub records carry ``produced: null``, the
schema's explicit-null convention. A re-saved v6 hub record is stamped
with the current schema, as the v5 and v6 bumps did. The records
``admit`` writes are pinned in ``test_admit.py``. The literal schema
version lives in ``test_records_v8.py``, the newest schema's file; the
stamps below assert ``RECORD_SCHEMA_VERSION``.

Expected red (test-first): ``records.produced_info`` does not exist
(ModuleNotFoundError naming the planned module), ``produced`` is not a
provenance value, and records still stamp 6.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from llm_preserver.records import (
    RECORD_FILENAME,
    RECORD_SCHEMA_VERSION,
    ArtifactEntry,
    FileEntry,
    ModelRecord,
    load_record,
    save_record,
)

RECIPE_SHA = "c" * 64


def produced_info(**overrides: object) -> object:
    from llm_preserver.records.produced_info import ProducedInfo

    fields: dict[str, object] = {
        "version": 2,
        "recipe_sha256": RECIPE_SHA,
        "recipe_schema_version": 1,
    }
    fields.update(overrides)
    return ProducedInfo(**fields)  # type: ignore[arg-type]


def produced_record(sample_record_dict) -> ModelRecord:
    data = sample_record_dict(hub_id="@acme/tiny-chat-q4", license=None)
    artifact = data["artifacts"][0]
    artifact.update(source_repo=None, revision=None, provenance="produced")
    for entry in artifact["files"]:
        entry["provenance"] = "produced"
    return ModelRecord(**data, produced=produced_info())


def on_disk(model_dir: Path) -> dict:
    loaded: dict = json.loads((model_dir / RECORD_FILENAME).read_text(encoding="utf-8"))
    return loaded


def test_a_saved_record_claims_the_current_schema_on_disk(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(ModelRecord(**sample_record_dict()), tmp_path)

    assert on_disk(tmp_path)["record_schema_version"] == RECORD_SCHEMA_VERSION


def test_resaving_a_v6_hub_record_stamps_the_current_schema(
    tmp_path: Path, sample_record_dict
) -> None:
    (tmp_path / RECORD_FILENAME).write_text(
        json.dumps(sample_record_dict(record_schema_version=6)), encoding="utf-8"
    )

    save_record(load_record(tmp_path), tmp_path)

    assert on_disk(tmp_path)["record_schema_version"] == RECORD_SCHEMA_VERSION


def test_produced_is_a_provenance_for_artifacts_and_files() -> None:
    entry_produced = FileEntry(
        path="gguf/x.gguf", sha256="a" * 64, size=3, source="original", provenance="produced"
    )
    artifact = ArtifactEntry(format="gguf", provenance="produced", files=[entry_produced])

    assert entry_produced.provenance == "produced"
    assert artifact.provenance == "produced"


def test_a_produced_record_round_trips_its_version_block(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(produced_record(sample_record_dict), tmp_path)

    stored = on_disk(tmp_path)
    loaded = load_record(tmp_path)

    assert stored["produced"] == {
        "version": 2,
        "recipe_sha256": RECIPE_SHA,
        "recipe_schema_version": 1,
    }
    assert stored["artifacts"][0]["provenance"] == "produced"
    assert loaded.produced is not None  # type: ignore[attr-defined]
    assert loaded.produced.version == 2  # type: ignore[attr-defined]
    assert loaded.produced.recipe_sha256 == RECIPE_SHA  # type: ignore[attr-defined]
    assert loaded.artifacts[0].files[0].provenance == "produced"


def test_a_hub_record_serializes_produced_as_explicit_null(
    tmp_path: Path, sample_record_dict
) -> None:
    save_record(ModelRecord(**sample_record_dict()), tmp_path)

    stored = on_disk(tmp_path)
    assert "produced" in stored
    assert stored["produced"] is None


@pytest.mark.parametrize(
    "bad",
    [
        {"recipe_sha256": "not-a-sha"},
        {"recipe_sha256": "c" * 63},
        {"version": 0},
    ],
)
def test_a_version_block_that_cannot_name_a_version_is_rejected(bad: dict) -> None:
    with pytest.raises(ValidationError):
        produced_info(**bad)
