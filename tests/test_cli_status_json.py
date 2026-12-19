"""``status --json``: the model half (spec 0041 criterion 12).

The document is the spec's ``### JSON fields`` section. What holds for
every command (one document, the envelope, the exit code of the text run,
JSON-only stderr) is checked by ``json_read_shapes.run_json``. The
derivation of shard sets, pairing states and scopes is pinned in their own
files; these tests pin that ``status`` carries each as data. The pairing
column and the engine half are in ``test_cli_status_json_engines.py``.

Expected red (test-first): ``status`` refuses ``--json``.
"""

from pathlib import Path

import pytest
from coverage_shapes import MODEL_ID, gguf_set, lay_model, named_files, shard_name
from json_read_shapes import SCOPE_KEYS, SHARD_SET_KEYS, read_json, refused
from migrate_shapes import Q4, Q4_REL, SNAPSHOT, SNAPSHOT_REL, build_directory, init_archive_dir
from produced_shapes import OUTPUT, PRODUCED_ID, admit_version, produced_shelf, version_path
from scope_shapes import COMMIT_B, SELECTIVE_A, WHOLE_B, Scope, edit_record, plant_scope

STATUS_KEYS = {"archive", "models", "engine_sources", "engine_sources_error", "notes"}
MODEL_KEYS = {
    "model_id",
    "version",
    "path",
    "formats",
    "roles",
    "total_size_bytes",
    "base_model",
    "base_model_archived",
    "integrity",
    "record_problems",
    "shard_sets",
    "acquisition_scope",
    "pairing",
}
FROM_THE_RECORD = MODEL_KEYS - {
    *("model_id", "version", "path", "integrity", "record_problems", "pairing")
}
"""Null, never empty, when the record could not be read."""

Q8 = "gguf/tiny-Q8_0"
COMPLETE = gguf_set(Q8, 2, [1, 2])


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


def root_of(model_dir: Path) -> Path:
    return model_dir.parents[2]


def only_model(root: Path) -> dict:
    (model,) = read_json("status", str(root))["data"]["models"]
    assert set(model) == MODEL_KEYS
    return model


def test_a_hub_model_row_is_complete_and_exact(tmp_path: Path) -> None:
    model_dir = lay_model(tmp_path, COMPLETE)
    plant_scope(model_dir, WHOLE_B)
    root = root_of(model_dir)

    data = read_json("status", str(root))["data"]

    assert set(data) == STATUS_KEYS
    assert data["archive"] == str(root)
    assert data["notes"] == []
    assert data["models"] == [
        {
            "model_id": MODEL_ID,
            "version": None,
            "path": str(model_dir),
            "formats": ["gguf"],
            "roles": ["chat"],
            "total_size_bytes": sum(len(content) for content in COMPLETE.values()),
            "base_model": None,
            "base_model_archived": None,
            "integrity": "not-checked",
            "record_problems": [],
            "shard_sets": [
                {
                    "name": f"{Q8}-*.gguf",
                    "state": "complete",
                    "source": "gguf-split-count",
                    "required": 2,
                    "archived": 2,
                    "missing": [],
                    "names_disagree": False,
                    "note": None,
                    "named_by": [],
                }
            ],
            "acquisition_scope": [
                {
                    "format": "gguf",
                    "quantization": None,
                    "source_repo": f"https://huggingface.co/{MODEL_ID}",
                    "scope": "whole-repo",
                    "revision": COMMIT_B,
                }
            ],
            "pairing": {"state": "unpaired", "latest": None, "proven": None},
        }
    ]


@pytest.mark.parametrize(
    ("payloads", "state", "source", "required", "archived", "missing"),
    [
        (
            gguf_set(Q8, 9, [1, 2, 4, 5, 6, 7, 9]),
            "partial",
            "gguf-split-count",
            9,
            7,
            [shard_name(Q8, 3, 9), shard_name(Q8, 8, 9)],
        ),
        (
            named_files([shard_name("gguf/model", 1, 2, ".safetensors")]),
            "partial",
            "filename",
            2,
            1,
            [shard_name("gguf/model", 2, 2, ".safetensors")],
        ),
        (named_files(["gguf/x-00001-of-00008.gguf_file"]), "unrecognized", None, None, 1, []),
    ],
    ids=["partial", "by-name", "unrecognized"],
)
def test_a_gap_names_the_missing_files_and_exits_zero(
    tmp_path: Path,
    payloads: dict[str, bytes],
    state: str,
    source: str | None,
    required: int | None,
    archived: int,
    missing: list[str],
) -> None:
    model = only_model(root_of(lay_model(tmp_path, payloads)))

    (found,) = model["shard_sets"]
    assert set(found) == SHARD_SET_KEYS
    assert (found["state"], found["source"]) == (state, source)
    assert (found["required"], found["archived"]) == (required, archived)
    assert found["missing"] == missing
    assert model["integrity"] == "not-checked"
    assert model["record_problems"] == []


