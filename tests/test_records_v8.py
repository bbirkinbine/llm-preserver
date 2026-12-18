"""Record schema 8 (spec 0041 criterion 11): the per-artifact acquisition scope.

``ArtifactEntry.acquisition_scope`` is ``{"scope", "revision"}``, or null
for unknown: a record from before the field, a capped pull that left
files out, or a produced version. Unknown is written as an explicit
null, the schema's convention. Which pull records which scope lives in
``test_pull_scope.py``; what a removal does to it in
``test_remove_scope.py``.

Expected red (test-first): records still stamp 7, ``ArtifactEntry`` has
no ``acquisition_scope`` attribute, and a malformed one passes through
as an unknown extra instead of being rejected.
"""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError
from scope_shapes import COMMIT_A

from llm_preserver.records import RECORD_FILENAME, ModelRecord, load_record, save_record


def write_raw(model_dir: Path, record: dict) -> bytes:
    path = model_dir / RECORD_FILENAME
    path.write_text(json.dumps(record), encoding="utf-8")
    return path.read_bytes()


def on_disk(model_dir: Path) -> dict:
    loaded: dict = json.loads((model_dir / RECORD_FILENAME).read_text(encoding="utf-8"))
    return loaded


def with_scope(sample_record_dict, scope: object) -> dict:
    record = sample_record_dict()
    record["artifacts"][0]["acquisition_scope"] = scope
    return record


def test_a_new_record_claims_schema_eight_on_disk(tmp_path: Path, sample_record_dict) -> None:
    save_record(ModelRecord(**sample_record_dict()), tmp_path)

    assert on_disk(tmp_path)["record_schema_version"] == 8


def test_resaving_a_v7_record_stamps_eight_and_writes_the_scope_as_unknown(
    tmp_path: Path, sample_record_dict
) -> None:
    write_raw(tmp_path, sample_record_dict(record_schema_version=7))

    save_record(load_record(tmp_path), tmp_path)

    stored = on_disk(tmp_path)
    assert stored["record_schema_version"] == 8
    assert "acquisition_scope" in stored["artifacts"][0]
    assert stored["artifacts"][0]["acquisition_scope"] is None


def test_a_v7_record_loads_with_an_unknown_scope(tmp_path: Path, sample_record_dict) -> None:
    before = write_raw(tmp_path, sample_record_dict(record_schema_version=7))

    loaded = load_record(tmp_path)

    assert loaded.record_schema_version == 7
    assert loaded.artifacts[0].acquisition_scope is None
    assert (tmp_path / RECORD_FILENAME).read_bytes() == before


@pytest.mark.parametrize("scope", ["whole-repo", "selective"])
def test_a_scope_round_trips_with_fields_a_newer_tool_added(
    tmp_path: Path, sample_record_dict, scope: str
) -> None:
    stored = {"scope": scope, "revision": COMMIT_A, "added_later": "kept"}
    write_raw(tmp_path, with_scope(sample_record_dict, stored))

    loaded = load_record(tmp_path)
    save_record(loaded, tmp_path)

    recorded = loaded.artifacts[0].acquisition_scope
    assert (recorded.scope, recorded.revision) == (scope, COMMIT_A)
    assert on_disk(tmp_path)["artifacts"][0]["acquisition_scope"] == stored


@pytest.mark.parametrize(
    "bad",
    [
        pytest.param({"scope": "partial", "revision": COMMIT_A}, id="scope-outside-vocabulary"),
        pytest.param({"scope": None, "revision": COMMIT_A}, id="scope-null"),
        pytest.param({"scope": "whole-repo", "revision": "main"}, id="revision-is-a-branch"),
        pytest.param({"scope": "whole-repo", "revision": "a" * 39}, id="revision-short"),
        pytest.param({"scope": "whole-repo", "revision": None}, id="revision-null"),
        pytest.param({"scope": "whole-repo"}, id="revision-absent"),
    ],
)
def test_a_record_with_a_malformed_scope_is_rejected(sample_record_dict, bad: dict) -> None:
    with pytest.raises(ValidationError, match="acquisition_scope"):
        ModelRecord(**with_scope(sample_record_dict, bad))
