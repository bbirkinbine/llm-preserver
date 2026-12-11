"""Spec 0032 review decisions A and B: the ``local_derivative`` flag guards.

A: a flagged artifact that *also* records a ``source_repo`` refuses the
migration, naming the directory, instead of being moved into the
upstream's directory and merged into its record (which dropped the
flag and every hand-written provenance field).

B: ``pull``'s v1-era adoption (a same-format artifact with no
``source_repo`` is "this pull's own history") skips an entry flagged
``local_derivative: true``, so a later pull of a hub repo never folds
hub files into the owner's derivative.
"""

from pathlib import Path

import pytest
from local_derivative_shapes import DERIVATIVE_FIELDS, DERIVATIVE_PAYLOADS, set_artifact_fields
from migrate_shapes import build_directory, init_archive_dir

from llm_preserver.hub.types import RepoInfo
from llm_preserver.migrate import MigrateError, plan_migration
from llm_preserver.pull_record import update_record
from llm_preserver.records import ArtifactEntry, FileEntry, ModelRecord

UPSTREAM_ID = "Qwen/tiny-chat"
UPSTREAM_URL = "https://huggingface.co/Qwen/tiny-chat"
FLAGGED_ID = "local-private/x"


def test_a_flagged_artifact_with_a_source_repo_refuses_the_run(tmp_path: Path) -> None:
    root = init_archive_dir(tmp_path)
    model_dir = build_directory(
        root, FLAGGED_ID, [("hf-snapshot", UPSTREAM_ID, DERIVATIVE_PAYLOADS)]
    )
    set_artifact_fields(model_dir, 0, dict(DERIVATIVE_FIELDS))

    with pytest.raises(MigrateError) as excinfo:
        plan_migration(root)

    message = str(excinfo.value)
    assert FLAGGED_ID in message
    assert "local_derivative" in message


def test_an_unflagged_artifact_with_a_foreign_source_still_plans_a_move(tmp_path: Path) -> None:
    # Pins kept behavior: only the flag changes the outcome.
    root = init_archive_dir(tmp_path)
    build_directory(root, FLAGGED_ID, [("hf-snapshot", UPSTREAM_ID, DERIVATIVE_PAYLOADS)])

    plan = plan_migration(root)

    assert [unit.model_id for unit in plan.units] == [FLAGGED_ID]


def _record_with(extra: dict[str, object]) -> ModelRecord:
    derivative = ArtifactEntry.model_validate(
        {
            "format": "hf-snapshot",
            "source_repo": None,
            "provenance": "hashed-locally",
            "files": [{"path": "exl3/model.safetensors", "source": "generated"}],
            **extra,
        }
    )
    return ModelRecord(name="tiny-chat", hub_id=UPSTREAM_ID, roles=[], artifacts=[derivative])


def _pull_snapshot(record: ModelRecord) -> ModelRecord:
    info = RepoInfo(commit="a" * 40, files=[], base_model=None, pipeline_tag=None, license=None)
    entry = FileEntry(path="model.safetensors", source="original")
    return update_record(record, info, UPSTREAM_ID, "Qwen", "tiny-chat", [], "hf-snapshot", [entry])


def test_pull_does_not_adopt_a_flagged_derivative(tmp_path: Path) -> None:
    record = _pull_snapshot(_record_with(dict(DERIVATIVE_FIELDS)))

    derivative, pulled = record.artifacts
    assert derivative.source_repo is None
    assert [f.path for f in derivative.files] == ["exl3/model.safetensors"]
    assert (derivative.model_extra or {}).get("local_derivative") is True
    assert pulled.source_repo == UPSTREAM_URL
    assert [f.path for f in pulled.files] == ["model.safetensors"]


def test_pull_still_adopts_an_unflagged_v1_artifact(tmp_path: Path) -> None:
    # Pins kept behavior: the v1-era merge is unchanged without the flag.
    record = _pull_snapshot(_record_with({}))

    (only,) = record.artifacts
    assert only.source_repo == UPSTREAM_URL
    assert sorted(f.path for f in only.files) == ["exl3/model.safetensors", "model.safetensors"]
