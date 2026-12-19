"""Coverage of safetensors sets from ``*.safetensors.index.json`` (spec 0041 criteria 2, 4, 6).

The distinct files an index names, relative to the index's own directory,
are the required set, and the set is named by the index's path. An index
that cannot be used falls back to the file names and says why; it never
raises. Pinned through ``shard_sets_of``.

Expected red (test-first): ``ModuleNotFoundError`` on
``llm_preserver.coverage``, per test.
"""

import json
from pathlib import Path

import pytest
from coverage_shapes import (
    facts,
    index_file,
    lay_model,
    named_files,
    only_set,
    sets_of,
    shard_name,
)

HOME = "hf-snapshot"
INDEX = f"{HOME}/model.safetensors.index.json"
SOURCE = "safetensors-index"
MEASURED_INDEX_BYTES = 13_953_459
"""Size of the dealignai index (spec 0041, External references)."""


def weights(number: int, total: int) -> str:
    """``model-NNNNN-of-NNNNN.safetensors``, as an index names it."""
    return shard_name("model", number, total, ".safetensors")


def lay_snapshot(tmp_path: Path, files: dict[str, bytes]) -> Path:
    return lay_model(tmp_path, files, fmt="hf-snapshot")


def lay_two_of_three(tmp_path: Path, index: bytes) -> Path:
    """Shards 1 and 2 of 3 and ``index``."""
    shards = [f"{HOME}/{weights(n, 3)}" for n in (1, 2)]
    return lay_snapshot(tmp_path, {INDEX: index, **named_files(shards)})


def assert_filename_fallback(model_dir: Path) -> None:
    """Two of three by name, with the reason the index was not used."""
    found = only_set(model_dir)
    name, missing = f"{HOME}/model-*.safetensors", (f"{HOME}/{weights(3, 3)}",)
    assert facts(found) == (name, "partial", "filename", 3, 2, missing)
    assert found.note


def test_an_index_mixing_two_totals_is_one_complete_set(tmp_path: Path) -> None:
    """The dealignai fixture: 44 files ``-of-00044`` and 2 ``-of-00048``."""
    from llm_preserver.coverage import ShardSet

    shards = [weights(n, 44) for n in range(1, 45)] + [weights(45, 48), weights(46, 48)]
    files = named_files(f"{HOME}/{name}" for name in shards)

    found = only_set(lay_snapshot(tmp_path, {INDEX: index_file(shards), **files}))

    assert found.held == tuple((f"{HOME}/{name}",) for name in sorted(shards))
    assert found == ShardSet(
        name=INDEX,
        state="complete",
        source=SOURCE,
        required=46,
        archived=46,
        missing=(),
        note=None,
        held=found.held,
    )


def test_each_component_index_is_its_own_set_relative_to_its_own_folder(tmp_path: Path) -> None:
    shards = [weights(1, 2), weights(2, 2)]
    encoder = f"{HOME}/text_encoder"
    transformer = f"{HOME}/transformer"
    files = named_files([f"{encoder}/{name}" for name in shards] + [f"{transformer}/{shards[0]}"])
    for folder in (transformer, encoder):
        files[f"{folder}/model.safetensors.index.json"] = index_file(shards)

    found = sets_of(lay_snapshot(tmp_path, files))

    assert [facts(each) for each in found] == [
        (f"{encoder}/model.safetensors.index.json", "complete", SOURCE, 2, 2, ()),
        (
            f"{transformer}/model.safetensors.index.json",
            "partial",
            SOURCE,
            2,
            1,
            (f"{transformer}/{shards[1]}",),
        ),
    ]


def test_an_index_with_none_of_its_shards_archived_is_not_a_set(tmp_path: Path) -> None:
    files = {INDEX: index_file([weights(1, 2), weights(2, 2)]), f"{HOME}/config.json": b"{}"}

    assert sets_of(lay_snapshot(tmp_path, files)) == []


