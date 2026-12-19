"""Coverage of shard sets known only by file name (spec 0041 criteria 1, 4, 5, 6).

With no index and no GGUF header, the ``-of-NNNNN`` total is all there is
and the source says ``filename``. A shard-shaped name with an extension
other than ``.gguf`` or ``.safetensors`` is reported without a count.
Pinned through ``shard_sets_of``.

Expected red (test-first): ``ModuleNotFoundError`` on
``llm_preserver.coverage``, per test.
"""

import json
from pathlib import Path

import pytest
from coverage_shapes import facts, lay_model, named_files, only_set, sets_of, shard_name

from llm_preserver.records import RECORD_FILENAME

HOME = "hf-snapshot"


def lay_names(tmp_path: Path, *names: str) -> Path:
    """A model directory holding ``names`` as opaque payload files."""
    return lay_model(tmp_path, named_files(names), fmt="hf-snapshot")


@pytest.mark.parametrize(
    ("archived", "required", "missing"),
    [
        (["00001-of-00003", "00003-of-00003"], 3, ["00002-of-00003"]),
        (["00001-of-000003", "00003-of-000003"], 3, ["00002-of-000003"]),
        (["00000-of-00003", "00002-of-00003"], 3, ["00001-of-00003"]),
        (["00001-of-00002", "00002-of-00002"], 2, []),
    ],
    ids=["five-digits", "six-digit-total", "counted-from-zero", "complete"],
)
def test_the_total_in_the_names_is_used_when_there_is_no_metadata(
    tmp_path: Path, archived: list[str], required: int, missing: list[str]
) -> None:
    model_dir = lay_names(tmp_path, *(f"{HOME}/model-{part}.safetensors" for part in archived))

    assert facts(only_set(model_dir)) == (
        f"{HOME}/model-*.safetensors",
        "partial" if missing else "complete",
        "filename",
        required,
        2,
        tuple(f"{HOME}/model-{part}.safetensors" for part in missing),
    )


def test_names_disagreeing_on_the_total_use_the_largest_and_say_so(tmp_path: Path) -> None:
    prefix = f"{HOME}/model"
    names = [shard_name(prefix, n, 12, ".safetensors") for n in range(1, 13)]
    names.append(shard_name(prefix, 13, 14, ".safetensors"))

    found = only_set(lay_names(tmp_path, *names))

    assert (found.state, found.source) == ("partial", "filename")
    assert (found.archived, found.required) == (13, 14)
    assert found.missing == (shard_name(prefix, 14, 14, ".safetensors"),)
    assert "12" in found.note
    assert "14" in found.note


@pytest.mark.parametrize(
    ("prefix", "ext"),
    [
        ("gguf/UD-IQ4_XS/GLM-UD-IQ4_XS", ".gguf_file"),
        ("gguf/UD-Q4_K_XL/GLM-UD-Q4_K_XL", ".gguf_file"),
        (f"{HOME}/pytorch_model", ".bin"),
    ],
    ids=["glm-iq4-xs", "glm-q4-k-xl", "pytorch-bin"],
)
def test_a_shard_shaped_name_with_another_extension_gets_no_completeness_claim(
    tmp_path: Path, prefix: str, ext: str
) -> None:
    name = shard_name(prefix, 1, 8, ext)

    found = only_set(lay_names(tmp_path, name))

    assert facts(found) == (f"{prefix}-*{ext}", "unrecognized", None, None, 1, ())
    assert found.held == ((name,),)


def test_the_same_set_name_in_two_folders_is_two_sets(tmp_path: Path) -> None:
    """Taken together the two folders would look like one complete set."""
    first = shard_name(f"{HOME}/a/model", 1, 2, ".safetensors")
    second = shard_name(f"{HOME}/b/model", 2, 2, ".safetensors")

    found = sets_of(lay_names(tmp_path, second, first))

    assert [(each.name, each.archived, each.required) for each in found] == [
        (f"{HOME}/a/model-*.safetensors", 1, 2),
        (f"{HOME}/b/model-*.safetensors", 1, 2),
    ]


@pytest.mark.parametrize(
    "kept_as",
    ["model-00002-of-00002.safetensors.superseded-2026-11-20", "old/model-00002-of-00002.bin"],
    ids=["name-the-tool-writes", "any-name-marked-superseded"],
)
def test_a_superseded_copy_neither_fills_a_gap_nor_forms_a_set(
    tmp_path: Path, kept_as: str
) -> None:
    live = f"{HOME}/model-00001-of-00002.safetensors"
    replaced = f"{HOME}/model-00002-of-00002.safetensors"
    model_dir = lay_names(tmp_path, live, f"{HOME}/{kept_as}")
    record_path = model_dir / RECORD_FILENAME
    record = json.loads(record_path.read_text(encoding="utf-8"))
    record["artifacts"][0]["files"][1].update(superseded_from=replaced, superseded_on="2026-11-20")
    record_path.write_text(json.dumps(record), encoding="utf-8")

    found = only_set(model_dir)

    assert (found.archived, found.required, found.missing) == (1, 2, (replaced,))


def test_a_total_too_large_to_believe_makes_no_completeness_claim(tmp_path: Path) -> None:
    """Every missing shard is listed, so a hub file name must not set the length."""
    found = only_set(lay_names(tmp_path, f"{HOME}/model-1-of-999999999999.safetensors"))

    assert facts(found) == (f"{HOME}/model-*.safetensors", "unrecognized", None, None, 1, ())
    assert found.note


def test_shards_are_counted_by_number_when_two_sets_share_a_name(tmp_path: Path) -> None:
    """Shard 1 of both a 2-part and a 3-part set is one shard, never a third."""
    parts = ["00001-of-00002", "00002-of-00002", "00001-of-00003"]
    one, two, also_one = (f"{HOME}/model-{part}.safetensors" for part in parts)

    found = only_set(lay_names(tmp_path, one, two, also_one))

    assert (found.state, found.archived, found.required) == ("partial", 2, 3)
    assert found.missing == (f"{HOME}/model-00003-of-00003.safetensors",)
    assert found.held == ((one, also_one), (two,))


def test_a_shard_number_past_the_total_does_not_count_toward_it(tmp_path: Path) -> None:
    names = [shard_name(f"{HOME}/model", n, 2, ".safetensors") for n in (1, 5)]
    found = only_set(lay_names(tmp_path, *names))

    assert (found.state, found.archived, found.required) == ("partial", 1, 2)
    assert found.held == ((names[0],),)
    assert found.note