@pytest.mark.parametrize(
    ("content", "problems"),
    [
        (None, {"no-record"}),
        ("{not json", {"record-unreadable"}),
        ('{"record_schema_version": 99}', {"record-unreadable", "newer-record-schema"}),
    ],
    ids=["missing", "unreadable", "newer-and-unreadable"],
)
def test_a_record_that_cannot_be_read_leaves_its_values_null(
    tmp_path: Path, content: str | None, problems: set[str]
) -> None:
    model_dir = lay_model(tmp_path, COMPLETE)
    record = model_dir / "model-record.json"
    record.unlink()
    if content is not None:
        record.write_text(content, encoding="utf-8")

    model = only_model(root_of(model_dir))

    assert {key: model[key] for key in FROM_THE_RECORD} == dict.fromkeys(FROM_THE_RECORD)
    assert (model["model_id"], model["path"]) == (MODEL_ID, str(model_dir))
    assert model["integrity"] == "not-checked"
    assert set(model["record_problems"]) == problems
    assert len(model["record_problems"]) == len(problems)


def test_record_level_gaps_are_record_problems_and_never_integrity(tmp_path: Path) -> None:
    model_dir = lay_model(tmp_path, COMPLETE)

    def edit(record) -> None:
        record.update(license=None, record_schema_version=99, future_field="kept")
        record["artifacts"][0]["files"][0]["sha256"] = None

    edit_record(model_dir, edit)

    model = only_model(root_of(model_dir))

    assert sorted(model["record_problems"]) == [
        "missing-checksums",
        "newer-record-schema",
        "no-license",
    ]
    assert model["integrity"] == "not-checked"
    assert model["formats"] == ["gguf"]


@pytest.mark.parametrize(
    ("planted", "scope", "revision"),
    [
        (WHOLE_B, "whole-repo", COMMIT_B),
        (SELECTIVE_A, "selective", SELECTIVE_A[1] if SELECTIVE_A else None),
        (None, "unknown", None),
    ],
    ids=["whole", "selective", "unknown"],
)
def test_scope_has_one_entry_per_artifact_in_record_order(
    tmp_path: Path, planted: Scope, scope: str, revision: str | None
) -> None:
    artifacts = [
        ("hf-snapshot", MODEL_ID, {SNAPSHOT_REL: SNAPSHOT}),
        ("gguf", MODEL_ID, {Q4_REL: Q4}),
    ]
    model_dir = build_directory(init_archive_dir(tmp_path), MODEL_ID, artifacts)
    plant_scope(model_dir, planted)

    entries = only_model(root_of(model_dir))["acquisition_scope"]

    assert all(set(entry) == SCOPE_KEYS for entry in entries)
    assert [(entry["format"], entry["scope"], entry["revision"]) for entry in entries] == [
        ("hf-snapshot", scope, revision),
        ("gguf", "unknown", None),
    ]


@pytest.mark.parametrize(
    ("base", "archived"),
    [(None, None), ("acme/base", True), ("nobody/else", False)],
    ids=["none-declared", "archived", "not-archived"],
)
def test_the_declared_base_says_whether_it_is_archived(
    tmp_path: Path, base: str | None, archived: bool | None
) -> None:
    model_dir = lay_model(tmp_path, COMPLETE)
    root = root_of(model_dir)
    build_directory(root, "acme/base", [("gguf", "acme/base", {Q4_REL: Q4})])
    if base is not None:
        edit_record(model_dir, lambda r: r.update(base_model=base, base_model_source="asserted"))

    models = read_json("status", str(root))["data"]["models"]

    (model,) = [model for model in models if model["model_id"] == MODEL_ID]
    assert (model["base_model"], model["base_model_archived"]) == (base, archived)
    assert "nobody/else" not in [model["model_id"] for model in models]


def test_produced_versions_follow_the_hub_models_with_their_number(tmp_path: Path) -> None:
    arch = produced_shelf(tmp_path)
    admit_version(arch, tmp_path)

    models = read_json("status", str(arch.root))["data"]["models"]

    assert [(model["model_id"], model["version"]) for model in models] == [
        ("acme/tiny-chat", None),
        ("other/tiny-chat-GGUF", None),
        (PRODUCED_ID, 1),
    ]
    produced = models[2]
    assert set(produced) == MODEL_KEYS
    assert produced["path"] == str(version_path(arch.root))
    assert produced["total_size_bytes"] == len(OUTPUT)
    assert produced["record_problems"] == []  # its license is in the recipe, not the record
    (scope,) = produced["acquisition_scope"]
    assert (scope["scope"], scope["revision"]) == ("not-applicable", None)


def test_an_empty_archive_lists_nothing_rather_than_null(tmp_path: Path) -> None:
    root = init_archive_dir(tmp_path)

    assert read_json("status", str(root))["data"] == {
        "archive": str(root),
        "models": [],
        "engine_sources": [],
        "engine_sources_error": None,
        "notes": [],
    }


def test_paths_are_absolute_for_a_relative_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = root_of(lay_model(tmp_path, COMPLETE))
    monkeypatch.chdir(tmp_path)

    data = read_json("status", root.name)["data"]

    assert Path(data["archive"]).is_absolute()
    assert Path(data["models"][0]["path"]) == root / "models" / MODEL_ID


def test_a_directory_that_is_not_an_archive_is_refused_as_an_envelope(tmp_path: Path) -> None:
    assert refused("status", str(tmp_path))["next"] == []
