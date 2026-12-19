"""Coverage of GGUF shard sets from ``split.count`` (spec 0041 criteria 1, 3, 4, 6).

The header of one archived shard says how many shards the set needs. A
header that cannot be used falls back to the file names and says why; it
never raises. Pinned through ``shard_sets_of``; the reader is called
directly only for a header decoded by hand and for the "no split key"
answer.

Expected red (test-first): ``ModuleNotFoundError`` on
``llm_preserver.coverage``, per test.
"""

import struct
from pathlib import Path

import pytest
from coverage_shapes import (
    ARRAY,
    MEASURED_TOKENS,
    STRING,
    UINT8,
    UINT16,
    facts,
    gguf_header,
    gguf_key,
    gguf_set,
    gguf_shard,
    gguf_string,
    lay_model,
    only_set,
    sets_of,
    shard_name,
    split_pairs,
)

PREFIX = "gguf/tiny-chat-Q4_K_M"
SET_NAME = f"{PREFIX}-*.gguf"
DEEPSEEK = "gguf/UD-Q8_K_XL/DeepSeek-V4.1-Flash-1214-UD-Q8_K_XL"
MAYA = "gguf/IQ1_S/Maya-IQ1_S"
SOURCE = "gguf-split-count"

# Second shard of nine, written out from the two cited documents rather
# than by coverage_shapes' writer. The count is at byte 69, the offset
# measured on the real DeepSeek shard 2 (spec 0041, External references).
HAND_DECODED_SECOND_SHARD = bytes.fromhex(
    "47475546"  # magic "GGUF"
    "03000000"  # version 3
    "0200000000000000"  # tensor count 2
    "0300000000000000"  # key count 3
    "0800000000000000" + b"split.no".hex() + "02000000"  # uint16
    "0100"  # 0-based: the second shard
    "0b00000000000000" + b"split.count".hex() + "02000000"  # uint16
    "0900"  # 9 shards
    "1300000000000000" + b"split.tensors.count".hex() + "05000000"  # int32
    "64000000"  # 100
)


def test_split_count_is_read_from_a_header_decoded_by_hand(tmp_path: Path) -> None:
    from llm_preserver.coverage.gguf_header import read_split_count

    assert HAND_DECODED_SECOND_SHARD[69:71] == b"\x09\x00"
    path = tmp_path / "second.gguf"
    path.write_bytes(HAND_DECODED_SECOND_SHARD)

    assert read_split_count(path) == 9


def test_a_valid_header_without_the_split_key_has_no_split_count(tmp_path: Path) -> None:
    from llm_preserver.coverage.gguf_header import read_split_count

    path = tmp_path / "whole.gguf"
    pair = gguf_key("general.architecture", STRING, gguf_string(b"llama"))
    path.write_bytes(gguf_header([pair]) + b"tensor data")

    assert read_split_count(path) is None


@pytest.mark.parametrize(
    ("prefix", "count", "archived", "missing"),
    [
        (DEEPSEEK, 9, [1, 2, 3, 4, 5, 6, 7, 9], [8]),
        (MAYA, 5, [4, 5], [1, 2, 3]),
        (PREFIX, 2, [1, 2], []),
    ],
    ids=["deepseek-shard-8-absent", "maya-shards-1-3-absent", "complete"],
)
def test_a_gguf_set_is_counted_against_its_split_count(
    tmp_path: Path, prefix: str, count: int, archived: list[int], missing: list[int]
) -> None:
    from llm_preserver.coverage import ShardSet

    model_dir = lay_model(tmp_path, gguf_set(prefix, count, archived))

    found = only_set(model_dir)

    assert found.held == tuple((shard_name(prefix, number, count),) for number in archived)
    assert found == ShardSet(
        name=f"{prefix}-*.gguf",
        state="partial" if missing else "complete",
        source=SOURCE,
        required=count,
        archived=len(archived),
        missing=tuple(shard_name(prefix, number, count) for number in missing),
        note=None,
        held=found.held,
    )


def test_a_shard_other_than_the_first_is_read_when_one_is_archived(tmp_path: Path) -> None:
    payloads = gguf_set(PREFIX, 3, [1, 2])
    payloads[shard_name(PREFIX, 1, 3)] = b"not a gguf header"

    assert only_set(lay_model(tmp_path, payloads)).source == SOURCE


def test_the_first_shard_alone_is_read_past_a_full_size_tokenizer(tmp_path: Path) -> None:
    first = gguf_shard(1, 4, tokens=MEASURED_TOKENS)
    assert first.index(b"split.count") > 5_762_837

    found = only_set(lay_model(tmp_path, {shard_name(PREFIX, 1, 4): first}))

    assert (found.source, found.archived, found.required) == (SOURCE, 1, 4)


@pytest.mark.parametrize(
    ("named_total", "split_count", "state", "missing_numbers"),
    [(3, 2, "complete", []), (2, 3, "partial", ["00003"])],
    ids=["names-claim-more", "names-claim-fewer"],
)
def test_split_count_wins_over_the_total_in_the_file_names(
    tmp_path: Path, named_total: int, split_count: int, state: str, missing_numbers: list[str]
) -> None:
    payloads = {shard_name(PREFIX, n, named_total): gguf_shard(n, split_count) for n in (1, 2)}

    found = only_set(lay_model(tmp_path, payloads))

    assert (found.state, found.source) == (state, SOURCE)
    assert (found.archived, found.required) == (2, split_count)
    assert [path.split("-of-")[0] for path in found.missing] == [
        f"{PREFIX}-{number}" for number in missing_numbers
    ]


def _endless_arrays() -> bytes:
    """An array of arrays of arrays..., deeper than any call stack, then end of file."""
    return gguf_header([gguf_key("x", ARRAY, struct.pack("<IQ", ARRAY, 1) * 50_000)])


