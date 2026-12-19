"""Which shards of a set a pairing leaves out (spec 0042 criteria 1-4).

Pinned through ``llm_preserver.pairings.partly_paired``, which takes a
pairing's file targets and answers from the archive's records. How a set
itself is derived is spec 0041's, in ``test_coverage_*.py``; what the
commands print is in ``test_cli_partly_paired.py``.

Expected red (test-first): ``ModuleNotFoundError`` on
``llm_preserver.pairings.partly_paired``, per test.
"""

import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path

import pytest
from coverage_shapes import gguf_set, gguf_shard, index_file, named_files, shard_name
from migrate_shapes import build_directory, init_archive_dir
from pairing_shapes import shelf
from partly_paired_shapes import MINE, admit_shards
from produced_shapes import PRODUCED_ID

MODEL_ID = "acme/tiny-shards"
Q8 = "gguf/tiny-Q8_0"
OTHER_FILE = "gguf/mmproj.gguf"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    return init_archive_dir(tmp_path)


def lay(root: Path, payloads: Mapping[str, bytes], model_id: str = MODEL_ID) -> Path:
    return build_directory(root, model_id, [("gguf", model_id, payloads)])


def partly(root: Path, paths: Iterable[str], model_id: str = MODEL_ID):
    """The result for a pairing naming ``paths`` of one model."""
    from llm_preserver.pairings.partly_paired import ShardSetBook, partly_paired_sets

    return partly_paired_sets([f"{model_id}/{path}" for path in paths], ShardSetBook(root))


def left_out(found) -> list[tuple[tuple[str, ...], bool]]:
    """A set's unnamed shards as ``(paths, archived)``."""
    return [(shard.paths, shard.archived) for shard in found.not_named]


def q8(number: int, total: int = 3) -> str:
    return shard_name(Q8, number, total)


@pytest.mark.parametrize(
    ("archived", "named", "expected"),
    [
        ([1, 2, 3], [1], [(2, True), (3, True)]),
        ([1, 2], [1], [(2, True), (3, False)]),
        ([2, 3], [2, 3], [(1, False)]),
        ([2, 3], [1], [(2, True), (3, True)]),
    ],
    ids=["archived", "archived-and-not", "never-pulled", "named-shard-no-longer-recorded"],
)
def test_each_shard_not_named_is_listed_and_marked_archived_or_not(
    root: Path, archived: list[int], named: list[int], expected: list[tuple[int, bool]]
) -> None:
    lay(root, gguf_set(Q8, 3, archived))

    result = partly(root, [q8(n) for n in named])

    (found,) = result.sets
    assert (found.model_id, found.name) == (MODEL_ID, f"{Q8}-*.gguf")
    assert (found.required, found.named) == (3, len(named))
    assert left_out(found) == [((q8(n),), held) for n, held in expected]
    assert result.unread is False


@pytest.mark.parametrize(
    "named", [[q8(1), q8(2), q8(3)], [OTHER_FILE]], ids=["named-in-full", "no-shard-named"]
)
def test_a_set_named_in_full_or_not_at_all_is_not_reported(root: Path, named: list[str]) -> None:
    lay(root, {**gguf_set(Q8, 3, [1, 2, 3]), OTHER_FILE: b"projector"})

    result = partly(root, named)

    assert (result.sets, result.unread) == ([], False)


@pytest.mark.parametrize(
    ("named", "expected"),
    [([1], [((q8(2, 2),), True)]), ([1, 2], None), ([5], None)],
    ids=["not-listed", "not-needed", "not-a-shard-of-the-set"],
)
def test_a_file_past_the_total_is_ignored(
    root: Path, named: list[int], expected: list[tuple[tuple[str, ...], bool]] | None
) -> None:
    lay(root, {q8(n, 2): gguf_shard(n, 2) for n in (1, 2, 5)})

    sets = partly(root, [q8(n, 2) for n in named]).sets

    assert [left_out(found) for found in sets] == ([] if expected is None else [expected])


def test_a_number_two_files_carry_is_named_by_either_and_listed_with_both(root: Path) -> None:
    first, second, third = (
        f"gguf/model-{part}.safetensors"
        for part in ("00001-of-00002", "00002-of-00002", "00001-of-00003")
    )
    absent = "gguf/model-00003-of-00003.safetensors"
    lay(root, named_files([first, second, third]))

    (by_either,) = partly(root, [third]).sets
    (by_neither,) = partly(root, [second]).sets

    assert left_out(by_either) == [((second,), True), ((absent,), False)]
    assert left_out(by_neither) == [((first, third), True), ((absent,), False)]
    assert by_neither.not_named[0].path == first


