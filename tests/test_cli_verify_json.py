"""``verify --json``: the model audit (spec 0041 criterion 12).

The document is the spec's ``### JSON fields`` section. What holds for
every command (one document, the envelope, the exit code of the text run,
JSON-only stderr) is checked by ``json_read_shapes.run_json``. The audit's
rules are pinned in ``test_verify*.py``; these tests pin that each finding
is data. Scoping, ``--staging``, interrupts and progress are in
``test_cli_verify_json_runs.py``; the source, pairing and produced sections
in ``test_cli_verify_json_sections.py`` and
``test_cli_verify_json_produced.py``.

Expected red (test-first): ``verify`` refuses ``--json``.
"""

from pathlib import Path

import pytest
from coverage_shapes import gguf_set, lay_model, shard_name
from json_read_shapes import events_named, next_argvs, read_json, run_json
from migrate_shapes import (
    Q4,
    Q4_REL,
    Q8,
    Q8_REL,
    RENAME_DIR_ID,
    RENAME_TARGET_ID,
    init_archive_dir,
    pure_rename_archive,
)
from scope_shapes import COMMIT_B, WHOLE_B, edit_record, plant_scope
from sources_shapes import write_marker

from llm_preserver.archive import SCHEMA_VERSION

MODEL_ID = "acme/tiny-chat"
VERIFY_KEYS = {
    "archive",
    "mode",
    "repo",
    "finished",
    "manifests_not_rewritten",
    "models",
    "produced",
    "engine_sources",
    "pairings",
    "abandoned_downloads",
    "notes",
}
MODEL_KEYS = {
    "model_id",
    "path",
    "integrity",
    "layout",
    "offending_repo",
    "problems",
    "unhashed",
    "unrecorded",
    "manifest_regenerated",
    "manifest_error",
    "record_problems",
    "shard_sets",
    "acquisition_scope",
}


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def model_dir(tmp_path: Path) -> Path:
    """One intact model with two files, in an archive holding nothing else."""
    return lay_model(tmp_path, {Q4_REL: Q4, Q8_REL: Q8}, model_id=MODEL_ID)


def root_of(model_dir: Path) -> Path:
    return model_dir.parents[2]


def only_model(envelope: dict) -> dict:
    assert set(envelope["data"]) == VERIFY_KEYS
    (model,) = envelope["data"]["models"]
    assert set(model) == MODEL_KEYS
    found: dict = model
    return found


def test_a_clean_full_run_is_complete_and_exact(model_dir: Path) -> None:
    plant_scope(model_dir, WHOLE_B)
    root = root_of(model_dir)

    envelope = read_json("verify", str(root))

    assert envelope["next"] == []
    assert envelope["data"] == {
        "archive": str(root),
        "mode": "full",
        "repo": None,
        "finished": True,
        "manifests_not_rewritten": False,
        "models": [
            {
                "model_id": MODEL_ID,
                "path": str(model_dir),
                "integrity": "valid",
                "layout": "ok",
                "offending_repo": None,
                "problems": [],
                "unhashed": [],
                "unrecorded": [],
                "manifest_regenerated": True,
                "manifest_error": None,
                "record_problems": [],
                "shard_sets": [],
                "acquisition_scope": [
                    {
                        "format": "gguf",
                        "quantization": None,
                        "source_repo": f"https://huggingface.co/{MODEL_ID}",
                        "scope": "whole-repo",
                        "revision": COMMIT_B,
                    }
                ],
            }
        ],
        "produced": None,
        "engine_sources": None,
        "pairings": None,
        "abandoned_downloads": [],
        "notes": [],
    }


def test_a_quick_run_reads_complete_and_leaves_the_manifest(model_dir: Path) -> None:
    envelope = read_json("verify", str(root_of(model_dir)), "--quick")

    model = only_model(envelope)
    assert envelope["data"]["mode"] == "quick"
    assert (model["integrity"], model["manifest_regenerated"]) == ("complete", False)


def test_a_manifest_that_already_matched_is_not_called_regenerated(model_dir: Path) -> None:
    root = str(root_of(model_dir))
    read_json("verify", root)

    assert only_model(read_json("verify", root))["manifest_regenerated"] is False


