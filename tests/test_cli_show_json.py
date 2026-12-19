"""``show OWNER/REPO --json`` (spec 0041 criterion 12, ``kind: "model"``).

The document is the spec's ``### JSON fields`` section. What holds for
every command is checked by ``json_read_shapes.run_json``. A source URL is
in ``test_cli_show_json_source.py``, a produced id in
``test_cli_show_json_produced.py``.

Expected red (test-first): ``show`` refuses ``--json``.
"""

import json
from pathlib import Path

import pytest
from coverage_shapes import MODEL_ID as SHARDS_ID
from coverage_shapes import gguf_set, lay_model, shard_name
from json_read_shapes import (
    SCOPE_KEYS,
    as_listed,
    listed_pairings,
    make_unwalkable,
    plant_unreadable_pairing,
    read_json,
    refused,
)
from migrate_shapes import Q4, Q4_REL, build_directory, init_archive_dir
from pairing_shapes import (
    COMPANION_ARG,
    COMPANION_ID,
    MODEL_ID,
    Shelf,
    pair,
    request,
    shelf,
)
from scope_shapes import COMMIT_A, SELECTIVE_A, edit_record, plant_scope

from llm_preserver.records import load_record, save_record

MODEL_KEYS = {
    "kind",
    "archive",
    "model_id",
    "path",
    "integrity",
    "record_problems",
    "record",
    "shard_sets",
    "acquisition_scope",
    "derived_models",
    "pairings",
    "notes",
}
Q8 = "gguf/tiny-Q8_0"


@pytest.fixture(autouse=True)
def _no_archive_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("LLM_PRESERVER_ARCHIVE", raising=False)


@pytest.fixture
def arch(tmp_path: Path) -> Shelf:
    return shelf(tmp_path)


@pytest.fixture
def model_dir(tmp_path: Path) -> Path:
    """A model with one complete and one partial shard set, its record as this tool writes it."""
    payloads = gguf_set(Q8, 3, [1, 3]) | gguf_set("gguf/tiny-Q6_K", 2, [1, 2])
    directory = lay_model(tmp_path, payloads)
    plant_scope(directory, SELECTIVE_A)
    save_record(load_record(directory), directory)
    return directory


def show(root: Path, model_id: str) -> dict:
    data: dict = read_json("show", model_id, str(root))["data"]
    assert set(data) == MODEL_KEYS
    assert data["kind"] == "model"
    return data


def record_on_disk(model_dir: Path) -> dict:
    loaded: dict = json.loads((model_dir / "model-record.json").read_text(encoding="utf-8"))
    return loaded


def test_a_model_is_shown_with_its_record_shard_sets_and_scope(model_dir: Path) -> None:
    root = model_dir.parents[2]

    data = show(root, SHARDS_ID)

    assert (data["archive"], data["model_id"]) == (str(root), SHARDS_ID)
    assert data["path"] == str(model_dir)
    assert data["record"] == record_on_disk(model_dir)
    assert (data["integrity"], data["record_problems"]) == ("not-checked", [])
    sets = {found["name"]: found for found in data["shard_sets"]}
    assert {name: found["state"] for name, found in sets.items()} == {
        f"{Q8}-*.gguf": "partial",
        "gguf/tiny-Q6_K-*.gguf": "complete",
    }
    assert sets[f"{Q8}-*.gguf"]["missing"] == [shard_name(Q8, 2, 3)]
    (scope,) = data["acquisition_scope"]
    assert set(scope) == SCOPE_KEYS
    assert (scope["scope"], scope["revision"]) == ("selective", COMMIT_A)
    assert (data["derived_models"], data["pairings"], data["notes"]) == ([], [], [])


def test_a_newer_records_unknown_fields_are_kept(model_dir: Path) -> None:
    def edit(record) -> None:
        record.update(record_schema_version=99, future_record={"from": "later"})
        record["artifacts"][0]["future_artifact"] = 1
        record["artifacts"][0]["files"][0]["future_file"] = [1, 2]

    edit_record(model_dir, edit)

    data = show(model_dir.parents[2], SHARDS_ID)

    assert data["record"] == record_on_disk(model_dir)
    assert data["record"]["future_record"] == {"from": "later"}
    assert data["record_problems"] == ["newer-record-schema"]
    (note,) = data["notes"]
    assert "record schema 99 is newer" in note


def test_the_archived_models_deriving_from_it_are_listed_by_id(tmp_path: Path) -> None:
    root = init_archive_dir(tmp_path)
    for model_id in (MODEL_ID, "zeta/tune", "beta/quant", "beta/unrelated"):
        build_directory(root, model_id, [("gguf", model_id, {Q4_REL: Q4})])
    for derived in ("zeta/tune", "beta/quant"):
        edit_record(
            root / "models" / derived,
            lambda r: r.update(base_model=MODEL_ID, base_model_source="asserted"),
        )

    assert show(root, MODEL_ID)["derived_models"] == ["beta/quant", "zeta/tune"]


def test_pairings_are_the_entries_pair_list_gives_plus_their_partly_paired_sets(
    arch: Shelf,
) -> None:
    files = [f"{Q4_REL}:primary", f"{COMPANION_ARG}:draft"]
    shared = pair(arch.root, request(arch, files=files))
    broken = plant_unreadable_pairing(arch.root, MODEL_ID)
    listed = listed_pairings(arch.root)
    shared_key = f"{MODEL_ID}/{shared.id}"  # type: ignore[attr-defined]

    owner, companion = show(arch.root, MODEL_ID), show(arch.root, COMPANION_ID)

    assert set(listed) == {shared_key, f"{MODEL_ID}/{broken}"}
    assert as_listed(owner["pairings"]) == listed
    assert as_listed(companion["pairings"]) == {shared_key: listed[shared_key]}
    assert [entry["partly_paired_sets"] for entry in companion["pairings"]] == [[]]
    assert [entry["partly_paired_sets"] for entry in owner["pairings"]] == [[], None]
    assert "1 pairing(s) could not be read" in " ".join(owner["notes"])


def test_pairings_are_null_when_they_cannot_be_read(arch: Shelf) -> None:
    pair(arch.root, request(arch))
    make_unwalkable(arch.root / "pairings")

    data = show(arch.root, MODEL_ID)

    assert data["pairings"] is None
    assert "pairings not read" in " ".join(data["notes"])


@pytest.mark.parametrize(
    ("target", "record"),
    [
        ("nobody/nothing", None),
        ("not-an-id", None),
        (SHARDS_ID, "{not json"),
        (SHARDS_ID, None),
    ],
    ids=["unknown", "malformed", "unreadable-record", "no-record"],
)
def test_a_model_that_cannot_be_shown_is_an_envelope_naming_it(
    model_dir: Path, target: str, record: str | None
) -> None:
    path = model_dir / "model-record.json"
    path.unlink()
    if record is not None:
        path.write_text(record, encoding="utf-8")

    envelope = refused("show", target, str(model_dir.parents[2]))

    assert target in envelope["message"]
    assert envelope["next"] == []


def test_a_directory_that_is_not_an_archive_is_refused_as_an_envelope(tmp_path: Path) -> None:
    assert refused("show", MODEL_ID, str(tmp_path))["next"] == []