def test_a_shard_the_index_does_not_name_is_still_grouped_by_file_name(tmp_path: Path) -> None:
    named = [weights(1, 2), weights(2, 2)]
    vision = f"{HOME}/vision-00001-of-00002.safetensors"
    files = {INDEX: index_file(named), **named_files([*(f"{HOME}/{n}" for n in named), vision])}

    found = sets_of(lay_snapshot(tmp_path, files))

    assert [(each.name, each.state, each.source) for each in found] == [
        (INDEX, "complete", SOURCE),
        (f"{HOME}/vision-*.safetensors", "partial", "filename"),
    ]


BAD_INDEXES = {
    "not-json": b'{"weight_map": {',
    "not-utf-8": b'{"weight_map": {"a": "\xff\xfe"}}',
    "endless-nesting": b"[" * 200_000,
    "top-level-list": json.dumps([weights(1, 3)]).encode(),
    "no-weight-map": b'{"metadata": {}}',
    "weight-map-is-a-list": json.dumps({"weight_map": [weights(1, 3)]}).encode(),
    "value-is-a-number": json.dumps({"weight_map": {"a": weights(1, 3), "b": 7}}).encode(),
    "path-leaves-the-folder": index_file([weights(1, 3), f"../other/{weights(2, 3)}"]),
    "name-that-is-not-text": index_file([weights(1, 3), "x\ud800.safetensors"]),
    "name-with-a-nul": index_file([weights(1, 3), "a\0b"]),
    "name-too-long-for-a-file": index_file([weights(1, 3), f"x-{'9' * 5000}-of-3.safetensors"]),
    "absolute-path": index_file([weights(1, 3), f"/models/{weights(2, 3)}"]),
}


@pytest.mark.parametrize("content", BAD_INDEXES.values(), ids=BAD_INDEXES.keys())
def test_an_unusable_index_falls_back_to_the_file_names_and_says_why(
    tmp_path: Path, content: bytes
) -> None:
    assert_filename_fallback(lay_two_of_three(tmp_path, content))


@pytest.mark.parametrize("on_disk", ["absent", "symlink"])
def test_an_index_that_is_not_a_real_file_falls_back(tmp_path: Path, on_disk: str) -> None:
    model_dir = lay_two_of_three(tmp_path, index_file([weights(1, 3), weights(2, 3)]))
    outside = (model_dir / INDEX).rename(tmp_path / "outside.json")
    if on_disk == "symlink":
        (model_dir / INDEX).symlink_to(outside)

    assert_filename_fallback(model_dir)


def test_an_unusable_index_with_no_shard_shaped_names_reports_no_set(tmp_path: Path) -> None:
    files = {INDEX: b"not json", f"{HOME}/model.safetensors": b"one whole file"}

    assert sets_of(lay_snapshot(tmp_path, files)) == []


def test_an_index_over_the_size_bound_falls_back(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    index = index_file([weights(1, 3), weights(2, 3)])
    model_dir = lay_two_of_three(tmp_path, index + b" " * 4096)
    monkeypatch.setattr("llm_preserver.coverage.safetensors_index.MAX_INDEX_BYTES", 4096)

    assert_filename_fallback(model_dir)


def test_an_index_as_large_as_the_measured_one_is_read(tmp_path: Path) -> None:
    index = index_file([weights(n, 3) for n in (1, 2, 3)]).ljust(MEASURED_INDEX_BYTES)

    assert only_set(lay_two_of_three(tmp_path, index)).source == SOURCE


def test_each_unusable_index_in_a_folder_is_named(tmp_path: Path) -> None:
    other = f"{HOME}/other.safetensors.index.json"
    files = {INDEX: b"x", other: b"y", **named_files([f"{HOME}/{weights(1, 2)}"])}

    note = only_set(lay_snapshot(tmp_path, files)).note

    assert "model.safetensors.index.json" in note
    assert "other.safetensors.index.json" in note