@pytest.mark.parametrize(
    ("damaged", "integrity"),
    [(bytes(reversed(Q4)), "invalid"), (None, "incomplete")],
    ids=["changed", "gone"],
)
def test_drift_is_data_naming_the_file_and_why(
    model_dir: Path, damaged: bytes | None, integrity: str
) -> None:
    (model_dir / Q4_REL).unlink()
    if damaged is not None:
        (model_dir / Q4_REL).write_bytes(damaged)

    model = only_model(read_json("verify", str(root_of(model_dir)), code=5))

    assert model["integrity"] == integrity
    (problem,) = model["problems"]
    assert set(problem) == {"path", "detail"}
    assert problem["path"] == Q4_REL
    assert problem["detail"]


@pytest.mark.parametrize(
    ("content", "word"), [(None, "no-record"), ("{not json", "record-unreadable")]
)
def test_a_model_without_a_readable_record_has_null_record_values(
    model_dir: Path, content: str | None, word: str
) -> None:
    record = model_dir / "model-record.json"
    record.unlink()
    if content is not None:
        record.write_text(content, encoding="utf-8")

    model = only_model(read_json("verify", str(root_of(model_dir)), code=5))

    assert (model["integrity"], model["record_problems"]) == (word, [word])
    assert (model["shard_sets"], model["acquisition_scope"]) == (None, None)


def test_unhashed_and_unrecorded_files_are_listed_beside_a_clean_verdict(model_dir: Path) -> None:
    def edit(record) -> None:
        record["license"] = None
        record["artifacts"][0]["files"][0]["sha256"] = None

    edit_record(model_dir, edit)
    (model_dir / "gguf" / "stray.bin").write_bytes(b"nobody recorded this")

    model = only_model(read_json("verify", str(root_of(model_dir))))

    assert (model["integrity"], model["problems"]) == ("valid", [])
    assert (model["unhashed"], model["unrecorded"]) == ([Q4_REL], ["gguf/stray.bin"])
    assert sorted(model["record_problems"]) == ["missing-checksums", "no-license"]


def test_an_unmigrated_layout_gives_the_migrate_plan_command(tmp_path: Path) -> None:
    root = init_archive_dir(tmp_path)
    pure_rename_archive(root)

    envelope = read_json("verify", str(root), code=1)

    model = only_model(envelope)
    assert (model["model_id"], model["integrity"]) == (RENAME_DIR_ID, "valid")
    assert (model["layout"], model["offending_repo"]) == ("unmigrated", RENAME_TARGET_ID)
    assert next_argvs(envelope) == [["llm-preserver", "migrate", str(root), "--plan"]]


@pytest.mark.parametrize(("argv", "integrity"), [([], "valid"), (["--quick"], "complete")])
def test_a_missing_shard_is_listed_and_changes_no_verdict(
    tmp_path: Path, argv: list[str], integrity: str
) -> None:
    prefix = "gguf/tiny-Q8_0"
    model_dir = lay_model(tmp_path, gguf_set(prefix, 3, [1, 3]))

    model = only_model(read_json("verify", str(root_of(model_dir)), *argv))

    assert model["integrity"] == integrity
    assert model["shard_sets"] == [
        {
            "name": f"{prefix}-*.gguf",
            "state": "partial",
            "source": "gguf-split-count",
            "required": 3,
            "archived": 2,
            "missing": [shard_name(prefix, 2, 3)],
            "names_disagree": False,
            "note": None,
            "named_by": [],
        }
    ]


def test_a_manifest_that_cannot_be_written_is_data_and_an_event(model_dir: Path) -> None:
    (model_dir / "manifest-sha256.txt").mkdir()

    envelope, events = run_json("verify", str(root_of(model_dir)))

    model = only_model(envelope)
    assert (model["integrity"], model["manifest_regenerated"]) == ("valid", False)
    assert model["manifest_error"]
    assert events_named(events, "manifest-not-refreshed") == [
        {
            "event": "manifest-not-refreshed",
            "model_id": MODEL_ID,
            "error": model["manifest_error"],
        }
    ]


def test_a_newer_archive_marker_says_the_manifests_were_left_alone(model_dir: Path) -> None:
    root = root_of(model_dir)
    newer = {"tool": "llm-preserver", "schema_version": SCHEMA_VERSION + 1, "min_reader_version": 2}
    write_marker(root, newer)

    envelope = read_json("verify", str(root))

    model = only_model(envelope)
    assert envelope["data"]["manifests_not_rewritten"] is True
    assert (model["integrity"], model["manifest_regenerated"]) == ("valid", False)