def test_unpadded_shard_numbers_are_listed_in_number_order(root: Path) -> None:
    """Archived and absent shards merge by number: by name, 10 would come before 2."""
    names = [f"gguf/tiny-{n}-of-11.safetensors" for n in range(1, 12)]
    lay(root, named_files([names[n - 1] for n in (1, 3, 10)]))

    (found,) = partly(root, [names[0]]).sets

    assert [shard.path for shard in found.not_named] == names[1:]


def test_a_set_that_cannot_be_counted_lists_only_its_archived_shards(root: Path) -> None:
    names = [shard_name("gguf/tiny-Q4_K", n, 8, ".gguf_file") for n in (1, 2, 3)]
    lay(root, named_files(names))

    (found,) = partly(root, names[:1]).sets

    assert (found.name, found.required, found.named) == ("gguf/tiny-Q4_K-*.gguf_file", None, 1)
    assert left_out(found) == [((names[1],), True), ((names[2],), True)]
    assert partly(root, names).sets == []


def test_an_index_sets_unnamed_files_are_listed_by_path(root: Path) -> None:
    """The index itself is not a shard, so leaving it out is not reported."""
    index = "gguf/model.safetensors.index.json"
    held = named_files(["gguf/text.safetensors", "gguf/vision.safetensors"])
    shards = ["vision.safetensors", "text.safetensors", "audio.safetensors"]
    lay(root, {index: index_file(shards), **held})

    (found,) = partly(root, ["gguf/text.safetensors"]).sets

    assert (found.name, found.required, found.named) == (index, 3, 1)
    assert left_out(found) == [
        (("gguf/audio.safetensors",), False),
        (("gguf/vision.safetensors",), True),
    ]


def test_sets_are_ordered_by_first_named_model_then_set_name(root: Path) -> None:
    from llm_preserver.pairings.partly_paired import ShardSetBook, partly_paired_sets

    q4 = "gguf/tiny-Q4_K"
    lay(root, gguf_set(Q8, 3, [1, 2, 3]) | gguf_set(q4, 2, [1, 2]))
    lay(root, gguf_set("gguf/z", 2, [1]), "zeta/tables")
    targets = [
        f"zeta/tables/{shard_name('gguf/z', 1, 2)}",
        f"{MODEL_ID}/{q8(1)}",
        f"{MODEL_ID}/{shard_name(q4, 1, 2)}",
    ]

    result = partly_paired_sets(targets, ShardSetBook(root))

    assert [(found.model_id, found.name) for found in result.sets] == [
        ("zeta/tables", "gguf/z-*.gguf"),
        (MODEL_ID, f"{q4}-*.gguf"),
        (MODEL_ID, f"{Q8}-*.gguf"),
    ]


def test_a_produced_versions_set_is_named_by_id_and_version(tmp_path: Path) -> None:
    arch = shelf(tmp_path)
    admit_shards(arch, tmp_path)
    version = f"{PRODUCED_ID}/v1"

    (found,) = partly(arch.root, [shard_name(MINE, 1, 3)], version).sets

    assert (found.model_id, found.name, found.required) == (version, f"{MINE}-*.gguf", 3)
    assert left_out(found) == [((shard_name(MINE, n, 3),), True) for n in (2, 3)]


@pytest.mark.parametrize(
    "unread",
    ["beta/damaged", "beta/absent", "@acme/absent/v1"],
    ids=["damaged-record", "hub-model-gone", "produced-version-gone"],
)
def test_a_record_that_cannot_be_read_is_said_and_stops_no_other_set(
    root: Path, unread: str
) -> None:
    from llm_preserver.pairings.partly_paired import ShardSetBook, partly_paired_sets

    lay(root, gguf_set(Q8, 3, [1, 2, 3]))
    damaged = lay(root, gguf_set(Q8, 3, [1]), "beta/damaged")
    (damaged / "model-record.json").write_text("{not json", encoding="utf-8")

    result = partly_paired_sets([f"{unread}/{q8(1)}", f"{MODEL_ID}/{q8(1)}"], ShardSetBook(root))

    assert [found.model_id for found in result.sets] == [MODEL_ID]
    assert result.unread is True


def test_one_book_reads_a_models_shard_sets_once(root: Path) -> None:
    """A run asks about the same model once per pairing, over what may be a network share.

    The payload says 3 shards and the names say 4, so a second read, with
    the payload gone, would answer 4.
    """
    from llm_preserver.pairings.partly_paired import ShardSetBook, partly_paired_sets

    model_dir = lay(root, {q8(n, 4): gguf_shard(n, 3) for n in (1, 2, 3)})
    book = ShardSetBook(root)
    partly_paired_sets([f"{MODEL_ID}/{q8(1, 4)}"], book)
    shutil.rmtree(model_dir)

    (found,) = partly_paired_sets([f"{MODEL_ID}/{q8(2, 4)}"], book).sets

    assert found.required == 3