SPLIT_NO, SPLIT_COUNT, _ = split_pairs(2, 9)
HUGE = struct.pack("<Q", 2**62)

BAD_HEADERS = {
    "empty-file": b"",
    "wrong-magic": b"GGML" + gguf_shard(2, 9)[4:],
    "big-endian": (
        b"GGUF"
        + struct.pack(">IQQ", 3, 1, 1)
        + struct.pack(">Q", 11)
        + b"split.count"
        + struct.pack(">IH", UINT16, 9)
    ),
    "cut-inside-the-count": gguf_shard(2, 9)[:70],
    "absurd-key-length": gguf_header([HUGE + b"split.count"]),
    "absurd-string-length": gguf_header([gguf_key("x", STRING, HUGE + b"abc")]),
    "absurd-key-count": gguf_header([SPLIT_NO], key_count=2**63),
    "absurd-array-length": gguf_header(
        [gguf_key("x", ARRAY, struct.pack("<I", UINT8) + HUGE), SPLIT_COUNT]
    ),
    "unknown-value-type": gguf_header([gguf_key("x", 99, b"\x00" * 8), SPLIT_COUNT]),
    "endless-nested-arrays": _endless_arrays(),
    "count-is-a-string": gguf_header([gguf_key("split.count", STRING, gguf_string(b"9"))]),
}


@pytest.mark.parametrize("content", BAD_HEADERS.values(), ids=BAD_HEADERS.keys())
def test_an_unusable_header_falls_back_to_the_file_names_and_says_why(
    tmp_path: Path, content: bytes
) -> None:
    found = only_set(lay_model(tmp_path, {shard_name(PREFIX, 2, 3): content}))

    missing = (shard_name(PREFIX, 1, 3), shard_name(PREFIX, 3, 3))
    assert facts(found) == (SET_NAME, "partial", "filename", 3, 1, missing)
    assert found.note


def test_only_one_shard_of_a_set_is_read(tmp_path: Path) -> None:
    """The preferred shard is unusable; the readable first shard is not tried after it."""
    payloads = gguf_set(PREFIX, 3, [1, 2])
    payloads[shard_name(PREFIX, 2, 3)] = b"not a gguf header"

    found = only_set(lay_model(tmp_path, payloads))

    assert found.source == "filename"
    assert found.note


def test_a_header_past_the_size_bound_is_not_read_to_its_end(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_dir = lay_model(tmp_path, {shard_name(PREFIX, 1, 3): gguf_shard(1, 3, tokens=2000)})
    monkeypatch.setattr("llm_preserver.coverage.gguf_header.MAX_HEADER_BYTES", 4096)

    found = only_set(model_dir)

    assert (found.source, found.required) == ("filename", 3)
    assert found.note


def test_the_size_bound_covers_the_header_not_the_weights(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_dir = lay_model(tmp_path, {shard_name(PREFIX, 2, 3): gguf_shard(2, 3, weights=100_000)})
    monkeypatch.setattr("llm_preserver.coverage.gguf_header.MAX_HEADER_BYTES", 4096)

    assert only_set(model_dir).source == SOURCE


def test_a_recorded_shard_missing_on_disk_is_not_a_coverage_gap(tmp_path: Path) -> None:
    """``verify`` reports the absent file; the set is judged by what the record names."""
    model_dir = lay_model(tmp_path, gguf_set(PREFIX, 3, [1, 2, 3]))
    (model_dir / shard_name(PREFIX, 2, 3)).unlink()

    assert facts(only_set(model_dir)) == (SET_NAME, "complete", SOURCE, 3, 3, ())


@pytest.mark.parametrize("linked", ["file", "directory"])
def test_a_symlinked_shard_is_not_followed(tmp_path: Path, linked: str) -> None:
    rel = shard_name(PREFIX, 2, 3)
    model_dir = lay_model(tmp_path, {rel: gguf_shard(2, 9)})
    outside = tmp_path / "outside"
    if linked == "file":
        (model_dir / rel).rename(outside)
        (model_dir / rel).symlink_to(outside)
    else:
        (model_dir / "gguf").rename(outside)
        (model_dir / "gguf").symlink_to(outside, target_is_directory=True)

    found = only_set(model_dir)

    assert (found.source, found.required) == ("filename", 3)


def test_a_split_count_of_zero_is_no_split_count(tmp_path: Path) -> None:
    """llama.cpp leaves 0 in a file merged from shards."""
    found = only_set(lay_model(tmp_path, {shard_name(PREFIX, 2, 3): gguf_shard(2, 0)}))

    assert (found.source, found.archived, found.required) == ("filename", 1, 3)
    assert "does not hold" not in found.note


@pytest.mark.parametrize(
    ("old", "new", "expected"),
    [
        ([1, 2], [1, 2], [("complete", 2, 2), ("partial", 2, 3)]),
        ([2], [1], [("partial", 1, 2), ("partial", 1, 3)]),
    ],
    ids=["re-split-half-pulled", "one-of-each"],
)
def test_two_splits_of_one_quant_are_two_sets(
    tmp_path: Path, old: list[int], new: list[int], expected: list[tuple[str, int, int]]
) -> None:
    """Merged, they would read as one complete set (spec 0041 D6)."""
    found = sets_of(lay_model(tmp_path, gguf_set(PREFIX, 2, old) | gguf_set(PREFIX, 3, new)))

    assert [each.name for each in found] == [
        f"{PREFIX}-*-of-00002.gguf",
        f"{PREFIX}-*-of-00003.gguf",
    ]
    assert [(each.state, each.archived, each.required) for each in found] == expected
